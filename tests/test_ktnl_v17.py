"""Nghiệm thu KTNL 1.7.0, định dạng Word, biểu đồ và phần DLNL (hai vòng)."""
from __future__ import annotations

import io
import re
import zipfile

import matplotlib
import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt

matplotlib.use("Agg")

from modules.ktnl import charts, word_post  # noqa: E402
from modules.ktnl.calc import regress  # noqa: E402
from modules.ktnl.docx_kit import BASE_DOCX, C, DocBuilder, TableSpec  # noqa: E402
from modules.ktnl.xlsx_template import write_dlnl_template  # noqa: E402
from tests.test_ktnl_gp_layouts import make_client, post  # noqa: E402

UNDER = "Đoạn văn dưới bảng"
GREY = "#bfbfbf"


def _narrow():
    return TableSpec(header=[["a", "b"]], rows=[["1", "2"]], caption="hẹp")


def _wide():
    return TableSpec(header=[[C(f"h{i}") for i in range(12)]],
                     rows=[[str(i) for i in range(12)], [str(i) for i in range(12)]],
                     caption="rộng")


def _sections(b):
    """(hướng, pgMar) của mọi sectPr gắn trong đoạn văn, theo thứ tự."""
    out = []
    for s in b.doc.element.body.findall(f"{qn('w:p')}/{qn('w:pPr')}/{qn('w:sectPr')}"):
        orient = s.find(qn("w:pgSz")).get(qn("w:orient"), "portrait")
        out.append((orient, s.find(qn("w:pgMar"))))
    return out


# ══════════════════════ Word ══════════════════════

def test_landscape_header_and_portrait_unchanged():
    b = DocBuilder(1, BASE_DOCX)
    b.table(_wide())
    (o1, m1), (o2, m2) = _sections(b)
    assert (o1, m1.get(qn("w:header")), m1.get(qn("w:top"))) == ("portrait", "864", "864")
    assert (o2, m2.get(qn("w:header")), m2.get(qn("w:top"))) == ("landscape", "1298", "1644")


def test_base_styles_under_table_and_headings():
    doc = Document(BASE_DOCX)
    st = doc.styles[UNDER]
    assert st.paragraph_format.space_before == Pt(6)
    assert st.base_style.name == "Đoạn văn"
    spacing = st.element.pPr.find(qn("w:spacing"))
    assert spacing.get(qn("w:beforeLines")) is None
    assert spacing.get(qn("w:beforeAutospacing")) is None
    for level in (1, 2, 3):
        assert doc.styles[f"heading {level}"].paragraph_format.keep_with_next is True


@pytest.mark.parametrize("write", ["para", "remark", "note"])
@pytest.mark.parametrize("wide", [False, True])
def test_only_first_paragraph_after_table(write, wide):
    b = DocBuilder(1, BASE_DOCX)
    assert b.para("trước bảng").style.name != UNDER
    b.table(_wide() if wide else _narrow())
    b.para("")                                    # đoạn trống không làm mất trạng thái
    assert getattr(b, write)("đoạn một").style.name == UNDER
    assert getattr(b, write)("đoạn hai").style.name != UNDER


@pytest.mark.parametrize("between", [
    lambda b: b.heading("Mục", 2), lambda b: b.figure([], "h"),
    lambda b: b.page_break(), lambda b: b.table_caption("c")])
def test_other_blocks_reset_under_table(between):
    b = DocBuilder(1, BASE_DOCX)
    b.table(_narrow())
    between(b)
    assert b.para("chữ").style.name != UNDER


def test_headings_keep_with_next():
    b = DocBuilder(1, BASE_DOCX)
    for level in (1, 2, 3):
        assert b.heading("x", level).paragraph_format.keep_with_next is True
    assert b.subhead("a. x").paragraph_format.keep_with_next is True


def test_landscape_row_height():
    for spec, expect in ((_wide(), "482"), (_narrow(), None)):
        t = (b := DocBuilder(1, BASE_DOCX)).table(spec)
        assert b is not None
        for i, row in enumerate(t.rows):
            h = row._tr.find(f"{qn('w:trPr')}/{qn('w:trHeight')}")
            if i < len(spec.header) or expect is None:
                assert h is None
            else:
                assert (h.get(qn("w:val")), h.get(qn("w:hRule"))) == (expect, "atLeast")


@pytest.mark.parametrize("between", [
    lambda b: None, lambda b: b.para(""), lambda b: b.page_break()])
def test_two_wide_tables_no_blank_portrait_section(between):
    b = DocBuilder(1, BASE_DOCX)
    b.table(_wide())
    between(b)
    b.table(_wide())
    assert [o for o, _m in _sections(b)] == ["portrait", "landscape"]
    body = [e for e in b.doc.element.body.iterchildren() if e.tag != qn("w:sectPr")]
    assert not any(x.tag == y.tag == qn("w:tbl") for x, y in zip(body, body[1:]))


@pytest.mark.parametrize("between", [
    lambda b: b.para("có chữ thật"), lambda b: b.figure([], "h"), lambda b: b.table(_narrow())])
def test_real_content_keeps_portrait_section(between):
    b = DocBuilder(1, BASE_DOCX)
    b.table(_wide())
    between(b)
    b.table(_wide())
    assert [o for o, _m in _sections(b)] == ["portrait", "landscape", "portrait", "landscape"]


# ══════════════════════ biểu đồ ══════════════════════

@pytest.fixture()
def figs(monkeypatch):
    caught = []
    orig = charts._save

    def spy(fig, outdir, name, **kw):
        caught.append(fig)
        return orig(fig, outdir, name, **kw)

    monkeypatch.setattr(charts, "_save", spy)
    return caught


def _hex(c):
    return matplotlib.colors.to_hex(c)


def test_chart_borders_light_grey(tmp_path, figs):
    d = str(tmp_path)
    charts.bars_by_period(d, "a", ["x", "y"], [1, 2])
    charts.bars_by_month(d, "b", [("x", list(range(12)))])
    charts.lines_by_month(d, "c", [("x", list(range(12)))])
    charts.bar_and_line(d, "d", ["x", "y"], [1, 2], [3, 4])
    charts.pie_share(d, "e", ["a", "b"], [1, 3])
    charts.scatter_baseline(d, "f", regress([1, 2, 3], [2, 4, 7], "T"))
    assert len(figs) == 6
    for fig in figs:
        assert _hex(fig.patch.get_edgecolor()) == GREY
        for ax in fig.axes:
            for p in ax.patches:
                assert type(p).__name__ != "Shadow"
                assert _hex(p.get_edgecolor()) == GREY
            if ax.axison and not any(type(p).__name__ == "Wedge" for p in ax.patches):
                assert {_hex(s.get_edgecolor()) for s in ax.spines.values()} == {GREY}


@pytest.fixture()
def pie_texts(monkeypatch):
    """Khung mọi chữ của ảnh tròn nhiều kỳ, đo ngay lúc lưu."""
    from matplotlib.figure import Figure
    seen = []
    orig = Figure.savefig

    def spy(fig, *a, **kw):
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        texts = [t for ax in fig.axes for t in ax.texts] + [ax.title for ax in fig.axes]
        seen.append((fig.bbox, [(t.get_text(), t.get_window_extent(r)) for t in texts
                                if t.get_text()],
                     [ax.get_window_extent(r) for ax in fig.axes]))
        return orig(fig, *a, **kw)

    monkeypatch.setattr(Figure, "savefig", spy)
    return seen


SHARES = [[95, 2, 3], [2, 95, 3], [3, 2, 95], [0.5, 0.5, 99], [5, 90, 5],
          [1, 1, 98], [50, 0.7, 49.3], [33, 63, 4]]


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_pie_labels_inside_image_and_same_size(tmp_path, pie_texts, n):
    for k in range(len(SHARES)):
        shares = [SHARES[(k + i) % len(SHARES)] for i in range(n)]
        charts.pies_by_period(str(tmp_path), "p", [f"Năm {2020 + i}" for i in range(n)],
                              shares, ["BT", "CD", "TD"])
        bbox, texts, axes = pie_texts[-1]
        for text, box in texts:
            assert box.x0 >= -0.5 and box.x1 <= bbox.width + 0.5, (shares, text)
            assert box.y0 >= -0.5 and box.y1 <= bbox.height + 0.5, (shares, text)
        assert max(a.width for a in axes) - min(a.width for a in axes) < 1


@pytest.mark.parametrize("lo,hi", [(900, 1100), (50_000, 51_000)])
def test_scatter_axes_follow_data(tmp_path, figs, lo, hi):
    xs = [lo + (hi - lo) * i / 5 for i in range(6)]
    ys = [3 * x + 10_000 + (i % 2) * (hi - lo) / 10 for i, x in enumerate(xs)]
    charts.scatter_baseline(str(tmp_path), "s", regress(xs, ys, "T"))
    ax = figs[0].axes[0]
    for (a0, a1), data in ((ax.get_xlim(), xs), (ax.get_ylim(), ys)):
        span = a1 - a0
        assert a0 > 0
        assert 0.04 <= (min(data) - a0) / span <= 0.16
        assert 0.04 <= (a1 - max(data)) / span <= 0.16


# ══════════════════════ phần DLNL ══════════════════════

@pytest.fixture(scope="module")
def dlnl_file(tmp_path_factory):
    p = tmp_path_factory.mktemp("v17") / "d.xlsx"
    write_dlnl_template(str(p))
    return p.read_bytes()


def _docx_of(res):
    assert res.status_code == 200, res.get_data(as_text=True)[:500]
    data = res.data
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if "word/document.xml" not in z.namelist():
            data = z.read(next(n for n in z.namelist() if n.endswith(".docx")))
    return Document(io.BytesIO(data))


@pytest.fixture()
def word_calls(monkeypatch):
    calls = []

    def fake(path, **_kw):
        calls.append(path)
        return {"ok": False, "message": "giả"}

    monkeypatch.setattr(word_post, "update_fields", fake)
    return calls


def test_defaults_when_form_only_sends_file(dlnl_file, word_calls):
    res = post(make_client(), "generate-dlnl", files={"file": (dlnl_file, "d.xlsx")})
    doc = _docx_of(res)
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Mức sử dụng năng lượng" in text and "suất tiêu hao" not in text.lower()
    assert "Bảng 3." in text and "Bảng 5." in text
    cells = [c.text for t in doc.tables for c in t.rows[0].cells]
    assert "Căn cứ pháp lý" in cells                      # có bảng biểu giá
    assert len(word_calls) == 1


@pytest.mark.parametrize("flag,n", [("0", 0), ("1", 1)])
def test_update_fields_flag(dlnl_file, word_calls, flag, n):
    res = post(make_client(), "generate-dlnl", files={"file": (dlnl_file, "d.xlsx")},
               form={"update_fields": flag})
    assert res.status_code == 200
    assert len(word_calls) == n


def test_word_failure_keeps_original(dlnl_file, monkeypatch):
    def boom(path, **_kw):
        with open(path, "wb") as f:
            f.write(b"hong")
        raise RuntimeError("Word lỗi")

    monkeypatch.setattr(word_post, "update_fields", boom)
    res = post(make_client(), "generate-dlnl", files={"file": (dlnl_file, "d.xlsx")})
    assert _docx_of(res).paragraphs


def test_price_and_baseline_cells_centered(dlnl_file, word_calls):
    doc = _docx_of(post(make_client(), "generate-dlnl",
                        files={"file": (dlnl_file, "d.xlsx")}))
    found = []
    for t in doc.tables:
        prev = t._tbl.getprevious()
        caption = "".join(x.text or "" for x in prev.iter(qn("w:t"))) if prev is not None else ""
        if not re.search(r"Biểu giá|giá trung bình|đường cơ sở", caption):
            continue
        found.append(caption)
        for row in t.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    assert p.alignment == WD_ALIGN_PARAGRAPH.CENTER, (caption, cell.text)
    assert len(found) >= 3, found
