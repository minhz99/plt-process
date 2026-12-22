"""Phần GP TKNL mặc định là chương 7: bỏ ô "Số chương", API vẫn nhận `chapter`. Số liệu giả."""
from __future__ import annotations

import io
import re

import pytest
from docx import Document

from modules.ktnl.xlsx_template import write_gp_template
from tests.test_ktnl_draft_ui import HTML, JS, needs_node, run
from tests.test_ktnl_gp_layouts import doc_xml, make_client, post, read


@pytest.fixture(scope="module")
def book(tmp_path_factory):
    path = tmp_path_factory.mktemp("ch") / "g.xlsx"
    write_gp_template(str(path))
    return read(path)


def call(ep, book, **form):
    base = {"kind": "gp"} if ep == "draft" else {"with_excel": "0", "photo_slots": "1"}
    return post(make_client(), ep, {"file": (book, "g.xlsx")}, {**base, **form})


def numbering(data):
    """(đề mục cấp 2 của chương giải pháp, chương của caption Hình, Bảng, dãy SEQ)."""
    paras = Document(io.BytesIO(data)).paragraphs
    heads = [m.group(1) for p in paras if p.style.name == "Heading 2"
             for m in [re.match(r"(\d+\.\d+)\.", p.text)] if m and not p.text.startswith("1.")]
    caps = {kind: {m.group(1) for p in paras for m in [re.match(kind + r" (\d+)\.\d+\.", p.text)] if m}
            for kind in ("Hình", "Bảng")}
    seq = set(re.findall(r"SEQ (\S+?)\.", doc_xml(data).decode("utf-8")))
    return heads, caps, seq


@pytest.mark.parametrize("form,ch", [({}, "7"), ({"chapter": ""}, "7"), ({"chapter": "7"}, "7"),
                                     ({"chapter": "1"}, "1"), ({"chapter": "5"}, "5"),
                                     ({"chapter": "20"}, "20")],
                         ids=["khong-gui", "rong", "7", "bien-duoi", "5", "bien-tren"])
def test_generate_numbering(book, form, ch):
    r = call("generate-gp", book, **form)
    assert r.status_code == 200, r.data[:300]
    heads, caps, seq = numbering(r.data)
    if ch != "1":
        assert heads == [f"{ch}.1", f"{ch}.2", f"{ch}.3"]
        assert caps["Hình"] == {ch} and caps["Bảng"] == {"1", ch}   # Bảng 1.x: tóm tắt chương 1
        assert seq == {f"Hình_{ch}", f"Bảng_1", f"Bảng_{ch}"}
    else:
        assert {"1.1", "1.2", "1.3"} <= {m for p in Document(io.BytesIO(r.data)).paragraphs
                                         for m in re.findall(r"^(1\.\d)\.", p.text)}
        assert caps["Hình"] == {"1"}


def test_draft_without_chapter_equals_chapter_7(book):
    default, seven = call("draft", book), call("draft", book, chapter="7")
    assert default.status_code == 200, default.data[:300]
    assert default.get_json()["sections"]
    assert default.get_json() == seven.get_json()


@pytest.mark.parametrize("ep", ["generate-gp", "draft"])
@pytest.mark.parametrize("bad", ["0", "21", "-1", "abc", "7.5"])
def test_invalid_chapter_rejected(book, ep, bad):
    r = call(ep, book, chapter=bad)
    assert r.status_code == 400, r.data[:300]
    assert "Số chương giải pháp" in r.get_json()["error"]


def test_ui_has_no_chapter_input():
    html, js = HTML.read_text(encoding="utf-8"), JS.read_text(encoding="utf-8")
    assert "ktnl_chapter_gp" not in html and "ktnl_chapter_gp" not in js
    assert "Số chương" not in html
    assert not re.search(r"""append\(\s*['"]chapter['"]""", js)


@needs_node
def test_js_gp_form_does_not_send_chapter():
    out = run("ktnlFiles.gp = {name: 'g.xlsx', size: 1, lastModified: 2};"
              "const r = ktnlFormData('gp');"
              "return {error: r.error || null, keys: r.fd.parts.map(p => p[0])};")
    assert out["error"] is None
    assert "file" in out["keys"] and "with_excel" in out["keys"]
    assert "chapter" not in out["keys"]
