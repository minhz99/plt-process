"""Nghiệm thu định dạng Word KTNL (TC13, TC14)."""
from __future__ import annotations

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
        p.text.strip().startswith("Hình ")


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
