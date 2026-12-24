"""Bảng tổng hợp giải pháp đủ cột theo Bảng 3 Phụ lục III của thông tư."""
from __future__ import annotations

import re

from modules.ktnl import loader_gp
from modules.ktnl.docx_kit import C, TableSpec, text_cell
from modules.ktnl.vnnum import is_num, norm_text, vn_num

TOE_KWH = 0.0001543
_DON_VI = re.compile(r"(?<![\w])(tấn|kg|lít|nm3|m3|m³|mmbtu|gj)(?![\w])", re.I)
KHONG_RO = "không rõ đơn vị"


def _la_cot_don_vi(ws, hdr: int, col: int) -> bool:
    # hàng tiêu đề đầu quyết định; chỉ khi ô đó trống mới xét hàng thứ hai
    text = norm_text(ws.cell(hdr, col).value) or norm_text(ws.cell(hdr + 1, col).value)
    return text.lower().startswith("đơn vị")


def _don_vi_o(value) -> str:
    """Đơn vị ghi trong một ô; bỏ đuôi '/năm'."""
    text = re.sub(r"\s*/\s*năm$", "", norm_text(value), flags=re.I)
    return text.lower() if _DON_VI.fullmatch(text) else text


def nhien_lieu_gp(duong_dan: str) -> dict[str, list[tuple[float, str]]]:
    """Cột nhiên liệu của sheet tổng hợp: khoá giải pháp -> [(lượng, đơn vị)]."""
    import openpyxl

    wb = openpyxl.load_workbook(duong_dan, data_only=True)
    try:
        ws = next((w for w in wb.worksheets
                   if re.search(r"Tong\s*hop|Tổng\s*hợp", w.title, re.I)), None)
        if ws is None:
            return {}
        hdr = loader_gp._find_header(ws)
        if hdr is None:
            return {}
        _cols, fuels = loader_gp._summary_columns(ws, hdr, loader_gp.GpData())
        # cột "Đơn vị nhiên liệu" ghi đơn vị theo dòng, không phải cột lượng
        fuels = [(col, title) for col, title in fuels if not _la_cot_don_vi(ws, hdr, col)]
        units, unit_cols = {}, {}
        for col, title in fuels:
            text = " ".join(norm_text(ws.cell(r, col).value) for r in (hdr, hdr + 1))
            found = _DON_VI.search(f"{title} {text}")
            units[col] = found.group(1).lower() if found else KHONG_RO
            if _la_cot_don_vi(ws, hdr, col + 1):
                unit_cols[col] = col + 1
        out: dict[str, list[tuple[float, str]]] = {}
        seen: dict[int, int] = {}
        for r in loader_gp._table_rows(ws, hdr + 2):
            value = ws.cell(r, 2).value
            if not is_num(value):
                continue
            index = int(value)
            seen[index] = seen.get(index, 0) + 1
            key = str(index) if seen[index] == 1 else f"{index}-{seen[index]}"
            for col, _title in fuels:
                v = ws.cell(r, col).value
                if is_num(v) and v:
                    row_unit = (_don_vi_o(ws.cell(r, unit_cols[col]).value)
                                if col in unit_cols else "")
                    out.setdefault(key, []).append((float(v), row_unit or units[col]))
        return out
    finally:
        wb.close()


def dong_bang3(gp, nhien_lieu: dict) -> tuple[list[dict], dict, list[str]]:
    """Các dòng số (MWh, tấn, 10³ VNĐ, năm), dòng tổng và chú thích dưới bảng."""
    rows: list[dict] = []
    notes: list[str] = []
    totals: dict = {"dien": None, "nhien_lieu": None, "dau_tu": None, "tiet_kiem": None}

    def add(key, value):
        if value is not None:
            totals[key] = (totals[key] or 0.0) + value

    lech_cap = False
    for s in gp.solutions:
        tons, other = None, []
        for value, unit in nhien_lieu.get(s.key, []) if s.key else []:
            if unit == "tấn":
                tons = (tons or 0.0) + value
            elif unit == "kg":
                tons = (tons or 0.0) + value / 1000
            else:
                other.append(f"{_n(value)} {unit}")
        elec = s.save_elec_kwh / 1000 if is_num(s.save_elec_kwh) else None
        invest = s.invest * 1000 if is_num(s.invest) else None
        save = s.save_cost * 1000 if is_num(s.save_cost) else None
        years = None
        if invest is not None and save is not None and save > 0:
            years = invest / save
        elif is_num(s.payback_months):
            years = s.payback_months / 12
        if other:
            note = (f"Giải pháp {s.index}: lượng nhiên liệu ghi theo đơn vị khác tấn nên không "
                    "cộng vào dòng tổng.")
            notes.append(note)
        add("dien", elec)
        add("nhien_lieu", tons)
        add("dau_tu", invest)
        add("tiet_kiem", save)
        lech_cap = lech_cap or (invest is None) != (save is None)
        rows.append({"tt": s.index, "ten": s.name, "dien": elec, "nhien_lieu": tons,
                     "khac": other, "dau_tu": invest, "tiet_kiem": save, "hoan_von": years})
    invest, save = totals["dau_tu"], totals["tiet_kiem"]
    totals["hoan_von"] = invest / save if invest is not None and save and save > 0 else None
    if lech_cap:
        notes.append("Có giải pháp thiếu chi phí đầu tư hoặc tiết kiệm chi phí; hoàn vốn ở dòng "
                     "tổng (tổng đầu tư chia tổng tiết kiệm) cần được soát lại.")
    return rows, totals, notes


def _n(v, decimals=1) -> str:
    # lượng nhỏ khác 0 thì thêm số lẻ, không để hiện "0,0"
    while is_num(v) and v and decimals < 6 and abs(v) < 0.5 * 10 ** -decimals:
        decimals += 1
    return vn_num(v, decimals, "-")


def viet(b, ng, no: str = "1.5"):
    """Mục 1.5: bảng tổng hợp theo mẫu của thông tư."""
    gp = ng.gp
    b.heading("Bảng tổng hợp giải pháp theo mẫu của thông tư", 2, no + ".")
    b.muc("ch1.bang3", tt_kiem_toan=ng.so_lieu.get("tt_kiem_toan"))
    try:
        fuels = nhien_lieu_gp(gp.source_file) if gp.source_file else {}
    except Exception as exc:                            # noqa: BLE001 - hàm nội bộ của GP đổi
        fuels = {}
        ng.canh_bao.append(f"Bảng 1.5: không đọc được cột nhiên liệu của Excel GP ({exc}).")
    rows, totals, notes = dong_bang3(gp, fuels)
    for s in gp.solutions:
        if any(unit == KHONG_RO for _v, unit in fuels.get(s.key, [])):
            ng.canh_bao.append(f"Giải pháp {s.index}: lượng nhiên liệu trong Excel GP không rõ "
                               "đơn vị; hãy ghi cột đơn vị.")
        if (is_num(s.save_toe) and is_num(s.save_elec_kwh) and not fuels.get(s.key)
                and abs(s.save_toe - s.save_elec_kwh * TOE_KWH) > 0.01 * max(abs(s.save_toe), 1e-9)):
            ng.canh_bao.append(f"Giải pháp {s.index}: TOE tiết kiệm không khớp với điện tiết kiệm "
                               "mà không đọc được lượng nhiên liệu; hãy soát sheet tổng hợp.")

    def cell(r):
        return "; ".join(([_n(r["nhien_lieu"])] if r["nhien_lieu"] is not None else [])
                         + r.get("khac", [])) or "-"

    body = [[C(str(r["tt"])), text_cell(r["ten"]), C(_n(r["dien"])), C(cell(r)),
             C(_n(r["dau_tu"], 0)), C(_n(r["tiet_kiem"], 0)), C(_n(r["hoan_von"]))]
            for r in rows]
    body.append([C("Tổng", cs=2, bold=True), C(_n(totals["dien"]), bold=True),
                 C(_n(totals["nhien_lieu"]), bold=True), C(_n(totals["dau_tu"], 0), bold=True),
                 C(_n(totals["tiet_kiem"], 0), bold=True), C(_n(totals["hoan_von"]), bold=True)])
    b.table(TableSpec(
        caption="Tổng hợp các giải pháp tiết kiệm năng lượng",
        header=[[C("TT"), C("Các giải pháp"), C("Điện năng\n(MWh/năm)"),
                 C("Nhiên liệu\n(tấn/năm)"), C("Dự kiến đầu tư\n(10³ VNĐ)"),
                 C("Tiết kiệm chi phí\n(10³ VNĐ/năm)"), C("Hoàn vốn\n(năm)")]],
        rows=body, widths=[0.8, 4.4, 1.5, 1.5, 1.8, 1.8, 1.1]))
    for note in notes:
        b.para(note, italic=True)
