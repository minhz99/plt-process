# -*- coding: utf-8 -*-
"""
Sinh file Excel tính toán đi kèm phần Word "Giải pháp tiết kiệm năng lượng".

File gồm:
    Thông tin   Giá điện, hệ số TOE/CO₂, giả định phân tích kinh tế, năm cơ sở
    Tổng hợp    Danh sách giải pháp theo đúng thứ tự trong báo cáo, liên kết tới
                từng sheet giải pháp; tổng tiềm năng tiết kiệm, tổng đầu tư
    Nhóm        Tổng hợp theo nhóm I/II/III bằng COUNTIF/SUMIF
    GP01, GP02… Mỗi giải pháp một sheet: bảng thông số kỹ thuật, bảng chi phí
                đầu tư (thành tiền = số lượng × đơn giá), thông số kinh tế, dòng tiền
                theo năm và các chỉ tiêu NPV, IRR, B/C, thời gian hoàn vốn

Quy ước phân tích kinh tế giống module finance (và bảng tính Excel gốc):
chi phí vận hành năm đầu 2% vốn đầu tư (nếu file gốc không ghi), tăng 10%/năm;
tiết kiệm chi phí tăng 5%/năm; hoàn vốn chiết khấu nội suy trên NPV cộng dồn.
"""
from __future__ import annotations

import os
import re
from datetime import datetime

from openpyxl.styles import Font

from modules.ktnl import finance
from modules.ktnl.loader_gp import GROUP_NAME, Block, GpData, Solution, _eco_params
from modules.ktnl.vnnum import is_num, norm_text
from modules.ktnl.xlsx_kit import (FMT_1, FMT_2, FMT_3, FMT_INT, FMT_PCT, FMT_PCT2, FONT_NAME,
                                   Sheet, add_sheet, addr, close_enough, col, new_workbook,
                                   sheet_ref)

YEARS_MIN = 20          # số năm tối thiểu của bảng dòng tiền, để sửa tuổi thọ vẫn tính đúng

ECO_RESULT_PATTERNS = {
    "payback": r"hoàn vốn giản đơn",
    "dpayback": r"hoàn vốn (có )?chiết khấu",
    "irr": r"irr|hoàn vốn nội tại",
    "npv": r"npv|hiện tại thuần",
    "bc": r"b/c|lợi ích/chi phí",
}


def _eco_results(s: Solution) -> dict:
    """Các chỉ tiêu kinh tế ghi trong bảng của file gốc, để đối chiếu."""
    out: dict = {}
    blk = s.block("eco")
    if blk is None:
        return out
    for row in blk.rows:
        label = row.text(1).lower()
        val = row.cells[-1].value if row.cells else None
        if not is_num(val):
            continue
        for key, pat in ECO_RESULT_PATTERNS.items():
            if key not in out and re.search(pat, label):
                out[key] = float(val)
                break
    return out


class _Globals:
    """Ô dùng chung trên sheet Thông tin."""
    price = toe = co2 = om_rate = om_growth = escalation = base_toe = ""
    price_val = toe_val = co2_val = 0.0


# ══════════════════════ Hàm chính ══════════════════════

def build_gp_xlsx(data: GpData, out_path: str, *, base_year_toe: float | None = None,
                  base_year_label: str | None = None) -> dict:
    """
    Ghi file Excel tính toán phần giải pháp, theo đúng danh sách và thứ tự đã chọn.

    Args:
        data: Dữ liệu giải pháp, đã áp dụng lựa chọn của người dùng (apply_selection).
        out_path: Đường dẫn file .xlsx.
        base_year_toe: Tổng tiêu thụ năng lượng năm cơ sở để tính tỷ lệ tiết kiệm.

    Returns:
        dict: Danh sách sheet và ghi chú.
    """
    wb = new_workbook()
    used: set[str] = set()
    notes: list[str] = []
    sh_info = add_sheet(wb, "Thông tin", used)
    sh_sum = add_sheet(wb, "Tổng hợp", used)
    sh_grp = add_sheet(wb, "Nhóm", used)
    g = _write_info(sh_info, data, base_year_toe, base_year_label)

    refs: list[tuple[Solution, dict | None, str | None]] = []
    for s in data.solutions:
        if s.library_only:
            refs.append((s, None, None))
            notes.append(f"Giải pháp {s.index} lấy từ thư viện, chưa có số liệu tính toán.")
            continue
        sh = add_sheet(wb, f"GP{s.index:02d}", used)
        refs.append((s, _write_solution(sh, s, g, notes), sh.title))

    _write_summary(sh_sum, data, refs, g)
    _write_groups(sh_grp, refs, sh_sum)
    if notes or data.warnings:
        sh_info.gap()
        sh_info.caption("Ghi chú và cảnh báo")
        for w in list(data.warnings) + notes:
            c = sh_info.ws.cell(row=sh_info.row, column=1, value="• " + w)
            c.font = Font(name=FONT_NAME, size=10, color="C00000")
            sh_info.row += 1
    wb.active = 1
    wb.save(out_path)
    return {"file": out_path, "sheets": wb.sheetnames, "notes": notes}


# ══════════════════════ Thông tin chung ══════════════════════

def _write_info(sh: Sheet, data: GpData, base_toe, base_label) -> _Globals:
    sh.title_line("FILE TÍNH TOÁN - GIẢI PHÁP TIẾT KIỆM NĂNG LƯỢNG", 16)
    for k, v in (("Đơn vị", data.company or "-"),
                 ("File dữ liệu gốc", os.path.basename(data.source_file or "") or "-"),
                 ("Số giải pháp", len(data.solutions)),
                 ("Ngày lập", datetime.now().strftime("%d/%m/%Y %H:%M"))):
        sh.put(sh.row, 1, k, bold=True)
        sh.put(sh.row, 2, v, align="left")
        sh.row += 1
    sh.gap()
    sh.legend()

    g = _Globals()
    toe = data.constants.get("toe", {})
    co2 = data.constants.get("co2", {})
    sh.caption("Thông số dùng chung")
    r = sh.row
    for i, h in enumerate(["Thông số", "Đơn vị", "Giá trị"], 1):
        sh.head(r, i, h)
    lines = [
        ("price", "Giá điện bình quân", "VNĐ/kWh", data.elec_price, FMT_INT),
        ("toe", "Hệ số quy đổi điện sang TOE", "TOE/kWh", toe.get("điện", 0.0001543), "0.0000000"),
        ("co2", "Hệ số phát thải CO₂ của lưới điện", "tCO₂/MWh", co2.get("điện", 0.6187), "0.0000"),
        ("om_rate", "Chi phí vận hành năm đầu (khi file gốc không ghi)", "% vốn đầu tư",
         finance.OM_RATE, FMT_PCT),
        ("om_growth", "Mức tăng chi phí vận hành mỗi năm", "%/năm", finance.OM_GROWTH, FMT_PCT),
        ("escalation", "Mức tăng giá năng lượng (tiết kiệm) mỗi năm", "%/năm",
         finance.PRICE_ESCALATION, FMT_PCT),
        ("base_toe", f"Tổng tiêu thụ năng lượng {base_label or 'năm cơ sở'}", "TOE",
         base_toe, FMT_1),
    ]
    for i, (key, label, unit, val, fmt) in enumerate(lines, 1):
        rr = r + i
        sh.put(rr, 1, label)
        sh.put(rr, 2, unit, align="center")
        sh.inp(rr, 3, val, fmt)
        setattr(g, key, sheet_ref(sh, rr, 3))
        if key in ("price", "toe", "co2") and is_num(val):
            setattr(g, key + "_val", float(val))
    sh.row = r + len(lines) + 2
    if data.elec_year_kwh:
        sh.put(sh.row, 1, "Điện năng tiêu thụ năm cơ sở")
        sh.put(sh.row, 2, "kWh/năm", align="center")
        sh.inp(sh.row, 3, data.elec_year_kwh, FMT_INT)
        sh.row += 2
    sh.widths(52, 16, 18, 14)
    return g


# ══════════════════════ Sheet giải pháp ══════════════════════

def _write_block(sh: Sheet, blk: Block, caption: str):
    """Bảng thông số (kỹ thuật hoặc bảng phụ): toàn bộ giá trị là đầu vào."""
    sh.caption(blk.title or caption)
    r = sh.row
    n = max(blk.ncols, len(blk.header), 1)
    if blk.subheads:
        for i, h in enumerate(blk.header[:3]):
            sh.head(r, 1 + i, h, rs=2)
        sh.head(r, 4, blk.header[3], cs=n - 3)
        for i, h in enumerate(blk.subheads):
            sh.head(r + 1, 4 + i, h)
        r += 1
    else:
        for i in range(n):
            sh.head(r, 1 + i, blk.header[i] if i < len(blk.header) else "")
    rr = r + 1
    for row in blk.rows:
        if row.is_group:
            sh.put(rr, 1, None, fill=None)
            sh.put(rr, 2, row.text(1), bold=True, italic=True)
            for i in range(2, n):
                sh.put(rr, 1 + i, None)
        else:
            for i in range(n):
                cv = row.cells[i] if i < len(row.cells) else None
                v = cv.value if cv else None
                if i == 0:
                    sh.put(rr, 1, int(v) if is_num(v) and float(v).is_integer() else v,
                           align="center")
                elif is_num(v):
                    dec = cv.decimals if cv else 2
                    sh.inp(rr, 1 + i, v, FMT_INT if dec == 0 else "#,##0." + "0" * min(dec, 6),
                           bold=row.is_total)
                else:
                    sh.put(rr, 1 + i, norm_text(v) if v is not None else None,
                           bold=row.is_total, wrap=(i == 1))
        rr += 1
    sh.row = rr + 1


def _write_capex(sh: Sheet, blk: Block) -> tuple[str | None, float | None]:
    """
    Bảng chi phí đầu tư: thành tiền = số lượng × đơn giá, tổng bằng SUM.

    Returns:
        (ô tổng đầu tư, tổng đầu tư trong file gốc)
    """
    if blk.subheads or blk.ncols < 6:
        _write_block(sh, blk, "Bảng chi phí đầu tư")
        return None, None
    sh.caption(blk.title or "Bảng ước tính chi phí đầu tư thực hiện giải pháp")
    r = sh.row
    for i, h in enumerate(blk.header[:6], 1):
        sh.head(r, i, h)
    sh.head(r, 7, "File gốc")
    rr = r + 1
    items: list[int] = []
    src_total = None
    for row in blk.rows:
        tt = row.cells[0].value if row.cells else None
        vals = [c.value for c in row.cells[:6]] + [None] * (6 - len(row.cells[:6]))
        if row.is_total and not is_num(tt):
            src_total = vals[5] if is_num(vals[5]) else src_total
            continue
        if row.is_group:
            sh.put(rr, 1, None)
            sh.put(rr, 2, row.text(1), bold=True, italic=True)
            for c in range(3, 8):
                sh.put(rr, c, None)
            rr += 1
            continue
        sh.put(rr, 1, int(tt) if is_num(tt) and float(tt).is_integer() else tt, align="center")
        sh.put(rr, 2, norm_text(vals[1]) if vals[1] is not None else None, wrap=True)
        sh.put(rr, 3, norm_text(vals[2]) if vals[2] is not None else None, align="center")
        sh.inp(rr, 4, vals[3], FMT_2)
        sh.inp(rr, 5, vals[4], FMT_3)
        q, p, t = vals[3], vals[4], vals[5]
        if is_num(q) and is_num(p) and (not is_num(t) or close_enough(q * p, t, 0.001)):
            sh.fx(rr, 6, f"=D{rr}*E{rr}", FMT_3)
        else:
            sh.inp(rr, 6, t, FMT_3)
        sh.chk(rr, 7, t, FMT_3)
        items.append(rr)
        rr += 1
    sh.put(rr, 1, None)
    sh.put(rr, 2, "Tổng đầu tư", bold=True)
    for c in (3, 4, 5):
        sh.put(rr, c, None)
    if items:
        sh.fx(rr, 6, f"=SUM(F{items[0]}:F{items[-1]})", FMT_3, bold=True)
    else:
        sh.inp(rr, 6, src_total, FMT_3, bold=True)
    sh.chk(rr, 7, src_total, FMT_3, bold=True)
    sh.row = rr + 2
    return addr(rr, 6, absolute=True), src_total


def _param(sh: Sheet, r: int, label: str, unit: str, *, formula: str | None = None,
           value=None, fmt: str = FMT_3, src=None) -> str:
    """Một dòng thông số kinh tế: công thức hoặc ô đầu vào, kèm giá trị file gốc."""
    sh.put(r, 2, label, wrap=True)
    sh.put(r, 3, unit, align="center")
    if formula:
        sh.fx(r, 4, formula, fmt)
    else:
        sh.inp(r, 4, value, fmt)
    sh.chk(r, 5, src, fmt)
    return addr(r, 4, absolute=True)


def _write_solution(sh: Sheet, s: Solution, g: _Globals, notes: list[str]) -> dict:
    """Ghi một sheet giải pháp và trả về ô của các chỉ tiêu chính."""
    sh.title_line(f"GIẢI PHÁP {s.index}: {s.name}", 13)
    meta = [("Nhóm", GROUP_NAME.get(s.group, "-") if s.group else "Chưa phân nhóm"),
            ("Số thứ tự trong file gốc", s.orig_index if s.orig_index is not None else s.index),
            ("Sheet tính toán gốc", s.sheet or "-")]
    if s.location:
        meta.append(("Vị trí thực hiện", s.location))
    if s.phases:
        meta.append(("Giai đoạn thực hiện", ", ".join(s.phases)))
    for k, v in meta:
        sh.put(sh.row, 2, k, bold=True, border=False)
        sh.put(sh.row, 3, v, border=False, align="left")
        sh.row += 1
    sh.gap()

    tech = s.block("tech")
    if tech is not None:
        _write_block(sh, tech, "Bảng tính năng lượng tiết kiệm và giảm phát thải CO₂")
    for i, blk in enumerate(s.extras(), 1):
        _write_block(sh, blk, f"Bảng phụ {i}")
    capex_ref, capex_src = (None, None)
    capex = s.block("capex")
    if capex is not None:
        capex_ref, capex_src = _write_capex(sh, capex)

    # ── thông số kinh tế ──
    eco = _eco_params(s)
    invest = eco.get("invest", s.invest)
    saving = eco.get("saving", s.save_cost)
    kwh = s.save_elec_kwh
    price_row = None
    if s.block("eco") is not None:
        for row in s.block("eco").rows:
            if re.search(r"giá năng lượng|giá điện", row.text(1).lower()):
                v = row.cells[-1].value if row.cells else None
                price_row = float(v) if is_num(v) else None
                break

    sh.caption("Thông số tính toán kinh tế")
    r = sh.row
    for i, h in enumerate(["Thông số", "Đơn vị", "Giá trị", "File gốc"], 2):
        sh.head(r, i, h)
    rr = r + 1
    ref: dict = {}

    if capex_ref and (not is_num(invest) or close_enough(invest, capex_src, 0.001)
                      or close_enough(invest, capex_src)):
        ref["invest"] = _param(sh, rr, "Tổng vốn đầu tư (I)", "triệu VNĐ",
                               formula=f"={capex_ref}", src=invest)
    else:
        ref["invest"] = _param(sh, rr, "Tổng vốn đầu tư (I)", "triệu VNĐ", value=invest, src=invest)
    rr += 1
    ref["kwh"] = _param(sh, rr, "Điện năng tiết kiệm", "kWh/năm", value=kwh, fmt=FMT_INT,
                        src=kwh)
    rr += 1
    price_src = price_row or None
    if price_src is None or close_enough(price_src, g.price_val):
        price = _param(sh, rr, "Giá điện", "VNĐ/kWh", formula=f"={g.price}", fmt=FMT_INT,
                       src=price_src)
    else:
        price = _param(sh, rr, "Giá điện", "VNĐ/kWh", value=price_src, fmt=FMT_INT, src=price_src)
    rr += 1

    # tiết kiệm chi phí: là công thức khi đúng bằng điện tiết kiệm × giá điện
    elec_only = (is_num(kwh) and kwh > 0 and is_num(saving)
                 and close_enough(kwh * (price_src or g.price_val) / 1e6, saving))
    if elec_only:
        ref["save"] = _param(sh, rr, "Tiết kiệm chi phí năm đầu (S₁)", "triệu VNĐ/năm",
                             formula=f"={ref['kwh']}*{price}/10^6", src=saving)
    else:
        ref["save"] = _param(sh, rr, "Tiết kiệm chi phí năm đầu (S₁)", "triệu VNĐ/năm",
                             value=saving, src=saving)
    rr += 1
    toe_f, co2_f = g.toe_val, g.co2_val
    if is_num(kwh) and kwh and is_num(s.save_toe) and close_enough(kwh * toe_f, s.save_toe):
        ref["toe"] = _param(sh, rr, "Năng lượng tiết kiệm quy đổi", "TOE/năm",
                            formula=f"={ref['kwh']}*{g.toe}", src=s.save_toe)
    else:
        ref["toe"] = _param(sh, rr, "Năng lượng tiết kiệm quy đổi", "TOE/năm",
                            value=s.save_toe, src=s.save_toe)
    rr += 1
    if is_num(kwh) and kwh and is_num(s.save_co2) and close_enough(kwh * co2_f / 1000, s.save_co2):
        ref["co2"] = _param(sh, rr, "Giảm phát thải CO₂", "tấn/năm",
                            formula=f"={ref['kwh']}*{g.co2}/1000", src=s.save_co2)
    else:
        ref["co2"] = _param(sh, rr, "Giảm phát thải CO₂", "tấn/năm",
                            value=s.save_co2, src=s.save_co2)
    rr += 1
    if "om" in eco:
        om = _param(sh, rr, "Chi phí vận hành, bảo dưỡng năm đầu", "triệu VNĐ/năm",
                    value=eco["om"], src=eco["om"])
    else:
        om = _param(sh, rr, "Chi phí vận hành, bảo dưỡng năm đầu", "triệu VNĐ/năm",
                    formula=f"={ref['invest']}*{g.om_rate}")
    rr += 1
    om_g = _param(sh, rr, "Mức tăng chi phí vận hành", "%/năm", formula=f"={g.om_growth}",
                  fmt=FMT_PCT)
    rr += 1
    esc = _param(sh, rr, "Mức tăng tiết kiệm chi phí (giá năng lượng)", "%/năm",
                 formula=f"={g.escalation}", fmt=FMT_PCT)
    rr += 1
    life = int(eco.get("lifetime") or finance.LIFETIME)
    life = max(1, life)
    n_ref = _param(sh, rr, "Tuổi thọ tính toán (N)", "năm", value=life, fmt=FMT_INT,
                   src=eco.get("lifetime"))
    rr += 1
    disc = (eco.get("discount") or finance.DISCOUNT * 100) / 100.0
    r_ref = _param(sh, rr, "Hệ số chiết khấu (r)", "%/năm", value=disc, fmt=FMT_PCT,
                   src=(eco["discount"] / 100.0) if "discount" in eco else None)
    sh.row = rr + 2

    has_cf = is_num(invest) and is_num(saving) and saving > 0
    if not has_cf:
        notes.append(f"Giải pháp {s.index}: không đủ vốn đầu tư hoặc tiết kiệm chi phí "
                     "để lập dòng tiền.")
        for k in ("payback", "dpayback", "npv", "irr", "bc"):
            ref[k] = None
        _widths(sh)
        return ref

    # ── dòng tiền: bảng đặt từ cột C ──
    years = max(YEARS_MIN, life)
    sh.caption("Dòng tiền theo năm (triệu VNĐ)")
    sh.note("Các năm vượt quá tuổi thọ N tự bằng 0, nên sửa N trong khoảng "
            f"1–{years} năm vẫn tính đúng.")
    r = sh.row
    cb = 3
    Y, SV, OM, NET, DF, PV, CUM, PB, PC, HV = (col(cb + i) for i in range(10))
    heads = ["Năm", "Tiết kiệm chi phí", "Chi phí vận hành", "Dòng tiền ròng", "Hệ số chiết khấu",
             "Dòng tiền chiết khấu", "NPV cộng dồn", "PV lợi ích", "PV chi phí",
             "Hoàn vốn (tháng)"]
    for i, h in enumerate(heads):
        sh.head(r, cb + i, h)
    sh.ws.row_dimensions[r].height = 30
    first = r + 1
    for y in range(0, years + 1):
        rr = first + y
        sh.put(rr, cb, y, align="center")
        if y == 0:
            sh.put(rr, cb + 1, 0, fmt=FMT_3)
            sh.put(rr, cb + 2, 0, fmt=FMT_3)
            sh.fx(rr, cb + 3, f"=-{ref['invest']}", FMT_3)
        else:
            act = f"AND({Y}{rr}>=1,{Y}{rr}<={n_ref})"
            sh.fx(rr, cb + 1, f"=IF({act},{ref['save']}*(1+{esc})^({Y}{rr}-1),0)", FMT_3)
            sh.fx(rr, cb + 2, f"=IF({act},{om}*(1+{om_g})^({Y}{rr}-1),0)", FMT_3)
            sh.fx(rr, cb + 3, f"={SV}{rr}-{OM}{rr}", FMT_3)
        sh.fx(rr, cb + 4, f"=1/(1+{r_ref})^{Y}{rr}", "0.0000")
        sh.fx(rr, cb + 5, f"={NET}{rr}*{DF}{rr}", FMT_3)
        sh.fx(rr, cb + 6, f"={PV}{rr}" if y == 0 else f"={CUM}{rr - 1}+{PV}{rr}", FMT_3)
        sh.fx(rr, cb + 7, f"={SV}{rr}*{DF}{rr}", FMT_3)
        sh.fx(rr, cb + 8, f"={OM}{rr}*{DF}{rr}", FMT_3)
        if y == 0:
            sh.put(rr, cb + 9, None)
        else:
            sh.fx(rr, cb + 9, f'=IF(AND({Y}{rr}<={n_ref},{CUM}{rr - 1}<0,{CUM}{rr}>=0,{PV}{rr}<>0),'
                              f'(({Y}{rr}-1)+(-{CUM}{rr - 1}/{PV}{rr}))*12,"")', FMT_2)
    last = first + years
    sh.row = last + 2

    # ── chỉ tiêu ──
    res = _eco_results(s)
    fin = s.finance
    sh.caption("Chỉ tiêu kinh tế")
    r = sh.row
    for i, h in enumerate(["Chỉ tiêu", "Đơn vị", "Giá trị", "File gốc"], 2):
        sh.head(r, i, h)
    rows = [
        ("payback", "Thời gian hoàn vốn giản đơn", "tháng",
         f'=IF({ref["save"]}>0,{ref["invest"]}/{ref["save"]}*12,"")', FMT_2, res.get("payback")),
        ("dpayback", "Thời gian hoàn vốn có chiết khấu", "tháng",
         f'=IF(COUNT({HV}{first}:{HV}{last})>0,MIN({HV}{first}:{HV}{last}),"Không hoàn vốn")',
         FMT_2, res.get("dpayback")),
        ("irr", "Suất hoàn vốn nội tại (IRR)", "%",
         f'=IFERROR(IRR({NET}{first}:{NET}{last}),"-")', FMT_PCT2,
         res["irr"] / 100.0 if is_num(res.get("irr")) else None),
        ("npv", "Giá trị hiện tại thuần (NPV)", "triệu VNĐ", f"=SUM({PV}{first}:{PV}{last})",
         FMT_3, res.get("npv")),
        ("bc", "Tỷ số lợi ích/chi phí (B/C)", "-",
         f'=IFERROR(SUM({PB}{first}:{PB}{last})/({ref["invest"]}+SUM({PC}{first}:{PC}{last})),"-")',
         FMT_3, res.get("bc")),
    ]
    for i, (key, label, unit, f, fmt, src) in enumerate(rows, 1):
        rr = r + i
        sh.put(rr, 1, i, align="center")
        sh.put(rr, 2, label)
        sh.put(rr, 3, unit, align="center")
        sh.fx(rr, 4, f, fmt, bold=True)
        sh.chk(rr, 5, src, fmt)
        ref[key] = addr(rr, 4, absolute=True)
    sh.row = r + len(rows) + 2
    if fin is not None:
        for key, label in (("payback", "giản đơn"), ("dpayback", "có chiết khấu")):
            mine = fin.simple_payback_months if key == "payback" else fin.discounted_payback_months
            src = res.get(key)
            in_years = (is_num(src) and is_num(mine) and not close_enough(src, mine, 0.01)
                        and close_enough(src * 12, mine, 0.01))
            if in_years:
                sh.note(f"Thời gian hoàn vốn {label} trong file gốc ({src:.2f}) là số năm dù ghi "
                        f"đơn vị tháng; quy ra tháng là {src * 12:.2f}, khớp với giá trị tính lại.",
                        color="C00000")
                notes.append(f"Giải pháp {s.index}: file gốc ghi thời gian hoàn vốn {label} "
                             "theo năm thay vì tháng.")
    if fin is not None and is_num(fin.npv):
        sh.note(f"Công cụ tính lại bằng Python: NPV = {fin.npv:.3f}; "
                f"IRR = {(fin.irr or 0) * 100:.2f}%; B/C = {(fin.bc or 0):.3f}.")
    _widths(sh)
    return ref


def _widths(sh: Sheet):
    sh.widths(7, 50, 14, 16, 16, 16, 15, 15, 15, 15, 15, 15)


# ══════════════════════ Tổng hợp ══════════════════════

SUM_COLS = [
    ("kwh", "Tiết kiệm điện\n(kWh/năm)", FMT_INT),
    ("toe", "Tiết kiệm\n(TOE/năm)", FMT_2),
    ("co2", "Giảm CO₂\n(tấn/năm)", FMT_2),
    ("invest", "Vốn đầu tư\n(triệu VNĐ)", FMT_1),
    ("save", "Tiết kiệm chi phí\n(triệu VNĐ/năm)", FMT_1),
    ("payback", "Hoàn vốn giản đơn\n(tháng)", FMT_1),
    ("dpayback", "Hoàn vốn chiết khấu\n(tháng)", FMT_1),
    ("npv", "NPV\n(triệu VNĐ)", FMT_1),
    ("irr", "IRR", FMT_PCT),
    ("bc", "B/C", FMT_2),
]


def _write_summary(sh: Sheet, data: GpData, refs, g: _Globals):
    sh.title_line("TỔNG HỢP GIẢI PHÁP TIẾT KIỆM NĂNG LƯỢNG", 14)
    sh.note("Số liệu liên kết tới từng sheet giải pháp; sửa ở sheet giải pháp, bảng này tự cập nhật. "
            "Bấm tên sheet ở cột cuối để mở.")
    sh.gap()
    r = sh.row
    heads = ["TT", "Tên giải pháp", "Nhóm"] + [h for _k, h, _f in SUM_COLS] + \
            ["Giai đoạn thực hiện", "Sheet"]
    for i, h in enumerate(heads, 1):
        sh.head(r, i, h)
    sh.ws.row_dimensions[r].height = 45
    sh.ws.freeze_panes = sh.ws.cell(row=r + 1, column=3)
    first = r + 1
    for i, (s, ref, title) in enumerate(refs):
        rr = first + i
        sh.put(rr, 1, s.index, align="center")
        sh.put(rr, 2, s.name, wrap=True)
        sh.put(rr, 3, GROUP_NAME.get(s.group, "") if s.group else "", align="center")
        for k, (key, _h, fmt) in enumerate(SUM_COLS):
            c = 4 + k
            cell_ref = ref.get(key) if ref else None
            if cell_ref and title:
                sh.fx(rr, c, f"='{title}'!{cell_ref}", fmt)
            else:
                sh.put(rr, c, None, fmt=fmt)
        sh.put(rr, 4 + len(SUM_COLS), ", ".join(s.phases) if s.phases else
               ("Thư viện - chưa có số liệu" if s.library_only else ""), wrap=True)
        link = sh.put(rr, 5 + len(SUM_COLS), title or "-", align="center",
                      color="0563C1" if title else None)
        if title:
            link.hyperlink = f"#'{title}'!A1"
    last = first + max(len(refs), 1) - 1
    tot = last + 1
    sh.put(tot, 1, None)
    sh.put(tot, 2, "Tổng cộng", bold=True)
    sh.put(tot, 3, None)
    idx = {key: 4 + k for k, (key, _h, _f) in enumerate(SUM_COLS)}
    for key, c in idx.items():
        L = col(c)
        fmt = SUM_COLS[c - 4][2]
        if key in ("kwh", "toe", "co2", "invest", "save", "npv"):
            sh.fx(tot, c, f"=SUM({L}{first}:{L}{last})", fmt, bold=True)
        elif key == "payback":
            iv, sv = col(idx["invest"]), col(idx["save"])
            sh.fx(tot, c, f'=IF({sv}{tot}>0,{iv}{tot}/{sv}{tot}*12,"")', fmt, bold=True)
        else:
            sh.put(tot, c, None)
    sh.put(tot, 4 + len(SUM_COLS), None)
    sh.put(tot, 5 + len(SUM_COLS), None)
    sh.row = tot + 2

    sh.caption("Tiềm năng tiết kiệm so với năm cơ sở")
    rr = sh.row
    sh.put(rr, 1, None, border=False)
    sh.put(rr, 2, "Tổng tiêu thụ năng lượng năm cơ sở (TOE)")
    sh.fx(rr, 3, f'=IF(N({g.base_toe})>0,{g.base_toe},"Nhập ở sheet Thông tin")', FMT_1)
    sh.put(rr + 1, 2, "Tỷ lệ tiết kiệm năng lượng")
    toe_c = col(idx["toe"])
    sh.fx(rr + 1, 3, f'=IF(N({g.base_toe})>0,{toe_c}{tot}/{g.base_toe},"")', FMT_PCT2)
    sh.row = rr + 3
    sh.widths(6, 48, 8, 15, 12, 12, 14, 15, 14, 14, 14, 10, 10, 26, 9)


def _write_groups(sh: Sheet, refs, sh_sum: Sheet):
    sh.title_line("TỔNG HỢP THEO NHÓM GIẢI PHÁP", 14)
    sh.note("Nhóm I: không/ít đầu tư; Nhóm II: đầu tư vừa phải; Nhóm III: đầu tư lớn.")
    sh.gap()
    # tìm dòng dữ liệu trong sheet Tổng hợp
    first = last = None
    for row in sh_sum.ws.iter_rows(min_col=1, max_col=1):
        c = row[0]
        if isinstance(c.value, int) and c.row > 3:
            first = first or c.row
            last = c.row
    r = sh.row
    keys = [("kwh", "Tiết kiệm điện\n(kWh/năm)", FMT_INT), ("toe", "Tiết kiệm\n(TOE/năm)", FMT_2),
            ("co2", "Giảm CO₂\n(tấn/năm)", FMT_2), ("invest", "Vốn đầu tư\n(triệu VNĐ)", FMT_1),
            ("save", "Tiết kiệm chi phí\n(triệu VNĐ/năm)", FMT_1)]
    heads = ["Nhóm", "Số giải pháp"] + [h for _k, h, _f in keys] + ["Hoàn vốn\n(tháng)",
                                                                    "Tỷ trọng TOE"]
    for i, h in enumerate(heads, 1):
        sh.head(r, i, h)
    sh.ws.row_dimensions[r].height = 45
    pos = {k: 4 + i for i, (k, _h, _f) in enumerate(SUM_COLS)}
    if first is None:
        sh.row = r + 2
        return
    grp_rng = f"'{sh_sum.title}'!$C${first}:$C${last}"
    rows = []
    for i, gname in enumerate(("I", "II", "III")):
        rr = r + 1 + i
        rows.append(rr)
        sh.put(rr, 1, f"Nhóm {gname}", align="center", bold=True)
        sh.fx(rr, 2, f'=COUNTIF({grp_rng},"{gname}")', FMT_INT)
        for k, (key, _h, fmt) in enumerate(keys):
            L = col(pos[key])
            sh.fx(rr, 3 + k, f"=SUMIF({grp_rng},\"{gname}\",'{sh_sum.title}'!${L}${first}:${L}${last})",
                  fmt)
    tot = r + 4
    sh.put(tot, 1, "Tổng", align="center", bold=True)
    for c in range(2, 3 + len(keys)):
        sh.fx(tot, c, f"=SUM({col(c)}{r + 1}:{col(c)}{r + 3})",
              FMT_INT if c == 2 else keys[c - 3][2], bold=True)
    inv_c, sav_c, toe_c = col(3 + 3), col(3 + 4), col(3 + 1)
    for rr in rows + [tot]:
        sh.fx(rr, 3 + len(keys), f'=IF({sav_c}{rr}>0,{inv_c}{rr}/{sav_c}{rr}*12,"")', FMT_1,
              bold=(rr == tot))
        sh.fx(rr, 4 + len(keys), f'=IF({toe_c}${tot}>0,{toe_c}{rr}/{toe_c}${tot},"")', FMT_PCT,
              bold=(rr == tot))
    sh.row = tot + 2
    sh.note("Giải pháp chưa phân nhóm không được cộng vào bảng này.")
    sh.widths(12, 12, 16, 14, 14, 16, 18, 14, 14)
