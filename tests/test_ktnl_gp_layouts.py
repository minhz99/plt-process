"""Nghiệm thu KTNL 1.6.0, phần giải pháp (TC1-TC10). Số liệu giả, workbook tự dựng."""
from __future__ import annotations

import io
import json
import re
import zipfile

import pytest
from docx import Document
from flask import Flask
from openpyxl import Workbook

from modules.ktnl import noi_vi
from modules.ktnl import gen_gp, loader_gp
from modules.ktnl.gen_dlnl import generate_dlnl
from modules.ktnl.gen_gp import draft_gp, generate_gp
from modules.ktnl.ktnl_api import ktnl_bp
from modules.ktnl.loader_gp import load_gp
from modules.ktnl.vnnum import vn_num
from modules.ktnl.xlsx_template import write_dlnl_template, write_gp_template

LIB_ID = "khi-nen-08---bt-cho-1-mnk"      # mục thư viện có cả hiện trạng và đề xuất
FIELDS = ("save_elec_kwh", "save_toe", "save_co2", "invest", "save_cost", "payback_months")


# ══════════════════════ Dựng workbook ══════════════════════

def values(k: int) -> dict:
    invest, save = 100.0 * k + 7, 40.0 * k + 3
    return {"save_elec_kwh": 1000.0 * k + 11, "save_toe": k + 0.25, "save_co2": k + 0.5,
            "invest": invest, "save_cost": save,
            "payback_months": round(invest / save * 12, 1)}


# bố cục -> (hàng tiêu đề 1, hàng tiêu đề 2, cột của từng chỉ tiêu)
T_GROUP = "Tiềm năng tiết kiệm năng lượng"
T_INV = "Dự kiến đầu tư\n(106 VNĐ)"
T_PB = "Thời gian hoàn vốn giản đơn\n(tháng)"
T_ELEC = "Điện\n(kWh/năm)"
T_TOE = "Quy về nguồn sơ cấp\n(TOE/năm)"
T_CO2 = "Giảm phát thải CO2\n(tấn/năm)"
T_COST = "Chi phí\n(106 VNĐ/năm)"

LAYOUTS = {
    "template": (
        {4: "Điện tiết kiệm", 5: "TOE", 6: "CO2", 7: "Đầu tư", 8: "Tiết kiệm chi phí",
         9: "Hoàn vốn"},
        {4: "kWh/năm", 5: "TOE/năm", 6: "tấn CO2/năm", 7: "triệu VNĐ", 8: "triệu VNĐ/năm",
         9: "tháng"},
        dict(zip(FIELDS, range(4, 10)))),
    "X": (
        {4: T_GROUP, 8: T_INV, 9: T_PB, 11: "Nội vi"},
        {4: T_ELEC, 5: T_TOE, 6: T_CO2, 7: T_COST, 11: 0.98},
        {"save_elec_kwh": 4, "save_toe": 5, "save_co2": 6, "save_cost": 7, "invest": 8,
         "payback_months": 9}),
    "Y": (
        {4: T_GROUP, 7: "Tiềm năng giảm phát thải CO2\n(tấn/năm)", 8: T_INV,
         9: "Tiết kiệm chi phí\n(106 VNĐ/năm)", 10: T_PB, 12: "Nội vi"},
        {4: T_ELEC, 5: "Nhiên liệu\n(m3/năm)",
         6: "Tổng lượng tiết kiệm quy về nguồn sơ cấp\n(TOE/năm)", 12: 0.25},
        {"save_elec_kwh": 4, "save_toe": 6, "save_co2": 7, "invest": 8, "save_cost": 9,
         "payback_months": 10}),
    "Z": (
        {4: T_GROUP, 10: "Dự kiến đầu tư", 11: T_PB, 13: "Nội vi"},
        {4: "Điện", 5: "Nhiên liệu", 7: T_TOE, 8: T_CO2, 9: T_COST},
        {"save_elec_kwh": 4, "save_toe": 7, "save_co2": 8, "save_cost": 9, "invest": 10,
         "payback_months": 11}),
}


def sol(tt, name=None, group=1, k=None, **extra):
    d = {"tt": tt, "name": name or f"Giải pháp giả {tt}", "group": group}
    d.update(values(k if k is not None else tt))
    d.update(extra)
    return d


def make_gp(path, sols, *, layout="template", tt="TT", rows=None, row1=None, row2=None,
            sheets=None, fuel=None, progress_rows=None, progress_tt=None):
    """
    rows: danh sách dòng của bảng tổng hợp; phần tử là chỉ số giải pháp (int) hoặc
    dict {cột: chữ} cho dòng chèn thêm. sheets: {tên sheet: dict tuỳ chọn}.
    """
    h1, h2, cols = LAYOUTS[layout]
    h1, h2 = dict(h1), dict(h2)
    h1.update(row1 or {})
    h2.update(row2 or {})
    wb = Workbook()
    info = wb.active
    info.title = "Thong tin chung"
    info["A1"] = "CÔNG TY TNHH GIẢ LẬP"
    ws = wb.create_sheet("Tong hop")
    ws.cell(3, 1, "Nhóm")
    ws.cell(3, 2, tt)
    ws.cell(3, 3, "Các giải pháp tiết kiệm năng lượng")
    for c, v in h1.items():
        ws.cell(3, c, v)
    for c, v in h2.items():
        ws.cell(4, c, v)
    r = 5
    for item in (rows if rows is not None else range(len(sols))):
        if isinstance(item, int):
            s = sols[item]
            ws.cell(r, 1, s["group"])
            ws.cell(r, 2, s["tt"])
            ws.cell(r, 3, s["name"])
            for f, c in cols.items():
                ws.cell(r, c, s[f])
            if fuel and layout in ("Y", "Z"):
                ws.cell(r, 5, fuel)
        else:
            for c, v in item.items():
                ws.cell(r, c, v)
        r += 1
    ws.cell(r, 3, "Tổng")
    for f, c in cols.items():
        ws.cell(r, c, 999999)
    r += 3
    ws.cell(r, 2, progress_tt or tt)
    ws.cell(r, 3, "Giải pháp tiết kiệm năng lượng")
    for i, name in enumerate(("Ngắn hạn", "Trung hạn", "Dài hạn")):
        ws.cell(r + 1, 4 + i, name)
    r += 2
    for item in (progress_rows if progress_rows is not None else range(len(sols))):
        if isinstance(item, int):
            s = sols[item]
            ws.cell(r, 2, s["tt"])
            ws.cell(r, 3, s["name"])
            ws.cell(r, s.get("phase_col", 4), "x")
        else:
            for c, v in item.items():
                ws.cell(r, c, v)
        r += 1
    for title, opt in (sheets or {}).items():
        add_solution_sheet(wb, title, **opt)
    wb.save(path)
    return str(path)


def add_solution_sheet(wb, title, *, invest=None, saving=None, capex=True, tt="TT",
                       tech=(("Công suất thiết bị giả", "kW", 37),)):
    ws = wb.create_sheet(title)

    def table(r, caption, heads, body):
        ws.cell(r, 1, caption)
        for c, h in enumerate(heads, 1):
            ws.cell(r + 1, c, h)
        for i, row in enumerate(body):
            for c, v in enumerate(row, 1):
                ws.cell(r + 2 + i, c, v)
        return r + 2 + len(body) + 2

    heads = [tt, "THÔNG SỐ", "ĐƠN VỊ", "GIÁ TRỊ"]
    r = table(1, "Bảng 1. Thông số kỹ thuật", heads,
              [(i, *row) for i, row in enumerate(tech, 1)])
    if capex:
        r = table(r, "Bảng 2. Chi phí đầu tư",
                  [tt, "HẠNG MỤC", "ĐƠN VỊ", "SỐ LƯỢNG", "ĐƠN GIÁ", "THÀNH TIỀN"],
                  [(1, "Thiết bị giả", "bộ", 1, invest or 1, invest or 1)])
    eco = []
    if invest is not None:
        eco.append(("Tổng đầu tư", "triệu VNĐ", invest))
    if saving is not None:
        eco.append(("Tổng tiết kiệm chi phí năng lượng hàng năm", "triệu VNĐ/năm", saving))
    eco += [("Giá trị hiện tại thuần (NPV)", "triệu VNĐ", 12),
            ("Suất hoàn vốn nội tại (IRR)", "%", 15)]
    table(r, "Bảng 3. Chỉ tiêu kinh tế", heads, [(i, *row) for i, row in enumerate(eco, 1)])


# ══════════════════════ Tiện ích đọc kết quả ══════════════════════

def make_client():
    app = Flask(__name__)
    app.register_blueprint(ktnl_bp, url_prefix="/api/ktnl")
    return app.test_client()


def post(client, ep, files=None, form=None):
    data = dict(form or {})
    for field, (content, name) in (files or {}).items():
        data[field] = (io.BytesIO(content), name)
    return client.post("/api/ktnl/" + ep, data=data, content_type="multipart/form-data")


def read(path) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def doc_xml(src) -> bytes:
    with zipfile.ZipFile(io.BytesIO(src) if isinstance(src, bytes) else src) as z:
        return z.read("word/document.xml")


def paragraphs(src) -> list[str]:
    return [p.text for p in Document(io.BytesIO(src) if isinstance(src, bytes) else src).paragraphs]


def gp_word(tmp_path, gp_path, **opts):
    out = str(tmp_path / "out.docx")
    info = generate_gp(gp_path, out, **opts)
    return out, info


def summary_rows(docx_path) -> dict[str, list[str]]:
    """Bảng 1.1: tên giải pháp -> các ô của dòng."""
    for t in Document(docx_path).tables:
        if any("Dự kiến đầu tư" in c.text for c in t.rows[0].cells):
            return {r.cells[1].text: [c.text for c in r.cells] for r in t.rows[2:]}
    raise AssertionError("không thấy bảng 1.1")


def zip_bytes(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in members.items():
            z.writestr(name, content)
    return buf.getvalue()


def two_sols():
    return [sol(1, "Lắp biến tần cho máy nén khí", 1), sol(2, "Tắt thiết bị khi không dùng", 2)]


# ══════════════════════ TC1: bố cục cột ══════════════════════

@pytest.mark.parametrize("layout", ["template", "X", "Y", "Z"])
def test_tc1_layout_values_and_word_table(tmp_path, layout):
    p = make_gp(tmp_path / "g.xlsx", two_sols(), layout=layout)
    data = load_gp(p)
    assert [s.name for s in data.solutions] == [s["name"] for s in two_sols()]
    for got, want in zip(data.solutions, two_sols()):
        assert {f: getattr(got, f) for f in FIELDS} == {f: want[f] for f in FIELDS}
    assert not any("cột" in w and "Bảng tổng hợp" in w for w in data.warnings)
    out, _info = gp_word(tmp_path, p, use_catalog=False)
    rows = summary_rows(out)
    for want in two_sols():
        cells = rows[want["name"]]
        order = ("save_elec_kwh", "save_toe", "save_co2", "invest", "save_cost",
                 "payback_months")
        assert cells[2:8] == [vn_num(want[f], 1) for f in order]


def test_tc1_repo_template_unchanged(tmp_path):
    p = str(tmp_path / "t.xlsx")
    write_gp_template(p)
    data = load_gp(p)
    assert data.warnings == []
    a, b = data.solutions
    assert (a.invest, a.save_elec_kwh, a.save_cost) == (250.0, 120000, 240.0)
    assert (b.invest, b.save_elec_kwh, b.save_cost) == (5.0, 20000, 40.0)
    assert a.payback_months == 12.5 and b.payback_months == 1.5


# ══════════════════════ TC2: thiếu tiêu đề, nhiên liệu ══════════════════════

def test_tc2_missing_invest_header(tmp_path):
    p = make_gp(tmp_path / "g.xlsx", two_sols(), layout="X", row1={8: "Ghi chú"})
    data = load_gp(p)
    assert all(s.invest is None for s in data.solutions)
    assert data.solutions[0].save_cost == two_sols()[0]["save_cost"]
    hits = [w for w in data.warnings if "không tìm thấy cột" in w]
    assert len(hits) == 1 and "Đầu tư" in hits[0]
    assert "Tiết kiệm chi phí" not in hits[0]


def test_tc2_no_header_recognised_uses_legacy_positions(tmp_path):
    none = {c: None for c in range(4, 10)}
    p = make_gp(tmp_path / "g.xlsx", two_sols(), row1=none, row2=none)
    data = load_gp(p)
    for got, want in zip(data.solutions, two_sols()):
        assert {f: getattr(got, f) for f in FIELDS} == {f: want[f] for f in FIELDS}
    assert any("không nhận ra tiêu đề cột" in w for w in data.warnings)


@pytest.mark.parametrize("layout", ["Y", "Z"])
def test_tc2_fuel_column_with_number_warns(tmp_path, layout):
    with_fuel = load_gp(make_gp(tmp_path / "a.xlsx", two_sols(), layout=layout, fuel=55))
    assert any("cột nhiên liệu" in w for w in with_fuel.warnings)
    zero = load_gp(make_gp(tmp_path / "b.xlsx", two_sols(), layout=layout, fuel=0))
    empty = load_gp(make_gp(tmp_path / "c.xlsx", two_sols(), layout=layout))
    for d in (zero, empty):
        assert not any("cột nhiên liệu" in w for w in d.warnings)


# ══════════════════════ TC3: STT, dòng nhóm, dòng Tổng ══════════════════════

def test_tc3_stt_in_three_places(tmp_path):
    sols = two_sols()
    p = make_gp(tmp_path / "g.xlsx", sols, tt="STT",
                sheets={"1-BT": dict(tt="STT", invest=sols[0]["invest"],
                                     saving=sols[0]["save_cost"])})
    data = load_gp(p)
    assert [s.index for s in data.solutions] == [1, 2]
    assert [s.phases for s in data.solutions] == [["Ngắn hạn"], ["Ngắn hạn"]]
    assert {b.kind for b in data.solutions[0].blocks} == {"tech", "capex", "eco"}


@pytest.mark.parametrize("col", [2, 3])
def test_tc3_group_row_in_middle_keeps_rest(tmp_path, col):
    sols = two_sols()
    sols[1]["phase_col"] = 5
    group_row = {col: "NHÓM GIẢI PHÁP GIỚI THIỆU THÊM"}
    p = make_gp(tmp_path / "g.xlsx", sols, rows=[0, group_row, {}, 1],
                progress_rows=[0, group_row, 1])
    data = load_gp(p)
    assert [s.index for s in data.solutions] == [1, 2]
    assert [s.phases for s in data.solutions] == [["Ngắn hạn"], ["Trung hạn"]]
    assert data.solutions[1].invest == sols[1]["invest"]


@pytest.mark.parametrize("col", [2, 3])
def test_tc3_total_row_stops_reading(tmp_path, col):
    sols = two_sols()
    p = make_gp(tmp_path / "g.xlsx", sols, rows=[0, {col: "Tổng cộng nhóm"}, 1])
    assert [s.index for s in load_gp(p).solutions] == [1]


def test_tc3_two_blank_rows_end_table(tmp_path):
    p = make_gp(tmp_path / "g.xlsx", two_sols(), rows=[0, {}, {}, 1])
    assert [s.index for s in load_gp(p).solutions] == [1]


# ══════════════════════ TC4: số TT trùng, lệch sheet ══════════════════════

def _dup(tmp_path):
    sols = [sol(3, "Giải pháp giả A", k=1, phase_col=4), sol(3, "Giải pháp giả B", k=2,
                                                            phase_col=6)]
    return make_gp(tmp_path / "d.xlsx", sols, sheets={
        "3-AAA": dict(invest=sols[0]["invest"], saving=sols[0]["save_cost"]),
        "3-BBB": dict(invest=sols[1]["invest"], saving=sols[1]["save_cost"])}), sols


def test_tc4_duplicate_number(tmp_path):
    p, _sols = _dup(tmp_path)
    data = load_gp(p)
    assert any("Số TT 3 bị trùng" in w for w in data.warnings)
    assert [s.key for s in data.solutions] == ["3", "3-2"]
    assert [s.sheet for s in data.solutions] == ["3-AAA", "3-BBB"]
    assert [s.phases for s in data.solutions] == [["Ngắn hạn"], ["Dài hạn"]]
    assert not any("ghép nhầm" in w for w in data.warnings)

    selection = [{"src": "excel", "index": 3, "key": "3"},
                 {"src": "excel", "index": 3, "key": "3-2"}]
    out, info = gp_word(tmp_path, p, selection=selection, use_catalog=False)
    assert [s["name"] for s in info["solutions"]][1:] == ["Giải pháp giả A", "Giải pháp giả B"]
    assert info["solutions"][0]["name"] == noi_vi.load()["name"]
    text = "\n".join(paragraphs(out))
    assert "Giải pháp giả A" in text and "Giải pháp giả B" in text

    ids = [s["id"] for s in draft_gp(p, selection=selection, use_catalog=False)["sections"]]
    assert len(ids) == len(set(ids))
    assert {"gp:3:hien-trang", "gp:3-2:hien-trang"} <= set(ids)


def test_tc4_duplicate_number_fewer_sheets_not_shared(tmp_path):
    sols = [sol(3, "A", k=1), sol(3, "B", k=2)]
    p = make_gp(tmp_path / "d.xlsx", sols, sheets={"3-AAA": dict(invest=sols[0]["invest"])})
    assert [s.sheet for s in load_gp(p).solutions] == ["3-AAA", None]


@pytest.mark.parametrize("field", ["invest", "saving"])
@pytest.mark.parametrize("factor,warns", [(1.02, True), (0.98, True), (1.005, False),
                                          (0.995, False), (1.0, False)])
def test_tc4_sheet_mismatch_threshold(tmp_path, field, factor, warns):
    s = sol(1, invest=1000.0, save_cost=400.0)
    kw = dict(invest=1000.0, saving=400.0)
    kw[field] = kw[field] * factor
    data = load_gp(make_gp(tmp_path / "g.xlsx", [s], sheets={"1-X": kw}))
    hits = [w for w in data.warnings if "ghép nhầm" in w]
    if not warns:
        assert hits == []
        return
    total = 1000.0 if field == "invest" else 400.0
    assert len(hits) == 1
    assert vn_num(kw[field], 2) in hits[0] and vn_num(total, 2) in hits[0]
    assert "1-X" in hits[0]


# ══════════════════════ TC5: cột nhóm ══════════════════════

GROUPS = [("I", 1), ("II", 2), ("Nhóm II", 2), ("nhóm iii", 3), ("2", 2), (3, 3), ("III", 3),
          ("IV", None), ("abc", None), (None, None)]


@pytest.mark.parametrize("raw,want", GROUPS)
def test_tc5_group_cell(tmp_path, raw, want):
    data = load_gp(make_gp(tmp_path / "g.xlsx", [sol(1, group=raw)]))
    assert data.solutions[0].group == want
    warned = any("chưa được phân nhóm" in w for w in data.warnings)
    assert warned is (want is None)


# ══════════════════════ TC6: số mục theo chương ══════════════════════

def _has_heading(paras, no):
    return any(p.startswith(no + ".") for p in paras)


def test_tc6_gp_chapter_numbers(tmp_path):
    p = make_gp(tmp_path / "g.xlsx", two_sols())
    paras = paragraphs(gp_word(tmp_path, p, chapter=8, use_catalog=False)[0])
    for no in ("8.1", "8.2", "8.3"):
        assert _has_heading(paras, no), no
    assert not any(_has_heading(paras, n) for n in ("7.1", "7.2", "7.3"))
    assert any("Chương 8" in x for x in paras)
    assert not any("Chương 7" in x for x in paras)


def test_tc6_gp_default_and_explicit_section(tmp_path):
    p = make_gp(tmp_path / "g.xlsx", two_sols())
    paras = paragraphs(gp_word(tmp_path, p, use_catalog=False)[0])
    assert all(_has_heading(paras, n) for n in ("7.1", "7.2", "7.3", "1.2"))
    assert any("Chương 7" in x for x in paras)
    paras = paragraphs(gp_word(tmp_path, p, chapter=8, section_list="9.4", section_detail="9.5",
                               section_end="9.6", use_catalog=False)[0])
    assert all(_has_heading(paras, n) for n in ("9.4", "9.5", "9.6"))
    assert not _has_heading(paras, "8.1")


def test_tc6_dlnl_chapter_numbers(tmp_path):
    x = str(tmp_path / "d.xlsx")
    write_dlnl_template(x)
    out = str(tmp_path / "d.docx")
    generate_dlnl(x, out, chapter_material=4, chapter_energy=6)
    paras = paragraphs(out)
    assert all(_has_heading(paras, n) for n in ("4.2", "6.3", "6.4", "6.5"))
    assert not any(_has_heading(paras, n) for n in ("3.2", "5.3", "5.4", "5.5"))
    generate_dlnl(x, out)
    paras = paragraphs(out)
    assert all(_has_heading(paras, n) for n in ("3.2", "5.3", "5.4", "5.5"))
    generate_dlnl(x, out, chapter_material=4, chapter_energy=6, section_material="2.7",
                  section_price="2.8", section_use="2.9", section_sec="2.10")
    paras = paragraphs(out)
    assert all(_has_heading(paras, n) for n in ("2.7", "2.8", "2.9", "2.10"))
    assert not _has_heading(paras, "4.2")


# ══════════════════════ TC7: ba đường sinh cho cùng kết quả ══════════════════════

def test_tc7_generate_all_matches_single(tmp_path):
    g = str(tmp_path / "g.xlsx")
    d = str(tmp_path / "d.xlsx")
    write_gp_template(g)
    write_dlnl_template(d)
    slots = zip_bytes({"gp1_hien_trang.md": "Hiện trạng soạn tay.".encode(),
                       "gp2_de_xuat.txt": "Đề xuất soạn tay.".encode()})
    form = {"chapter": "8", "chapter_material": "4", "chapter_energy": "6", "photo_slots": "2",
            "use_catalog": "0", "base_year_toe": "1234.5", "base_year_label": "năm 2025",
            "with_excel": "0", "include_tariff": "0", "sec_term": "suat_tieu_hao"}
    client = make_client()
    gp_files = {"slots": (slots, "s.zip")}
    one_gp = post(client, "generate-gp", {"file": (read(g), "g.xlsx"), **gp_files}, form)
    one_dl = post(client, "generate-dlnl", {"file": (read(d), "d.xlsx")}, form)
    both = post(client, "generate-all",
                {"gp": (read(g), "g.xlsx"), "dlnl": (read(d), "d.xlsx"), **gp_files}, form)
    assert [r.status_code for r in (one_gp, one_dl, both)] == [200, 200, 200]
    with zipfile.ZipFile(io.BytesIO(both.data)) as z:
        parts = {n.split(" - ")[0]: z.read(n) for n in z.namelist() if n.endswith(".docx")}
    assert doc_xml(parts["GP TKNL"]) == doc_xml(one_gp.data)
    assert doc_xml(parts["DLNL"]) == doc_xml(one_dl.data)
    paras = paragraphs(parts["GP TKNL"])
    assert "Hiện trạng soạn tay." in paras and "Đề xuất soạn tay." in paras
    assert _has_heading(paras, "8.1")


# ══════════════════════ TC8: đầu vào phải bị từ chối ══════════════════════

@pytest.fixture(scope="module")
def tpl_gp(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("tc8") / "g.xlsx")
    write_gp_template(p)
    return read(p)


def _broken_zips():
    good = zip_bytes({"gp1_hien_trang.md": b"noi dung " * 200})
    bad_body = bytearray(good)
    start = 30 + len("gp1_hien_trang.md")
    bad_body[start:start + 6] = b"\xff" * 6
    return [b"khong phai zip", bytes(bad_body), good[: len(good) // 2]]


@pytest.mark.parametrize("content", _broken_zips(), ids=["rac", "hong-du-lieu", "cat-cut"])
@pytest.mark.parametrize("ep", ["generate-gp", "draft", "generate-all"])
def test_tc8_broken_zip(tpl_gp, content, ep):
    field = "gp" if ep == "generate-all" else "file"
    r = post(make_client(), ep, {field: (tpl_gp, "g.xlsx"), "slots": (content, "s.zip")},
             {"kind": "gp"})
    assert r.status_code == 400, r.data[:200]
    assert "ZIP" in r.get_json()["error"]


@pytest.mark.parametrize("ep", ["generate-gp", "draft"])
def test_tc8_slot_not_utf8(tpl_gp, ep):
    slots = zip_bytes({"gp1_hien_trang.md": b"\xf0\xfd \xec ng cp1258"})
    r = post(make_client(), ep, {"file": (tpl_gp, "g.xlsx"), "slots": (slots, "s.zip")},
             {"kind": "gp"})
    assert r.status_code == 400
    err = r.get_json()["error"]
    assert "gp1_hien_trang.md" in err and "UTF-8" in err


@pytest.mark.parametrize("size,status", [(2 * 1024 * 1024, 200), (2 * 1024 * 1024 + 1, 400)])
def test_tc8_slot_size_limit(tpl_gp, size, status):
    slots = zip_bytes({"gp1_hien_trang.md": (b"a" * 99 + b"\n") * (size // 100)
                       + b"a" * (size % 100)})
    r = post(make_client(), "draft", {"file": (tpl_gp, "g.xlsx"), "slots": (slots, "s.zip")},
             {"kind": "gp"})
    assert r.status_code == status


def test_tc8_slot_bom_removed(tpl_gp):
    slots = zip_bytes({"GP1_Hien_Trang.MD": "\ufeffCâu có BOM.".encode("utf-8")})
    r = post(make_client(), "generate-gp",
             {"file": (tpl_gp, "g.xlsx"), "slots": (slots, "s.zip")}, {"with_excel": "0"})
    assert r.status_code == 200
    assert "Câu có BOM." in paragraphs(r.data)
    assert "\ufeff".encode() not in doc_xml(r.data)


BAD_INTS = [("generate-gp", "gp", "chapter"), ("draft", "gp", "chapter"),
            ("generate-gp", "gp", "photo_slots"), ("draft", "gp", "photo_slots"),
            ("generate-dlnl", "dlnl", "chapter_material"),
            ("generate-dlnl", "dlnl", "chapter_energy"),
            ("draft", "dlnl", "chapter_material"), ("draft", "dlnl", "chapter_energy"),
            ("generate-all", "gp", "chapter"), ("generate-all", "gp", "photo_slots")]


@pytest.fixture(scope="module")
def tpl_dlnl(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("tc8d") / "d.xlsx")
    write_dlnl_template(p)
    return read(p)


@pytest.mark.parametrize("ep,kind,name", BAD_INTS)
def test_tc8_bad_integers(tpl_gp, tpl_dlnl, ep, kind, name):
    content = tpl_gp if kind == "gp" else tpl_dlnl
    field = kind if ep == "generate-all" else "file"
    bad = ["abc", "1.5", "21", "-1"] + ([] if name == "photo_slots" else ["0"])
    client = make_client()
    for value in bad:
        r = post(client, ep, {field: (content, "f.xlsx")}, {"kind": kind, name: value})
        assert r.status_code == 400, (value, r.status_code)
        assert "phải là số nguyên từ" in r.get_json()["error"], value


@pytest.mark.parametrize("name,value", [("chapter", "1"), ("chapter", "20"), ("chapter", " "),
                                        ("photo_slots", "0"), ("photo_slots", "20")])
def test_tc8_integer_boundaries_accepted(tpl_gp, name, value):
    r = post(make_client(), "generate-gp", {"file": (tpl_gp, "g.xlsx")},
             {name: value, "with_excel": "0"})
    assert r.status_code == 200, r.data[:200]


# ══════════════════════ TC9: gạch đầu dòng, giải pháp kind C ══════════════════════

def _gp_with_sheet(tmp_path, *, capex=True):
    s = sol(1, "Lắp biến tần cho máy nén khí")
    return make_gp(tmp_path / "g.xlsx", [s], sheets={"1-X": dict(
        invest=s["invest"], saving=s["save_cost"], capex=capex)})


def _slots_dir(tmp_path, **files):
    d = tmp_path / "slots"
    d.mkdir(exist_ok=True)
    for name, text in files.items():
        (d / f"{name}.md").write_text(text, encoding="utf-8")
    return str(d)


def test_tc9_lead_sentence_and_bullets(tmp_path):
    slots = _slots_dir(tmp_path, gp1_hien_trang="Câu dẫn giả:\n- ý thứ nhất\n- ý thứ hai")
    paras = paragraphs(gp_word(tmp_path, _gp_with_sheet(tmp_path), slots_dir=slots,
                               use_catalog=False)[0])
    i = paras.index("Câu dẫn giả:")
    assert paras[i + 1: i + 3] == ["- ý thứ nhất", "- ý thứ hai"]


LIB_SEL = [{"src": "excel", "index": 1, "key": "1", "narr": None}]


def _narr_key():
    from modules.ktnl import catalog, narrative
    return narrative.key_for(LIB_ID, narrative.path_beside(catalog.CATALOG_PATH))


def _sections(path, **opts):
    return {s["id"]: s for s in draft_gp(path, **opts)["sections"]}


def test_tc9_kind_c_prints_proposal_slot_after_current(tmp_path):
    p = _gp_with_sheet(tmp_path, capex=False)
    assert load_gp(p).solutions[0].kind == "C"
    slots = _slots_dir(tmp_path, gp1_hien_trang="Hiện trạng giả.", gp1_de_xuat="Đề xuất giả.")
    paras = paragraphs(gp_word(tmp_path, p, slots_dir=slots, use_catalog=False,
                               photo_slots=1)[0])
    i = paras.index("Hiện trạng giả.")
    assert paras[i + 1] == "Đề xuất giả."
    assert paras.count("Đề xuất giả.") == 1
    assert "a. Hiện trạng và đề xuất giải pháp" in paras[:i]


def test_tc9_kind_c_keeps_library_proposal(tmp_path):
    p = _gp_with_sheet(tmp_path, capex=False)
    slots = _slots_dir(tmp_path, gp1_hien_trang="Hiện trạng giả.")
    selection = [{**LIB_SEL[0], "narr": _narr_key()}]
    sections = _sections(p, selection=selection, slots_dir=slots)
    assert sections["gp:1:hien-trang"]["source"] == "slot"
    proposal = sections["gp:1:de-xuat"]
    assert proposal["source"] == "library" and proposal["text"]
    paras = paragraphs(gp_word(tmp_path, p, selection=selection, slots_dir=slots)[0])
    first = proposal["text"].split("\n")[0].removeprefix("## ")
    assert paras.index("Hiện trạng giả.") < paras.index(first)


def test_tc9_kind_c_without_library_has_no_proposal(tmp_path):
    p = _gp_with_sheet(tmp_path, capex=False)
    assert "gp:1:de-xuat" not in _sections(p, use_catalog=False)


# ══════════════════════ TC10: hiện trạng và kiến nghị ══════════════════════

def test_tc10_current_state_excludes_results(tmp_path):
    p = str(tmp_path / "t.xlsx")
    write_gp_template(p)
    selection = [{**LIB_SEL[0], "narr": _narr_key()}]
    text = _sections(p, selection=selection)["gp:1:hien-trang"]["text"]
    assert "công suất định mức máy nén khí 125 kW" in text
    assert "tỷ lệ tiết kiệm điện sau khi lắp biến tần" not in text.lower()
    assert "điện năng tiết kiệm" not in text.lower()
    out, _ = gp_word(tmp_path, p, selection=selection)
    cells = {c.text for t in Document(out).tables for r in t.rows for c in r.cells}
    assert {"Tỷ lệ tiết kiệm điện sau khi lắp biến tần", "Điện năng tiết kiệm"} <= cells


@pytest.mark.parametrize("label", ["Lượng tiết kiệm giả", "Công suất sau khi thay",
                                   "Công suất sau cải tạo", "Công suất sau giải pháp"])
def test_tc10_each_excluded_word(tmp_path, label):
    tech = (("Công suất hiện tại", "kW", 37), (label, "kW", 11))
    p = make_gp(tmp_path / "g.xlsx", [sol(1)], sheets={"1-X": dict(invest=107.0, tech=tech)})
    selection = [{**LIB_SEL[0], "narr": _narr_key()}]
    text = _sections(p, selection=selection)["gp:1:hien-trang"]["text"]
    assert "công suất hiện tại 37 kW" in text and label.lower() not in text.lower()


def _ungrouped_line(paras):
    return [x for x in paras if "chưa phân nhóm" in x]


def test_tc10_ungrouped_placeholder_lists_exactly(tmp_path):
    sols = [sol(1, "Có nhóm", 1), sol(2, "Không nhóm hai", None), sol(3, "Nhóm sai", "IV")]
    p = make_gp(tmp_path / "g.xlsx", sols)
    lines = _ungrouped_line(paragraphs(gp_word(tmp_path, p, use_catalog=False)[0]))
    assert len(lines) == 1
    assert "Giải pháp 3: Không nhóm hai" in lines[0] and "Giải pháp 4: Nhóm sai" in lines[0]
    assert "Có nhóm" not in lines[0]


def test_tc10_library_solution_counts_as_ungrouped(tmp_path):
    p = make_gp(tmp_path / "g.xlsx", [sol(1, "Có nhóm", 1)])
    selection = [{"src": "excel", "index": 1, "key": "1"}, {"src": "library", "id": LIB_ID}]
    lines = _ungrouped_line(paragraphs(gp_word(tmp_path, p, selection=selection)[0]))
    assert len(lines) == 1 and "Giải pháp 3:" in lines[0]


def test_tc10_all_grouped_or_none_grouped(tmp_path):
    p = make_gp(tmp_path / "a.xlsx", two_sols())
    assert not _ungrouped_line(paragraphs(gp_word(tmp_path, p, use_catalog=False)[0]))
    p = make_gp(tmp_path / "b.xlsx", [sol(1, group=None)])
    paras = paragraphs(gp_word(tmp_path, p, use_catalog=False)[0])
    # GP1 nội vi luôn thuộc nhóm I nên giải pháp chưa nhóm hiện ở khung chưa phân nhóm
    lines = _ungrouped_line(paras)
    assert len(lines) == 1 and "Giải pháp 2:" in lines[0]
    assert not any("Phân nhóm giải pháp chưa được khai báo" in x for x in paras)
