"""Nghiệm thu KTNL 1.6.0, bước duyệt nội dung (TC14-TC21). Số liệu giả."""
from __future__ import annotations

import json
from urllib.parse import unquote

import matplotlib.figure
import pytest

from modules.ktnl import charts, review
from modules.ktnl.gen_gp import draft_gp, generate_gp
from modules.ktnl.xlsx_template import write_dlnl_template, write_gp_template
from tests.test_ktnl_gp_layouts import (LIB_ID, doc_xml, make_client, make_gp, paragraphs, post,
                                        read, sol, zip_bytes)

NOTE = "Nhận xét: "


@pytest.fixture(scope="module")
def books(tmp_path_factory):
    d = tmp_path_factory.mktemp("rv")
    write_dlnl_template(str(d / "d.xlsx"))
    write_gp_template(str(d / "g.xlsx"))
    return {"dlnl": str(d / "d.xlsx"), "gp": str(d / "g.xlsx")}


def draft(kind, books, form=None, files=None):
    f = {"file": (read(books[kind]), "f.xlsx"), **(files or {})}
    r = post(make_client(), "draft", f, {"kind": kind, **(form or {})})
    assert r.status_code == 200, r.data[:300]
    return r.get_json()


def generate(kind, books, edits=None, form=None, files=None):
    data = {"with_excel": "0", **(form or {})}
    if edits is not None:
        data["edits"] = edits if isinstance(edits, str) else json.dumps(edits)
    f = {"file": (read(books[kind]), "f.xlsx"), **(files or {})}
    return post(make_client(), f"generate-{kind}", f, data)


def ok(response):
    assert response.status_code == 200, response.data[:300]
    return response


def header_warnings(response):
    return json.loads(unquote(response.headers["X-Ktnl-Edit-Warnings"]))


def by_id(d):
    return {s["id"]: s for s in d["sections"]}


def highlighted(docx_bytes):
    import io
    from docx import Document
    return [p.text for p in Document(io.BytesIO(docx_bytes)).paragraphs
            if any(r.font.highlight_color for r in p.runs)]


LIB_FORM = {"selection": json.dumps([{"src": "library", "id": LIB_ID}])}


# ══════════════════════ TC14: nháp khớp Word ══════════════════════

def test_tc14_dlnl_draft_matches_word(books):
    d = draft("dlnl", books)
    notes = [p[len(NOTE):] for p in paragraphs(ok(generate("dlnl", books)).data)
             if p.startswith(NOTE)]
    assert d["kind"] == "dlnl" and len(notes) >= 8
    assert [s["text"] for s in d["sections"]] == notes
    ids = [s["id"] for s in d["sections"]]
    assert len(ids) == len(set(ids)) and all(i.startswith("dlnl:") for i in ids)
    for s in d["sections"]:
        assert set(s) >= {"id", "group", "title", "text", "facts", "source", "sig"}
        assert s["facts"] and s["sig"]


def test_tc14_draft_does_not_draw(books, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("bản nháp không được vẽ biểu đồ")

    monkeypatch.setattr(charts.plt, "subplots", boom)
    monkeypatch.setattr(charts.plt, "figure", boom)
    monkeypatch.setattr(matplotlib.figure.Figure, "savefig", boom)
    assert draft("dlnl", books)["sections"]
    assert draft("gp", books)["sections"]


def _all_lines(section):
    return [x for x in section["text"].split("\n") if x and not x.startswith("[[")]


@pytest.mark.parametrize("form", [{}, LIB_FORM], ids=["excel", "library"])
def test_tc14_gp_draft_matches_word(books, form):
    files = {} if form else {"file": (read(books["gp"]), "f.xlsx")}
    client = make_client()
    d = post(client, "draft", files, {"kind": "gp", **form}).get_json()
    word = ok(post(client, "generate-gp", files, {"with_excel": "0", **form})).data
    paras = paragraphs(word)
    assert d["sections"]
    for s in d["sections"]:
        for line in _all_lines(s):
            assert line.removeprefix("## ") in paras, (s["id"], line)


def test_tc14_gp_library_only_needs_no_file():
    r = post(make_client(), "draft", form={"kind": "gp", **LIB_FORM})
    assert r.status_code == 200
    assert {f"gp:lib:{LIB_ID}:hien-trang", f"gp:lib:{LIB_ID}:de-xuat"} <= set(by_id(r.get_json()))


@pytest.mark.parametrize("form", [{}, {"kind": "xyz"}, {"kind": "dlnl"}, {"kind": "gp"}])
def test_tc14_draft_rejects_bad_requests(form):
    r = post(make_client(), "draft", form=form)
    assert r.status_code == 400 and r.get_json()["error"]


# ══════════════════════ TC15: id, sig không phụ thuộc thứ tự ══════════════════════

def test_tc15_ids_and_sig_stable(tmp_path):
    p = make_gp(tmp_path / "g.xlsx", [sol(1, "Lắp biến tần cho máy nén khí"),
                                      sol(2, "Giải pháp giả hai", 2)])
    ex = lambda k: {"src": "excel", "index": k, "key": str(k)}      # noqa: E731
    lib = {"src": "library", "id": LIB_ID}

    def sigs(selection):
        return {s["id"]: s["sig"] for s in draft_gp(p, selection=selection)["sections"]}

    full = sigs([ex(1), ex(2), lib])
    assert sigs([lib, ex(2), ex(1)]) == full
    assert sigs([ex(2)]) == {k: v for k, v in full.items() if k.startswith("gp:2:")}
    assert sigs([lib]) == {k: v for k, v in full.items() if k.startswith("gp:lib:")}


# ══════════════════════ TC16: không sửa thì Word y như cũ ══════════════════════

@pytest.mark.parametrize("kind", ["dlnl", "gp"])
def test_tc16_unchanged_edits_same_document(books, kind):
    d = draft(kind, books)
    base = doc_xml(ok(generate(kind, books)).data)
    same = {s["id"]: {"text": s["text"], "sig": s["sig"], "approved": False}
            for s in d["sections"]}
    crlf = {s["id"]: {"text": s["text"].replace("\n", "\r\n")} for s in d["sections"]}
    for edits in ("", {}, same, crlf):
        r = ok(generate(kind, books, edits))
        assert doc_xml(r.data) == base
        assert "X-Ktnl-Edit-Warnings" not in r.headers


# ══════════════════════ TC17: sửa, bỏ, duyệt, ưu tiên ══════════════════════

def test_tc17_dlnl_replace_and_remove(books):
    first, second = draft("dlnl", books)["sections"][:2]
    base = paragraphs(ok(generate("dlnl", books)).data)
    n = sum(p.startswith(NOTE) for p in base)
    r = ok(generate("dlnl", books, {
        first["id"]: {"text": "Câu đã sửa thứ nhất.\n\nĐoạn thêm.\n- ý phụ"},
        second["id"]: {"text": ""}}))
    paras = paragraphs(r.data)
    i = paras.index(NOTE + "Câu đã sửa thứ nhất.")
    assert paras[i + 1: i + 3] == ["Đoạn thêm.", "- ý phụ"]
    assert NOTE + first["text"] not in paras and NOTE + second["text"] not in paras
    assert sum(p.startswith(NOTE) for p in paras) == n - 1


def test_tc17_placeholder_only_note_has_no_label(books):
    first = draft("dlnl", books)["sections"][0]
    r = ok(generate("dlnl", books, {first["id"]: {"text": "[Bổ sung số đo giả]"}}))
    paras = paragraphs(r.data)
    assert "[Bổ sung số đo giả]" in paras
    assert "[Bổ sung số đo giả]" in highlighted(r.data)
    assert NOTE + first["text"] not in paras


def _lib(edits=None):
    data = {"with_excel": "0", **LIB_FORM}
    if edits:
        data["edits"] = json.dumps(edits)
    return ok(post(make_client(), "generate-gp", form=data))


def test_tc17_approved_removes_library_highlight_only():
    sec = by_id(post(make_client(), "draft", form={"kind": "gp", **LIB_FORM}).get_json())
    ids = [f"gp:lib:{LIB_ID}:hien-trang", f"gp:lib:{LIB_ID}:de-xuat"]
    texts = [x.removeprefix("## ") for i in ids for x in _all_lines(sec[i])]
    plain = [x for x in texts if not x.startswith("[")]
    boxes = [x for x in texts if x.startswith("[")]
    assert plain and boxes
    before = highlighted(_lib().data)
    assert all(x in before for x in plain)
    after = highlighted(_lib({i: {"approved": True} for i in ids}).data)
    assert not any(x in after for x in plain)
    assert all(x in after for x in boxes)


def test_tc17_unapproved_edit_of_library_stays_highlighted():
    sid = f"gp:lib:{LIB_ID}:de-xuat"
    assert "Nội dung sửa giả." in highlighted(_lib({sid: {"text": "Nội dung sửa giả."}}).data)
    done = _lib({sid: {"text": "Nội dung sửa giả.", "approved": True}}).data
    assert "Nội dung sửa giả." not in highlighted(done)
    assert "Nội dung sửa giả." in paragraphs(done)


def test_tc17_priority_edits_slots_library(books):
    slots = {"slots": (zip_bytes({"gp1_de_xuat.md": "Từ file nội dung giả.".encode()}),
                       "s.zip")}
    lib = paragraphs(ok(generate("gp", books)).data)
    with_slot = paragraphs(ok(generate("gp", books, files=slots)).data)
    assert "Từ file nội dung giả." in with_slot and "Từ file nội dung giả." not in lib
    edited = paragraphs(ok(generate("gp", books, {"gp:1:de-xuat": {"text": "Từ bản sửa."}},
                                    files=slots)).data)
    assert "Từ bản sửa." in edited and "Từ file nội dung giả." not in edited


def test_tc17_empty_gp_text_drops_section(books):
    sec = by_id(draft("gp", books))["gp:2:de-xuat"]
    line = _all_lines(sec)[0]
    assert line in paragraphs(ok(generate("gp", books)).data)
    r = ok(generate("gp", books, {"gp:2:de-xuat": {"text": ""}}))
    assert line not in paragraphs(r.data)


def test_tc17_generate_all_routes_edits(books):
    import io
    import zipfile
    note = draft("dlnl", books)["sections"][0]
    r = ok(post(make_client(), "generate-all",
                {"dlnl": (read(books["dlnl"]), "d.xlsx"), "gp": (read(books["gp"]), "g.xlsx")},
                {"with_excel": "0", "edits": json.dumps({
                    note["id"]: {"text": "Sửa phần dữ liệu."},
                    "gp:1:de-xuat": {"text": "Sửa phần giải pháp."}})}))
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        parts = {n.split(" - ")[0]: paragraphs(z.read(n)) for n in z.namelist()}
    assert NOTE + "Sửa phần dữ liệu." in parts["DLNL"]
    assert "Sửa phần giải pháp." in parts["GP TKNL"]
    assert "X-Ktnl-Edit-Warnings" not in r.headers


def test_tc17_ph_solution_number_follows_order(books):
    sec = by_id(draft("gp", books))["gp:2:hien-trang"]
    assert "giải pháp số 3" in sec["text"]
    r = ok(generate("gp", books, {"gp:2:hien-trang": {"text": sec["text"] + "\n\nThêm câu."}},
                    form={"selection": json.dumps([{"src": "excel", "index": 2, "key": "2"}])}))
    text = "\n".join(paragraphs(r.data))
    assert "Thêm câu." in text and "giải pháp số 3" not in text
    assert "giải pháp số 2" in text


# ══════════════════════ TC18: bảng và đi vòng khối <-> chữ ══════════════════════

BLOCKS = [{"t": "h", "text": "Tiêu đề phụ"}, {"t": "p", "text": "Đoạn một."},
          {"t": "b", "items": ["ý a", "ý b"]}, {"t": "ph", "text": "Bổ sung ảnh"},
          {"t": "table", "caption": "Bảng giả", "rows": [["A", "B"]]},
          {"t": "p", "text": "Giảm -5 độ so với 2,5 bar."}]


def test_tc18_round_trip():
    tables = [b for b in BLOCKS if b["t"] == "table"]
    got, warnings = review.text_to_blocks(review.blocks_to_text(BLOCKS), tables)
    assert got == BLOCKS and warnings == []


@pytest.mark.parametrize("token", ["[[BẢNG 2: x]]", "[[BẢNG 0]]"])
def test_tc18_unknown_token_warns(token):
    got, warnings = review.text_to_blocks(token, [BLOCKS[4]])
    assert got == [] and len(warnings) == 1


def test_tc18_repeated_token_warns():
    got, warnings = review.text_to_blocks("[[BẢNG 1]]\n[[BẢNG 1]]", [BLOCKS[4]])
    assert got == [BLOCKS[4]] and len(warnings) == 1


@pytest.fixture()
def table_catalog(tmp_path):
    cat = {"version": 1, "categories": [], "solutions": [
        {"id": "gia", "name": "Giải pháp giả có bảng", "category": "khac",
         "category_name": "Khác", "file": "gia.xls", "narrative": "n"}]}
    table = {"t": "table", "caption": "Bảng tra giả", "ncols": 2,
             "header": [[{"t": "Thông số"}, {"t": "Trị số"}]], "rows": [["Mức", "Một"]]}
    narr = {"version": 1, "by_catalog": {"gia": "n"}, "items": {"n": {
        "title": "Giải pháp giả có bảng", "hien_trang": [],
        "de_xuat": [{"t": "p", "text": "Đề xuất giả."}, table]}}}
    path = tmp_path / "gp_catalog.json"
    path.write_text(json.dumps(cat), encoding="utf-8")
    (tmp_path / "gp_narrative.json").write_text(json.dumps(narr), encoding="utf-8")
    return str(path)


def test_tc18_table_token_keep_delete_unknown(tmp_path, table_catalog):
    from docx import Document
    selection = [{"src": "library", "id": "gia"}]
    sec = by_id(draft_gp(None, selection=selection,
                         catalog_path=table_catalog))["gp:lib:gia:de-xuat"]
    assert "[[BẢNG 1: Bảng tra giả]]" in sec["text"]

    def build(text):
        out = str(tmp_path / "o.docx")
        info = generate_gp(None, out, selection=selection, catalog_path=table_catalog,
                           edits={sec["id"]: {"text": text}})
        cells = {c.text for t in Document(out).tables for r in t.rows for c in r.cells}
        return "Trị số" in cells, info["edit_warnings"]

    assert build(sec["text"] + "\n\nCâu thêm.") == (True, [])
    assert build("Chỉ còn chữ.") == (False, [])
    has, warnings = build("Chữ.\n\n[[BẢNG 7: lạ]]")
    assert not has and len(warnings) == 1 and "BẢNG 7" in warnings[0]


# ══════════════════════ TC19: id lạ, sig cũ ══════════════════════

@pytest.mark.parametrize("kind", ["dlnl", "gp"])
def test_tc19_unknown_id_and_stale_sig(books, kind):
    first = draft(kind, books)["sections"][0]
    base = doc_xml(ok(generate(kind, books)).data)
    r = ok(generate(kind, books, {"la:khong-co": {"text": "x"},
                                  first["id"]: {"text": "Không được áp.", "sig": "cu"}}))
    assert doc_xml(r.data) == base
    warnings = header_warnings(r)
    assert any("la:khong-co" in w for w in warnings)
    assert any("nội dung gốc đã thay đổi" in w for w in warnings)


def test_tc19_header_is_bounded(books):
    r = ok(generate("dlnl", books, {f"x{i}-" + "y" * 190: {"text": "a"} for i in range(30)}))
    warnings = header_warnings(r)
    assert len(warnings) == 10 and all(len(w) <= 200 for w in warnings)


# ══════════════════════ TC20: edits phải bị từ chối ══════════════════════

BAD_EDITS = {
    "json-hong": "{a", "mang": "[]", "chuoi": '"a"',
    "muc-khong-phai-object": '{"a": 1}',
    "text-la-so": '{"a": {"text": 5}}',
    "approved-la-chuoi": '{"a": {"approved": "true"}}',
    "sig-la-so": '{"a": {"sig": 1}}',
    "501-muc": json.dumps({f"k{i}": {} for i in range(501)}),
    "text-20001": json.dumps({"a": {"text": "a" * 20001}}),
    "khoa-201": json.dumps({"k" * 201: {}}),
}


@pytest.mark.parametrize("raw", BAD_EDITS.values(), ids=BAD_EDITS.keys())
@pytest.mark.parametrize("ep", ["generate-dlnl", "generate-gp", "generate-all"])
def test_tc20_rejected(books, ep, raw):
    kind = "dlnl" if ep == "generate-dlnl" else "gp"
    field = kind if ep == "generate-all" else "file"
    r = post(make_client(), ep, {field: (read(books[kind]), "f.xlsx")}, {"edits": raw})
    assert r.status_code == 400, r.data[:200]
    error = r.get_json()["error"]
    assert any(w in error for w in ("Nội dung", "Mục", "Trường", "Mã mục")), error


@pytest.mark.parametrize("edits", [
    {f"k{i}": {} for i in range(500)},
    {"a": {"text": "a" * 20000}},
    {"k" * 200: {"text": None, "khac": 1}},
    {f"k{i}": {"text": "a" * 20000} for i in range(100)},     # > 500 KB mặc định của Flask
], ids=["500-muc", "20000-ky-tu", "khoa-200", "form-2MB"])
def test_tc20_limits_accepted(books, edits):
    ok(generate("dlnl", books, edits))


# ══════════════════════ TC21: new_numbers ══════════════════════

@pytest.mark.parametrize("text,sources,want", [
    ("Đạt 1.234,5 kWh", ["1234,5"], []),
    ("Đạt 1234,5", ["1.234,5"], []),
    ("Đạt 25%", ["25,0%"], []),
    ("Đạt 26% và 25%", ["25%"], ["26"]),
    ("Giảm CO2 của 3 m3 ở T8", ["3"], []),
    ("1. Ý một\n2) Ý hai", [], []),
    ("Tháng 8 năm 2026", ["01 - 08/2026"], []),
    ("99 rồi 99 rồi 99,0", [], ["99"]),
    ("Tăng 1.000", ["999"], ["1.000"]),
    ("7 và 8", [], ["7", "8"]),
])
def test_tc21_new_numbers(text, sources, want):
    assert review.new_numbers(text, sources) == want


def test_tc21_endpoint_uses_original_and_facts():
    r = make_client().post("/api/ktnl/check-numbers", json={
        "text": "Có 10, 20 và 30", "original": "10", "facts": ["x = 20"]})
    assert r.get_json() == {"numbers": ["30"]}


@pytest.mark.parametrize("payload", [
    [], {"text": 1}, {"text": "a" * 20001}, {"original": "a" * 20001}, {"title": "a" * 501},
    {"instruction": "a" * 2001}, {"facts": "1"}, {"facts": [1]}, {"facts": ["a"] * 401},
    {"facts": ["a" * 5001]}])
@pytest.mark.parametrize("ep", ["check-numbers", "ai/rewrite"])
def test_tc21_payload_rejected(ep, payload):
    r = make_client().post("/api/ktnl/" + ep, json=payload)
    assert r.status_code == 400 and r.get_json()["error"]


def test_tc21_payload_limits_accepted():
    r = make_client().post("/api/ktnl/check-numbers", json={
        "text": "a" * 20000, "title": "a" * 500, "instruction": "a" * 2000,
        "facts": ["a" * 5000] * 400})
    assert r.status_code == 200


# ══════════════════════ TC54 (vòng 3): ký tự không hợp lệ trong XML ══════════════════════

BAD_CHARS = [chr(c) for c in (*range(0x00, 0x09), *range(0x0e, 0x20), 0x7f, 0xd800, 0xdfff,
                              0xfffe, 0xffff)]


def test_tc54_invalid_characters_removed():
    text = "Câu " + "".join(BAD_CHARS) + "giả."
    blocks, warnings = review.text_to_blocks(text)
    assert blocks == [{"t": "p", "text": "Câu giả."}] and warnings == []


@pytest.mark.parametrize("char", ["\x00", "\x1f", "\ud800", "\uffff"],
                         ids=["nul", "us", "surrogate", "ffff"])
def test_tc54_invalid_character_in_every_block_kind(char):
    text = f"## Đề{char} mục\n- ý{char} một\n[Bổ{char} sung]\nđoạn{char} văn"
    assert review.text_to_blocks(text)[0] == [
        {"t": "h", "text": "Đề mục"}, {"t": "b", "items": ["ý một"]},
        {"t": "ph", "text": "Bổ sung"}, {"t": "p", "text": "đoạn văn"}]


def test_tc54_valid_characters_kept():
    text = "a\tb \ud7ff \ue000 \ufffd \U0001F600 đ"
    assert review.text_to_blocks(text)[0] == [{"t": "p", "text": text}]
    assert review.text_to_blocks("một\r\n\r\nhai")[0] == [
        {"t": "p", "text": "một"}, {"t": "p", "text": "hai"}]
    assert review.text_to_blocks("\x00\x01") == ([], [])


@pytest.mark.parametrize("kind", ["dlnl", "gp"])
def test_tc54_generate_with_invalid_characters(books, kind):
    first = draft(kind, books)["sections"][0]
    # chen 'z' giữa hai nửa surrogate để JSON không ghép thành một ký tự hợp lệ
    text = "Câu sửa " + "".join(BAD_CHARS).replace("\udfff", "z\udfff") + "giả."
    r = ok(generate(kind, books, {first["id"]: {"text": text}}))
    assert any(p.endswith("Câu sửa zgiả.") for p in paragraphs(r.data))
