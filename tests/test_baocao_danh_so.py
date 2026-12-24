"""Đánh số SEQ, id và số trang: TC4, TC6, TC20 (mức đơn vị)."""
from __future__ import annotations

from docx import Document
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn

from modules.baocao_ktnl import danh_so
from modules.ktnl.docx_kit import _el
from tests import baocao_mau as m


def _seq(p, name, cached, extra=""):
    for kind, text in (("begin", None), (None, f" SEQ {name} {extra}"), ("separate", None),
                       ("t", cached), ("end", None)):
        r = _el("w:r")
        if kind == "t":
            child = _el("w:t")
            child.text = text
        elif kind is None:
            child = _el("w:instrText")
            child.text = text
        else:
            child = _el("w:fldChar", fldCharType=kind)
        r.append(child)
        p._p.append(r)


def test_tc4_seq_theo_thu_tu_ca_trong_o_bang():
    doc = Document()
    _seq(doc.add_paragraph(), "Bảng_4.", "7")
    cell = doc.add_table(rows=1, cols=1).cell(0, 0)
    _seq(cell.paragraphs[0], "Bảng_4.", "7")
    _seq(doc.add_paragraph(), "Hình_4.", "9")
    _seq(doc.add_paragraph(), "Bảng_4.", "1")
    _seq(doc.add_paragraph(), "Bảng_5.", "5")
    _seq(doc.add_paragraph(), "Bảng_5.", "5", r"\c")
    danh_so.danh_so(doc)
    assert [(n, v) for n, v, _t in m.chu_thich(doc)] == [
        ("Bảng_4.", "1"), ("Bảng_4.", "2"), ("Hình_4.", "1"), ("Bảng_4.", "3"),
        ("Bảng_5.", "1"), ("Bảng_5.", "1")]


def test_tc6_sua_id_bookmark_trung_va_mo_coi():
    doc = Document()
    for _ in range(2):
        p = doc.add_paragraph("x")
        p._p.append(_el("w:bookmarkStart", id="1", name="trung"))
        p._p.append(_el("w:bookmarkEnd", id="1"))
    doc.add_paragraph()._p.append(_el("w:bookmarkStart", id="5", name="mo_coi"))
    doc.add_paragraph()._p.append(_el("w:bookmarkEnd", id="6"))
    danh_so.sua_id(doc)
    starts = list(doc.element.body.iter(qn("w:bookmarkStart")))
    ends = list(doc.element.body.iter(qn("w:bookmarkEnd")))
    assert len(starts) == len(ends) == 2
    assert len({s.get(qn("w:id")) for s in starts}) == 2
    assert len({s.get(qn("w:name")) for s in starts}) == 2


def test_tc20_phan_sau_khong_dat_lai_so_trang():
    doc = Document()
    for _ in range(4):
        doc.add_section(WD_SECTION.NEW_PAGE)
    danh_so.dat_phan_trang(doc, "Tiêu đề")
    sects = list(doc.element.body.iter(qn("w:sectPr")))
    nums = [s.find(qn("w:pgNumType")) for s in sects]
    assert nums[0] is None and nums[3] is None and nums[4] is None
    assert (nums[1].get(qn("w:fmt")), nums[1].get(qn("w:start"))) == ("lowerRoman", "1")
    assert (nums[2].get(qn("w:fmt")), nums[2].get(qn("w:start"))) == ("decimal", "1")
    assert not sects[0].findall(qn("w:headerReference"))
    assert not sects[0].findall(qn("w:footerReference"))
    for s in sects[2:]:
        assert not s.findall(qn("w:headerReference"))
