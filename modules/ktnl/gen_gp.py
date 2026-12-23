# -*- coding: utf-8 -*-
"""
Sinh phần Word "Giải pháp tiết kiệm năng lượng" của báo cáo kiểm toán năng lượng.

Gồm bảng danh sách giải pháp, phần trình bày từng giải pháp (hiện trạng, đề
xuất, tính toán) và mục kết luận - kiến nghị phân theo nhóm I/II/III.

Nội dung mô tả hiện trạng và đề xuất là phần kiểm toán viên viết tay; công cụ
chèn sẵn khung nội dung và, nếu được yêu cầu, khung ảnh có caption tự đánh số.
"""
from __future__ import annotations

import os
import re
from dataclasses import asdict

from modules.ktnl import catalog, finance, localize, narrative, noi_vi, review
from modules.ktnl.docx_kit import (BASE_DOCX, C, DocBuilder, NullBuilder, TableSpec,
                                   num_cell, text_cell)
from modules.ktnl.loader_gp import GP1_ID, GROUP_NAME, Block, GpData, Solution, load_gp
from modules.ktnl.vnnum import is_num, norm_text, vn_num

# Mục con của từng giải pháp, theo các báo cáo mẫu.
SUB_HT = "a. Hiện trạng"
SUB_DX = "b. Đề xuất giải pháp"
SUB_HT_DX = "a. Hiện trạng và đề xuất giải pháp"
SUB_CALC = "Tính toán tiềm năng tiết kiệm của giải pháp"
SUB_FEAS = "Sơ bộ phân tích tính khả thi đầu tư cho giải pháp"
SUB_COST = "Ước tính chi phí đầu tư"

# Ngưỡng cơ sở sử dụng năng lượng trọng điểm (TOE/năm) dùng cho câu kết luận mục 7.3.
# 1.000 TOE/năm là ngưỡng của cơ sở sản xuất công nghiệp; công trình xây dựng (tòa nhà)
# và đơn vị vận tải có ngưỡng khác (thấp hơn) — báo cáo cho các loại cơ sở đó chỉnh tại đây.
KEY_FACILITY_TOE = 1000

GROUP_INTRO = {
    1: ("đây là nhóm giải pháp tập trung vào việc nâng cao hiệu quả quản lý, vận hành và "
        "bảo dưỡng thiết bị, có tính khả thi cao, chi phí thực hiện nhìn chung không lớn và ít "
        "ảnh hưởng đến hoạt động sản xuất. Mặc dù không đòi hỏi nguồn vốn đầu tư lớn, các giải "
        "pháp này cần được duy trì thường xuyên và gắn với trách nhiệm của từng bộ phận để "
        "mang lại hiệu quả lâu dài. Công ty nên ưu tiên triển khai ngay bằng nguồn lực sẵn có."),
    2: ("đây là nhóm giải pháp cần mức đầu tư vừa phải, kỹ thuật không phức tạp, có thể triển "
        "khai linh hoạt theo từng giai đoạn, phù hợp với điều kiện kỹ thuật và khả năng bố trí "
        "nguồn vốn của Công ty. Công ty nên đưa nhóm giải pháp này vào kế hoạch ngắn hạn sau "
        "khi cân đối nguồn vốn."),
    3: ("đây là nhóm giải pháp cải tạo kỹ thuật và đầu tư thiết bị nhằm nâng cao hiệu quả sử "
        "dụng năng lượng của các hệ thống hiện hữu. Việc triển khai đòi hỏi nguồn vốn đầu tư, "
        "đồng thời cần nghiên cứu kỹ điều kiện vận hành thực tế, đặc tính phụ tải và khả năng "
        "tương thích của thiết bị mới với hệ thống hiện hữu; Công ty nên khảo sát chi tiết và "
        "đưa vào kế hoạch đầu tư trung hạn."),
}

# Khi file Excel chưa khai báo tiến độ, chia giai đoạn theo nhóm giải pháp.
DEFAULT_PHASES = ("Ngắn hạn\n(năm thứ nhất)", "Trung hạn\n(1 - 2 năm)", "Dài hạn\n(sau 2 năm)")


_QUOTE_CHARS = ' “”"'


def _quote(name: str) -> str:
    """Tên giải pháp đặt trong ngoặc kép như báo cáo mẫu."""
    return f"“{norm_text(name).strip(_QUOTE_CHARS)}”"


def _company(data: GpData) -> str:
    """Tên công ty dùng trong câu văn."""
    name = norm_text(data.company or "").strip()
    if not name:
        return "Công ty"
    return name if name.lower().startswith("công ty") else f"Công ty {name}"


def _next_no(no: str, k: int) -> str:
    """'1.2' và k=1 -> '1.3'."""
    head, _, last = no.rpartition(".")
    try:
        return f"{head}.{int(last) + k}" if head else str(int(last) + k)
    except ValueError:
        return no


def _join_vn(items: list[str]) -> str:
    """Nối danh sách theo kiểu '1, 2, 3 và 7'."""
    items = [str(i) for i in items]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " và " + items[-1]


def _loses_money(s: Solution) -> bool:
    """Có đầu tư mà không tiết kiệm được: bộ đọc không tính NPV cho trường hợp này."""
    return is_num(s.invest) and s.invest > 0 and is_num(s.save_cost) and s.save_cost <= 0


def _weak(data: GpData) -> list[Solution]:
    """Giải pháp chưa đạt hiệu quả đầu tư (NPV âm hoặc không có tiết kiệm)."""
    return [s for s in data.solutions
            if (s.finance and is_num(s.finance.npv) and s.finance.npv < 0) or _loses_money(s)]


# ══════════════════════ Dựng bảng ══════════════════════

def _cells_to_row(row, *, bold: bool | None = None) -> list[C]:
    """Chuyển một hàng đọc từ Excel thành hàng ô của bảng Word."""
    out: list[C] = []
    is_bold = row.is_total if bold is None else bold
    for i, cv in enumerate(row.cells):
        v = cv.value
        if is_num(v):
            out.append(C(t=vn_num(v, cv.decimals), align="center", bold=is_bold))
        else:
            txt = norm_text(v)
            align = "left" if i == 1 else "center"
            out.append(C(t=txt, align=align, bold=is_bold or row.is_group))
    return out


def _block_table(blk: Block, caption: str) -> TableSpec:
    """Dựng bảng Word từ một bảng đọc được trong sheet giải pháp."""
    ncols = blk.ncols
    header = [C(norm_text(h)) for h in blk.header]
    rows: list[list] = []
    for r in blk.rows:
        if r.is_group:
            label = r.text(1)
            rows.append([C(""), C(label, cs=ncols - 1, bold=True, align="left",
                                  shade="F2F2F2")])
        else:
            rows.append(_cells_to_row(r))
    head_rows = [header]
    if blk.subheads:
        head_rows = [[C(h.t, rs=2) for h in header[:3]] + [C(header[3].t, cs=ncols - 3)],
                     [C(h) for h in blk.subheads]]
    if blk.subheads and len(blk.subheads) <= 5:
        each = min(1.6, 5.8 / len(blk.subheads))
        widths = [0.7, 10.5 - 0.7 - 1.0 - each * len(blk.subheads), 1.0] \
            + [each] * len(blk.subheads)
    elif ncols == 4:
        widths = [0.9, 6.0, 1.6, 2.0]
    elif ncols == 6:
        widths = [0.9, 4.6, 1.1, 1.2, 1.6, 1.6]
    else:
        widths = [1.0] * ncols
        if blk.subheads:            # trên 5 cột giá trị: cột thông số vẫn đủ rộng
            widths[1] = 2.5
    return TableSpec(caption=caption, header=head_rows, rows=rows, widths=widths[:ncols])


def _solution_list_table(data: GpData) -> TableSpec:
    """Bảng danh sách các giải pháp (mục 7.1)."""
    header = [C("TT"), C("Giải pháp tiết kiệm năng lượng"), C("Vị trí")]
    rows = [[C(str(s.index)), text_cell(s.name),
             text_cell(s.location or "Toàn Công ty", align="center")] for s in data.solutions]
    return TableSpec(caption="Danh sách các giải pháp tiết kiệm năng lượng",
                     header=[header], rows=rows, widths=[0.9, 7.8, 2.6])


def _summary_table(data: GpData) -> TableSpec:
    """Bảng 1.1: tiềm năng tiết kiệm và ước tính chi phí đầu tư, mọi số một chữ số thập phân."""
    header1 = [C("TT", rs=2), C("Các giải pháp tiết kiệm năng lượng", rs=2),
               C("Tiềm năng tiết kiệm năng lượng", cs=2),
               C("Tổng lượng giảm phát thải\n(tCO₂e)", rs=2),
               C("Dự kiến đầu tư\n(10⁶ VNĐ)", rs=2),
               C("Tiết kiệm chi phí\n(10⁶ VNĐ/năm)", rs=2),
               C("Thời gian hoàn vốn giản đơn\n(tháng)", rs=2)]
    header2 = [C("Điện\n(kWh/năm)"),
               C("Tổng lượng tiết kiệm quy về nguồn sơ cấp\n(TOE/năm)")]
    rows = []
    for s in data.solutions:
        rows.append([C(str(s.index)), text_cell(s.name),
                     num_cell(s.save_elec_kwh, 1), num_cell(s.save_toe, 1),
                     num_cell(s.save_co2, 1), num_cell(s.invest, 1),
                     num_cell(s.save_cost, 1), num_cell(s.payback_months, 1)])
    t = data.totals()
    rows.append([C("Tổng", bold=True, cs=2, align="center"),
                 C(vn_num(t["save_elec_kwh"], 1), bold=True),
                 C(vn_num(t["save_toe"], 1), bold=True),
                 C(vn_num(t["save_co2"], 1), bold=True),
                 C(vn_num(t["invest"], 1), bold=True),
                 C(vn_num(t["save_cost"], 1), bold=True), C("")])
    return TableSpec(caption="Tiềm năng tiết kiệm năng lượng và ước tính chi phí đầu tư",
                     header=[header1, header2], rows=rows,
                     widths=[0.8, 4.4, 1.5, 1.6, 1.3, 1.2, 1.3, 1.3])


def _sid(s: Solution) -> int:
    """Khoá tra cứu theo đối tượng giải pháp, vì số TT trong file có thể trùng."""
    return id(s)


def _phases_of(data: GpData) -> tuple[list[str], dict[int, list[str]]]:
    """Các giai đoạn và giai đoạn của từng giải pháp; suy từ nhóm nếu Excel chưa khai báo."""
    phases: list[str] = []
    for s in data.solutions:
        for p in s.phases:
            if p not in phases:
                phases.append(p)
    if phases:
        return phases, {_sid(s): list(s.phases) for s in data.solutions}
    if not any(s.group for s in data.solutions):
        return [], {}
    plan = {}
    for s in data.solutions:
        g = int(s.group) if s.group else 2
        plan[_sid(s)] = [DEFAULT_PHASES[min(max(g, 1), 3) - 1]]
    return list(DEFAULT_PHASES), plan


def _phase_table(data: GpData) -> TableSpec | None:
    """Bảng kế hoạch dự kiến thực hiện các giải pháp (mục 1.4)."""
    phases, plan = _phases_of(data)
    if not phases:
        return None
    header1 = [C("TT", rs=2), C("Giải pháp đề xuất", rs=2),
               C("Tiến độ dự kiến thực hiện giải pháp", cs=len(phases))]
    header2 = [C(p, italic=True) for p in phases]
    rows = [[C(str(s.index)), text_cell(s.name)]
            + [C("x" if p in plan.get(_sid(s), []) else "") for p in phases]
            for s in data.solutions]
    return TableSpec(caption="Bảng kế hoạch dự kiến thực hiện các giải pháp tiết kiệm năng lượng",
                     header=[header1, header2], rows=rows,
                     widths=[0.9, 6.4] + [1.7] * len(phases))


# ══════════════════════ Nội dung người dùng viết ══════════════════════

def _read_slot(slots_dir: str | None, name: str) -> str | None:
    """Đọc một đoạn nội dung do kiểm toán viên soạn sẵn, nếu có."""
    if not slots_dir:
        return None
    path = os.path.join(slots_dir, name)
    for p in (path, path + ".md", path + ".txt"):
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8-sig") as f:
                    return f.read().strip()
            except UnicodeDecodeError as exc:
                raise ValueError(f"File nội dung '{os.path.basename(p)}' không phải mã hoá "
                                 "UTF-8. Hãy lưu lại dạng UTF-8.") from exc
    return None


def _slot_blocks(text: str, rv: review.Review, name: str) -> list[dict]:
    """Khối nội dung của một file người dùng soạn."""
    blocks, warnings = review.text_to_blocks(text)
    rv.warnings.extend(f"{name}: {w}" for w in warnings)
    return blocks


# ══════════════════════ Nội dung có thể duyệt ══════════════════════

def _facts(s: Solution) -> list[str]:
    """Số liệu nguồn của một giải pháp (không chứa số thứ tự trong báo cáo)."""
    out = [f"Tên giải pháp: {norm_text(s.name)}"]
    if s.location:
        out.append(f"Vị trí: {s.location}")
    tech = s.block("tech")
    if tech is not None:
        out += [x for r in tech.rows if (x := localize.row_fact(r, tech.subheads))][:60]
    f = s.finance
    for label, value, unit in (
            ("Tổng đầu tư", s.invest, "triệu VNĐ"),
            ("Tiết kiệm chi phí", s.save_cost, "triệu VNĐ/năm"),
            ("Điện tiết kiệm", s.save_elec_kwh, "kWh/năm"),
            ("Quy đổi TOE", s.save_toe, "TOE/năm"),
            ("Giảm phát thải CO2", s.save_co2, "tấn/năm"),
            ("Thời gian hoàn vốn giản đơn",
             s.payback_months if is_num(s.payback_months)
             else (f.simple_payback_months if f else None), "tháng"),
            ("NPV", f.npv if f else None, "triệu VNĐ"),
            ("IRR", f.irr * 100 if f and is_num(f.irr) else None, "%"),
            ("B/C", f.bc if f else None, "")):
        if is_num(value):
            out.append(f"{label}: {vn_num(value, 1)} {unit}".rstrip())
    return out


def _emit(b: DocBuilder, rv: review.Review, s: Solution, part: str, title: str,
          blocks: list[dict], source: str, *, highlight: bool = False):
    """Ghi một phần nội dung của giải pháp: ghi nhận vào bản nháp, áp bản sửa rồi ghi Word."""
    if not blocks:
        return
    base = (f"gp:lib:{s.entry_id}" if s.library_only
            else f"gp:{s.key or (s.orig_index if s.orig_index is not None else s.index)}")
    edit = rv.add(f"{base}:{part}", group=f"Giải pháp {s.index}: {norm_text(s.name)}",
                  title=title, text=review.blocks_to_text(blocks), facts=_facts(s),
                  source=source)
    new = edit.get("text")
    if new is not None:
        tables = [blk for blk in blocks if blk["t"] == "table"]
        blocks, warnings = review.text_to_blocks(new, tables)
        rv.warnings.extend(f"Giải pháp {s.index} - {title}: {w}" for w in warnings)
        blocks = [{**blk, "text": re.sub(r"(giải pháp số )\d+", rf"\g<1>{s.index}", blk["text"])}
                  if blk["t"] == "ph" else blk for blk in blocks]
    narrative.write_blocks(b, blocks, highlight=highlight and source == "library"
                           and not edit.get("approved"))


def _current_blocks(s: Solution, m, rec, ctx, slot: str | None, rv) -> tuple[list[dict], str]:
    """Nội dung Hiện trạng: file người dùng soạn, thư viện, khung nhắc."""
    if slot:
        return _slot_blocks(slot, rv, f"Giải pháp {s.index}, hiện trạng"), "slot"
    if rec:
        # hiện trạng mẫu là của công trình khác: chỉ giữ câu nguyên lý,
        # thông số lấy từ bảng tính của chính giải pháp này
        return localize.current_state(rec["hien_trang"], ctx), "library"
    return [{"t": "ph", "text": _slot_hint(m, s.index, "Mô tả hiện trạng")}], "placeholder"


def _proposal_blocks(s: Solution, m, rec, ctx, slot: str | None, rv) -> tuple[list[dict], str]:
    """Nội dung Đề xuất: file người dùng soạn, thư viện, khung nhắc (trừ mục gộp)."""
    if slot:
        return _slot_blocks(slot, rv, f"Giải pháp {s.index}, đề xuất"), "slot"
    if rec and rec["de_xuat"]:
        return localize.localize(rec["de_xuat"], ctx), "library"
    if s.kind == "C":
        return [], "placeholder"
    return [{"t": "p", "text": "Với hiện trạng trên, đề xuất Công ty nên thực hiện giải pháp: "
                               f"{_quote(s.name)}."},
            {"t": "ph", "text": _slot_hint(m, s.index, "Mô tả nội dung đề xuất")}], "placeholder"


# ══════════════════════ Sinh tài liệu ══════════════════════

def _prepare_gp(gp_path: str | None, selection: list[dict] | None, catalog_path: str,
                use_catalog: bool) -> tuple[GpData, dict]:
    """Đọc file, áp danh sách chọn và ghép danh mục."""
    data = load_gp(gp_path, strict=True) if gp_path else GpData()
    loaded = list(data.solutions)
    apply_selection(data, selection, catalog_path)
    noi_vi.ensure_first(data, loaded, warn=bool(gp_path))
    missing_images = noi_vi.image_warning()
    if missing_images:
        data.warnings.append(missing_images)
    matches = _match_catalog(data, catalog_path) if use_catalog else {}
    return data, matches


def _build_gp(b: DocBuilder, data: GpData, matches: dict, rv: review.Review, *,
              chapter: int = 7, section_list: str | None = None,
              section_detail: str | None = None, section_end: str | None = None,
              slots_dir: str | None = None, photo_slots: dict | int | None = None,
              include_summary: bool = True, chapter_summary: int = 1,
              section_summary: str = "1.2", base_year_toe: float | None = None,
              base_year_label: str | None = None, use_library_text: bool = True,
              highlight_library: bool = True,
              catalog_path: str = catalog.CATALOG_PATH) -> dict:
    """Viết toàn bộ phần giải pháp; dùng chung cho Word và bản nháp. Trả nội dung đã dùng."""
    used: dict[int, str | None] = {}
    if include_summary:
        b.chapter = chapter_summary
        _write_summary_section(b, data, section_summary, chapter)
    b.chapter = chapter

    _write_list_section(b, data, section_list or f"{chapter}.1")
    _write_detail_sections(b, data, section_detail or f"{chapter}.2", slots_dir,
                           photo_slots if photo_slots is not None else {}, matches,
                           use_library_text=use_library_text, highlight=highlight_library,
                           narr_path=narrative.path_beside(catalog_path), used=used, rv=rv,
                           base_year_label=base_year_label)
    _write_conclusion(b, data, section_end or f"{chapter}.3", base_year_toe, base_year_label)
    rv.finish()
    return used


def generate_gp(gp_path: str | None, out_path: str, *, base_docx: str = BASE_DOCX,
                chapter: int = 7, section_list: str | None = None,
                section_detail: str | None = None, section_end: str | None = None,
                slots_dir: str | None = None,
                photo_slots: dict | int | None = None, include_summary: bool = True,
                chapter_summary: int = 1, section_summary: str = "1.2",
                base_year_toe: float | None = None,
                base_year_label: str | None = None,
                use_catalog: bool = True,
                selection: list[dict] | None = None,
                use_library_text: bool = True,
                highlight_library: bool = True,
                catalog_path: str = catalog.CATALOG_PATH,
                xlsx_out: str | None = None,
                edits: dict | None = None) -> dict:
    """
    Sinh file Word phần Giải pháp tiết kiệm năng lượng.

    Args:
        gp_path: File Excel giải pháp; None nếu báo cáo chỉ gồm giải pháp thêm
            từ thư viện.
        out_path: Đường dẫn file .docx sẽ ghi ra.
        section_list, section_detail, section_end: Số mục; None thì suy từ chương.
        slots_dir: Thư mục chứa nội dung hiện trạng/đề xuất do người dùng soạn.
            Đặt tên theo số thứ tự giải pháp trong file Excel: gp3_hien_trang.md.
        photo_slots: Số khung ảnh cho mỗi giải pháp, hoặc từ điển
            {số giải pháp: số khung hoặc danh sách caption}.
        include_summary: Có sinh kèm bảng tổng hợp cho chương 1 hay không.
        use_catalog: Ghép mỗi giải pháp với danh mục thư viện để gợi ý vị trí
            thực hiện và nguồn nội dung tham khảo.
        selection: Danh sách giải pháp đưa vào báo cáo theo đúng thứ tự, mỗi
            phần tử có dạng {"src": "excel", "index": 3, "narr": None} hoặc
            {"src": "library", "id": "<mã thư viện>", "narr": None}. None để
            đưa toàn bộ giải pháp trong file Excel.
        use_library_text: Tự điền phần hiện trạng và đề xuất từ thư viện khi
            người dùng chưa soạn nội dung.
        highlight_library: Tô nền vàng nội dung lấy từ thư viện để rà soát.
        base_year_toe: Tổng tiêu thụ năng lượng năm cơ sở (TOE), dùng cho kết luận.
        base_year_label: Nhãn năm cơ sở, ví dụ 'năm 2025'.
        xlsx_out: Đường dẫn file Excel tính toán đi kèm; None thì không sinh.
        edits: Bản sửa của người dùng theo id mục (xem review.parse_edits).

    Returns:
        dict: Thông tin kết quả gồm số bảng, số hình, cảnh báo và đường dẫn file.
    """
    data, matches = _prepare_gp(gp_path, selection, catalog_path, use_catalog)
    b = DocBuilder(chapter_summary if include_summary else chapter, base_docx)
    rv = review.Review(edits)
    used = _build_gp(
        b, data, matches, rv, chapter=chapter, section_list=section_list,
        section_detail=section_detail, section_end=section_end, slots_dir=slots_dir,
        photo_slots=photo_slots, include_summary=include_summary,
        chapter_summary=chapter_summary, section_summary=section_summary,
        base_year_toe=base_year_toe, base_year_label=base_year_label,
        use_library_text=use_library_text, highlight_library=highlight_library,
        catalog_path=catalog_path)

    b.save(out_path)
    xlsx_info = None
    if xlsx_out:
        from modules.ktnl.xlsx_gp import build_gp_xlsx
        xlsx_info = build_gp_xlsx(data, xlsx_out, base_year_toe=base_year_toe,
                                  base_year_label=base_year_label)
    return {
        "file": out_path,
        "xlsx": xlsx_info,
        "company": data.company,
        "solutions": [{"index": s.index, "orig_index": s.orig_index, "name": s.name,
                       "kind": s.kind, "group": s.group, "sheet": s.sheet,
                       "location": s.location, "tables": len(s.blocks),
                       "library_only": s.library_only,
                       "narrative": used.get(_sid(s)),
                       "catalog": _match_info(matches.get(_sid(s)))}
                      for s in data.solutions],
        "totals": data.totals(),
        "tables": b.n_tables,
        "figures": b.n_figures,
        "warnings": list(data.warnings),
        "edit_warnings": rv.warnings,
    }


def draft_gp(gp_path: str | None, *, selection: list[dict] | None = None,
             catalog_path: str = catalog.CATALOG_PATH, use_catalog: bool = True,
             **options) -> dict:
    """
    Các mục văn bản của phần giải pháp để người dùng xem và sửa.

    options: các tuỳ chọn trình bày như generate_gp.
    """
    data, matches = _prepare_gp(gp_path, selection, catalog_path, use_catalog)
    rv = review.Review()
    _build_gp(NullBuilder(), data, matches, rv, catalog_path=catalog_path, **options)
    return {"kind": "gp", "company": data.company,
            "warnings": list(data.warnings) + rv.warnings,
            "sections": [asdict(s) for s in rv.sections]}


def apply_selection(data: GpData, selection: list[dict] | None,
                    catalog_path: str = catalog.CATALOG_PATH) -> None:
    """
    Áp dụng danh sách giải pháp người dùng chọn: lọc, sắp thứ tự và đánh số lại.

    Giải pháp lấy từ file Excel giữ số thứ tự gốc trong `orig_index` để còn tìm
    đúng file nội dung do người dùng soạn. Giải pháp thêm từ thư viện chưa có
    số liệu nên chỉ trình bày phần mô tả.
    """
    for s in data.solutions:
        s.orig_index = s.index
    data.excel_numbers = {s.index for s in data.solutions}
    if selection is None:
        return
    by_index: dict[int, Solution] = {}
    for s in data.solutions:
        by_index.setdefault(s.index, s)        # số TT trùng: lấy giải pháp đầu tiên
    by_key = {s.key: s for s in data.solutions if s.key}
    chosen: list = []
    entries = {e["id"]: e for e in catalog.load_catalog(catalog_path).get("solutions", [])}
    seen: set = set()
    for item in selection:
        if item.get("key") == GP1_ID and GP1_ID not in by_key:
            continue                               # GP1 luôn được thêm sau
        if item.get("src") == "library" and item.get("id") == GP1_ID:
            continue
        if (item.get("src") or "excel") == "excel":
            try:
                key = item.get("key")
                s = by_key[str(key)] if key else by_index[int(item.get("index"))]
            except (KeyError, TypeError, ValueError):
                data.warnings.append(f"Bỏ qua giải pháp số {item.get('index')}: không có trong file Excel.")
                continue
            if id(s) in seen:
                data.warnings.append(f"Giải pháp số {s.orig_index} được chọn nhiều lần, chỉ giữ lần đầu.")
                continue
            seen.add(id(s))
            s.narr = item.get("narr")
            chosen.append(s)
        else:
            e = entries.get(item.get("id"))
            if e is None:
                data.warnings.append(f"Bỏ qua giải pháp thư viện '{item.get('id')}': không còn trong danh mục.")
                continue
            # tên trong danh mục đã bỏ mã, số hiệu thiết bị của công trình mẫu
            s = Solution(index=0, name=e["name"], library_only=True,
                         entry_id=e["id"], narr=item.get("narr"))
            s.location = catalog.location_for(e, e["name"])
            chosen.append(s)
    for i, s in enumerate(chosen, 1):
        s.index = i
    data.solutions = chosen


def _match_catalog(data: GpData, catalog_path: str) -> dict:
    """Ghép từng giải pháp với danh mục và điền vị trí thực hiện còn trống."""
    out = {}
    entries = {e["id"]: e for e in catalog.load_catalog(catalog_path).get("solutions", [])}
    for s in data.solutions:
        if s.noi_vi:
            continue
        if s.library_only:
            e = entries.get(s.entry_id)
            out[_sid(s)] = catalog.Match(entry=catalog.public(e), score=1.0) if e else None
            continue
        e = entries.get(s.entry_id) if s.entry_id else None
        if e:                                      # file do công cụ tạo: biết chắc mục
            out[_sid(s)] = catalog.Match(entry=catalog.public(e), score=1.0)
            s.location = s.location or catalog.location_for(e, s.name)
            continue
        try:
            m = catalog.match(s.name, catalog_path)
        except Exception:                               # noqa: BLE001
            continue
        out[_sid(s)] = m
        if not s.location:
            s.location = catalog.location_for(m.entry if m.ok else None, s.name)
    return out


def _match_info(m) -> dict | None:
    """Rút gọn kết quả ghép danh mục để trả về cho giao diện."""
    if m is None or not m.entry:
        return None
    return {"id": m.entry.get("id"), "name": m.entry.get("name"),
            "category": m.entry.get("category"),
            "category_name": m.entry.get("category_name"),
            "file": m.entry.get("file"), "score": m.score, "ok": m.ok,
            "narrative": m.entry.get("narrative")}


def _slot_hint(m, index: int, what: str) -> str:
    """Khung nhắc nội dung, kèm nguồn tham khảo trong thư viện nếu ghép được."""
    base = f"{what} của giải pháp số {index}"
    if m is not None and m.ok and m.entry.get("file"):
        # bỏ phần đuôi file vì nội dung mô tả nằm ở bản .doc cùng tên
        ref = os.path.splitext(m.entry["file"])[0]
        return f"{base} — tham khảo thư viện: {ref}"
    return base


def _write_summary_section(b: DocBuilder, data: GpData, no: str, chapter: int = 7):
    """Viết các mục 1.2 (tóm tắt tiềm năng), 1.3 (khả năng triển khai), 1.4 (kế hoạch)."""
    b.heading("Tóm tắt tiềm năng tiết kiệm năng lượng được phát hiện và đề xuất", 2, no + ".")
    quantified = data.quantified()
    b.para("Sau quá trình khảo sát hiện trạng, đo đạc các thông số vận hành, thu thập số liệu "
           "tiêu thụ năng lượng và đánh giá công tác quản lý, sử dụng năng lượng tại "
           f"{_company(data)}, đơn vị Kiểm toán năng lượng đã xác định được "
           f"{len(data.solutions) or 'một số'} giải pháp tiết kiệm năng lượng có tiềm năng triển khai tại "
           "Công ty.")
    b.para("Trên cơ sở kết quả khảo sát, từng giải pháp được phân tích về hiện trạng thiết bị và "
           "phương án triển khai. Đồng thời, đơn vị Kiểm toán tiến hành tính toán mức tiết kiệm năng "
           "lượng dự kiến, chi phí đầu tư, thời gian hoàn vốn, hiệu quả kinh tế và lượng phát thải "
           "khí nhà kính có thể cắt giảm. Đây là cơ sở để Công ty xem xét, lựa chọn thứ tự ưu "
           "tiên và xây dựng kế hoạch triển khai phù hợp với điều kiện sản xuất cũng như khả năng "
           "tài chính.")
    b.para("Việc áp dụng các giải pháp không chỉ giúp giảm chi phí năng lượng, nâng cao hiệu quả "
           "sử dụng năng lượng mà còn góp phần cải thiện điều kiện vận hành, tăng độ tin cậy và "
           "kéo dài tuổi thọ thiết bị. Bên cạnh hiệu quả kinh tế, các giải pháp còn hỗ trợ giảm "
           "phát thải khí nhà kính, góp phần thực hiện mục tiêu phát triển bền vững và nâng cao "
           "năng lực cạnh tranh của Công ty.")
    if not quantified:
        b.placeholder("Bảng tổng hợp tiềm năng tiết kiệm — bổ sung sau khi có số liệu tính toán")
    else:
        t = data.totals()
        pending = len(data.solutions) - len(quantified)
        b.para("Bảng sau đây tổng hợp các giải pháp tiết kiệm năng lượng được đề xuất cùng với "
               "mức tiết kiệm năng lượng, chi phí đầu tư, thời gian hoàn vốn và lượng phát thải "
               "khí nhà kính dự kiến cắt giảm tương ứng.")
        b.table(_summary_table(data))
        elec = t["save_elec_kwh"]
        # nhóm giải pháp đổi nhiên liệu sang điện: điện tăng thêm, không ghi tiết kiệm âm
        energy = (f"{vn_num(elec, 1)} kWh điện/năm, tương đương {vn_num(t['save_toe'], 1)} TOE/năm"
                  if (elec or 0) >= 0 else
                  f"{vn_num(t['save_toe'], 1)} TOE/năm (đã trừ phần điện tăng thêm "
                  f"{vn_num(-elec, 1)} kWh/năm)")
        b.para(f"Tổng hợp lại, các giải pháp mang lại tiềm năng tiết kiệm {energy}, giảm phát thải {vn_num(t['save_co2'], 1)} "
               f"tCO₂e/năm và tiết kiệm {vn_num(t['save_cost'], 1)} triệu VNĐ/năm với tổng mức "
               f"đầu tư dự kiến {vn_num(t['invest'], 1)} triệu VNĐ."
               + (f" Còn {pending} giải pháp chưa có số liệu tính toán nên chưa được tính vào "
                  "tổng." if pending else ""))

    b.heading("Đánh giá khả năng triển khai dự án", 2, _next_no(no, 1) + ".")
    b.para("Bảng trên trình bày kết quả tính toán cho các giải pháp tiết kiệm năng lượng được đề "
           "xuất. Qua đó đã cho thấy các tiềm năng tiết kiệm năng lượng và khả năng cắt giảm chi "
           "phí tiêu thụ năng lượng cho Công ty là đáng quan tâm. Chi phí đầu tư cho các giải pháp "
           "được tạm tính. Khi quyết định thực hiện mỗi dự án cần tính toán chi tiết hơn, cân nhắc "
           "thêm nhiều yếu tố đặc thù vận hành để đảm bảo tính an toàn, độ tin cậy và tính liên "
           "tục trong vận hành.")
    weak = _weak(data)
    if not weak:
        b.para("Tuy nhiên, theo đánh giá của chúng tôi, các giải pháp tiết kiệm năng lượng đã đề xuất "
               "ở trên là khả thi về mặt kỹ thuật cũng như có độ hấp dẫn về hiệu quả đầu tư.")
    else:
        others = any(s not in weak for s in quantified)
        one = len(weak) == 1
        if len(weak) < len(data.solutions):
            lead = ("Riêng " + ("giải pháp số " if one else "các giải pháp số ")
                    + _join_vn([s.index for s in weak]))
        else:
            lead = "Tuy nhiên, " + ("giải pháp này" if one else "các giải pháp này")
        txt = ("Theo đánh giá của chúng tôi, các giải pháp tiết kiệm năng lượng đã đề xuất ở trên "
               f"là khả thi về mặt kỹ thuật. {lead} chưa đạt hiệu quả đầu tư nếu chỉ tính "
               "phần tiết kiệm năng lượng, Công ty nên cân nhắc khi có thêm lợi ích khác như chất "
               "lượng điện, độ tin cậy hoặc yêu cầu thay thế thiết bị.")
        if others:
            txt += " Các giải pháp còn lại có độ hấp dẫn về hiệu quả đầu tư."
        b.para(txt)

    b.heading("Đề xuất kế hoạch thực hiện", 2, _next_no(no, 2) + ".")
    b.para("Các cơ hội tiết kiệm năng lượng đã được phát hiện và phân tích một cách đầy đủ cơ sở "
           f"để đề xuất như trình bày chi tiết ở Chương {chapter} là đáng quan tâm. Để đưa các cơ "
           "hội tiết kiệm năng lượng đó trở thành hiện thực, Công ty cần thiết xây dựng một kế "
           "hoạch triển khai các dự án tiết kiệm năng lượng dựa trên chiến lược, kế hoạch sản "
           "xuất kinh doanh nói chung và chiến lược tiết kiệm năng lượng nói riêng. Đơn vị Kiểm "
           "toán năng lượng dự thảo đề xuất một kế hoạch thực hiện như sau:")
    pt = _phase_table(data)
    if pt:
        b.table(pt)
    else:
        b.placeholder("Bảng kế hoạch thực hiện — khai báo giai đoạn hoặc nhóm giải pháp trong "
                      "sheet tổng hợp của file Excel")


def _write_list_section(b: DocBuilder, data: GpData, no: str):
    """Viết mục 7.1: danh sách giải pháp."""
    b.heading("Danh sách các giải pháp tiết kiệm năng lượng", 2, no + ".")
    b.table(_solution_list_table(data))


def _narrative_for(s: Solution, m, use_library_text: bool, narr_path: str):
    """
    Chọn nội dung mô tả thư viện cho một giải pháp.

    Thứ tự: khoá do người dùng chọn; nếu không, nội dung của mục thư viện đã ghép
    (chỉ khi use_library_text bật). Giải pháp thêm từ thư viện luôn dùng nội
    dung của chính nó. Khoá rỗng nghĩa là người dùng không muốn dùng nội dung mẫu.
    """
    if s.narr == "":
        return None, None
    key = s.narr
    if key is None and (use_library_text or s.library_only):
        if m is not None and (s.library_only or m.narr_ok):
            key = narrative.key_for(m.entry.get("id"), narr_path)
    rec = narrative.get(key, narr_path) if key else None
    return (key, rec) if rec else (None, None)


def _write_detail_sections(b: DocBuilder, data: GpData, no: str,
                           slots_dir: str | None, photo_slots, matches: dict | None = None,
                           *, use_library_text: bool = True, highlight: bool = True,
                           narr_path: str = narrative.NARRATIVE_PATH,
                           used: dict | None = None, rv: review.Review | None = None,
                           base_year_label: str | None = None):
    """
    Viết mục 7.2: trình bày từng giải pháp theo các mục a, b, c, d như báo cáo mẫu.

    Nội dung hiện trạng và đề xuất lấy theo thứ tự ưu tiên: file do người dùng
    soạn, nội dung mô tả trong thư viện, khung nhắc để điền thủ công.
    """
    b.heading("Phân tích các giải pháp tiết kiệm năng lượng (TKNL)", 2, no + ".")
    matches = matches or {}
    used = used if used is not None else {}
    rv = rv if rv is not None else review.Review()
    for s in data.solutions:
        if s.noi_vi:
            used[_sid(s)] = None
            noi_vi.write(b, data, s, no, base_year_label)
            continue
        m = matches.get(_sid(s))
        slot_no = s.orig_index if s.orig_index is not None and not s.library_only else s.index
        if s.library_only and slot_no in data.excel_numbers:
            slot_no = None                         # số này thuộc giải pháp của file Excel
        key, rec = _narrative_for(s, m, use_library_text, narr_path)
        used[_sid(s)] = key
        merged = s.kind == "C"
        b.heading(f"Giải pháp TKNL số {s.index}: {_quote(s.name)}", 3, f"{no}.{s.index}.")

        ctx = _localize_ctx(data, s, rec, m)

        def slot(part, slot_no=slot_no):
            return (_read_slot(slots_dir, f"gp{slot_no}_{part}")
                    if slot_no is not None else None)

        b.subhead(SUB_HT_DX if merged else SUB_HT)
        blocks, source = _current_blocks(
            s, m, rec, ctx, slot("hien_trang"), rv)
        _emit(b, rv, s, "hien-trang", "Hiện trạng", blocks, source, highlight=highlight)
        proposal, p_source = _proposal_blocks(
            s, m, rec, ctx, slot("de_xuat"), rv)
        if merged:
            _emit(b, rv, s, "de-xuat", "Đề xuất giải pháp", proposal, p_source,
                  highlight=highlight)
        _write_photos(b, photo_slots, slot_no, f"Hiện trạng giải pháp số {s.index}")
        if not merged:
            b.subhead(SUB_DX)
            _emit(b, rv, s, "de-xuat", "Đề xuất giải pháp", proposal, p_source,
                  highlight=highlight)

        def remark(text, s=s):
            _emit(b, rv, s, "hieu-qua", "Đánh giá hiệu quả đầu tư",
                  [{"t": "p", "text": text}], "auto")

        letters = iter("bcd" if merged else "cd")
        b.subhead(f"{next(letters)}. {SUB_CALC}")
        _write_calc(b, s, remark)
        if s.kind == "N":
            continue
        if s.kind == "B":
            b.subhead(f"{next(letters)}. {SUB_COST}")
            _write_cost_note(b, s)
        else:
            b.subhead(f"{next(letters)}. {SUB_FEAS}")
            _write_feasibility(b, s, remark)


def _localize_ctx(data: GpData, s: Solution, rec: dict | None, m=None) -> localize.Context:
    """Thông tin của báo cáo để thay vào nội dung mẫu của thư viện."""
    location = s.location or ""
    if location in catalog.DEFAULT_LOCATION.values():
        location = ""                              # vị trí mặc định trùng tên hệ thống
    if m is not None and (s.library_only or m.ok):
        category = m.category
    else:
        category = catalog.guess_category(s.name)
    return localize.Context(
        name=norm_text(s.name), company=_company(data), location=location,
        category=category or "",
        title=norm_text((rec or {}).get("title") or ""), index=s.index,
        facts=localize.facts_from_tech(s.block("tech")))


def _write_photos(b: DocBuilder, photo_slots, slot_no: int, default_caption: str):
    """Chèn khung ảnh trống nếu được yêu cầu cho giải pháp này."""
    if isinstance(photo_slots, dict):
        captions = photo_slots.get(slot_no)
    else:
        captions = photo_slots
    if not captions:
        return
    if isinstance(captions, int):
        captions = [default_caption] * captions
    b.photo_slots(list(captions))


def _write_calc(b: DocBuilder, s: Solution, remark=None):
    """Mục c: bảng tính kỹ thuật và các bảng tra đi kèm."""
    if s.kind == "N":
        b.placeholder(f"Bảng tính toán tiềm năng tiết kiệm và phân tích đầu tư của giải pháp số "
                      f"{s.index} — chưa có số liệu, bổ sung vào file Excel rồi sinh lại báo cáo")
        return
    if s.kind == "B" and not s.is_management:
        b.para("Tiềm năng tiết kiệm năng lượng và các chỉ tiêu kinh tế tài chính của giải pháp "
               "được tổng hợp trong bảng sau:")
        _finance_table(b, s, remark)
        b.placeholder(f"Bổ sung bảng tính kỹ thuật của giải pháp số {s.index} — file Excel "
                      "không có sheet tính toán khớp")
        return
    if s.kind == "B":
        b.para("Giải pháp mang tính quản lý, không đòi hỏi đầu tư thiết bị lớn. Tiềm năng tiết "
               "kiệm được ước tính theo tỷ lệ trên tổng mức tiêu thụ năng lượng hiện tại của Công "
               "ty. Dưới đây là kết quả tính toán các chỉ tiêu kinh tế tài chính cho giải pháp:")
        _finance_table(b, s, remark)
        return
    for i, extra in enumerate(s.extras(), 1):
        title = re.sub(r"^Bảng\s*", "", extra.title).strip() or f"Bảng tra số {i}"
        b.table(_block_table(extra, title[:1].upper() + title[1:]))
    tech = s.block("tech")
    if tech is not None:
        b.para("Các thông số sử dụng cho tính toán và kết quả tiềm năng tiết kiệm năng lượng của "
               "giải pháp được trình bày trong bảng sau:")
        b.table(_block_table(tech, f"Bảng tính kỹ thuật của giải pháp {_quote(s.name)}"))


def _write_feasibility(b: DocBuilder, s: Solution, remark=None):
    """Mục d: chi phí đầu tư và chỉ tiêu kinh tế."""
    capex = s.block("capex")
    if capex is not None:
        b.para("Dự kiến chi phí thực hiện giải pháp được thể hiện qua bảng sau:")
        b.table(_block_table(capex, f"Ước tính chi phí đầu tư giải pháp {_quote(s.name)}"))
    eco = s.block("eco")
    if eco is not None:
        b.para("Dưới đây là kết quả tính toán các chỉ tiêu kinh tế tài chính cho giải pháp:")
        b.table(_block_table(eco, f"Tóm tắt kết quả tính toán kinh tế giải pháp "
                                  f"{_quote(s.name)}"))
    elif s.finance or s.has_numbers:
        b.para("Dưới đây là kết quả tính toán các chỉ tiêu kinh tế tài chính cho giải pháp:")
        _finance_table(b, s, remark)
        return
    _write_finance_remark(b, s, remark)


def _write_cost_note(b: DocBuilder, s: Solution):
    """Mục d của giải pháp không có sheet tính toán: chi phí đầu tư và thời gian hoàn vốn."""
    pb = s.payback_months if is_num(s.payback_months) else (
        s.finance.simple_payback_months if s.finance else None)
    if not s.is_management:
        parts = []
        if is_num(s.invest):
            parts.append("chi phí đầu tư thực hiện giải pháp ước tính khoảng "
                         f"{vn_num(s.invest, 1)} triệu VNĐ")
        if is_num(pb):
            parts.append(f"thời gian hoàn vốn giản đơn {finance.payback_text(pb)}")
        if parts:
            txt = "; ".join(parts)
            b.para(txt[:1].upper() + txt[1:] + ".")
        else:
            b.placeholder(f"Bổ sung chi phí đầu tư của giải pháp số {s.index}")
        return
    txt = ("Chi phí thực hiện giải pháp chủ yếu dành cho công tác kiểm tra, bảo dưỡng, đào tạo "
           "và duy trì các quy trình vận hành")
    if is_num(s.invest):
        txt += f", ước tính khoảng {vn_num(s.invest, 1)} triệu VNĐ"
    if is_num(pb):
        txt += f"; thời gian hoàn vốn giản đơn {finance.payback_text(pb)}"
    b.para(txt + ". Giải pháp có thể triển khai ngay bằng nguồn lực sẵn có của Công ty.")


def _finance_table(b: DocBuilder, s: Solution, remark=None):
    """Bảng tóm tắt chỉ tiêu kinh tế khi file Excel không có bảng riêng."""
    f = s.finance
    rows = [
        ("Tổng đầu tư", "triệu VNĐ", s.invest, 1, True),
        ("Năng lượng (điện) tiết kiệm được hằng năm", "kWh/năm", s.save_elec_kwh, 0, False),
        ("Năng lượng tiết kiệm quy chuẩn", "TOE/năm", s.save_toe, 1, False),
        ("Giảm phát thải khí CO₂", "tấn/năm", s.save_co2, 1, False),
        ("Tổng tiết kiệm chi phí năng lượng hàng năm đem lại sau khi thực hiện giải pháp TKNL",
         "triệu VNĐ/năm", s.save_cost, 1, True),
        ("Thời gian hoàn vốn giản đơn", "tháng", s.payback_months if is_num(s.payback_months)
         else (f.simple_payback_months if f else None), 1, True),
    ]
    if f:
        rows += [
            ("Thời gian hoàn vốn chiết khấu", "tháng", f.discounted_payback_months, 1, True),
            ("Suất hoàn vốn nội tại (IRR)", "%", f.irr * 100 if is_num(f.irr) else None, 1, True),
            ("Giá trị hiện tại thuần (NPV)", "triệu VNĐ", f.npv, 1, True),
            ("Tỉ số lợi ích/chi phí (B/C)", "", f.bc, 1, True),
        ]
    body = [[C(str(i)), text_cell(lbl), C(unit), C(vn_num(v, d) if is_num(v) else "-", bold=bold)]
            for i, (lbl, unit, v, d, bold) in enumerate(rows, 1)]
    b.table(TableSpec(caption=f"Tóm tắt kết quả tính toán kinh tế giải pháp {_quote(s.name)}",
                      header=[[C("TT"), C("THÔNG SỐ"), C("ĐƠN VỊ"), C("GIÁ TRỊ")]],
                      rows=body, widths=[0.9, 6.4, 1.8, 1.8]))
    _write_finance_remark(b, s, remark)


def _write_finance_remark(b: DocBuilder, s: Solution, remark=None):
    """Đoạn đánh giá hiệu quả đầu tư của giải pháp."""
    f = s.finance
    if _loses_money(s):
        effect = (f"làm chi phí năng lượng tăng {vn_num(-s.save_cost, 1)}" if s.save_cost < 0
                  else f"tiết kiệm {vn_num(s.save_cost, 1)}")
        (remark or b.para)(
            f"Như vậy, với mức đầu tư {vn_num(s.invest, 1)} triệu VNĐ, giải pháp {effect} "
            "triệu VNĐ/năm. Giải pháp chưa đạt hiệu quả đầu tư theo "
            "các chỉ tiêu tính toán.")
        return
    if not f or not is_num(f.npv):
        return
    pb = finance.payback_text(s.payback_months if is_num(s.payback_months)
                              else f.simple_payback_months)
    verdict = ("có hiệu quả đầu tư tốt" if (f.npv > 0 and is_num(f.bc) and f.bc >= 1.5)
               else "có hiệu quả đầu tư" if f.npv > 0
               else "chưa đạt hiệu quả đầu tư theo các chỉ tiêu tính toán")
    txt = (f"Như vậy, với mức đầu tư {vn_num(s.invest, 1)} triệu VNĐ, giải pháp tiết kiệm "
           f"{vn_num(s.save_cost, 1)} triệu VNĐ/năm, thời gian hoàn vốn giản đơn {pb}")
    txt += f", NPV đạt {vn_num(f.npv, 1)} triệu VNĐ"
    if is_num(f.irr) and f.irr >= 0:
        txt += f", IRR {vn_num(f.irr * 100, 1)}%"
    if is_num(f.bc):
        txt += f" và tỉ số lợi ích/chi phí {vn_num(f.bc, 1)}"
    (remark or b.para)(txt + f". Giải pháp {verdict}.")


def _write_conclusion(b: DocBuilder, data: GpData, no: str,
                      base_year_toe: float | None, base_year_label: str | None):
    """Viết mục 7.3: kết luận và kiến nghị theo nhóm giải pháp."""
    b.heading("Kết luận và kiến nghị", 2, no + ".")
    t = data.totals()
    quantified = data.quantified()

    b.heading("Kết luận", 3, f"{no}.1.")
    label = base_year_label or "năm cơ sở"
    save_call = ("Công ty cần quan tâm đến và thực hiện các biện pháp tiết kiệm năng lượng, "
                 "điều đó góp phần giảm phát thải CO₂ ra ngoài môi trường và giảm ô nhiễm môi trường.")
    if is_num(base_year_toe) and float(base_year_toe) >= KEY_FACILITY_TOE:
        b.para(f"Nhu cầu sử dụng năng lượng của Công ty là tương đối lớn với tổng tiêu thụ trong "
               f"{label} là {vn_num(base_year_toe, 1)} TOE. Là đơn vị tiêu thụ năng lượng lớn "
               "trong danh sách cơ sở sử dụng năng lượng trọng điểm, vì vậy Nhà máy cần quan tâm "
               "đến và thực hiện các biện pháp để tiết kiệm năng lượng, điều đó góp phần giảm phát "
               "thải CO₂ ra ngoài môi trường và giảm ô nhiễm môi trường.")
    elif is_num(base_year_toe):
        b.para(f"Tổng tiêu thụ năng lượng của Công ty trong {label} là "
               f"{vn_num(base_year_toe, 1)} TOE. " + save_call)
    else:
        b.para(save_call)
    if quantified:
        pending = len(data.solutions) - len(quantified)
        share = (f", chiếm {vn_num(t['save_toe'] / base_year_toe * 100, 1)}% tổng tiêu thụ "
                 f"năng lượng {label}" if is_num(base_year_toe) and base_year_toe
                 and is_num(t["save_toe"]) else "")
        b.para(f"Đơn vị Kiểm toán đã đề xuất {len(quantified)} giải pháp tiết kiệm năng lượng với "
               f"tổng tiềm năng tiết kiệm {vn_num(t['save_toe'], 1)} TOE/năm{share}. Tổng mức đầu "
               f"tư dự kiến {vn_num(t['invest'], 1)} triệu VNĐ, mang lại mức tiết kiệm chi phí "
               f"{vn_num(t['save_cost'], 1)} triệu VNĐ/năm và giảm phát thải "
               f"{vn_num(t['save_co2'], 1)} tCO₂e/năm."
               + (f" Ngoài ra còn {pending} giải pháp chưa có số liệu tính toán." if pending
                  else ""))

    b.heading("Kiến nghị", 3, f"{no}.2.")
    weak = _weak(data)
    opening = ("Các giải pháp tiết kiệm năng lượng được đề xuất trong báo cáo đều có tiềm năng mang "
               "lại hiệu quả kinh tế và lợi ích thiết thực cho Công ty.")
    if weak and len(weak) * 2 < len(data.solutions):
        opening = "Phần lớn c" + opening[1:]
    elif weak:
        opening = ("Các giải pháp tiết kiệm năng lượng được đề xuất trong báo cáo có mức hiệu quả "
                   "kinh tế khác nhau.")
    b.para(opening + " Tuy nhiên, việc triển khai "
           "thực tế cần được cân nhắc trên cơ sở nhiều yếu tố, bao gồm định hướng phát triển và "
           "chiến lược kinh doanh của Ban lãnh đạo, khả năng bố trí nguồn vốn đầu tư cũng như mức "
           "độ ảnh hưởng đến hoạt động sản xuất trong quá trình thực hiện. Do đó, Nhà máy cần xem "
           "xét, đánh giá cụ thể tính khả thi và hiệu quả của từng giải pháp, từ đó xây dựng lộ "
           "trình và kế hoạch triển khai phù hợp. Căn cứ mức đầu tư và độ phức tạp về kỹ thuật, "
           "các giải pháp được chia thành các nhóm sau:")
    groups = data.by_group()
    if not groups:
        b.placeholder("Phân nhóm giải pháp chưa được khai báo trong sheet tổng hợp")
        return
    ungrouped = [s for s in data.solutions if not s.group]
    for g, items in groups.items():
        line = "; ".join(f"Giải pháp {s.index}: {norm_text(s.name)}" for s in items)
        b.para(f"- Nhóm {GROUP_NAME.get(g, g)}: {line}.", italic=True)
        nums = _join_vn([str(s.index) for s in items])
        what = "giải pháp" if len(items) == 1 else "các giải pháp"
        inv = sum(s.invest for s in items if is_num(s.invest))
        sav = sum(s.save_cost for s in items if is_num(s.save_cost))
        txt = f"Đối với {what} {nums}, {GROUP_INTRO.get(g, '')}"
        if sav < 0:
            txt += (f" Tổng mức đầu tư của nhóm khoảng {vn_num(inv, 1)} triệu VNĐ, chi phí "
                    f"năng lượng tăng {vn_num(-sav, 1)} triệu VNĐ/năm.")
        elif inv or sav:
            txt += (f" Tổng mức đầu tư của nhóm khoảng {vn_num(inv, 1)} triệu VNĐ, mang lại "
                    f"mức tiết kiệm {vn_num(sav, 1)} triệu VNĐ/năm"
                    + (f", thời gian hoàn vốn giản đơn bình quân "
                       f"{finance.payback_text(inv / sav * 12)}" if inv > 0 and sav > 0 else "") + ".")
        b.para(txt)
    if ungrouped:
        b.placeholder("Giải pháp chưa phân nhóm, cần xếp vào nhóm I, II hoặc III: "
                      + "; ".join(f"Giải pháp {s.index}: {norm_text(s.name)}" for s in ungrouped))
