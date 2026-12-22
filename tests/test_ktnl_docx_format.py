"""Nghiệm thu định dạng Word KTNL (TC13, TC14)."""
from __future__ import annotations

import re

import pytest
from docx import Document
from docx.oxml.ns import qn

from modules.ktnl.docx_kit import BASE_DOCX, DocBuilder
from modules.ktnl.gen_dlnl import generate_dlnl
from modules.ktnl.gen_gp import generate_gp
from modules.ktnl.xlsx_template import write_dlnl_template, write_gp_template

SIDES = ("top", "left", "bottom", "right", "insideH", "insideV")


@pytest.fixture(scope="module")
def dlnl_doc(tmp_path_factory):
    d = tmp_path_factory.mktemp("fmt")
    src = str(d / "t.xlsx")
    write_dlnl_template(src)
    out = str(d / "o.docx")
    generate_dlnl(src, out, workdir=str(d / "w"))
    return Document(out)


@pytest.fixture(scope="module")
def gp_doc(tmp_path_factory):
    d = tmp_path_factory.mktemp("fmtgp")
    src = str(d / "g.xlsx")
    write_gp_template(src)
    out = str(d / "o.docx")
    generate_gp(src, out, photo_slots=1)
    return Document(out)


def _is_caption(p) -> bool:
    return (p.style is not None and p.style.name == "Danh mục hình") or \
        re.match(r"Hình \d+(\.\d+)*\.", p.text.strip()) is not None


def _check_captions(doc):
    body = doc.element.body
    n = 0
    for p in doc.paragraphs:
        if not _is_caption(p):
            continue
        prev = p._p.getprevious()
        assert prev is not None and prev.tag == qn("w:tbl"), p.text
        assert len(prev.findall(".//" + qn("w:tc"))) == 1, p.text
        assert len(prev.findall(qn("w:tr"))) == 1
        b = prev.find(qn("w:tblPr")).find(qn("w:tblBorders"))
        assert b is not None
        for s in SIDES:
            e = b.find(qn("w:" + s))
            assert e is not None and e.get(qn("w:val")) in ("nil", "none"), s
        jc = prev.find(qn("w:tblPr")).find(qn("w:jc"))
        assert jc is not None and jc.get(qn("w:val")) == "center"
        n += 1
    return n


# TC13
def test_tc13_note_runs_in_generated_doc(dlnl_doc):
    paras = [p for p in dlnl_doc.paragraphs if p.text.startswith("Nhận xét:")]
    assert paras
    for p in paras:
        r = p.runs
        assert r[0].text == "Nhận xét:"
        assert r[0].bold and r[0].italic and r[0].underline
        for x in r[1:]:
            assert x.italic is True
            assert x.underline is not True
            assert x.bold is not True


def test_tc13_note_empty_skipped_and_custom_label():
    b = DocBuilder(1, BASE_DOCX)
    assert b.note("") is None
    assert b.note("   ") is None
    p = b.note("abc", label="Ghi:")
    assert [r.text for r in p.runs] == ["Ghi:", " abc"]
    assert p.style.name == "Đoạn văn"


# TC14
def test_tc14_dlnl_captions(dlnl_doc):
    assert _check_captions(dlnl_doc) > 0


def test_tc14_gp_captions(gp_doc):
    assert _check_captions(gp_doc) > 0


def test_tc14_two_images_one_cell(tmp_path):
    from PIL import Image
    a, c = str(tmp_path / "a.png"), str(tmp_path / "c.png")
    Image.new("RGB", (40, 30), "red").save(a)
    Image.new("RGB", (40, 30), "blue").save(c)
    b = DocBuilder(1, BASE_DOCX)
    b.figure([a, c], "x")
    tbl = b.doc.element.body.findall(qn("w:tbl"))[-1]
    assert len(tbl.findall(".//" + qn("w:tc"))) == 1
    assert len(tbl.findall(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip")) == 2
    assert len(tbl.findall(".//" + qn("w:p"))) == 1
    assert _check_captions(b.doc) == 1


def test_tc14_no_image_placeholder_inside_cell():
    b = DocBuilder(1, BASE_DOCX)
    b.figure([], "thiếu ảnh")
    b.photo_slots(["một", "hai"])
    assert _check_captions(b.doc) == 3


# ---- Thứ tự w:tblPr (TC2-TC5) ----
from modules.ktnl import docx_kit  # noqa: E402
from modules.ktnl.docx_kit import (TBL_PR_ORDER, TableSpec, _borderless, _cell_margins,  # noqa: E402
                                   _el, _set_tbl_pr_child, _table_fixed_width)

_RANK = {qn(t): i for i, t in enumerate(TBL_PR_ORDER)}


def _check_tblpr(tbl):
    pr = tbl.find(qn("w:tblPr"))
    tags = [c.tag for c in pr]
    assert len(tags) == len(set(tags)), tags
    ranks = [_RANK[t] for t in tags if t in _RANK]
    assert ranks == sorted(ranks), [t.split("}")[1] for t in tags]
    return [t.split("}")[1] for t in tags]


def _all_tbls(doc):
    return doc.element.body.findall(".//" + qn("w:tbl"))


def test_tc2_dlnl_tblpr_order(dlnl_doc):
    tbls = _all_tbls(dlnl_doc)
    assert tbls
    for t in tbls:
        _check_tblpr(t)


def test_tc2_gp_tblpr_order(gp_doc):
    tbls = _all_tbls(gp_doc)
    assert tbls
    for t in tbls:
        _check_tblpr(t)


def test_tc3_figure_tblpr():
    b = DocBuilder(1, BASE_DOCX)
    b.figure([], "x")
    tbl = b.doc.element.body.findall(qn("w:tbl"))[-1]
    names = _check_tblpr(tbl)
    sub = [n for n in names if n in ("tblW", "jc", "tblBorders", "tblLayout")]
    assert sub == ["tblW", "jc", "tblBorders", "tblLayout"]
    if "tblLook" in names:
        assert names.index("tblLook") > names.index("tblLayout")


def test_tc3_table_tblpr():
    b = DocBuilder(1, BASE_DOCX)
    b.table(TableSpec(header=[["A", "B"]], rows=[["1", "2"]], caption="t"))
    tbl = b.doc.element.body.findall(qn("w:tbl"))[-1]
    names = _check_tblpr(tbl)
    seq = [n for n in ("tblStyle", "tblW", "jc", "tblLayout", "tblCellMar") if n in names]
    assert seq == [n for n in names if n in seq]
    assert {"tblW", "jc", "tblLayout", "tblCellMar"} <= set(names)
    if "tblLook" in names:
        assert names.index("tblLook") > names.index("tblCellMar")


def test_tc4_repeat_calls():
    b = DocBuilder(1, BASE_DOCX)
    b.figure([], "x")
    t_el = b.doc.element.body.findall(qn("w:tbl"))[-1]
    from docx.table import Table
    t = Table(t_el, b.doc._body)
    for _ in range(2):
        _borderless(t)
        _table_fixed_width(t, 5000)
        _cell_margins(t)
    names = _check_tblpr(t_el)
    for n in ("tblBorders", "tblW", "tblLayout", "tblCellMar"):
        assert names.count(n) == 1, n
    pr = t_el.find(qn("w:tblPr"))
    assert pr.find(qn("w:tblW")).get(qn("w:w")) == "5000"
    assert names.index("tblW") < names.index("jc") < names.index("tblBorders") \
        < names.index("tblLayout") < names.index("tblCellMar")
    if "tblLook" in names:
        assert names.index("tblLook") > names.index("tblCellMar")
    assert _check_captions(b.doc) == 1


def test_tc5_unknown_tag_rejected():
    b = DocBuilder(1, BASE_DOCX)
    b.figure([], "x")
    pr = b.doc.element.body.findall(qn("w:tbl"))[-1].find(qn("w:tblPr"))
    before = [c.tag for c in pr]
    with pytest.raises(ValueError):
        _set_tbl_pr_child(pr, _el("w:foo"))
    assert [c.tag for c in pr] == before


# ---- Thứ tự w:tcPr (TC1-TC5 của kế hoạch tcPr) ----
from modules.ktnl.docx_kit import (TC_PR_ORDER, C, _set_tc_pr_child, _shade,  # noqa: E402
                                   _vcenter, group_row)

_TC_RANK = {qn(t): i for i, t in enumerate(TC_PR_ORDER)}


def _names(tc_pr):
    return [c.tag.split("}")[1] for c in tc_pr]


def _check_tcpr(tc_pr):
    tags = [c.tag for c in tc_pr]
    assert all(t in _TC_RANK for t in tags), _names(tc_pr)
    assert len(tags) == len(set(tags)), _names(tc_pr)
    ranks = [_TC_RANK[t] for t in tags]
    assert ranks == sorted(ranks), _names(tc_pr)
    return _names(tc_pr)


def _check_doc_tcprs(doc):
    pairs = 0
    for pr in doc.element.body.findall(".//" + qn("w:tc") + "/" + qn("w:tcPr")):
        n = _check_tcpr(pr)
        if "shd" in n and "vAlign" in n:
            assert n.index("shd") < n.index("vAlign")
            pairs += 1
        if "shd" in n:
            for e in ("tcW", "gridSpan", "vMerge"):
                if e in n:
                    assert n.index(e) < n.index("shd")
    assert pairs > 0


def test_tcpr_tc1_dlnl_order(dlnl_doc):
    _check_doc_tcprs(dlnl_doc)


def test_tcpr_tc1_gp_order(gp_doc):
    _check_doc_tcprs(gp_doc)


def _build_tc2(header_shade=True):
    b = DocBuilder(1, BASE_DOCX)
    b.table(TableSpec(header=[[C("A", rs=2), C("B", cs=2)], [C("b1"), C("b2")]],
                      rows=[["1", "2", "3"], group_row("Nhóm", 3)], caption="t"),
            header_shade=header_shade)
    return b.doc.element.body.findall(qn("w:tbl"))[-1]


def _tcs_by_text(tbl):
    out = {}
    for tc in tbl.iter(qn("w:tc")):
        txt = "".join(t.text or "" for t in tc.iter(qn("w:t")))
        out.setdefault(txt, []).append(tc)
    return out


def test_tcpr_tc2_merge_and_shade_order():
    tbl = _build_tc2()
    for pr in tbl.iter(qn("w:tcPr")):
        _check_tcpr(pr)
    cells = _tcs_by_text(tbl)
    nb = _names(cells["B"][0].find(qn("w:tcPr")))
    assert nb.index("gridSpan") < nb.index("shd") < nb.index("vAlign")
    pa = cells["A"][0].find(qn("w:tcPr"))
    na = _names(pa)
    assert na.index("vMerge") < na.index("shd") < na.index("vAlign")
    assert pa.find(qn("w:vMerge")).get(qn("w:val")) == "restart"
    pg = cells["Nhóm"][0].find(qn("w:tcPr"))
    ng = _names(pg)
    assert pg.find(qn("w:shd")).get(qn("w:fill")) == "F2F2F2"
    assert ng.index("shd") < ng.index("vAlign")


def test_tcpr_tc3_display_preserved():
    tbl = _build_tc2()
    cells = _tcs_by_text(tbl)
    for txt in ("A", "B", "b1", "b2", "1", "2", "3", "Nhóm"):
        pr = cells[txt][0].find(qn("w:tcPr"))
        va = pr.findall(qn("w:vAlign"))
        assert len(va) == 1 and va[0].get(qn("w:val")) == "center", txt
    for txt in ("A", "B", "b1", "b2"):
        shd = cells[txt][0].find(qn("w:tcPr")).findall(qn("w:shd"))
        assert len(shd) == 1, txt
        assert shd[0].get(qn("w:val")) == "clear"
        assert shd[0].get(qn("w:color")) == "auto"
        assert shd[0].get(qn("w:fill")) == "D9D9D9"
    for txt in ("1", "2", "3"):
        assert cells[txt][0].find(qn("w:tcPr")).find(qn("w:shd")) is None, txt


def test_tcpr_tc3_no_header_shade():
    tbl = _build_tc2(header_shade=False)
    cells = _tcs_by_text(tbl)
    for txt in ("A", "B", "b1", "b2"):
        pr = cells[txt][0].find(qn("w:tcPr"))
        assert pr.find(qn("w:shd")) is None, txt
        va = pr.findall(qn("w:vAlign"))
        assert len(va) == 1 and va[0].get(qn("w:val")) == "center"


def test_tcpr_tc4_repeat_and_reverse_calls():
    from docx.shared import Emu
    b = DocBuilder(1, BASE_DOCX)
    t = b.doc.add_table(rows=1, cols=1)
    cell = t.cell(0, 0)
    cell.width = Emu(635 * 2000)
    _shade(cell, "FF0000")
    _vcenter(cell)
    _shade(cell, "00FF00")
    _vcenter(cell)
    pr = cell._tc.tcPr
    n = _check_tcpr(pr)
    assert n.count("shd") == 1 and n.count("vAlign") == 1
    assert pr.find(qn("w:shd")).get(qn("w:fill")) == "00FF00"
    assert n.index("shd") < n.index("vAlign")
    assert n[0] == "tcW"


def test_tcpr_tc5_unknown_tag_rejected():
    b = DocBuilder(1, BASE_DOCX)
    t = b.doc.add_table(rows=1, cols=1)
    cell = t.cell(0, 0)
    _shade(cell, "FF0000")
    _vcenter(cell)
    pr = cell._tc.tcPr
    before = [c.tag for c in pr]
    for tag in ("w:foo", "w:tblLayout"):
        with pytest.raises(ValueError):
            _set_tc_pr_child(pr, _el(tag))
        assert [c.tag for c in pr] == before
