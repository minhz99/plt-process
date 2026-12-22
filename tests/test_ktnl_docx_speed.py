"""Nghiệm thu tối ưu DocBuilder.table: đầu ra phải giống hệt bản cũ (TC3-TC8)."""
from __future__ import annotations

import copy

import pytest
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn
from docx.parts.document import DocumentPart
from docx.shared import Emu
from docx.table import Table, _Cell
from lxml import etree

import modules.ktnl.docx_kit as dk
from modules.ktnl.docx_kit import (
    BASE_DOCX, C, DocBuilder, TableSpec, _ALIGN, _repeat_header, _no_split,
    _cell_margins, _set_cell_text, _set_grid, _shade, _table_fixed_width,
    group_row,
)


# ───────── bản tham chiếu: thân DocBuilder.table cũ (origin/main) ─────────
def _ref_table(self, spec, *, caption=True, header_shade=True):
    ncols = spec.grid_cols()
    nrows = len(spec.header) + len(spec.rows)
    if ncols == 0 or nrows == 0:
        return None
    want_landscape = (ncols >= dk.WIDE_TABLE_COLS) if spec.landscape is None \
        else bool(spec.landscape)
    opened = False
    if want_landscape and not self._landscape:
        self.begin_landscape()
        opened = True
    if caption and spec.caption:
        self.table_caption(spec.caption)
    t = self.doc.add_table(rows=nrows, cols=ncols)
    try:
        t.style = dk.S_TABLE
    except KeyError:
        pass
    from docx.enum.table import WD_TABLE_ALIGNMENT
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    page_width = self.content_width_dxa
    _table_fixed_width(t, page_width)
    weights = list(spec.widths) if spec.widths else [1.0] * ncols
    weights = (weights + [1.0] * ncols)[:ncols]
    total_w = float(sum(weights)) or 1.0
    col_dxa = [max(560, int(page_width * w / total_w)) for w in weights]
    _set_grid(t, col_dxa)
    size_pt = dk.CELL_FONT_PT
    taken = [[False] * ncols for _ in range(nrows)]
    all_rows = [(r, True) for r in spec.header] + [(r, False) for r in spec.rows]
    for ri, (row_cells, is_head) in enumerate(all_rows):
        ci = 0
        for raw in row_cells:
            c = C.of(raw)
            while ci < ncols and taken[ri][ci]:
                ci += 1
            if ci >= ncols:
                break
            cs = max(1, min(c.cs, ncols - ci))
            rs = max(1, min(c.rs, nrows - ri))
            cell = t.cell(ri, ci)
            if cs > 1 or rs > 1:
                cell = cell.merge(t.cell(ri + rs - 1, ci + cs - 1))
            for rr in range(ri, ri + rs):
                for cc in range(ci, ci + cs):
                    taken[rr][cc] = True
            _set_cell_text(cell, c.t, bold=c.bold or is_head, italic=c.italic,
                           align=_ALIGN[c.align], size_pt=size_pt)
            sh = c.shade or (dk.HEADER_SHADE if is_head else None)
            if sh and (header_shade or not is_head):
                _shade(cell, sh)
            ci += cs
    for ri in range(len(spec.header)):
        _repeat_header(t.rows[ri])
    for row in t.rows:
        _no_split(row)
    if self._landscape:                       # 1.7.0: hàng dữ liệu trang ngang cao 0,85 cm
        for ri in range(len(spec.header), nrows):
            dk._min_height(t.rows[ri], 482)
    _cell_margins(t)
    for ci, dxa in enumerate(col_dxa):
        width = Emu(int(dxa * 635))
        for ri in range(nrows):
            try:
                t.cell(ri, ci).width = width
            except IndexError:
                break
    if opened:
        self.end_landscape()
    return t


def _c14n(b):
    return etree.tostring(b.doc.element.body, method="c14n")


def _specs():
    return {
        "a_1x1": (TableSpec(rows=[["x"]], caption="a"), {}),
        "b_2tier": (TableSpec(header=[[C("A", rs=2), C("B", cs=2)], [C("b1"), C("b2")]],
                              rows=[["1", "2", "3"], group_row("Nhóm", 3)], caption="t"), {}),
        "c_group": (TableSpec(header=[["a", "b", "c"]],
                              rows=[group_row("G", 3), ["1", "2", "3"]], caption="c"), {}),
        "d_rs_cs": (TableSpec(header=[[C("H", rs=2, cs=2), C("I")], [C("J")]],
                              rows=[["1", "2", "3"], [C("m", rs=2, cs=2), "x"], ["y"]],
                              ncols=3, caption="d"), {}),
        "e_clamp": (TableSpec(header=[[C("A", cs=9, rs=9)]],
                              rows=[["1", "2"], ["3", C("z", cs=5)]], ncols=3, caption="e"), {}),
        "f_overflow": (TableSpec(rows=[["1", "2", "3", "4", "5"], ["a", "b"]],
                                 ncols=3, caption="f"), {}),
        "g_text": (TableSpec(rows=[["l1\nl2\nl3", "", None], [C("b\nc", bold=True, italic=True,
                                                               align="left"), "x", C("r", align="right")]],
                             caption="g"), {}),
        "h_shade": (TableSpec(header=[["a", C("b", shade="FFCC00")]],
                              rows=[[C("c", shade="00FF00"), "d"]], caption="h"),
                    {"header_shade": False}),
        "h2_shade": (TableSpec(header=[["a", C("b", shade="FFCC00")]],
                               rows=[[C("c", shade="00FF00"), "d"]], caption="h"), {}),
        "i_wide": (TableSpec(header=[[C(f"h{i}") for i in range(12)]],
                             rows=[[str(i) for i in range(12)]],
                             widths=[1, 2, 3] * 4, caption="i"), {}),
        "j_nocap": (TableSpec(header=[["a", "b"]], rows=[["1", "2"]], caption="j"),
                    {"caption": False}),
    }


@pytest.mark.parametrize("name", list(_specs()))
def test_tc3_table_equals_reference(name):
    spec, kw = _specs()[name]
    new = DocBuilder(1, BASE_DOCX)
    new.table(copy.deepcopy(spec), **kw)
    old = DocBuilder(1, BASE_DOCX)
    _ref_table(old, copy.deepcopy(spec), **kw)
    assert _c14n(new) == _c14n(old)
    assert new.doc.element.body.findall(qn("w:tbl")), "phải có bảng"


def test_tc3_wide_is_landscape_and_empty_returns_none():
    spec, _ = _specs()["i_wide"]
    b = DocBuilder(1, BASE_DOCX)
    b.table(spec)
    assert b.doc.element.body.findall(".//" + qn("w:pgSz"))
    assert DocBuilder(1, BASE_DOCX).table(TableSpec()) is None


# ───────── TC4 ─────────
@pytest.mark.parametrize("name", ["b_2tier", "d_rs_cs"])
def test_tc4_no_table_cell_and_few_cells_rebuilds(monkeypatch, name):
    spec, _ = _specs()[name]
    ref = DocBuilder(1, BASE_DOCX)
    _ref_table(ref, copy.deepcopy(spec))
    expected = _c14n(ref)

    def boom(self, r, c):
        raise AssertionError("Table.cell không được gọi")
    monkeypatch.setattr(Table, "cell", boom)
    counts = {"cells": 0, "merge": 0}
    orig = Table._cells.fget
    orig_merge = _Cell.merge

    def cells(self):
        counts["cells"] += 1
        return orig(self)

    def merge(self, other):
        counts["merge"] += 1
        return orig_merge(self, other)
    monkeypatch.setattr(Table, "_cells", property(cells))
    monkeypatch.setattr(_Cell, "merge", merge)
    b = DocBuilder(1, BASE_DOCX)
    b.table(copy.deepcopy(spec))
    assert counts["merge"] >= 1
    assert counts["cells"] <= counts["merge"] + 2
    assert _c14n(b) == expected


# ───────── TC5 ─────────
def test_tc5_style_lookup_cached(monkeypatch):
    calls = []
    orig = DocumentPart.get_style_id

    def spy(self, style_or_name, style_type):
        calls.append((style_or_name, style_type))
        return orig(self, style_or_name, style_type)
    monkeypatch.setattr(DocumentPart, "get_style_id", spy)
    b = DocBuilder(1, BASE_DOCX)
    n_cells = 0
    for _ in range(3):
        b.table(TableSpec(header=[["a", "b", "c"]], rows=[["1", "2", "3"]] * 6, caption="x"))
        n_cells += 21
    for _ in range(10):
        b.para("x")
    assert n_cells >= 50
    para_calls = [n for n, ty in calls if ty == WD_STYLE_TYPE.PARAGRAPH]
    assert para_calls.count(dk.S_CELL) == 1
    assert para_calls.count(dk.S_BODY) == 1


# ───────── TC6 ─────────
def _old_para_xml(name):
    b = DocBuilder(1, BASE_DOCX)
    p = b.doc.add_paragraph()
    p.style = name
    return p._p


def _p_style_names():
    return ["Normal"]


@pytest.mark.parametrize("name", ["Normal"])
def test_tc6_default_style_no_pstyle(name):
    b = DocBuilder(1, BASE_DOCX)
    for _ in range(2):          # lần 2: cache trả None vẫn đúng
        b.para("x", style=name)
    ps = b.doc.element.body.findall(qn("w:p"))[-2:]
    for p in ps:
        assert p.find(qn("w:pPr") + "/" + qn("w:pStyle")) is None
    ref = _old_para_xml(name)
    assert ref.find(qn("w:pPr")) is None or ref.find(qn("w:pPr") + "/" + qn("w:pStyle")) is None


def test_tc6_default_style_name_from_styles_xml():
    b = DocBuilder(1, BASE_DOCX)
    default = [s for s in b.doc.styles if s.type == WD_STYLE_TYPE.PARAGRAPH
               and s.element.get(qn("w:default")) in ("1", "true")]
    assert default, "base.docx phải có style đoạn mặc định"
    name = default[0].name
    for _ in range(2):
        b.para("x", style=name)
    for p in b.doc.element.body.findall(qn("w:p"))[-2:]:
        assert p.find(qn("w:pPr") + "/" + qn("w:pStyle")) is None


def test_tc6_para_xml_equals_old_way():
    b = DocBuilder(1, BASE_DOCX)
    b.para("x", style="Normal")
    new_p = b.doc.element.body.findall(qn("w:p"))[-1]
    b2 = DocBuilder(1, BASE_DOCX)
    p = b2.doc.add_paragraph()
    p.style = "Normal"
    p.add_run("x")
    assert new_p.find(qn("w:pPr") + "/" + qn("w:pStyle")) is None
    assert p._p.find(qn("w:pPr") + "/" + qn("w:pStyle")) is None


# ───────── TC7 ─────────
def _pstyle(p):
    el = p.find(qn("w:pPr") + "/" + qn("w:pStyle"))
    return None if el is None else el.get(qn("w:val"))


def test_tc7a_missing_style_falls_back_to_normal():
    b = DocBuilder(1, BASE_DOCX)
    b.para("x", style="KhongTonTai")
    b.para("y", style="KhongTonTai")      # lần hai qua cache
    new = b.doc.element.body.findall(qn("w:p"))[-2:]
    b2 = DocBuilder(1, BASE_DOCX)
    p = b2.doc.add_paragraph()
    try:
        p.style = "KhongTonTai"
    except KeyError:
        p.style = "Normal"
    for q in new:
        assert _pstyle(q) == _pstyle(p._p) is None


def test_tc7b_set_cell_text_missing_style_old_signature():
    b = DocBuilder(1, BASE_DOCX)
    t = b.doc.add_table(rows=1, cols=1)
    cell = t.cell(0, 0)
    _set_cell_text(cell, "x", style="KhongTonTai")
    assert _pstyle(cell.paragraphs[0]._p) is None
    assert cell.text == "x"


def test_tc7c_figure_box_missing_style_skipped(monkeypatch):
    monkeypatch.setattr(dk, "S_CELL_IMG", "KhongTonTai")
    b = DocBuilder(1, BASE_DOCX)
    cell = b._figure_box()
    assert _pstyle(cell.paragraphs[0]._p) is None


def test_tc7c_figure_box_existing_style_applied():
    b = DocBuilder(1, BASE_DOCX)
    cell = b._figure_box()
    sid = b.doc.part.get_style_id(dk.S_CELL_IMG, WD_STYLE_TYPE.PARAGRAPH)
    assert _pstyle(cell.paragraphs[0]._p) == sid


def test_tc7d_character_style_raises_valueerror_every_time():
    b = DocBuilder(1, BASE_DOCX)
    names = [s.name for s in b.doc.styles if s.type == WD_STYLE_TYPE.CHARACTER]
    assert "Default Paragraph Font" in names
    for _ in range(2):
        with pytest.raises(ValueError):
            b.para("x", style="Default Paragraph Font")
    assert "Default Paragraph Font" not in b._pstyle_cache
    for _ in range(2):
        with pytest.raises(ValueError):
            b._set_pstyle(b.doc.add_paragraph(), "Default Paragraph Font", "Normal")


def test_tc7_missing_fallback_also_missing_raises_keyerror(monkeypatch):
    b = DocBuilder(1, BASE_DOCX)
    with pytest.raises(KeyError):
        b._set_pstyle(b.doc.add_paragraph(), "KhongTonTai", "CungKhongTonTai")


# ───────── TC8 ─────────
@pytest.mark.parametrize("text,kw", [
    ("x", {}), ("a\nb", {"bold": True, "italic": True}), ("", {"size_pt": 9}),
    ("r", {"align": _ALIGN["right"]}),
])
def test_tc8_set_cell_text_old_signature_equals_new_style_id(text, kw):
    b = DocBuilder(1, BASE_DOCX)
    t = b.doc.add_table(rows=1, cols=2)
    _set_cell_text(t.cell(0, 0), text, **kw)
    _set_cell_text(t.cell(0, 1), text, style_id=b._pstyle_id(dk.S_CELL), **kw)
    c0 = etree.tostring(t.cell(0, 0)._tc, method="c14n")
    c1 = etree.tostring(t.cell(0, 1)._tc, method="c14n")
    assert c0 == c1
    assert _pstyle(t.cell(0, 0).paragraphs[0]._p) is not None
