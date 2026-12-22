"""Nghiệm thu KTNL vòng 2 (TC28-TC48): ghép sheet, hoàn vốn, nhãn kỳ lệch. Số liệu giả."""
from __future__ import annotations

import json
import unicodedata
from pathlib import Path

import pytest
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook

from modules.ktnl import noi_vi
from modules.ktnl import gen_dlnl, loader_gp, remarks, xlsx_template
from modules.ktnl.gen_dlnl import generate_dlnl
from modules.ktnl.gen_gp import generate_gp
from modules.ktnl.loader_dlnl import (DlnlData, Period, SecBlock, Series, _align_labels,
                                      _fix_partial, load_dlnl)
from modules.ktnl.loader_gp import load_gp
from modules.ktnl.vnnum import vn_num
from modules.ktnl.xlsx_template import write_dlnl_template, write_gp_template

from tests.test_ktnl_dlnl_periods import all_text, month_table
from tests.test_ktnl_gp_layouts import doc_xml, gp_word, make_gp, paragraphs, sol


# ══════════════════════ Tiện ích GP ══════════════════════

def edit(path, fn):
    wb = load_workbook(path)
    fn(wb)
    wb.save(path)
    return path


def sheet_for(s, mark, **extra):
    """Sheet tính toán khớp số liệu giải pháp s, có một thông số riêng để nhận ra."""
    d = dict(invest=s["invest"], saving=s["save_cost"],
             tech=((f"Thông số riêng {mark}", "kW", 10),))
    d.update(extra)
    return d


def tables_by_solution(docx_path) -> dict[int, str]:
    """Chữ của các bảng nằm dưới đề mục của từng giải pháp."""
    doc = Document(docx_path)
    out: dict[int, str] = {}
    cur = None
    for el in doc.element.body.iterchildren():
        if el.tag.endswith("}p"):
            text = Paragraph(el, doc).text
            if "Giải pháp TKNL số " in text:
                cur = int(text.split("Giải pháp TKNL số ")[1].split(":")[0])
                out[cur] = ""
            elif Paragraph(el, doc).style.name in ("Heading 1", "Heading 2"):
                cur = None
        elif el.tag.endswith("}tbl") and cur is not None:
            out[cur] += " | ".join(c.text for r in Table(el, doc).rows for c in r.cells) + "\n"
    return out


def plan_table(docx_path) -> list[list[str]]:
    for t in Document(docx_path).tables:
        if any("Tiến độ dự kiến" in c.text for c in t.rows[0].cells):
            return [[c.text for c in r.cells] for r in t.rows]
    raise AssertionError("không thấy bảng kế hoạch")


def warns(data, needle):
    return [w for w in data.warnings if needle in w]


MATCHED = "Đã ghép sheet theo số liệu"


def trio():
    return [sol(1, "Giải pháp giả một"), sol(2, "Giải pháp giả hai"), sol(3, "Giải pháp giả ba")]


# ══════════════════════ TC28-TC32: ghép sheet ══════════════════════

def test_tc28_all_numbers_shifted(tmp_path):
    a, b, c = trio()
    p = make_gp(tmp_path / "g.xlsx", [a, b, c], sheets={
        "01-B": sheet_for(b, "BBB"), "02-C": sheet_for(c, "CCC"), "03-A": sheet_for(a, "AAA")})
    data = load_gp(p)
    assert [s.sheet for s in data.solutions] == ["03-A", "01-B", "02-C"]
    hits = warns(data, MATCHED)
    assert len(hits) == 1
    for pair in ("giải pháp 1 <- '03-A'", "giải pháp 2 <- '01-B'", "giải pháp 3 <- '02-C'"):
        assert pair in hits[0]
    assert not warns(data, "ghép nhầm")

    out, _ = gp_word(tmp_path, p, use_catalog=False)
    tables = tables_by_solution(out)
    for no, mark, s in ((2, "AAA", a), (3, "BBB", b), (4, "CCC", c)):
        assert f"Thông số riêng {mark}" in tables[no]
        assert vn_num(s["invest"], 0) in tables[no]          # bảng kinh tế đúng giải pháp
        for other in {"AAA", "BBB", "CCC"} - {mark}:
            assert f"Thông số riêng {other}" not in tables[no]


@pytest.mark.parametrize("title", ["Thay đèn", "1_Thay đèn"])
def test_tc29_unnumbered_sheet(tmp_path, title):
    s = sol(1, "Thay đèn giả")
    p = make_gp(tmp_path / "g.xlsx", [s], sheets={title: sheet_for(s, "A")})
    data = load_gp(p)
    assert data.solutions[0].sheet == title
    assert len(warns(data, MATCHED)) == 1


def test_tc29_hidden_sheet_and_visible_preferred(tmp_path):
    s = sol(1, "Thay đèn giả")
    p = make_gp(tmp_path / "g.xlsx", [s], sheets={"An": sheet_for(s, "A")})
    edit(p, lambda wb: setattr(wb["An"], "sheet_state", "hidden"))
    data = load_gp(p)
    assert data.solutions[0].sheet == "An"
    assert "(sheet ẩn)" in warns(data, MATCHED)[0]

    p = make_gp(tmp_path / "h.xlsx", [s], sheets={"An": sheet_for(s, "A"),
                                                  "Hien": sheet_for(s, "B")})
    edit(p, lambda wb: setattr(wb["An"], "sheet_state", "hidden"))
    assert load_gp(p).solutions[0].sheet == "Hien"


def test_tc30_same_numbers_one_sheet_goes_to_same_tt(tmp_path):
    a, b = sol(1, "A giả", k=1), sol(2, "B giả", k=1)
    data = load_gp(make_gp(tmp_path / "g.xlsx", [a, b], sheets={"2-X": sheet_for(b, "B")}))
    assert [s.sheet for s in data.solutions] == [None, "2-X"]


@pytest.mark.parametrize("titles", [("Máy nén", "Thay đèn"), ("Thay đèn", "Máy nén")])
def test_tc30_choose_by_name_and_no_sharing(tmp_path, titles):
    a, b = sol(1, "Thay đèn chiếu sáng", k=1), sol(2, "Bảo dưỡng máy nén", k=1)
    p = make_gp(tmp_path / "g.xlsx", [a, b], sheets={t: sheet_for(a, t) for t in titles})
    assert [s.sheet for s in load_gp(p).solutions] == ["Thay đèn", "Máy nén"]


@pytest.mark.parametrize("sheet_invest,matched", [(1010, True), (990, True), (1011, False),
                                                  (989, False)])
def test_tc30_one_percent_boundary(tmp_path, sheet_invest, matched):
    s = sol(1, invest=1000.0, save_cost=400.0)
    p = make_gp(tmp_path / "g.xlsx", [s], sheets={"Z": dict(invest=sheet_invest, saving=400.0)})
    assert load_gp(p).solutions[0].sheet == ("Z" if matched else None)


def test_tc31_sheet_taken_by_other_solution(tmp_path):
    a, b = sol(1, "A giả"), sol(2, "B giả")
    p = make_gp(tmp_path / "g.xlsx", [a, b], sheets={"1-X": sheet_for(b, "CUA-B")})
    data = load_gp(p)
    assert [s.sheet for s in data.solutions] == [None, "1-X"]
    assert data.solutions[0].blocks == []
    tables = tables_by_solution(gp_word(tmp_path, p, use_catalog=False)[0])
    assert "CUA-B" not in tables.get(2, "") and "CUA-B" in tables[3]


@pytest.mark.parametrize("invest,saving,sheet_kw", [
    (0, 0, dict(invest=0, saving=0)),
    (None, None, dict()),
    (100.0, 40.0, dict(invest=100.0)),            # sheet thiếu tiết kiệm chi phí
    (100.0, 0, dict(invest=100.0, saving=0)),     # một giá trị là 0
])
def test_tc31_zero_or_missing_is_not_a_match(tmp_path, invest, saving, sheet_kw):
    s = sol(1, invest=invest, save_cost=saving)
    p = make_gp(tmp_path / "g.xlsx", [s], sheets={"KhongSo": sheet_kw})
    assert load_gp(p).solutions[0].sheet is None


def test_tc31_hidden_sheet_same_tt_partial_match_rejected(tmp_path):
    s = sol(1, invest=100.0, save_cost=40.0)
    p = make_gp(tmp_path / "g.xlsx", [s], sheets={"1-X": dict(invest=100.0, saving=77.0)})
    edit(p, lambda wb: setattr(wb["1-X"], "sheet_state", "hidden"))
    data = load_gp(p)
    assert data.solutions[0].sheet is None and data.solutions[0].blocks == []


def test_tc32_prefers_sheet_with_one_value(tmp_path):
    s = sol(1, invest=100.0, save_cost=40.0)
    p = make_gp(tmp_path / "g.xlsx", [s], sheets={
        "1-Khong": dict(invest=555.0, saving=66.0), "1-Mot": dict(invest=100.0, saving=66.0)})
    assert load_gp(p).solutions[0].sheet == "1-Mot"


def test_tc32_one_mismatch_warning_with_all_numbers(tmp_path):
    a = sol(1, invest=1111.0, save_cost=222.0)
    b = sol(2, invest=3333.0, save_cost=444.0)
    p = make_gp(tmp_path / "g.xlsx", [a, b], sheets={
        "1-X": dict(invest=5555.0, saving=666.0), "2-Y": dict(invest=7777.0, saving=888.0)})
    data = load_gp(p)
    assert [s.sheet for s in data.solutions] == ["1-X", "2-Y"]
    hits = warns(data, "ghép nhầm")
    assert len(hits) == 1
    for v in (1111, 222, 5555, 666, 3333, 444, 7777, 888):
        assert vn_num(float(v), 2) in hits[0]
    assert not warns(data, MATCHED)


# ══════════════════════ TC33: đọc sheet một lần, ô chữ ══════════════════════

def test_tc33_each_sheet_read_once(tmp_path, monkeypatch):
    a, b = sol(1), sol(2)
    p = make_gp(tmp_path / "g.xlsx", [a, b], sheets={
        "1-A": sheet_for(a, "A"), "Khac": sheet_for(b, "B"), "Thua": dict(invest=9.0),
        "An": dict(invest=8.0)})
    edit(p, lambda wb: setattr(wb["An"], "sheet_state", "hidden"))
    seen = []
    original = loader_gp._read_solution_sheet

    def counting(wb, wbf, name, s):
        seen.append(name)
        return original(wb, wbf, name, s)

    monkeypatch.setattr(loader_gp, "_read_solution_sheet", counting)
    load_gp(p)
    assert sorted(seen) == sorted(["1-A", "Khac", "Thua", "An"])


def test_tc33_text_numbers_only_from_used_sheets(tmp_path):
    s = sol(1)
    text_tech = (("Công suất dạng chữ", "kW", "1234"),)
    p = make_gp(tmp_path / "g.xlsx", [s], sheets={
        "1-Dung": sheet_for(s, "A"),
        "Nhap": dict(invest=9.0, saving=3.0, tech=text_tech)})
    edit(p, lambda wb: setattr(wb["Nhap"], "sheet_state", "hidden"))
    assert not warns(load_gp(p), "Nhap")

    p = make_gp(tmp_path / "h.xlsx", [s], sheets={"1-Dung": sheet_for(s, "A", tech=text_tech)})
    assert warns(load_gp(p), "1-Dung")


# ══════════════════════ TC34: hoàn vốn năm/tháng ══════════════════════

PB = "Đã đổi thời gian hoàn vốn"


def _payback(tmp_path, unit, value, invest=200.0, saving=100.0):
    s = sol(1, invest=invest, save_cost=saving, payback_months=value)
    return load_gp(make_gp(tmp_path / "g.xlsx", [s], row2={9: unit}))


@pytest.mark.parametrize("unit,value,want", [
    ("năm", 2.0, 24.0),          # tiêu đề năm, giá trị năm
    ("năm", 24.0, 24.0),         # tiêu đề năm, giá trị tháng
    ("tháng", 2.0, 24.0),        # tiêu đề tháng, giá trị năm
    ("tháng", 24.0, 24.0),       # tiêu đề tháng, giá trị tháng
    ("năm", 7.0, 84.0),          # không khớp: theo tiêu đề
    ("tháng", 7.0, 7.0),
    ("tháng", 2.039, 24.468),    # sát trong ngưỡng 2% so với năm
    ("tháng", 2.05, 2.05),       # vượt ngưỡng: theo tiêu đề
    ("năm", 24.47, 24.47),       # sát trong ngưỡng 2% so với tháng
    ("năm", 24.5, 294.0),        # vượt ngưỡng: theo tiêu đề
])
def test_tc34_payback_units(tmp_path, unit, value, want):
    data = _payback(tmp_path, unit, value)
    assert data.solutions[0].payback_months == pytest.approx(want)
    assert len(warns(data, PB)) == (1 if want != value else 0)


@pytest.mark.parametrize("invest", [None, 0])
@pytest.mark.parametrize("unit,want", [("năm", 36.0), ("tháng", 3.0)])
def test_tc34_missing_or_zero_invest(tmp_path, invest, unit, want):
    assert _payback(tmp_path, unit, 3.0, invest=invest).solutions[0].payback_months == want


def test_tc34_zero_payback_untouched(tmp_path):
    data = _payback(tmp_path, "năm", 0)
    assert data.solutions[0].payback_months == 0 and not warns(data, PB)


def test_tc34_one_combined_warning_no_unit_mismatch(tmp_path):
    sols = [sol(1, invest=200.0, save_cost=100.0, payback_months=2.0),
            sol(2, invest=300.0, save_cost=100.0, payback_months=3.0)]
    data = load_gp(make_gp(tmp_path / "g.xlsx", sols, row2={9: "năm"}))
    hits = warns(data, PB)
    assert len(hits) == 1 and "giải pháp 1, 2." in hits[0]
    assert not warns(data, "tính lại được")


@pytest.mark.parametrize("value,want", [(2.0, 24.0), (7.0, 7.0)])
def test_tc34_legacy_positions(tmp_path, value, want):
    none = {c: None for c in range(4, 10)}
    s = sol(1, invest=200.0, save_cost=100.0, payback_months=value)
    data = load_gp(make_gp(tmp_path / "g.xlsx", [s], row1=none, row2=none))
    assert data.solutions[0].payback_months == want


# ══════════════════════ TC35: tiêu đề bảng tổng hợp, tiến độ ══════════════════════

FIELDS = ("save_elec_kwh", "save_toe", "save_co2", "invest", "save_cost", "payback_months")


def two():
    return [sol(1, "Giải pháp giả một", phase_col=4), sol(2, "Giải pháp giả hai", phase_col=6)]


def _progress_header_row(ws):
    return next(r for r in range(6, ws.max_row + 1) if ws.cell(r, 2).value == "TT")


def _check_summary(data, phases):
    for got, want in zip(data.solutions, two()):
        assert {f: getattr(got, f) for f in FIELDS} == {f: want[f] for f in FIELDS}
    assert [s.phases for s in data.solutions] == phases


PHASES = [["Ngắn hạn"], ["Dài hạn"]]


@pytest.mark.parametrize("progress_c", [None, "Giải pháp"])
def test_tc35_empty_c_header_progress_below(tmp_path, progress_c):
    p = make_gp(tmp_path / "g.xlsx", two())

    def fn(wb):
        ws = wb["Tong hop"]
        ws.cell(3, 3).value = None
        ws.cell(_progress_header_row(ws), 3).value = progress_c

    _check_summary(load_gp(edit(p, fn)), PHASES)


def test_tc35_progress_above_summary(tmp_path):
    p = make_gp(tmp_path / "g.xlsx", two())

    def fn(wb):
        ws = wb["Tong hop"]
        r = _progress_header_row(ws)
        block = [[ws.cell(rr, c).value for c in range(1, 8)] for rr in range(r, r + 4)]
        ws.delete_rows(r, 4)
        ws.insert_rows(1, 7)
        for i, row in enumerate(block):
            for c, v in enumerate(row, 1):
                ws.cell(1 + i, c).value = v

    data = load_gp(edit(p, fn))
    assert [s.index for s in data.solutions] == [1, 2]
    _check_summary(data, PHASES)


@pytest.mark.parametrize("with_progress", [True, False])
def test_tc35_second_summary_table_is_not_progress(tmp_path, with_progress):
    p = make_gp(tmp_path / "g.xlsx", two())

    def fn(wb):
        ws = wb["Tong hop"]
        r = _progress_header_row(ws)
        if not with_progress:
            ws.delete_rows(r, 4)
        ws.insert_rows(r - 1, 6)
        top = r
        for c, v in enumerate(("TT", "Giải pháp", "Đầu tư", "Tiết kiệm chi phí"), 2):
            ws.cell(top, c).value = v
        for i, s in enumerate(two()):
            ws.cell(top + 2 + i, 2).value = s["tt"]
            ws.cell(top + 2 + i, 3).value = s["name"]
            ws.cell(top + 2 + i, 5).value = "x"

    _check_summary(load_gp(edit(p, fn)), PHASES if with_progress else [[], []])


# ══════════════════════ TC36-TC37 ══════════════════════

def test_tc36_single_ungrouped_warning(tmp_path):
    sols = [sol(1, group=None), sol(2, group=None), sol(3, group=None)]
    data = load_gp(make_gp(tmp_path / "g.xlsx", sols))
    hits = warns(data, "chưa được phân nhóm")
    assert len(hits) == 1 and hits[0].startswith("Giải pháp 1, 2, 3 ")


def test_tc37_duplicate_number_without_selection(tmp_path):
    names = ("Lắp biến tần cho máy nén khí", "Thay đèn huỳnh quang bằng đèn LED")

    def run(tts, sub):
        d = tmp_path / sub
        d.mkdir()
        sols = [sol(tts[0], names[0], k=1, phase_col=4), sol(tts[1], names[1], k=2, phase_col=6)]
        p = make_gp(d / "g.xlsx", sols)
        out, info = gp_word(d, p)
        keep = [{k: s[k] for k in ("name", "narrative", "catalog", "location")}
                for s in info["solutions"]]
        return out, keep

    out, dup = run((3, 3), "dup")
    _ref_out, ref = run((3, 4), "ref")
    assert dup == ref
    assert dup[1]["catalog"] != dup[2]["catalog"]       # dup[0] là GP1 nội vi
    rows = plan_table(out)
    assert [r[2:] for r in rows[2:]] == [["x", ""], ["x", ""], ["", "x"]]
    assert [r[1] for r in rows[2:]] == [noi_vi.load()["name"], *names]


# ══════════════════════ TC47: ô TT lỗi công thức ══════════════════════

REF = "#REF!"
ERR_TT = "Ô số TT bị lỗi công thức"
ERR_NAME = "tên giải pháp bị lỗi công thức"


def test_tc47_error_numbers_in_middle(tmp_path):
    sols = [sol(1, "Một", k=1), sol(REF, "Hai", k=2), sol(REF, "Ba", k=3), sol(4, "Bốn", k=4)]
    data = load_gp(make_gp(tmp_path / "g.xlsx", sols))
    assert [(s.index, s.name) for s in data.solutions] == [(1, "Một"), (2, "Hai"), (3, "Ba"),
                                                          (4, "Bốn")]
    assert [s.invest for s in data.solutions] == [s["invest"] for s in sols]
    assert [s.phases for s in data.solutions] == [["Ngắn hạn"]] * 4
    hits = warns(data, ERR_TT)
    assert len(hits) == 1 and "'Hai' (tạm đánh số 2)" in hits[0] and "'Ba' (3)" in hits[0]


def test_tc47_skips_used_numbers(tmp_path):
    sols = [sol(1, "Một", k=1), sol(REF, "Hai", k=2), sol(2, "Ba", k=3)]
    data = load_gp(make_gp(tmp_path / "g.xlsx", sols))
    assert [s.index for s in data.solutions] == [1, 3, 2]
    assert not warns(data, "bị trùng")


@pytest.mark.parametrize("name", ["Tổng nhóm", "Cộng nhóm giả", "Nhóm II", "NHÓM 3 giả"])
def test_tc47_group_or_total_row_not_a_solution(tmp_path, name):
    sols = [sol(1, k=1), sol(2, k=2)]
    extra = {2: REF, 3: name, 7: 500, 8: 200}
    data = load_gp(make_gp(tmp_path / "g.xlsx", sols, rows=[0, extra, 1]))
    assert name not in [s.name for s in data.solutions]
    assert not warns(data, ERR_TT)


def test_tc47_error_row_without_numbers_ignored(tmp_path):
    sols = [sol(1, k=1), sol(2, k=2)]
    data = load_gp(make_gp(tmp_path / "g.xlsx", sols, rows=[0, {2: REF, 3: "Ghi chú", 7: 5}, 1]))
    assert [s.index for s in data.solutions] == [1, 2]


def test_tc47_error_name_dropped_with_warning(tmp_path):
    sols = [sol(1, k=1), sol(2, REF, k=2), sol(3, k=3)]
    data = load_gp(make_gp(tmp_path / "g.xlsx", sols))
    assert [s.index for s in data.solutions] == [1, 3]
    hits = warns(data, ERR_NAME)
    assert len(hits) == 1 and "số TT 2" in hits[0]


# ══════════════════════ TC48: tiến độ ghép theo tên ══════════════════════

def _prog(tt, name, col):
    return {2: tt, 3: name, col: "x"}


def _phases(tmp_path, progress):
    sols = [sol(1, "Giải pháp giả một"), sol(2, "Giải pháp giả hai")]
    data = load_gp(make_gp(tmp_path / "g.xlsx", sols, progress_rows=progress))
    return [s.phases for s in data.solutions]


def test_tc48_by_name_despite_shifted_numbers(tmp_path):
    assert _phases(tmp_path, [_prog(1, "  GIẢI PHÁP  giả HAI ", 6),
                              _prog(2, "giải pháp giả một", 5)]) == [["Trung hạn"], ["Dài hạn"]]


def test_tc48_unknown_name_falls_back_to_number(tmp_path):
    assert _phases(tmp_path, [_prog(1, "Tên khác", 5),
                              _prog(2, "Tên khác nữa", 6)]) == [["Trung hạn"], ["Dài hạn"]]


def test_tc48_number_ignored_if_solution_matched_by_name(tmp_path):
    assert _phases(tmp_path, [_prog(2, "Giải pháp giả một", 4),
                              _prog(1, "Tên khác", 6)]) == [["Ngắn hạn"], []]


def test_tc48_error_name_matches_by_number(tmp_path):
    assert _phases(tmp_path, [_prog(1, "Giải pháp giả một", 4),
                              _prog(2, REF, 6)]) == [["Ngắn hạn"], ["Dài hạn"]]


# ══════════════════════ Tiện ích DLNL ══════════════════════

KEYS_ELEC = ("elec", "bt", "cd", "td", "c_bt", "c_cd", "c_td", "c_elec")
KEYS_TOE = ("toe",)
KEYS_PROD = ("prod",)
KEYS_DO = ("do", "c_do")
KEYS_ALL = KEYS_ELEC + KEYS_TOE + KEYS_PROD + KEYS_DO + ("water", "c_water")


def book(tmp_path, *, label="Năm 2026", last=9, extend=None, fill=None, only_last=False,
         name="d.xlsx"):
    """
    File mẫu 3 kỳ, kỳ 2026 mang nhãn label, số liệu đến tháng last.

    extend: {nhóm khoá: tháng cuối riêng}; fill: giá trị điền vào tháng trống (None/0).
    """
    original = xlsx_template._dlnl_numbers

    def patched():
        out = original()
        d = out[-1]
        d["label"] = label
        until = {k: last for k in KEYS_ALL}
        for keys, m in (extend or {}).items():
            until.update({k: m for k in keys})
        for k in KEYS_ALL:
            d[k] = [v if m <= until[k] else fill for m, v in enumerate(d[k], 1)]
        d["n"] = max(until.values())
        return out[-1:] if only_last else out

    path = str(tmp_path / name)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(xlsx_template, "PERIODS",
                   xlsx_template.PERIODS[:2] + [("x", 12, 1.05)])
        mp.setattr(xlsx_template, "_dlnl_numbers", patched)
        write_dlnl_template(path)
    return path


def relabel(path, old, new, sheets=None, skip=()):
    def fn(wb):
        n = 0
        for ws in wb.worksheets:
            if (sheets and ws.title not in sheets) or ws.title in skip:
                continue
            for row in ws.iter_rows():
                for c in row:
                    if c.value == old:
                        c.value, n = new, n + 1
        assert n, (old, sheets)

    return edit(path, fn)


def snapshot(data: DlnlData) -> dict:
    """Mọi cấu trúc trong danh sách D6, bỏ ô trống."""
    def clean(d):
        return {k: v for k, v in d.items() if v is not None}

    out = {}
    for s in data.fuels:
        out[f"fuel qty {s.name}"] = clean(s.qty)
        out[f"fuel cost {s.name}"] = clean(s.cost)
    out["toe_month"] = clean(data.toe_month)
    out["product_month"] = clean(data.product_month)
    for group in ("products", "materials", "prices", "costs", "totals"):
        for s in getattr(data, group):
            out[f"{group} {s.name}"] = clean(s.qty)
    for s in data.toe_split:
        out[f"toe_split qty {s.name}"] = clean(s.qty)
        out[f"toe_split cost {s.name}"] = clean(s.cost)
    for b in data.sec:
        for attr in ("energy", "product", "rate", "avg"):
            out[f"sec {attr} {b.fuel}"] = clean(getattr(b, attr))
    out["elec_tiers"] = clean(data.elec_tiers)
    out["elec_tier_cost"] = clean(data.elec_tier_cost)
    out["baseline"] = [r for r in data.baseline_rows]
    return out


def assert_same_data(got, ref, label):
    a, b = snapshot(got), snapshot(ref)
    assert a.keys() == b.keys()
    for key in b:
        if key != "baseline":
            assert any((k[0] if isinstance(k, tuple) else k) == label for k in b[key]), key
        assert a[key] == b[key], key
    assert any(r["period"] == label for r in b["baseline"])
    assert [(p.label, p.partial, p.months) for p in got.periods] == \
           [(p.label, p.partial, p.months) for p in ref.periods]


def docx_of(tmp_path, path, name="o.docx"):
    out = str(tmp_path / name)
    generate_dlnl(path, out)
    return out


ALIGNED = "Nhãn kỳ ghi khác nhau giữa các sheet"
STRANGE = "Có kỳ không khớp các kỳ của báo cáo"
NOT3P = ("02-Materials", "04-Product", "07-Energy", "09-Consumption rate", "10-Baseline")


# ══════════════════════ TC38: nhãn lệch giữa các sheet ══════════════════════

ALL_TABLES = ("tiêu thụ năng lượng", "TOE", "sản lượng tháng", "sản phẩm", "nguyên liệu",
              "giá năng lượng", "chi phí", "tổng tiêu thụ", "quy đổi TOE", "mức sử dụng",
              "đường cơ sở")


def test_tc38_full_year_on_tier_sheet(tmp_path):
    ref = str(tmp_path / "ref.xlsx")
    write_dlnl_template(ref)
    p = str(tmp_path / "d.xlsx")
    write_dlnl_template(p)
    relabel(p, "Năm 2025", "01 - 09/2025", sheets=NOT3P)
    data = load_dlnl(p)
    assert_same_data(data, load_dlnl(ref), "Năm 2025")
    hits = warns(data, ALIGNED)
    assert len(hits) == 1 and "'01 - 09/2025'" in hits[0] and "'Năm 2025'" in hits[0]
    for table in ALL_TABLES:
        assert table in hits[0], table


@pytest.mark.parametrize("tier_label,other,last", [
    ("Năm 2026", "01 - 09/2026", 9),
    ("01 - 09/2026", "Năm 2026", 9),
    ("01 - 06/2026", "01 - 09/2026", 9),
    ("01 - 09/2026", "01 - 06/2026", 9),
])
def test_tc38_label_directions(tmp_path, tier_label, other, last):
    ref = load_dlnl(book(tmp_path, label="01 - 09/2026", last=last, name="ref.xlsx"))
    p = book(tmp_path, label="TAM", last=last)
    relabel(p, "TAM", tier_label, sheets=("06-3 Prices",))
    relabel(p, "TAM", other, sheets=NOT3P)
    data = load_dlnl(p)
    assert_same_data(data, ref, "01 - 09/2026")
    if tier_label != other:
        assert len(warns(data, ALIGNED)) == 1


def test_tc38_no_tier_sheet_does_not_create_overlapping_periods(tmp_path):
    p = book(tmp_path, label="01 - 09/2026", last=9)

    def fn(wb):
        del wb["06-3 Prices"]
        ws = wb["07-Energy"]
        hdr = [c for row in ws.iter_rows() for c in row if c.value == "01 - 09/2026"]
        hdr[1].value = "Năm 2026"            # khối Dầu DO ghi khác khối Điện

    data = load_dlnl(edit(p, fn))
    assert [x.year for x in data.periods] == [2024, 2025, 2026]
    do = data.fuel("Dầu DO")
    assert sum(1 for k, v in do.qty.items() if k[0] == data.periods[-1].label and v) == 9


# ══════════════════════ TC39: biên của việc gộp nhãn ══════════════════════

def _data(*periods):
    d = DlnlData()
    d.periods = list(periods)
    return d


@pytest.mark.parametrize("target,want", [(5.0, 5.0), (0, 7.0), (None, 7.0), ("thieu", 7.0)])
def test_tc39_nonzero_target_is_kept(target, want):
    d = _data(Period("Năm 2025", 2025))
    d.toe_month[("01 - 09/2025", 1)] = 7.0
    if target != "thieu":
        d.toe_month[("Năm 2025", 1)] = target
    block = SecBlock("TOE", avg={"01 - 09/2025": 7.0})
    if target != "thieu":
        block.avg["Năm 2025"] = target
    d.sec.append(block)
    _align_labels(d)
    assert d.toe_month == {("Năm 2025", 1): want}
    assert block.avg == {"Năm 2025": want}


def test_tc39_disjoint_periods_same_year_stay():
    a = Period("01 - 03/2026", 2026, 3, True, 1)
    b = Period("07 - 09/2026", 2026, 3, True, 7)
    d = _data(a, b)
    d.toe_month.update({(a.label, 1): 1.0, (b.label, 7): 2.0})
    before = dict(d.toe_month)
    _align_labels(d)
    assert d.toe_month == before and not d.warnings


def test_tc39_no_common_month_is_strange():
    d = _data(Period("01 - 06/2026", 2026, 6, True, 1))
    d.fuels.append(Series("Điện", "kWh", {("07 - 09/2026", 7): 3.0}))
    _align_labels(d)
    assert d.fuels[0].qty == {("07 - 09/2026", 7): 3.0}
    assert len(warns(d, STRANGE)) == 1 and "'07 - 09/2026'" in warns(d, STRANGE)[0]


@pytest.mark.parametrize("value", [4321, None])
def test_tc39_unknown_year_column(tmp_path, value):
    p = str(tmp_path / "d.xlsx")
    write_dlnl_template(p)

    def fn(wb):
        ws = wb["02-Materials"]
        ws.cell(3, 14).value = "Năm 2022"
        ws.cell(4, 14).value = value

    data = load_dlnl(edit(p, fn))
    hits = warns(data, STRANGE)
    if value is None:
        assert hits == []
    else:
        assert len(hits) == 1 and "'Năm 2022' (nguyên liệu)" in hits[0]
    assert [x.year for x in data.periods] == [2024, 2025, 2026]
    xml = doc_xml(docx_of(tmp_path, p))
    assert "Năm 2022".encode() not in xml and "4.321".encode() not in xml


# ══════════════════════ TC40-TC43: năm dở dang ══════════════════════

def _zero_after(tmp_path, last):
    """Như book() đủ 12 tháng nhưng các tháng sau last ghi 0 thay vì trống."""
    full = book(tmp_path, last=12, name="full.xlsx")
    part = load_workbook(book(tmp_path, last=last, name="part.xlsx"))

    def fn(wb):
        for ws in wb.worksheets:
            if ws.title in ("10-Baseline", "01-Information"):
                continue
            for row in ws.iter_rows():
                for c in row:
                    if (isinstance(c.value, (int, float)) and c.column > 1
                            and part[ws.title].cell(c.row, c.column).value is None):
                        c.value = 0
        ws = wb["10-Baseline"]
        rows = [r for r in range(4, ws.max_row + 1)][-(12 - last):]
        for r in rows:
            for c in (3, 4, 5):
                ws.cell(r, c).value = 0

    return edit(full, fn)


@pytest.mark.parametrize("zero", [False, True], ids=["trong", "bang-0"])
def test_tc40_latest_year_partial(tmp_path, zero):
    p = _zero_after(tmp_path, 9) if zero else book(tmp_path, last=9)
    data = load_dlnl(p)
    last = data.periods[-1]
    assert (last.label, last.partial, last.n_months) == ("01 - 09/2026", True, 9)
    assert data.base_period.label == "Năm 2025"
    assert ("Kỳ 'Năm 2026' mới có số liệu đến tháng 9: đã đổi thành '01 - 09/2026', "
            "không dùng làm năm cơ sở.") in data.warnings
    assert all(r["month"] <= 9 for r in data.baseline_rows if r["period"] == last.label)
    # chi phí theo kỳ: đúng số ghi trong ô của file, không cộng lại theo tháng
    ws = load_workbook(p)["07-Energy"]
    top = next(r for r in range(1, ws.max_row + 1)
               if ws.cell(r, 1).value == "Chi phí năng lượng và nước")
    cells = [ws.cell(top + 4 + i, 5).value for i in range(3)]        # cột kỳ 2026
    assert ws.cell(top + 3, 5).value == "Năm 2026" and all(cells)
    assert [c.qty[(last.label, 0)] for c in data.costs] == cells
    text = all_text(docx_of(tmp_path, p))
    assert "9 tháng đầu năm 2026" in text and "cùng kỳ năm 2025" in text


@pytest.mark.parametrize("last,label", [(1, "01 - 01/2026"), (11, "01 - 11/2026"),
                                        (12, "Năm 2026")])
def test_tc40_month_boundaries(tmp_path, last, label):
    data = load_dlnl(book(tmp_path, last=last))
    assert data.periods[-1].label == label


def test_tc40_single_period_wording(tmp_path):
    data = load_dlnl(book(tmp_path, last=9, only_last=True))
    assert [x.label for x in data.periods] == ["01 - 09/2026"]
    hit = warns(data, "mới có số liệu đến tháng 9")
    assert len(hit) == 1 and "năm cơ sở" not in hit[0]


@pytest.mark.parametrize("extend", [{KEYS_PROD: 12}, {KEYS_TOE + KEYS_PROD: 12}],
                         ids=["san-luong-du", "toe-va-san-luong-du"])
def test_tc41_other_source_full_year_unchanged(tmp_path, extend):
    data = load_dlnl(book(tmp_path, last=9, extend=extend))
    assert (data.periods[-1].label, data.periods[-1].partial) == ("Năm 2026", False)
    assert data.base_period.label == "Năm 2026"
    assert not warns(data, "đã đổi thành")


def test_tc41_middle_year_and_full_year_unchanged(tmp_path):
    p = str(tmp_path / "d.xlsx")
    original = xlsx_template._dlnl_numbers

    def patched():
        out = original()
        for k in KEYS_ALL:
            out[1][k] = [v if m <= 9 else None for m, v in enumerate(out[1][k], 1)]
        return out

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(xlsx_template, "_dlnl_numbers", patched)
        write_dlnl_template(p)
    data = load_dlnl(p)
    assert [x.label for x in data.periods] == ["Năm 2024", "Năm 2025", "01 - 08/2026"]
    assert not data.periods[1].partial and not warns(data, "đã đổi thành")
    full = load_dlnl(book(tmp_path, last=12, name="f.xlsx"))
    assert [x.partial for x in full.periods] == [False] * 3


def _no_elec_2026(wb):
    ws = wb["06-3 Prices"]
    for m in range(1, 13):
        for c in range(2, 10):
            ws.cell(1 + 34 + 3 + m, c).value = None
        wb["07-Energy"].cell(4 + m - 0, 6).value = None
        wb["07-Energy"].cell(4 + m - 0, 7).value = None
        wb["09-Consumption rate"].cell(18 + 4 + m - 0 - 0, 8).value = None
        wb["09-Consumption rate"].cell(18 + 4 + m, 10).value = None
    base = wb["10-Baseline"]
    start = next(r for r in range(4, base.max_row + 1) if base.cell(r, 1).value == "Năm 2026")
    for r in range(start, base.max_row + 1):
        base.cell(r, 5).value = None


def test_tc42_toe_decides_when_no_electricity(tmp_path):
    p = edit(book(tmp_path, last=9, extend={KEYS_PROD: 10}), _no_elec_2026)
    data = load_dlnl(p)
    assert data.fuel("Điện").qty.get(("01 - 09/2026", 1)) is None     # điện đã trống thật
    assert not any(v for k, v in data.elec_tiers.items() if k[0] == "01 - 09/2026")
    assert data.periods[-1].label == "01 - 09/2026"
    assert "sản lượng" in warns(data, "không đưa vào báo cáo")[0]


def test_tc42_product_decides_when_no_electricity_no_toe(tmp_path):
    def fn(wb):
        _no_elec_2026(wb)
        ws = wb["07-Energy"]
        top = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 2).value == "TOE")
        for m in range(1, 13):
            ws.cell(top + 2 + m, 4).value = None

    data = load_dlnl(edit(book(tmp_path, last=9), fn))
    assert not any(v for k, v in data.toe_month.items() if k[0] == data.periods[-1].label)
    assert data.periods[-1].label == "01 - 09/2026"


def test_tc42_secondary_fuel_after_last_month_is_cut(tmp_path):
    p = book(tmp_path, last=9, extend={KEYS_DO: 10})
    data = load_dlnl(p)
    last = data.periods[-1]
    assert last.label == "01 - 09/2026" and last.months[-1] == 9
    hit = warns(data, "Số liệu sau tháng 9 không đưa vào báo cáo")
    assert len(hit) == 1 and "Dầu DO" in hit[0]
    rows = month_table(docx_of(tmp_path, p), "Sản lượng sản phẩm")
    assert rows["10"][-1] == "-"


def test_tc42_label_shorter_than_data(tmp_path):
    p = book(tmp_path, label="01 - 06/2026", last=9)
    data = load_dlnl(p)
    assert (data.periods[-1].label, data.periods[-1].n_months) == ("01 - 09/2026", 9)
    assert "Nhãn kỳ '01 - 06/2026' không khớp số liệu: đã đổi thành '01 - 09/2026'." \
        in data.warnings


def test_tc43_align_and_partial_together(tmp_path):
    ref = book(tmp_path, label="01 - 09/2026", last=9, name="ref.xlsx")
    p = book(tmp_path, label="TAM", last=9)
    relabel(p, "TAM", "Năm 2026", sheets=("06-3 Prices",))
    relabel(p, "TAM", "01 - 09/2026", sheets=NOT3P)
    data = load_dlnl(p)
    assert [x.label for x in data.periods] == ["Năm 2024", "Năm 2025", "01 - 09/2026"]
    assert_same_data(data, load_dlnl(ref), "01 - 09/2026")
    assert doc_xml(docx_of(tmp_path, p)) == doc_xml(docx_of(tmp_path, ref, "ref.docx"))


# ══════════════════════ TC44: năm đầu trống hoặc 0 ══════════════════════

Y = [Period(f"Năm {y}", y) for y in (2023, 2024, 2025)]
EMPTY = [0, None]


@pytest.mark.parametrize("empty", EMPTY)
def test_tc44_yearly_trend(empty):
    text = remarks.yearly_trend("sản lượng", "tấn", Y,
                                {"Năm 2023": empty, "Năm 2024": 10, "Năm 2025": 20})
    assert "2023" not in text and "2024 - 2025" in text
    one = remarks.yearly_trend("sản lượng", "tấn", Y,
                               {"Năm 2023": empty, "Năm 2024": empty, "Năm 2025": 20})
    assert "2025" in one and "20" in one and "xu hướng" not in one and "2024" not in one
    assert remarks.yearly_trend("sản lượng", "tấn", Y, {p.label: empty for p in Y}) == ""


def test_tc44_drop_to_zero_at_end_is_reported():
    text = remarks.yearly_trend("dầu", "lít", Y,
                                {"Năm 2023": 100, "Năm 2024": 50, "Năm 2025": 0})
    assert "đến năm 2025 không còn phát sinh" in text and "2023" in text


@pytest.mark.parametrize("empty", EMPTY)
def test_tc44_items_note(empty):
    def item(name, *vals):
        return Series(name, "tấn", {(p.label, 0): v for p, v in zip(Y, vals)})

    text = remarks.items_note("sản phẩm", [item("A giả", empty, 10, 20)], Y)
    assert "So với năm 2024" in text and "2023" not in text
    assert remarks.items_note("sản phẩm", [item("A giả", empty, empty, 20)], Y) == ""
    gone = remarks.items_note("sản phẩm", [item("A giả", 10, 10, 0)], Y)
    assert "giảm" in gone


@pytest.mark.parametrize("empty", EMPTY)
def test_tc44_sec_note(empty):
    text = remarks.sec_note("mức sử dụng", "Điện", "kWh/tấn", Y,
                            {"Năm 2023": empty, "Năm 2024": 2.0, "Năm 2025": 1.0})
    assert "2023" not in text and "2024" in text
    assert remarks.sec_note("mức sử dụng", "Điện", "kWh/tấn", Y,
                            {p.label: empty for p in Y}) == ""


def _zero_first_year(wb):
    def zero(ws, r, c):
        v = ws.cell(r, c).value
        if isinstance(v, (int, float)):
            ws.cell(r, c).value = 0

    for ws in wb.worksheets:
        if ws.title in ("10-Baseline", "01-Information"):
            continue
        anchors = [(c.row, c.column) for row in ws.iter_rows() for c in row
                   if c.value == "Năm 2024"]
        for r, c in anchors:
            if ws.title == "06-3 Prices":
                cells = [(rr, cc) for rr in range(r + 4, r + 17) for cc in range(2, 10)]
                for rr, cc in cells:
                    zero(ws, rr, cc)
                continue
            width = {"07-Energy": 2, "09-Consumption rate": 3}.get(ws.title, 1)
            if ws.title == "07-Energy" and ws.cell(r - 2, 2).value == "TOE":
                width = 1
            for rr in range(r + 1, r + 19):
                a = ws.cell(rr, 1).value
                if isinstance(a, str) and a.startswith(("Bảng", "Chi phí", "Thống kê")):
                    break
                for cc in range(c, c + width):
                    zero(ws, rr, cc)
    base = wb["10-Baseline"]
    for r in range(4, 16):
        for c in (3, 4, 5):
            base.cell(r, c).value = 0


def test_tc44_word_does_not_anchor_on_empty_year(tmp_path):
    p = str(tmp_path / "d.xlsx")
    write_dlnl_template(p)
    edit(p, _zero_first_year)
    data = load_dlnl(p)
    first = data.periods[0]
    assert not any(data.product_month.get((first.label, m)) for m in range(1, 13))
    assert not any(data.toe_month.get((first.label, m)) for m in range(1, 13))
    assert not any(s.qty.get((first.label, 0)) for s in data.products)
    text = all_text(docx_of(tmp_path, p))
    assert "từ 0 " not in text
    assert "So với năm 2024" not in text
    assert "giai đoạn 2025 - " in text or "So với năm 2025" in text
    trends = [s for s in text.split(". ") if "Xét theo từng năm" in s]
    assert not any("2024" in s for s in trends)


# ══════════════════════ TC45: file mẫu không cảnh báo ══════════════════════

def test_tc45_templates_have_no_warnings(tmp_path):
    d, g = str(tmp_path / "d.xlsx"), str(tmp_path / "g.xlsx")
    write_dlnl_template(d)
    write_gp_template(g)
    assert load_dlnl(d).warnings == []
    assert load_gp(g).warnings == []


# ══════════════════════ Vòng 3 ══════════════════════
# TC49: kỳ dở dang đủ 12 tháng

def _full_book(tmp_path, label, sheets=None, name="f.xlsx"):
    p = str(tmp_path / name)
    write_dlnl_template(p)
    relabel(p, "Năm 2025", label, sheets=sheets)
    return p


def test_tc49_partial_label_with_12_months_becomes_full_year(tmp_path):
    ref = str(tmp_path / "ref.xlsx")
    write_dlnl_template(ref)
    p = _full_book(tmp_path, "01 - 09/2025")
    data = load_dlnl(p)
    assert data.warnings == ["Nhãn kỳ '01 - 09/2025' nhưng số liệu đủ 12 tháng: "
                             "đã đổi thành 'Năm 2025'."]
    assert_same_data(data, load_dlnl(ref), "Năm 2025")
    last = data.periods[1]          # file mẫu: kỳ giữa; kỳ cuối là '01-08/2026'
    assert (last.label, last.n_months, last.partial) == ("Năm 2025", 12, False)
    assert data.base_period is last
    assert doc_xml(docx_of(tmp_path, p)) == doc_xml(docx_of(tmp_path, ref, "ref.docx"))


def test_tc49_label_01_12_changes_silently(tmp_path):
    data = load_dlnl(_full_book(tmp_path, "01 - 12/2025"))
    assert data.warnings == []
    assert (data.periods[1].label, data.periods[1].partial) == ("Năm 2025", False)
    assert data.base_period.label == "Năm 2025"


def test_tc49_partial_tier_sheet_full_others(tmp_path):
    data = load_dlnl(_full_book(tmp_path, "01 - 09/2025", sheets=("06-3 Prices",)))
    assert [(x.label, x.partial) for x in data.periods][1] == ("Năm 2025", False)
    assert data.base_period.label == "Năm 2025"
    assert not warns(data, "không đưa vào báo cáo")


def _one_period(label, year, n, start, months, partial=True):
    d = DlnlData()
    d.periods = [Period(label, year, n, partial, start)]
    d.toe_month = {(label, m): 1.0 for m in months}
    return d


@pytest.mark.parametrize("start,months,want,partial", [
    (1, range(1, 13), "Năm 2025", False),
    (1, range(1, 12), "01 - 11/2025", True),       # thiếu tháng 12
    (2, range(2, 13), "02 - 12/2025", True),       # không bắt đầu từ tháng 1
])
def test_tc49_boundaries(start, months, want, partial):
    old = f"{start:02d} - 09/2025"
    d = _one_period(old, 2025, 10 - start, start, months)
    _fix_partial(d)
    assert (d.periods[0].label, d.periods[0].partial) == (want, partial)
    assert set(k[0] for k in d.toe_month) == {want}


def test_tc49_duplicate_full_year_not_merged():
    d = _one_period("01 - 09/2025", 2025, 9, 1, range(1, 13))
    d.periods.insert(0, Period("Năm 2025", 2025))
    d.toe_month[("Năm 2025", 1)] = 5.0
    before = dict(d.toe_month)
    _fix_partial(d)
    assert [x.label for x in d.periods] == ["Năm 2025", "01 - 09/2025"]
    assert d.toe_month == before


# TC53: số liệu ngoài kỳ dở dang

def _tiers_to(path, last, year_label):
    """Xoá số liệu sheet ba giá của kỳ ở các tháng sau last."""
    def fn(wb):
        ws = wb["06-3 Prices"]
        top = next(c for row in ws.iter_rows() for c in row if c.value == year_label)
        cleared = 0
        for r in range(top.row + 1, top.row + 20):
            v = ws.cell(r, 1).value
            m = str(v).strip().removeprefix("Tháng").strip() if v is not None else ""
            if m.isdigit() and last < int(m) <= 12:
                for c in range(2, ws.max_column + 1):
                    ws.cell(r, c).value = None
                cleared += 1
        assert cleared == 12 - last

    return edit(path, fn)


def test_tc53_tiers_01_06_other_sheets_01_09(tmp_path):
    p = book(tmp_path, label="TAM", last=9)
    relabel(p, "TAM", "01 - 06/2026", sheets=("06-3 Prices",))
    relabel(p, "TAM", "01 - 09/2026", sheets=NOT3P)
    data = load_dlnl(_tiers_to(p, 6, "01 - 06/2026"))
    last = data.periods[-1]
    assert (last.label, last.months[-1]) == ("01 - 06/2026", 6)
    hits = warns(data, "không đưa vào báo cáo")
    assert len(hits) == 1, data.warnings
    assert hits[0].startswith("Kỳ '01 - 06/2026': số liệu sau tháng 6 không đưa vào báo cáo: ")
    names = hits[0].split("báo cáo: ")[1].split(". Các bảng")[0].split(", ")
    assert {"Điện", "Dầu DO", "TOE", "sản lượng"} <= set(names)
    assert len(names) == len(set(names))
    assert hits[0].endswith("Các bảng cộng sẵn theo kỳ (chi phí, giá, tổng, quy đổi TOE) "
                            "có thể đã gồm cả các tháng này.")


def test_tc53_relabel_warning_not_repeated(tmp_path):
    data = load_dlnl(book(tmp_path, last=9, extend={KEYS_DO: 10}))
    hits = warns(data, "không đưa vào báo cáo")
    assert len(hits) == 1
    assert "đã đổi thành '01 - 09/2026'" in hits[0]
    assert "Số liệu sau tháng 9 không đưa vào báo cáo: Dầu DO." in hits[0]
    assert "Các bảng cộng sẵn theo kỳ" in hits[0]


def _outside(months_out, start=1, n=6, value=2.0):
    label = f"{start:02d} - {start + n - 1:02d}/2026"
    d = _one_period(label, 2026, n, start, range(start, start + n))
    d.product_month = {(label, m): value for m in months_out}
    _fix_partial(d)
    return warns(d, "không đưa vào báo cáo")


@pytest.mark.parametrize("months,value,n_warn", [
    ([6], 2.0, 0),              # đúng tháng cuối
    ([7], 2.0, 1),              # cuối + 1
    ([12], 2.0, 1),
    ([7, 12], 0, 0),            # số 0 không phải số liệu
    ([7], None, 0),
    ([], 2.0, 0),
])
def test_tc53_boundaries(months, value, n_warn):
    hits = _outside(months, value=value)
    assert len(hits) == n_warn
    if n_warn:
        assert hits[0].startswith("Kỳ '01 - 06/2026': số liệu sau tháng 6 ")
        assert hits[0].split("báo cáo: ")[1].split(". Các bảng")[0] == "sản lượng"


@pytest.mark.parametrize("months", [[2], [2, 10]])
def test_tc53_data_before_first_month(months):
    hits = _outside(months, start=3, n=6)
    assert len(hits) == 1 and "số liệu ngoài tháng 3-8 không đưa vào báo cáo" in hits[0]


# TC52 (biểu đồ): chỉ vẽ tháng thuộc kỳ

def test_tc52_charts_only_plot_period_months(tmp_path, monkeypatch):
    p = book(tmp_path, last=6)
    original = gen_dlnl.load_dlnl
    label = "01 - 06/2026"
    injected = []

    def patched(path, **kw):
        data = original(path, **kw)
        assert data.periods[-1].label == label
        stores = [s.qty for s in data.fuels] + [data.toe_month, data.product_month]
        stores += [b.rate for b in data.sec]
        for d in stores:
            d[(label, 7)] = d[(label, 12)] = 9e7
            injected.append(d)
        return data

    calls = {}
    for fn_name in ("bars_by_month", "lines_by_month"):
        real = getattr(gen_dlnl.charts, fn_name)

        def spy(outdir, name, series, *a, _real=real, **kw):
            calls[name] = (series, kw)
            return _real(outdir, name, series, *a, **kw)

        monkeypatch.setattr(gen_dlnl.charts, fn_name, spy)
    monkeypatch.setattr(gen_dlnl, "load_dlnl", patched)
    docx_of(tmp_path, p)
    assert {"prod_month", "elec_month", "toe_month", "water_month", "sec_0"} <= set(calls)
    assert any(c.startswith("fuel_") for c in calls), sorted(calls)
    for name, (series, kw) in calls.items():
        values = dict(series)[label]
        assert values[6:] == [None] * 6, name
        assert any(v for v in values[:6]), name
        # số ngoài kỳ không được làm đổi đơn vị trục
        if name == "elec_month" or name.startswith("fuel_"):
            top = max(v for _, vals in series for v in vals if v)
            assert top < 9e7
    top = max(v for _, vals in calls["elec_month"][0] for v in vals if v)
    assert calls["elec_month"][1]["scale"] == gen_dlnl.charts.auto_scale([top], "kWh")[0]


def test_tc52_outlier_outside_period_does_not_change_unit(tmp_path, monkeypatch):
    original = gen_dlnl.load_dlnl
    label = "01 - 06/2026"

    def patched(path, **kw):
        data = original(path, **kw)
        for p in data.periods:
            for key in [k for k in data.fuel("Điện").qty if k[0] == p.label]:
                data.fuel("Điện").qty[key] = 1000.0           # dưới ngưỡng đổi sang MWh
        data.fuel("Điện").qty[(label, 9)] = 5e6
        return data

    calls = {}
    real = gen_dlnl.charts.bars_by_month

    def spy(outdir, name, series, *a, **kw):
        calls[name] = kw
        return real(outdir, name, series, *a, **kw)

    monkeypatch.setattr(gen_dlnl.charts, "bars_by_month", spy)
    monkeypatch.setattr(gen_dlnl, "load_dlnl", patched)
    docx_of(tmp_path, book(tmp_path, last=6))
    assert (calls["elec_month"]["unit"], calls["elec_month"]["scale"]) == ("kWh", 1.0)


def test_tc52_by_month_helper():
    values = {("01 - 06/2026", m): m for m in range(1, 13)}
    partial = Period("01 - 06/2026", 2026, 4, True, 3)
    assert gen_dlnl._by_month(values, partial) == [None, None, 3, 4, 5, 6] + [None] * 6
    assert gen_dlnl._by_month(values, Period("01 - 06/2026", 2026)) == list(range(1, 13))
    assert gen_dlnl._by_month({}, partial) == [None] * 12


# TC50: số TT tự gán không dùng để ghép

def _err(s):
    return dict(s, tt="#REF!")


@pytest.mark.parametrize("title", ["2-X", "02 Giả", "2"])
def test_tc50_auto_number_does_not_match_sheet_by_number(tmp_path, title):
    a, b = sol(1, "A giả"), _err(sol(2, "B giả"))
    p = make_gp(tmp_path / "g.xlsx", [a, b],
                sheets={title: dict(invest=5555, saving=4444)})
    data = load_gp(p)
    assert [(s.index, s.auto_index, s.sheet) for s in data.solutions] == \
           [(1, False, None), (2, True, None)]


def test_tc50_auto_number_still_matches_by_data_and_warns(tmp_path):
    a, b = sol(1, "A giả"), _err(sol(2, "B giả"))
    p = make_gp(tmp_path / "g.xlsx", [a, b], sheets={"2-X": sheet_for(b, "BBB")})
    data = load_gp(p)
    assert [s.sheet for s in data.solutions] == [None, "2-X"]
    hits = warns(data, MATCHED)
    assert len(hits) == 1 and "giải pháp 2 <- '2-X'" in hits[0]


def test_tc50_real_number_beats_auto_number(tmp_path):
    a, b = sol(1, "A giả", k=1), _err(sol(2, "B giả", k=1))
    c = sol(3, "C giả", k=1)
    p = make_gp(tmp_path / "g.xlsx", [a, b, c], sheets={"2-X": sheet_for(a, "A"),
                                                        "3-Y": sheet_for(a, "C")})
    data = load_gp(p)
    by = {s.name: s.sheet for s in data.solutions}
    assert by["C giả"] == "3-Y" and by["A giả"] == "2-X" and by["B giả"] is None


def test_tc50_progress_ignores_auto_number(tmp_path):
    a, b = sol(1, "A giả"), _err(sol(2, "B giả"))
    phases = _phases_of(tmp_path, [a, b], [_prog(1, "A giả", 4), _prog(2, "Tên khác", 6)])
    assert phases["B giả"] == [] and len(phases["A giả"]) == 1
    phases = _phases_of(tmp_path, [a, b], [_prog(1, "A giả", 4), _prog(2, "#REF!", 6)])
    assert phases["B giả"] == []


def test_tc50_progress_auto_matches_by_name_any_number(tmp_path):
    a, b = sol(1, "A giả"), _err(sol(2, "B giả"))
    phases = _phases_of(tmp_path, [a, b], [
        _prog(1, "A giả", 4), _prog(9, "B giả", 5), _prog(2, "B giả", 6)])
    assert len(phases["B giả"]) == 2 and len(phases["A giả"]) == 1


def test_tc50_progress_duplicate_auto_names_not_merged(tmp_path):
    a, b = _err(sol(1, "Trùng tên giả")), _err(sol(2, "Trùng tên giả"))
    data = load_gp(make_gp(tmp_path / "g.xlsx", [a, b], progress_rows=[
        _prog(1, "Trùng tên giả", 4), _prog(2, "Trùng tên giả", 5),
        _prog(3, "Trùng tên giả", 6)]))
    assert [len(s.phases) for s in data.solutions] == [1, 1]
    assert data.solutions[0].phases != data.solutions[1].phases


def _phases_of(tmp_path, sols, progress):
    data = load_gp(make_gp(tmp_path / "ph.xlsx", sols, progress_rows=progress))
    return {s.name: s.phases for s in data.solutions}


# TC51: biên 2% của hoàn vốn

@pytest.mark.parametrize("value,want", [
    (2.04, 24.48),      # đúng biên 2% theo năm: đổi sang tháng
    (1.96, 23.52),
    (2.05, 2.05),       # ngoài biên: giữ
    (1.95, 1.95),
    (24.48, 24.48),     # đúng biên theo tháng: giữ
    (23.52, 23.52),
])
def test_tc51_two_percent_boundary_template_unit(tmp_path, value, want):
    s = _payback(tmp_path, "tháng", value).solutions[0]
    assert s.payback_months == pytest.approx(want)


@pytest.mark.parametrize("value,want", [(24.48, 24.48), (24.5, 294.0)])
def test_tc51_boundary_under_year_title(tmp_path, value, want):
    s = _payback(tmp_path, "năm", value).solutions[0]
    assert s.payback_months == pytest.approx(want)


# TC60: file mẫu không sinh cảnh báo

def test_tc60_templates_without_warnings(tmp_path):
    d, g = str(tmp_path / "d.xlsx"), str(tmp_path / "g.xlsx")
    write_dlnl_template(d)
    write_gp_template(g)
    assert load_dlnl(d).warnings == []
    data = load_gp(g)
    assert data.warnings == [] and not any(s.auto_index for s in data.solutions)


# ══════════════════════ TC61-TC64: giải pháp không có sheet tính toán ══════════════════════

NO_SHEET = "Không tìm thấy sheet tính toán"
NEW_LEAD = "được tổng hợp trong bảng sau"
NEED_SHEET = "Bổ sung bảng tính kỹ thuật của giải pháp số"
MGMT_PHRASES = ("mang tính quản lý", "nguồn lực sẵn có")


def _word(tmp_path, path):
    out, _ = gp_word(tmp_path, path, use_catalog=False)
    return out, "\n".join(paragraphs(out))


def test_tc61_equipment_solution_without_sheet(tmp_path):
    s = sol(1, "Thay máy nén khí giả", invest=10000.0, save_cost=2500.0, payback_months=48.0,
            group=2)
    p = make_gp(tmp_path / "g.xlsx", [s], sheets={"Thua": dict(invest=55.0, saving=11.0)})
    data = load_gp(p)
    assert data.solutions[0].sheet is None and not data.solutions[0].is_management
    hits = warns(data, NO_SHEET)
    assert len(hits) == 1
    assert "1 'Thay máy nén khí giả'" in hits[0] and "Sheet chưa dùng: 'Thua'." in hits[0]
    assert "Sửa ô TT" not in hits[0]

    out, text = _word(tmp_path, p)
    for phrase in MGMT_PHRASES:
        assert phrase not in text[:text.index("Kết luận và kiến nghị")]
    assert NEW_LEAD in text and f"{NEED_SHEET} 2" in text
    assert "Chi phí đầu tư thực hiện giải pháp ước tính khoảng" in text
    assert "thời gian hoàn vốn giản đơn" in text
    assert vn_num(10000.0, 1) in tables_by_solution(out)[2]


# nhóm I có đoạn dẫn chung ở mục Kiến nghị (GROUP_INTRO) nên chỉ soát phần trước đó
@pytest.mark.parametrize("group", [1, 2, 3])
def test_tc61_detail_section_clean_in_every_group(tmp_path, group):
    p = make_gp(tmp_path / "g.xlsx", [sol(1, "Thay máy nén giả", group=group)])
    text = _word(tmp_path, p)[1]
    detail = text[:text.index("Kết luận và kiến nghị")]
    assert f"{NEED_SHEET} 2" in detail
    for phrase in MGMT_PHRASES:
        assert phrase not in detail


@pytest.mark.parametrize("invest,payback,want", [
    (500.0, None, "Chi phí đầu tư thực hiện giải pháp ước tính khoảng 500"),
    (None, 30.0, "Thời gian hoàn vốn giản đơn"),
    (None, None, None),
])
def test_tc61_cost_sentence_drops_missing_parts(tmp_path, invest, payback, want):
    s = sol(1, "Lắp biến tần giả", invest=invest, save_cost=None, payback_months=payback,
            group=2)
    text = _word(tmp_path, make_gp(tmp_path / "g.xlsx", [s]))[1]
    assert ("ước tính khoảng" in text) == (invest is not None)
    assert ("hoàn vốn giản đơn" in text) == (payback is not None)
    if want:
        assert want in text
    for phrase in MGMT_PHRASES:
        assert phrase not in text[:text.index("Kết luận và kiến nghị")]


def test_tc61_one_grouped_warning_and_unused_limit(tmp_path):
    a, b = sol(4, "Thay lò hơi giả"), sol(5, "Thay chiller giả")
    sheets = {f"T{i}": dict(invest=9000.0 + i, saving=8000.0 + i) for i in range(1, 7)}
    sheets["An"] = dict(invest=7000.0, saving=6000.0)
    p = make_gp(tmp_path / "g.xlsx", [a, b], sheets=sheets)
    edit(p, lambda wb: setattr(wb["An"], "sheet_state", "hidden"))
    hits = warns(load_gp(p), NO_SHEET)
    assert len(hits) == 1
    assert "4 'Thay lò hơi giả', 5 'Thay chiller giả'" in hits[0]
    unused = hits[0].split("Sheet chưa dùng: ")[1]
    assert unused == "'T1', 'T2', 'T3', 'T4', 'T5'."


def test_tc61_no_unused_clause_without_spare_sheet(tmp_path):
    hits = warns(load_gp(make_gp(tmp_path / "g.xlsx", [sol(1, "Thay bơm giả")])), NO_SHEET)
    assert len(hits) == 1 and "Sheet chưa dùng" not in hits[0]


@pytest.mark.parametrize("name", [
    "Tăng cường QUẢN LÝ năng lượng giả", "Đào tạo công nhân giả",
    "Nâng cao nhận thức giả", "Bảo dưỡng máy nén giả", "Tắt đèn khi không dùng giả",
    unicodedata.normalize("NFD", "Đào tạo vận hành giả"),
])
def test_tc62_management_solution_unchanged(tmp_path, name):
    p = make_gp(tmp_path / "g.xlsx", [sol(1, name)])
    data = load_gp(p)
    assert data.solutions[0].is_management and not warns(data, NO_SHEET)
    text = _word(tmp_path, p)[1]
    for phrase in MGMT_PHRASES:
        assert phrase in text
    assert NEW_LEAD not in text and NEED_SHEET not in text


def test_tc62_library_only_solution_unchanged(tmp_path):
    out = str(tmp_path / "lib.docx")
    generate_gp(None, out, selection=[{"src": "library", "id": "khi-nen-08---bt-cho-1-mnk"}])
    text = "\n".join(paragraphs(out))
    assert "chưa có số liệu, bổ sung vào file Excel" in text
    assert NEW_LEAD not in text and NEED_SHEET not in text


def test_tc62_no_numbers_no_warning(tmp_path):
    s = sol(1, "Thay quạt giả", **{f: None for f in (
        "save_elec_kwh", "save_toe", "save_co2", "invest", "save_cost", "payback_months")})
    data = load_gp(make_gp(tmp_path / "g.xlsx", [s]))
    assert not warns(data, NO_SHEET)


def _catalog_bms_name() -> str:
    path = Path(__file__).resolve().parents[1] / "static" / "ktnl-template" / "gp_catalog.json"
    found = []

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("name"), str) and "BMS" in node["name"]:
                found.append(node["name"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(json.loads(path.read_text(encoding="utf-8")))
    assert found, "thư viện không còn giải pháp BMS"
    return found[0]


INVEST_NAMES = [
    _catalog_bms_name(),
    "Triển khai EMS để quản lý năng lượng giả",
    "Thay thế máy nén giả giảm chi phí bảo dưỡng",
]


def _assert_investment(tmp_path, path, count):
    out, text = _word(tmp_path, path)
    detail = text[:text.index("Kết luận và kiến nghị")]
    for no in range(2, count + 2):
        assert f"{NEED_SHEET} {no}" in detail
    assert detail.count(NEW_LEAD) == count
    for phrase in MGMT_PHRASES:
        assert phrase not in detail
    return out, detail


@pytest.mark.parametrize("name", INVEST_NAMES)
def test_tc61_investment_name_with_management_word(tmp_path, name):
    p = make_gp(tmp_path / "g.xlsx", [sol(1, name)])
    data = load_gp(p)
    assert data.solutions[0].sheet is None and not data.solutions[0].is_management
    hits = warns(data, NO_SHEET)
    assert len(hits) == 1 and f"1 '{name}'" in hits[0]
    out, detail = _assert_investment(tmp_path, p, 1)
    assert "Chi phí đầu tư thực hiện giải pháp ước tính khoảng" in detail
    assert vn_num(data.solutions[0].invest, 1) in tables_by_solution(out)[2]


def test_tc61_investment_names_share_one_warning(tmp_path):
    p = make_gp(tmp_path / "g.xlsx", [sol(i, n) for i, n in enumerate(INVEST_NAMES, 1)])
    hits = warns(load_gp(p), NO_SHEET)
    assert len(hits) == 1
    for i, name in enumerate(INVEST_NAMES, 1):
        assert f"{i} '{name}'" in hits[0]
    _assert_investment(tmp_path, p, len(INVEST_NAMES))


# mỗi tên có đúng một dấu hiệu đầu tư kèm một từ quản lý
@pytest.mark.parametrize("name", [
    "Ứng dụng bms trong quản lý giả", "Ứng dụng EMS trong quản lý giả",
    "Ứng dụng SCADA trong quản lý giả", "Xây dựng HỆ THỐNG QUẢN LÝ giả",
    "Phần mềm quản lý giả", "Lắp đặt đồng hồ để quản lý giả",
    "Thay thế van khi bảo dưỡng giả", "Đầu tư công cụ đào tạo giả",
    unicodedata.normalize("NFD", "Lắp đặt thiết bị quản lý giả"),
])
def test_tc61_each_investment_marker_overrides_management(tmp_path, name):
    data = load_gp(make_gp(tmp_path / "g.xlsx", [sol(1, name)]))
    assert not data.solutions[0].is_management
    assert len(warns(data, NO_SHEET)) == 1


@pytest.mark.parametrize("name", ["Quản lý hệ thống chiếu sáng giả", "Bảo dưỡng hệ thống giả"])
def test_tc62_near_marker_names_stay_management(tmp_path, name):
    data = load_gp(make_gp(tmp_path / "g.xlsx", [sol(1, name)]))
    assert data.solutions[0].is_management and not warns(data, NO_SHEET)


NEED_INVEST = "Bổ sung chi phí đầu tư của giải pháp số"


@pytest.mark.parametrize("invest,payback,box", [
    (None, None, True), (500.0, None, False), (None, 30.0, False), (500.0, 30.0, False),
])
def test_tc61_placeholder_only_when_both_missing(tmp_path, invest, payback, box):
    s = sol(1, "Lắp biến tần giả", invest=invest, save_cost=None, payback_months=payback)
    text = _word(tmp_path, make_gp(tmp_path / "g.xlsx", [s]))[1]
    assert (f"[{NEED_INVEST} 2]" in text) == box
    assert f"{NEED_SHEET} 2" in text


def test_tc62_management_missing_cost_has_no_placeholder(tmp_path):
    s = sol(1, "Đào tạo công nhân giả", invest=None, save_cost=None, payback_months=None)
    text = _word(tmp_path, make_gp(tmp_path / "g.xlsx", [s]))[1]
    assert NEED_INVEST not in text
    assert "nguồn lực sẵn có" in text


def test_tc63_auto_number_unmatched_asks_to_fix_tt(tmp_path):
    a, b = sol(1, "Thay đèn giả"), _err(sol(2, "Thay motor giả"))
    p = make_gp(tmp_path / "g.xlsx", [a, b], sheets={
        "1-A": sheet_for(a, "A"), "2-X": dict(invest=5555.0, saving=4444.0)})
    hits = warns(load_gp(p), NO_SHEET)
    assert len(hits) == 1
    assert "2 'Thay motor giả'" in hits[0] and "1 'Thay đèn giả'" not in hits[0]
    assert "Sửa ô TT bị lỗi rồi tạo lại." in hits[0] and "Sheet chưa dùng: '2-X'." in hits[0]


def test_tc63_auto_number_matched_by_data_has_no_warning(tmp_path):
    a, b = sol(1, "Thay đèn giả"), _err(sol(2, "Thay motor giả"))
    p = make_gp(tmp_path / "g.xlsx", [a, b], sheets={
        "1-A": sheet_for(a, "A"), "2-X": sheet_for(b, "B")})
    data = load_gp(p)
    assert [s.sheet for s in data.solutions] == ["1-A", "2-X"]
    assert not warns(data, NO_SHEET)


def test_tc64_template_has_no_new_wording(tmp_path):
    g = str(tmp_path / "g.xlsx")
    write_gp_template(g)
    assert load_gp(g).warnings == []
    text = _word(tmp_path, g)[1]
    assert NEW_LEAD not in text and NEED_SHEET not in text
