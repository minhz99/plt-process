# -*- coding: utf-8 -*-
"""
Sinh phần Word "Dữ liệu năng lượng" của báo cáo kiểm toán năng lượng.

Bố cục và câu chữ theo các báo cáo mẫu của đơn vị (2022 - 2026):

    3.2. Chế độ vận hành và tình hình sản xuất
         giờ vận hành, nguyên liệu, sản lượng theo tháng, sản phẩm
    5.3. Giá năng lượng
         biểu giá điện EVN, giá năng lượng và nước trung bình
    5.4. Dữ liệu tiêu thụ năng lượng
         5.4.1 Tình hình tiêu thụ điện, 5.4.x từng nhiên liệu,
         Tổng hợp tình hình tiêu thụ năng lượng (TOE), Tình hình tiêu thụ nước,
         Chi phí năng lượng và nước
    5.5. Mức sử dụng năng lượng và đường cơ sở năng lượng

Mỗi bảng/hình có câu dẫn và một đoạn "Nhận xét:" dựng từ số liệu. Số bảng/hình
dùng trường SEQ theo chương, đã ghi sẵn số nên mở file là thấy đúng thứ tự.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict

from modules.ktnl import calc, charts, remarks, review
from modules.ktnl.docx_kit import (BASE_DOCX, C, DocBuilder, NullBuilder, TableSpec,
                                   num_cell, text_cell)
from modules.ktnl.loader_dlnl import MONTHS, TIERS, TIER_LABELS, DlnlData, Period, load_dlnl
from modules.ktnl.remarks import stage, when
from modules.ktnl.vnnum import auto_decimals, clean_unit, is_num, lc, norm_text, vn_num

WATER_NAMES = {"nước", "nuoc", "water"}
ELEC_NAMES = {"điện", "dien", "electricity"}
TARIFF_PATH = os.path.join("static", "ktnl-template", "evn_tariff.json")

SEC_TERM = "Mức sử dụng"          # thuật ngữ cố định của mục 5.5


def _is_water(name: str) -> bool:
    """Nhận biết chuỗi số liệu nước (không phải năng lượng)."""
    return name.strip().lower() in WATER_NAMES


def _is_elec(name: str) -> bool:
    """Nhận biết chuỗi số liệu điện."""
    return name.strip().lower() in ELEC_NAMES


def _unit_head(name: str, unit: str) -> str:
    """Tiêu đề cột 'Tên\n(đơn vị)'."""
    unit = clean_unit(unit or "")
    return f"{name}\n({unit})" if unit else name


def _by_month(values: dict, p: Period) -> list:
    """12 giá trị theo tháng cho biểu đồ; tháng ngoài kỳ để None."""
    return [values.get((p.label, m)) if m in p.months else None for m in MONTHS]


# ══════════════════════ Dựng bảng ══════════════════════

def _month_year_table(data: DlnlData, values: dict, *, caption: str, unit: str,
                      decimals: int = 0, total_label: str = "Tổng", head: str = "") -> TableSpec:
    """Bảng tháng × kỳ, có dòng tổng. head: nhãn nhóm cột, ví dụ 'Sản lượng sản phẩm'."""
    if head:
        head1 = [C("Tháng", rs=2), C(_unit_head(head, unit), cs=len(data.periods))]
        head2 = [C(p.short) for p in data.periods]
        header = [head1, head2]
    else:
        header = [[C("Tháng")] + [C(_unit_head(p.short, unit)) for p in data.periods]]
    rows = []
    for m in MONTHS:
        row = [C(str(m))]
        for p in data.periods:
            row.append(num_cell(values.get((p.label, m)) if m in p.months else None, decimals))
        rows.append(row)
    total = [C(total_label, bold=True)]
    for p in data.periods:
        nums = [v for m in p.months if is_num(v := values.get((p.label, m)))]
        total.append(C(vn_num(sum(nums), decimals) if nums else "-", bold=True))
    rows.append(total)
    return TableSpec(caption=caption, header=header, rows=rows,
                     widths=[1.0] + [1.4] * len(data.periods))


def _qty_cost_table(data: DlnlData, series, *, caption: str, decimals: int = 0,
                    scale: float = 1.0, unit: str | None = None) -> TableSpec:
    """Bảng tháng × kỳ, mỗi kỳ hai cột: lượng tiêu thụ và chi phí. scale đổi kWh -> MWh."""
    unit = unit if unit is not None else series.unit
    dec = 1 if scale != 1 else decimals
    head1 = [C("Tháng", rs=2)]
    head2 = []
    for p in data.periods:
        head1.append(C(p.short, cs=2))
        head2.append(C(_unit_head(series.name, unit)))
        head2.append(C("Chi phí\n(triệu VNĐ)"))
    rows = []
    for m in MONTHS:
        row = [C(str(m))]
        for p in data.periods:
            inside = m in p.months
            q = series.qty.get((p.label, m)) if inside else None
            row.append(num_cell(q * scale if is_num(q) else None, dec))
            row.append(num_cell(series.cost.get((p.label, m)) if inside else None, 1))
        rows.append(row)
    total = [C("Tổng", bold=True)]
    for p in data.periods:
        q = series.year_sum(p)
        total.append(C(vn_num(q * scale, dec) if is_num(q) else "-", bold=True))
        cs = series.year_sum(p, "cost")
        total.append(C(vn_num(cs, 1) if is_num(cs) else "-", bold=True))
    rows.append(total)
    return TableSpec(caption=caption, header=[head1, head2], rows=rows,
                     widths=[1.1] + [1.42, 1.06] * len(data.periods))


def _elec_three_price_table(data: DlnlData, p: Period) -> TableSpec:
    """Bảng điện ba giá của một kỳ, tiêu đề hai tầng như báo cáo mẫu."""
    head1 = [C("Tháng", rs=2), C("Điện theo giờ\n(kWh)", cs=3), C("Tổng\n(kWh)", rs=2),
             C("Chi phí tiền điện ba giá\n(triệu VNĐ)", cs=3), C("Tổng\n(triệu VNĐ)", rs=2)]
    head2 = [C(TIER_LABELS[t]) for t in TIERS] + [C(TIER_LABELS[t]) for t in TIERS]
    rows = []
    sums = {("q", t): 0.0 for t in TIERS}
    sums.update({("c", t): 0.0 for t in TIERS})
    tot_q = tot_c = 0.0
    any_data = False
    for m in MONTHS:
        inside = m in p.months
        qs = [data.elec_tiers.get((p.label, m, t)) if inside else None for t in TIERS]
        cs = [data.elec_tier_cost.get((p.label, m, t)) if inside else None for t in TIERS]
        q_sum = sum(v for v in qs if is_num(v)) if any(is_num(v) for v in qs) else None
        c_sum = sum(v for v in cs if is_num(v)) if any(is_num(v) for v in cs) else None
        if is_num(q_sum):
            any_data = True
            tot_q += q_sum
            for t, v in zip(TIERS, qs):
                if is_num(v):
                    sums[("q", t)] += v
        if is_num(c_sum):
            tot_c += c_sum
            for t, v in zip(TIERS, cs):
                if is_num(v):
                    sums[("c", t)] += v
        rows.append([C(str(m))] + [num_cell(v) for v in qs] + [num_cell(q_sum)]
                    + [num_cell(v, 1) for v in cs] + [num_cell(c_sum, 1)])
    if any_data:
        rows.append([C("Tổng", bold=True)]
                    + [C(vn_num(sums[("q", t)]), bold=True) for t in TIERS]
                    + [C(vn_num(tot_q), bold=True)]
                    + [C(vn_num(sums[("c", t)], 1), bold=True) for t in TIERS]
                    + [C(vn_num(tot_c, 1), bold=True)])
    label = p.short if p.partial else f"năm {p.year}"
    return TableSpec(caption=f"Thống kê dữ liệu tiêu thụ điện {label}",
                     header=[head1, head2], rows=rows,
                     widths=[0.9, 1.2, 1.2, 1.2, 1.45, 1.03, 1.03, 1.03, 1.12])


def _item_table(data: DlnlData, items, *, caption: str, label_header: str,
                with_unit: bool = True, decimals: int = 0, total: bool = True,
                group: str = "", center: bool = False) -> TableSpec:
    """Bảng danh mục (nguyên liệu, sản phẩm, giá, chi phí) theo kỳ, tiêu đề hai tầng."""
    n = len(data.periods)
    fixed = [C("TT", rs=2), C(label_header, rs=2)] + ([C("Đơn vị", rs=2)] if with_unit else [])
    head1 = fixed + [C(group or "Giá trị", cs=n)]
    head2 = [C(p.short) for p in data.periods]
    rows = []
    for i, s in enumerate(items, 1):
        row = [C(str(i)), text_cell(s.name, align="center" if center else "left")]
        if with_unit:
            row.append(C(clean_unit(s.unit) if not is_num(s.unit) else ""))
        row += [num_cell(s.qty.get((p.label, 0)), decimals) for p in data.periods]
        rows.append(row)
    if total and items:
        row = [C(""), C("Tổng", bold=True, align="center" if center else "left")]
        if with_unit:
            row.append(C(""))
        for p in data.periods:
            nums = [v for s in items if is_num(v := s.qty.get((p.label, 0)))]
            row.append(C(vn_num(sum(nums), decimals) if nums else "-", bold=True))
        rows.append(row)
    w = [0.9, 4.0] + ([1.0] if with_unit else []) + [1.6] * n
    return TableSpec(caption=caption, header=[head1, head2], rows=rows, widths=w)


def _sec_decimals(blk) -> int:
    """Số chữ số thập phân chung cho bảng, biểu đồ, nhận xét của một khối mức sử dụng."""
    return auto_decimals(list(blk.rate.values()) + list(blk.avg.values()))


def _sec_table(data: DlnlData, blk, product_unit: str, term: str) -> TableSpec:
    """Bảng mức sử dụng: mỗi kỳ ba cột (tiêu thụ, sản lượng, mức sử dụng), dòng TB."""
    dec = _sec_decimals(blk)
    head1 = [C("Tháng", rs=2)]
    head2 = []
    runit = clean_unit(blk.rate_unit)
    ename = "TOE" if blk.fuel.upper() == "TOE" else blk.fuel
    for p in data.periods:
        head1.append(C(p.short, cs=3))
        head2 += [C(_unit_head(ename, blk.energy_unit)),
                  C(_unit_head("Sản phẩm", product_unit)),
                  C(_unit_head(term, runit))]
    rows = []
    for m in MONTHS:
        row = [C(str(m))]
        for p in data.periods:
            inside = m in p.months
            row += [num_cell(blk.energy.get((p.label, m)) if inside else None,
                             1 if ename == "TOE" else 0),
                    num_cell(blk.product.get((p.label, m)) if inside else None),
                    num_cell(blk.rate.get((p.label, m)) if inside else None, dec)]
        rows.append(row)
    avg = [C("TB", bold=True)]
    for p in data.periods:
        e = [v for m in p.months if is_num(v := blk.energy.get((p.label, m)))]
        q = [v for m in p.months if is_num(v := blk.product.get((p.label, m)))]
        avg += [C(vn_num(sum(e) / len(e), 1 if ename == "TOE" else 0) if e else "-", bold=True),
                C(vn_num(sum(q) / len(q), 0) if q else "-", bold=True),
                C(vn_num(blk.avg.get(p.label), dec) if is_num(blk.avg.get(p.label)) else "-",
                  bold=True)]
    rows.append(avg)
    what = "năng lượng" if ename == "TOE" else lc(ename)
    return TableSpec(caption=f"{term} {what} trong {stage(data.periods)}",
                     header=[head1, head2], rows=rows,
                     widths=[1.0] + [1.1, 1.0, 1.2] * len(data.periods))


def _baseline_table(regs) -> TableSpec:
    """Bảng phương trình đường cơ sở."""
    head = [C("TT"), C("Loại năng lượng"), C("Phương trình\n(y = a.x + c)"),
            C("Hệ số góc\n(a)"), C("Hệ số tự do\n(c)"), C("Độ sai lệch thống kê\n(R²)")]
    rows = []
    for i, r in enumerate(regs, 1):
        c_dec = 0 if abs(r.c) >= 1000 else 3
        a_dec = r.a_decimals()
        rows.append([C(str(i)), text_cell(r.name, align="center"), C(r.equation(a_dec)),
                     C(vn_num(r.a, a_dec)), C(vn_num(r.c, c_dec)), C(vn_num(r.r2, 4))])
    return TableSpec(caption="Phương trình của đường cơ sở năng lượng",
                     header=[head], rows=rows, widths=[0.9, 3.0, 2.6, 1.3, 1.5, 1.8])


def _toe_split_table(data: DlnlData) -> TableSpec | None:
    """Bảng quy đổi các dạng năng lượng sang TOE: mỗi kỳ hai cột TOE và %."""
    items = [s for s in data.toe_split if any(is_num(v) and v for v in s.qty.values())]
    if not items:
        return None
    head1 = [C("Năng lượng", rs=2)] + [C(p.short, cs=2) for p in data.periods]
    head2 = []
    for _p in data.periods:
        head2 += [C("TOE"), C("%")]
    totals = {}
    for p in data.periods:
        nums = [v for s in items if is_num(v := s.qty.get((p.label, 0)))]
        totals[p.label] = sum(nums) if nums else None
    rows = []
    for s in items:
        row = [text_cell(s.name)]
        for p in data.periods:
            v, t = s.qty.get((p.label, 0)), totals[p.label]
            row += [num_cell(v, 1), num_cell(v / t * 100 if is_num(v) and t else None, 1)]
        rows.append(row)
    row = [C("Tổng", bold=True, align="left")]
    for p in data.periods:
        t = totals[p.label]
        row += [C(vn_num(t, 1), bold=True), C("100,0" if t else "-", bold=True)]
    rows.append(row)
    return TableSpec(caption="Bảng quy đổi các dạng năng lượng sang đơn vị quy chuẩn",
                     header=[head1, head2], rows=rows,
                     widths=[2.2] + [1.3, 0.9] * len(data.periods))


def _tariff_table(first_year: int) -> tuple[TableSpec | None, str]:
    """Bảng biểu giá điện EVN từ năm đầu của số liệu, kèm đoạn ghi chú khung giờ."""
    try:
        with open(TARIFF_PATH, encoding="utf-8") as f:
            tariff = json.load(f)
    except (OSError, ValueError):
        return None, ""
    rows_src = [r for r in tariff.get("rows", []) if r.get("year", 0) >= first_year - 1]
    # luôn giữ biểu giá đang áp dụng ở đầu giai đoạn
    earlier = [r for r in tariff.get("rows", []) if r.get("year", 0) < first_year - 1]
    if earlier:
        rows_src = [earlier[-1]] + rows_src
    if not rows_src:
        return None, ""
    head = [C("TT"), C("Thời điểm áp dụng"), C("Căn cứ pháp lý"), C("Cấp điện áp"),
            C("Giờ bình thường"), C("Giờ thấp điểm"), C("Giờ cao điểm")]
    rows = [[C(str(i)), C(f"Từ {r['from']}"), C(r["decision"]), text_cell(r["voltage"], align="center"),
             num_cell(r["bt"]), num_cell(r["td"]), num_cell(r["cd"])]
            for i, r in enumerate(rows_src, 1)]
    spec = TableSpec(caption=f"{tariff.get('caption', 'Biểu giá điện')} (VNĐ/kWh)",
                     header=[head], rows=rows, widths=[0.8, 2.0, 2.2, 3.4, 1.4, 1.4, 1.4])
    return spec, tariff.get("tou_note", "")


# ══════════════════════ Đoạn nhận xét và số liệu nguồn ══════════════════════

G_MATERIAL = "Chế độ vận hành và tình hình sản xuất"
G_USE = "Tiêu thụ năng lượng"
G_SEC = "Mức sử dụng năng lượng"
G_BASE = "Đường cơ sở năng lượng"


def _note(b: DocBuilder, rv: review.Review, sid: str, group: str, title: str, text: str,
          facts: list[str]):
    """Đoạn 'Nhận xét:' có ghi nhận vào bản nháp và áp bản sửa của người dùng."""
    text = norm_text(text)
    if not text:
        return
    new = rv.add(sid, group=group, title=title, text=text, facts=facts, source="auto").get("text")
    if new is None:
        b.note(text)
        return
    blocks, warnings = review.text_to_blocks(new)
    rv.warnings.extend(f"{group} - {title}: {w}" for w in warnings)
    labelled = False
    for blk in blocks:
        if blk["t"] == "ph":
            b.placeholder(blk["text"])
            continue
        lines = [f"- {x}" for x in blk["items"]] if blk["t"] == "b" else [blk["text"]]
        for line in lines:
            if not norm_text(line):
                continue
            if labelled:
                b.para(line, italic=True)
            else:
                b.note(line)
                labelled = True


def _slug(name: str) -> str:
    """Tên dạng năng lượng dùng trong id của mục."""
    return re.sub(r"[^\w]+", "-", norm_text(name).lower()).strip("-")


def _fnum(v, decimals: int) -> str:
    return vn_num(v, decimals) if is_num(v) else "-"


def _month_facts(periods, values: dict, unit: str, decimals: int = 0) -> list[str]:
    """Mỗi kỳ một dòng: giá trị từng tháng và tổng."""
    out = []
    head_unit = f" ({clean_unit(unit)})" if unit else ""
    for p in periods:
        row = [values.get((p.label, m)) for m in p.months]
        nums = [v for v in row if is_num(v)]
        cells = "; ".join(f"tháng {m} = {_fnum(v, decimals)}" for m, v in zip(p.months, row))
        out.append(f"{p.short}{head_unit}: {cells}; tổng = "
                   f"{_fnum(sum(nums) if nums else None, decimals)}")
    return out


def _item_facts(periods, items) -> list[str]:
    """Mỗi loại một dòng, giá trị theo kỳ."""
    out = []
    for s in items:
        unit = clean_unit(s.unit) if s.unit and not is_num(s.unit) else ""
        head = f"{s.name} ({unit})" if unit else s.name
        out.append(head + ": " + "; ".join(
            f"{p.short} = {_fnum(s.qty.get((p.label, 0)), 0)}" for p in periods))
    return out


# ══════════════════════ Sinh tài liệu ══════════════════════

def _build_dlnl(b: DocBuilder, data: DlnlData, figdir: str, rv: review.Review, *,
                chapter_material: int = 3, chapter_energy: int = 5,
                section_material: str | None = None, section_price: str | None = None,
                section_use: str | None = None, section_sec: str | None = None,
                include_tariff: bool = True):
    """Viết toàn bộ phần DLNL vào bộ dựng; dùng chung cho Word và bản nháp."""
    stats = calc.period_stats(data)
    product_unit = clean_unit(data.product_unit or
                              (data.products[0].unit if data.products and
                               not is_num(data.products[0].unit) else "") or "sản phẩm")

    b.chapter = chapter_material
    _write_material_section(b, data, figdir, section_material or f"{chapter_material}.2",
                            product_unit, rv)

    b.chapter = chapter_energy
    _write_price_section(b, data, section_price or f"{chapter_energy}.3", include_tariff)
    sub = _write_use_sections(b, data, stats, figdir, section_use or f"{chapter_energy}.4", rv)
    regs = _write_sec_sections(b, data, figdir, section_sec or f"{chapter_energy}.5",
                               product_unit, rv)
    rv.finish()
    return sub, regs


def _dlnl_warnings(data: DlnlData, regs) -> list[str]:
    trimmed = [f"Đường cơ sở {r.name}: đã loại {len(r.excluded)} điểm "
               f"({remarks.excluded_months(r)})." for r in regs if r.excluded]
    return list(data.warnings) + trimmed + [r.trim_warning for r in regs if r.trim_warning]


def generate_dlnl(dlnl_path: str, out_path: str, *, base_docx: str = BASE_DOCX,
                  chapter_material: int = 3, chapter_energy: int = 5,
                  section_material: str | None = None, section_price: str | None = None,
                  section_use: str | None = None, section_sec: str | None = None,
                  include_tariff: bool = True,
                  workdir: str | None = None, xlsx_out: str | None = None,
                  edits: dict | None = None) -> dict:
    """
    Sinh file Word phần Dữ liệu năng lượng từ file Excel DLNL.

    Args:
        dlnl_path: Đường dẫn file Excel dữ liệu năng lượng.
        out_path: Đường dẫn file .docx sẽ ghi ra.
        base_docx: File nền chứa style của báo cáo.
        chapter_material: Số chương chứa mục nguyên liệu/sản phẩm.
        chapter_energy: Số chương chứa các mục năng lượng.
        section_material, section_price, section_use, section_sec: Số mục; None thì
            suy từ số chương.
        include_tariff: Chèn bảng biểu giá điện EVN vào mục giá năng lượng.
        workdir: Thư mục tạm để lưu ảnh biểu đồ.
        xlsx_out: Đường dẫn file Excel tính toán đi kèm; None thì không sinh.
        edits: Bản sửa của người dùng theo id mục (xem review.parse_edits).

    Returns:
        dict: Thông tin kết quả gồm số bảng, số hình, cảnh báo và đường dẫn file.
    """
    data = load_dlnl(dlnl_path, strict=True)
    figdir = workdir or tempfile.mkdtemp(prefix="ktnl_fig_")
    b = DocBuilder(chapter_material, base_docx)
    rv = review.Review(edits)
    sub, regs = _build_dlnl(
        b, data, figdir, rv, chapter_material=chapter_material, chapter_energy=chapter_energy,
        section_material=section_material, section_price=section_price,
        section_use=section_use, section_sec=section_sec,
        include_tariff=include_tariff)

    b.save(out_path)
    xlsx_info = None
    if xlsx_out:
        from modules.ktnl.xlsx_dlnl import build_dlnl_xlsx
        xlsx_info = build_dlnl_xlsx(data, xlsx_out)
    return {
        "file": out_path,
        "xlsx": xlsx_info,
        "company": data.company,
        "periods": [p.short for p in data.periods],
        "base_period": data.base_period.short if data.base_period else None,
        "tables": b.n_tables,
        "figures": b.n_figures,
        "subsections": sub,
        "baselines": [r.to_dict() for r in regs],
        "warnings": _dlnl_warnings(data, regs),
        "edit_warnings": rv.warnings,
    }


def draft_dlnl(dlnl_path: str, **options) -> dict:
    """
    Các mục văn bản của phần DLNL để người dùng xem và sửa; không vẽ biểu đồ.

    options: các tuỳ chọn trình bày như generate_dlnl.
    """
    data = load_dlnl(dlnl_path, strict=True)
    rv = review.Review()
    with charts.no_draw():
        _sub, regs = _build_dlnl(NullBuilder(), data, "", rv, **options)
    return {"kind": "dlnl", "company": data.company,
            "warnings": _dlnl_warnings(data, regs) + rv.warnings,
            "sections": [asdict(s) for s in rv.sections]}


# ── 3.2. Chế độ vận hành và tình hình sản xuất ──

def _write_material_section(b: DocBuilder, data: DlnlData, figdir: str,
                            no: str, product_unit: str, rv: review.Review):
    """Viết mục chế độ vận hành, nguyên liệu và sản phẩm."""
    periods = data.periods
    st = stage(periods)
    b.heading("Chế độ vận hành và tình hình sản xuất", 2, no + ".")
    if data.operating_days or data.operating_hours:
        b.para("Tổng hợp thời gian làm việc của khu vực sản xuất được trình bày trong bảng sau:")
        hours = vn_num(data.operating_hours, 0) if is_num(data.operating_hours) else "-"
        days = vn_num(data.operating_days, 0) if is_num(data.operating_days) else "-"
        b.table(TableSpec(
            caption="Số giờ vận hành trong năm của khu vực sản xuất",
            header=[[C("TT"), C("Khu vực"), C("Số giờ vận hành trong ngày\n(giờ/ngày)"),
                     C("Số ngày hoạt động trong năm\n(ngày/năm)")]],
            rows=[[C("1"), text_cell("Khối sản xuất"), C(hours), C(days)]],
            widths=[0.9, 5.0, 3.4, 3.4]))

    if data.materials:
        b.para(f"Tiêu thụ nguyên liệu tại Công ty {st} được thống kê trong bảng sau:")
        b.table(_item_table(data, data.materials,
                            caption=f"Nguyên liệu sử dụng {st}",
                            label_header="Loại nguyên liệu", group="Lượng tiêu thụ",
                            total=_same_unit(data.materials)))
        imgs = []
        for i, s in enumerate(data.materials[:2]):
            vals = [s.qty.get((p.label, 0)) for p in periods]
            sc, un = charts.auto_scale(vals, s.unit)
            imgs.append(charts.bars_by_period(
                figdir, f"mat{i}", [p.short for p in periods], vals,
                ylabel=s.name, unit=un, scale=sc, pair=True))
        b.para("Từ số liệu trong bảng xây dựng được biểu đồ nguyên liệu như sau:")
        b.figure(imgs, f"Biểu đồ nguyên liệu sử dụng tại nhà máy {st}")
        _note(b, rv, "dlnl:nguyen-lieu", G_MATERIAL, "Nguyên liệu",
              remarks.items_note("nguyên liệu", data.materials, periods),
              _item_facts(periods, data.materials))

    if data.product_month:
        b.para("Thống kê sản lượng sản xuất theo tháng của Công ty được trình bày trong bảng sau:")
        b.table(_month_year_table(data, data.product_month,
                                  caption=f"Tổng sản lượng sản phẩm {st}",
                                  unit=product_unit, head="Sản lượng sản phẩm"))
        f1 = charts.bars_by_month(
            figdir, "prod_month",
            [(p.short, _by_month(data.product_month, p)) for p in periods],
            ylabel="Sản lượng", unit=product_unit)
        b.para(f"Biểu đồ tổng sản lượng sản phẩm theo tháng và năm {st} như sau:")
        b.figure([f1], f"Tổng sản lượng sản phẩm theo tháng và năm {st}")
        _note(b, rv, "dlnl:san-luong-thang", G_MATERIAL, "Sản lượng theo tháng",
              remarks.series_note("sản lượng sản phẩm", product_unit, periods,
                                  data.product_month, base=data.base_period),
              _month_facts(periods, data.product_month, product_unit))
    if data.products:
        b.para("Sản lượng theo từng loại sản phẩm của Công ty như sau:")
        b.table(_item_table(data, data.products,
                            caption=f"Sản lượng theo từng loại sản phẩm {st}",
                            label_header="Loại sản phẩm", group="Sản lượng",
                            total=_same_unit(data.products)))
        _note(b, rv, "dlnl:san-pham", G_MATERIAL, "Sản lượng theo loại sản phẩm",
              remarks.items_note("sản phẩm", data.products, periods),
              _item_facts(periods, data.products))


def _same_unit(items) -> bool:
    """Chỉ cộng tổng khi các dòng cùng đơn vị."""
    units = {clean_unit(str(s.unit)).lower() for s in items if s.unit and not is_num(s.unit)}
    return len(units) <= 1


# ── 5.3. Giá năng lượng ──

def _write_price_section(b: DocBuilder, data: DlnlData, no: str, include_tariff: bool,
                         tariff: dict | None = None):
    """
    Viết mục giá năng lượng: biểu giá EVN và giá trung bình theo kỳ.

    `tariff` ({mo_dau, dan, bang, ghi_chu}) thay phần biểu giá ngành sản xuất.
    """
    b.heading("Giá năng lượng", 2, no + ".")
    b.para(tariff["mo_dau"] if tariff else "Điện là năng lượng chính phục vụ cho quá trình sản xuất tại Công ty, được cung cấp "
           "từ lưới điện quốc gia. Công ty mua điện theo biểu giá bán lẻ điện cho các ngành sản "
           "xuất của EVN, áp dụng ba khung giá theo thời điểm sử dụng trong ngày gồm giờ bình "
           "thường, giờ cao điểm và giờ thấp điểm.")
    if include_tariff and data.periods:
        spec, note = (tariff["bang"], tariff["ghi_chu"]) if tariff \
            else _tariff_table(data.periods[0].year)
        if spec:
            b.para(tariff["dan"] if tariff else
                   "Biểu giá điện cho các ngành sản xuất công nghiệp của EVN qua các thời kỳ "
                   "như sau:")
            b.table(spec)
            if note:
                b.para(note)
    prices = [s for s in data.prices if any(is_num(v) and v for v in s.qty.values())]
    if prices:
        b.para("Dựa vào dữ liệu tiêu thụ và thống kê chi phí năng lượng do Công ty cung cấp, "
               "nhóm kiểm toán đã tổng hợp được giá năng lượng và nước trung bình của Công ty "
               f"trong {stage(data.periods)} trong bảng sau:")
        b.table(_item_table(data, prices,
                            caption=f"Bảng giá trung bình của năng lượng và nước "
                                    f"{stage(data.periods)}",
                            label_header="Năng lượng và nước", group="Giá trung bình",
                            decimals=0, total=False, center=True))


# ── 5.4. Dữ liệu tiêu thụ năng lượng ──

def _write_use_sections(b: DocBuilder, data: DlnlData, stats, figdir: str, no: str,
                        rv: review.Review) -> list[str]:
    """Viết các mục tiêu thụ từng dạng năng lượng, tổng hợp TOE, nước và chi phí."""
    b.heading("Dữ liệu tiêu thụ năng lượng", 2, no + ".")
    periods = data.periods
    st = stage(periods)
    fuels = [s for s in data.active_fuels() if not _is_water(s.name)]
    names = ", ".join(lc(s.name) for s in fuels)
    main = next((s for s in fuels if _is_elec(s.name)), fuels[0] if fuels else None)
    b.para(f"Các dạng năng lượng Công ty sử dụng gồm {names or 'điện'}, trong đó "
           f"{lc(main.name) if main else 'điện'} là năng lượng chính phục vụ sản xuất. Tổng hợp "
           "thống kê tiêu thụ từng dạng năng lượng (và quy đổi chung ra TOE) cũng như chi phí "
           "tương ứng được trình bày lần lượt ở các bảng sau.")
    partial = [p for p in periods if p.partial]
    if partial:
        last = partial[-1]
        span = (f" (từ tháng {last.start} đến tháng {last.last_month})"
                if last.start > 1 else "")
        b.para(f"Số liệu năm {last.year} mới có {last.n_months} tháng{span} nên được "
               "dùng để tham khảo xu thế; việc so sánh với năm trước được thực hiện trên cùng "
               "các tháng tương ứng.")
    idx = 0
    written: list[str] = []

    # ── điện ──
    elec = next((s for s in fuels if _is_elec(s.name)), None)
    if elec is not None:
        idx += 1
        written.append("Điện")
        b.heading("Tình hình tiêu thụ điện", 3, f"{no}.{idx}.")
        b.para("Hầu hết các thiết bị máy móc trong dây chuyền sản xuất và tại các khu vực, "
               "phòng ban trong Công ty đều sử dụng điện năng.")
        if data.elec_tiers:
            b.para(f"Thống kê tiêu thụ điện và chi phí của Công ty trong {st} được thể hiện "
                   "qua các bảng dưới đây:")
            for p in periods:
                if any(is_num(data.elec_tiers.get((p.label, m, t)))
                       for m in p.months for t in TIERS):
                    b.table(_elec_three_price_table(data, p))
        all_vals = [v for p in periods for v in _by_month(elec.qty, p)]
        sc, un = charts.auto_scale(all_vals, elec.unit or "kWh")
        b.para("Tổng hợp tiêu thụ điện của Công ty được thể hiện như sau:")
        b.table(_qty_cost_table(data, elec, caption=f"Tiêu thụ điện {st}", scale=sc, unit=un))
        f1 = charts.bars_by_month(
            figdir, "elec_month",
            [(p.short, _by_month(elec.qty, p)) for p in periods],
            ylabel="Tiêu thụ điện", unit=un, scale=sc)
        b.para("Dựa vào dữ liệu từ bảng trên xây dựng được biểu đồ tiêu thụ điện của Công ty:")
        b.figure([f1], f"Biểu đồ tiêu thụ điện theo tháng và năm {st}")
        _note(b, rv, "dlnl:dien", G_USE, "Điện",
              remarks.series_note("điện năng tiêu thụ", elec.unit or "kWh", periods, elec.qty,
                                  base=data.base_period, driver=data.product_month),
              _month_facts(periods, elec.qty, elec.unit or "kWh"))

        tier_periods = [p for p in periods
                        if all(is_num(stats[p.label].tier_share.get(t)) for t in TIERS)]
        if tier_periods:
            cols = [charts.TIER_COLORS[t] for t in TIERS]
            labels = [TIER_LABELS[t] for t in TIERS]
            b.para("Tỷ trọng tiêu thụ và chi phí điện theo ba khung giờ bình thường, cao điểm, "
                   "thấp điểm được thể hiện qua các hình sau:")
            f2 = charts.pies_by_period(
                figdir, "elec_tier_q", [p.short for p in tier_periods],
                [[stats[p.label].tier_share[t] for t in TIERS] for p in tier_periods],
                labels, colors=cols)
            b.figure([f2], f"Tỷ trọng tiêu thụ điện theo 3 khung giờ {stage(tier_periods)}")
            f3 = charts.pies_by_period(
                figdir, "elec_tier_c", [p.short for p in tier_periods],
                [[stats[p.label].tier_cost_share.get(t) for t in TIERS] for p in tier_periods],
                labels, colors=cols)
            b.figure([f3], f"Tỷ trọng chi phí điện theo 3 khung giờ {stage(tier_periods)}")
            facts = []
            for p in tier_periods:
                for what, share in (("điện năng", stats[p.label].tier_share),
                                    ("chi phí", stats[p.label].tier_cost_share)):
                    facts.append(f"{p.short}, tỷ trọng {what}: " + "; ".join(
                        f"{TIER_LABELS[t].lower()} = {_fnum(share.get(t), 1)}%" for t in TIERS))
            _note(b, rv, "dlnl:dien-ba-gia", G_USE, "Điện theo ba khung giờ",
                  remarks.tier_note(stats, tier_periods), facts)

    # ── các dạng năng lượng khác ──
    for s in fuels:
        if _is_elec(s.name):
            continue
        idx += 1
        written.append(s.name)
        b.heading(f"Tình hình tiêu thụ {lc(s.name)}", 3, f"{no}.{idx}.")
        b.para(f"Thống kê lượng tiêu thụ {lc(s.name)} trong {st} của Công ty như sau:")
        b.table(_qty_cost_table(data, s, caption=f"Tình hình tiêu thụ {lc(s.name)} {st}"))
        vals = [v for p in periods for v in _by_month(s.qty, p)]
        sc, un = charts.auto_scale(vals, s.unit)
        f = charts.bars_by_month(
            figdir, f"fuel_{idx}",
            [(p.short, _by_month(s.qty, p)) for p in periods],
            ylabel=f"Tiêu thụ {lc(s.name)}", unit=un, scale=sc)
        b.para(f"Dựa vào dữ liệu từ bảng trên xây dựng được biểu đồ tiêu thụ {lc(s.name)} "
               "của Công ty:")
        b.figure([f], f"Biểu đồ tiêu thụ {lc(s.name)} theo tháng và năm {st}")
        _note(b, rv, f"dlnl:nhien-lieu:{_slug(s.name)}", G_USE, s.name,
              remarks.series_note(f"lượng {lc(s.name)} tiêu thụ", clean_unit(s.unit), periods,
                                  s.qty, base=data.base_period, driver=data.product_month),
              _month_facts(periods, s.qty, s.unit))

    # ── tổng hợp TOE ──
    if data.toe_month:
        idx += 1
        written.append("TOE")
        b.heading("Tổng hợp tình hình tiêu thụ năng lượng", 3, f"{no}.{idx}.")
        b.para("Từ dữ liệu thống kê ở các bảng trên và hệ số quy đổi sang tấn dầu tương đương "
               "(TOE) theo Công văn 3505/BCT-KHCN, nhóm kiểm toán thống kê được lượng tiêu thụ "
               "năng lượng theo đơn vị TOE như trong bảng và hình bên dưới:")
        b.table(_month_year_table(data, data.toe_month,
                                  caption="Thống kê dữ liệu tiêu thụ năng lượng quy đổi về TOE",
                                  unit="TOE", decimals=1))
        split = _toe_split_table(data)
        if split:
            b.table(split)
        f = charts.bars_by_month(
            figdir, "toe_month",
            [(p.short, _by_month(data.toe_month, p)) for p in periods],
            ylabel="Năng lượng quy đổi", unit="TOE", decimals=0)
        b.para("Dựa vào dữ liệu thống kê, xây dựng được biểu đồ năng lượng quy đổi về TOE của "
               "Công ty như sau:")
        b.figure([f], f"Biểu đồ năng lượng quy đổi về TOE {st}")
        txt = remarks.series_note("năng lượng tiêu thụ quy đổi", "TOE", periods,
                                  data.toe_month, base=data.base_period, decimals=1,
                                  driver=data.product_month)
        facts = _month_facts(periods, data.toe_month, "TOE", 1)
        if data.base_period:
            share = calc.toe_share(data, data.base_period)
            parts = [f"{lc(n)} chiếm {vn_num(pc, 1)}%" for n, _v, pc in share if is_num(pc)]
            if parts:
                facts.append(f"Cơ cấu TOE {data.base_period.short}: " + "; ".join(parts))
                if len(parts) >= 2:
                    top = max((x for x in share if is_num(x[2])), key=lambda x: x[2])[0]
                    txt += (f" Trong cơ cấu năng lượng {when(data.base_period)}, {lc(top)} "
                            "chiếm tỷ trọng lớn nhất, do đó diễn biến tổng mức tiêu thụ năng "
                            "lượng phụ thuộc chủ yếu vào dạng năng lượng này.")
        _note(b, rv, "dlnl:toe", G_USE, "Tổng hợp TOE", txt, facts)

    # ── nước ──
    water = next((s for s in data.active_fuels() if _is_water(s.name)), None)
    if water is not None:
        idx += 1
        written.append("Nước")
        b.heading("Tình hình tiêu thụ nước", 3, f"{no}.{idx}.")
        b.para("Công ty sử dụng nước sạch phục vụ sản xuất và sinh hoạt. Thống kê tình hình "
               "tiêu thụ nước của Công ty được thể hiện chi tiết qua bảng dưới đây:")
        b.table(_qty_cost_table(data, water, caption=f"Thống kê dữ liệu tiêu thụ nước {st}"))
        f = charts.bars_by_month(
            figdir, "water_month",
            [(p.short, _by_month(water.qty, p)) for p in periods],
            ylabel="Tiêu thụ nước", unit=clean_unit(water.unit))
        b.para("Dựa vào dữ liệu từ bảng trên xây dựng được biểu đồ tiêu thụ nước như trong "
               "hình sau:")
        b.figure([f], f"Biểu đồ tình hình tiêu thụ nước {st}")
        _note(b, rv, "dlnl:nuoc", G_USE, "Nước",
              remarks.series_note("lượng nước tiêu thụ", clean_unit(water.unit), periods,
                                  water.qty, base=data.base_period,
                                  driver=data.product_month),
              _month_facts(periods, water.qty, water.unit))

    # ── chi phí ──
    costs = [s for s in data.costs if any(is_num(v) and v for v in s.qty.values())]
    if costs:
        idx += 1
        written.append("Chi phí")
        b.heading("Chi phí năng lượng và nước", 3, f"{no}.{idx}.")
        b.para(f"Tổng chi phí năng lượng và nước của Công ty {st} được thể hiện qua bảng sau:")
        b.table(_item_table(data, costs,
                            caption=f"Thống kê chi phí năng lượng và nước tiêu thụ {st}",
                            label_header="Năng lượng và nước", with_unit=False, decimals=1,
                            group="Tổng chi phí (triệu VNĐ)"))
        cost_periods = [p for p in periods
                        if any(is_num(s.qty.get((p.label, 0))) and s.qty.get((p.label, 0))
                               for s in costs)]
        if cost_periods:
            f = charts.pies_by_period(
                figdir, "cost_share", [p.short for p in cost_periods],
                [[s.qty.get((p.label, 0)) for s in costs] for p in cost_periods],
                [s.name for s in costs])
            b.para("Dựa vào dữ liệu từ bảng trên, xây dựng được biểu đồ chi phí năng lượng và "
                   "nước:")
            b.figure([f], "Biểu đồ tỷ lệ chi phí năng lượng và nước")
            rows = [(p, [(s.name, s.qty.get((p.label, 0))) for s in costs]) for p in cost_periods]
            facts = []
            for p, items in rows:
                total = sum(v for _n, v in items if is_num(v))
                parts = [f"{n} = {vn_num(v, 1)}"
                         + (f" ({vn_num(v / total * 100, 1)}%)" if total else "")
                         for n, v in items if is_num(v)]
                facts.append(f"{p.short} (triệu VNĐ): " + "; ".join(parts)
                             + f"; tổng = {vn_num(total, 1)}")
            _note(b, rv, "dlnl:chi-phi", G_USE, "Chi phí năng lượng và nước",
                  remarks.cost_note(rows, cost_periods), facts)
    return written


# ── 5.5. Mức sử dụng năng lượng và đường cơ sở ──

def _write_sec_sections(b: DocBuilder, data: DlnlData, figdir: str, no: str,
                        product_unit: str, rv: review.Review,
                        explain: list[str] | None = None):
    """Viết mục mức sử dụng năng lượng và đường cơ sở năng lượng."""
    st = stage(data.periods)
    term = SEC_TERM
    b.heading(f"{term} năng lượng và đường cơ sở năng lượng", 2, no + ".")

    if data.sec:
        b.heading(f"{term} năng lượng", 3, f"{no}.1.")
        b.para("Qua khảo sát thu thập số liệu về tiêu thụ năng lượng và sản phẩm, có thể đánh "
               f"giá cơ bản tình hình sử dụng năng lượng ở Công ty. Cách tính {lc(term)} năng "
               "lượng cho một đơn vị sản phẩm như sau:")
        for blk in data.sec:
            what = "năng lượng" if blk.fuel.upper() == "TOE" else lc(blk.fuel)
            src = "Năng lượng tiêu thụ" if blk.fuel.upper() == "TOE" else f"Lượng tiêu thụ {what}"
            b.para(f"{term} {what} = {src} / Sản lượng sản phẩm", italic=True, align="center")
        b.para(f"Dưới đây là các dữ liệu theo dõi, đánh giá {lc(term)} năng lượng cho sản phẩm "
               "của Công ty thể hiện trong các bảng sau:")
        for blk in data.sec:
            b.table(_sec_table(data, blk, product_unit, term))
        b.para(f"Dựa vào dữ liệu thống kê trong bảng xây dựng được biểu đồ {lc(term)} năng "
               "lượng cho toàn bộ quá trình sản xuất như sau:")
        for i, blk in enumerate(data.sec):
            what = "năng lượng" if blk.fuel.upper() == "TOE" else lc(blk.fuel)
            runit = clean_unit(blk.rate_unit)
            dec = _sec_decimals(blk)
            f = charts.lines_by_month(
                figdir, f"sec_{i}",
                [(p.short, _by_month(blk.rate, p)) for p in data.periods],
                ylabel=f"{term} {what}", unit=runit, decimals=dec)
            b.figure([f], f"{term} {what} {st}")
            facts = []
            for p in data.periods:
                cells = "; ".join(f"tháng {m} = {_fnum(blk.rate.get((p.label, m)), dec)}"
                                  for m in p.months)
                facts.append(f"{p.short} ({runit}): {cells}; trung bình = "
                             f"{_fnum(blk.avg.get(p.label), dec)}")
            _note(b, rv, f"dlnl:muc-su-dung:{_slug(blk.fuel)}", G_SEC, blk.fuel,
                  remarks.sec_note(lc(term), what, runit, data.periods, blk.avg, decimals=dec,
                                   energy=blk.energy, product=blk.product),
                  facts)

    regs = calc.baselines(data)
    if regs:
        b.heading("Đường cơ sở năng lượng", 3, f"{no}.2.")
        b.para("Trên cơ sở các đường cơ sở năng lượng, Công ty có thể dự báo mức tiêu thụ tương "
               "ứng với kế hoạch sản xuất trong từng giai đoạn. Đường cơ sở được xây dựng bằng "
               "phương pháp hồi quy tuyến tính giữa sản lượng và lượng năng lượng tiêu thụ theo "
               "từng tháng, có dạng y = a.x + c. Để xây dựng đường cơ sở chi tiết cho từng sản "
               "phẩm hoặc dây chuyền, Công ty cần bổ sung thiết bị đo đếm và tăng cường ghi chép "
               "số liệu tiêu thụ năng lượng tại từng khu vực, nhóm thiết bị.")
        x_label = (list(data.baseline_cols.values()) or ["Sản lượng"])[0]
        x_name, _, x_unit = x_label.partition("(")
        for i, r in enumerate(regs):
            y_name, _, y_unit = r.name.partition("(")
            what = "năng lượng (quy đổi ra TOE)" if y_name.strip().upper() == "TOE" \
                else f"tiêu thụ {lc(y_name.strip())}"
            b.para(f"- Đường cơ sở năng lượng theo {what}:", italic=True)
            f = charts.scatter_baseline(
                figdir, f"base_{i}", r,
                xlabel=x_name.strip() or "Tổng sản lượng",
                x_unit=x_unit.strip(" )"),
                ylabel=f"Tiêu thụ {lc(y_name.strip())}", y_unit=y_unit.strip(" )"))
            b.figure([f], f"Đường cơ sở năng lượng theo {what}")
            trim_txt = remarks.baseline_trim_note(r)
            if trim_txt:
                b.para(trim_txt, italic=True)
        facts = [f"{r.name}: phương trình {r.equation()}; R² = {vn_num(r.r2, 4)}; "
                 f"số điểm = {r.n}; số điểm loại = {len(r.excluded or [])}"
                 for r in regs if r.ok]
        _note(b, rv, "dlnl:duong-co-so", G_BASE, "Đường cơ sở",
              remarks.baseline_note(regs, x_name.strip() or "sản lượng"), facts)
        b.table(_baseline_table(regs))
        b.italic_paras(remarks.BASELINE_EXPLAIN if explain is None else explain)
    return regs
