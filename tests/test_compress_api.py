"""Nghiệm thu nâng cấp nén & chuyển đổi ảnh (TC1..TC24)."""
from __future__ import annotations

import io
import json
import logging
import re
import struct
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from app import app
from modules.compress import compress_api

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "static/js/image_compress.js").read_text(encoding="utf-8")
HTML_SRC = (ROOT / "templates/components/workspaces/_image_tool.html").read_text(encoding="utf-8")
BASE = "/api/compress"


@pytest.fixture()
def client():
    app.config["TESTING"] = True
    return app.test_client()


def _noise(w, h, mode="RGB"):
    ch = len(mode)
    return Image.frombytes(mode, (w, h), __import__("os").urandom(w * h * ch))


def _bytes(img, fmt, **kw):
    b = io.BytesIO()
    img.save(b, fmt, **kw)
    return b.getvalue()


def _transparent_png():
    return _bytes(Image.new("RGBA", (10, 10), (0, 0, 0, 0)), "PNG")


def _post_convert(client, data, name="a.png", **form):
    f = {"file": (io.BytesIO(data), name)}
    f.update(form)
    return client.post(BASE + "/convert", data=f, content_type="multipart/form-data")


def _info(r):
    return json.loads(r.headers["X-Convert-Result"])


def _zip(entries):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in entries:
            z.writestr(n, d)
    return b.getvalue()


def _post_zip(client, content, name="x.zip"):
    return client.post(BASE + "/extract-zip", data={"file": (io.BytesIO(content), name)},
                       content_type="multipart/form-data")


needs_avif = pytest.mark.skipif(not compress_api._avif_supported(), reason="no AVIF")


# ---- TC1, TC2
def test_tc1_formats(client):
    r = client.get(BASE + "/formats")
    assert r.status_code == 200
    j = r.get_json()
    ids = [f["id"] for f in j["formats"]]
    assert ids[:3] == ["jpg", "png", "webp"]
    assert ("avif" in ids) == compress_api._avif_supported()
    assert j["default"] == "jpg" and "max_items" not in j
    assert ".avif" in j["inputs"] and ".heic" in j["inputs"]


def test_tc2_no_avif(client, monkeypatch):
    monkeypatch.setattr(compress_api, "_avif_supported", lambda: False)
    ids = [f["id"] for f in client.get(BASE + "/formats").get_json()["formats"]]
    assert "avif" not in ids
    r = _post_convert(client, _transparent_png(), format="avif")
    assert r.status_code == 400 and "error" in r.get_json()


# ---- TC3, TC4
def test_tc3_alpha_to_jpg_white(client):
    r = _post_convert(client, _transparent_png(), format="jpg")
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("image/jpeg")
    img = Image.open(io.BytesIO(r.data)).convert("RGB")
    assert all(c >= 250 for c in img.getpixel((5, 5)))
    i = _info(r)
    assert i["name"].endswith(".jpg") and i["format"] == "jpg" and i["kept_original"] is False


@pytest.mark.parametrize("fmt,mime", [
    ("png", "image/png"), ("webp", "image/webp"),
    pytest.param("avif", "image/avif", marks=needs_avif)])
def test_tc4_alpha_preserved(client, fmt, mime):
    r = _post_convert(client, _transparent_png(), format=fmt)
    assert r.status_code == 200 and r.headers["Content-Type"].startswith(mime)
    img = Image.open(io.BytesIO(r.data))
    assert "A" in img.mode
    assert img.convert("RGBA").getpixel((5, 5))[3] <= 5


# ---- TC5
def test_tc5_header(client):
    data = _transparent_png()
    r = _post_convert(client, data, format="webp")
    i = _info(r)
    for k in "name original_name format mime kept_original original_size output_size saved_size saved_percent width height".split():
        assert k in i
    assert i["original_size"] == len(data)
    assert i["output_size"] == len(r.data)
    assert "X-Convert-Result" in r.headers["Access-Control-Expose-Headers"]


# ---- TC6
def test_tc6_resize(client):
    data = _bytes(_noise(400, 300), "JPEG")
    r = _post_convert(client, data, "a.jpg", format="jpg", max_width="100", max_height="0")
    assert Image.open(io.BytesIO(r.data)).size == (100, 75)
    small = _bytes(_noise(50, 50), "JPEG")
    r = _post_convert(client, small, "s.jpg", format="jpg", max_width="100", max_height="100")
    assert Image.open(io.BytesIO(r.data)).size == (50, 50)


# ---- TC7, TC8
def test_tc7_keep_original(client):
    data = _bytes(_noise(64, 64), "JPEG", quality=10)
    r = _post_convert(client, data, "orig.jpg", format="jpg", quality="100", max_width="0", max_height="0")
    assert r.status_code == 200
    i = _info(r)
    assert i["kept_original"] is True and r.data == data and i["name"] == "orig.jpg"


def test_tc8_other_format_not_kept(client):
    data = _bytes(_noise(64, 64), "JPEG", quality=10)
    r = _post_convert(client, data, "orig.jpg", format="png")
    i = _info(r)
    assert i["kept_original"] is False and r.headers["Content-Type"].startswith("image/png")
    assert i["output_size"] > i["original_size"]


# ---- TC9, TC10
def test_tc9_exif(client):
    ex = Image.Exif()
    ex[0x010F] = "TestCam"
    data = _bytes(_noise(200, 200), "JPEG", quality=95, exif=ex.tobytes())
    r = _post_convert(client, data, "e.jpg", format="jpg", quality="60", strip_metadata="true")
    assert 0x010F not in Image.open(io.BytesIO(r.data)).getexif()
    r = _post_convert(client, data, "e.jpg", format="jpg", quality="60", strip_metadata="false")
    assert Image.open(io.BytesIO(r.data)).getexif().get(0x010F) == "TestCam"


def test_tc10_orient(client):
    ex = Image.Exif()
    ex[0x0112] = 6
    data = _bytes(_noise(40, 20), "JPEG", exif=ex.tobytes())
    r = _post_convert(client, data, "o.jpg", format="jpg", auto_orient="true")
    assert Image.open(io.BytesIO(r.data)).size == (20, 40)
    r = _post_convert(client, data, "o.jpg", format="jpg", auto_orient="false")
    assert Image.open(io.BytesIO(r.data)).size == (40, 20)


# ---- TC11
def test_tc11_vietnamese_name(client):
    r = _post_convert(client, _transparent_png(), "ảnh 1.png", format="jpg")
    assert r.status_code == 200
    i = _info(r)
    assert i["name"] == "ảnh 1.jpg" and i["original_name"] == "ảnh 1.png"


# ---- TC12
def test_tc12_rejects(client):
    png = _transparent_png()
    u = BASE + "/convert"
    cases = [
        client.post(u, data={"format": "jpg"}, content_type="multipart/form-data"),
        _post_convert(client, png, ""),
        _post_convert(client, b"hello", "x.txt"),
        _post_convert(client, b"PK", "x.zip"),
        _post_convert(client, b"garbage" * 10, "hong.jpg"),
        _post_convert(client, png, "a.png", quality="abc"),
        _post_convert(client, png, "a.png", format="gif"),
    ]
    for r in cases:
        assert r.status_code == 400 and "error" in r.get_json()


# ---- TC13
def test_tc13a_heic_missing_lib(client, monkeypatch):
    monkeypatch.setattr(compress_api, "HEIF_SUPPORT", False)
    r = _post_convert(client, b"x" * 50, "a.heic", format="jpg")
    assert r.status_code == 400
    assert "pillow-heif" in r.get_json()["error"]


@pytest.mark.skipif(not compress_api.HEIF_SUPPORT, reason="thiếu pillow-heif")
def test_tc13b_heic_real(client):
    import pillow_heif
    try:
        b = io.BytesIO()
        pillow_heif.from_pillow(_noise(32, 32)).save(b, format="HEIF")
        heic = b.getvalue()
    except Exception:
        pytest.skip("không tạo được HEIC (thiếu encoder)")
    r = _post_convert(client, heic, "a.heic", format="jpg")
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("image/jpeg")
    Image.open(io.BytesIO(r.data)).load()


# ---- TC14..TC17
def _imgs():
    return (_bytes(_noise(8, 8), "JPEG"), _bytes(_noise(8, 8), "PNG"), _bytes(_noise(8, 8), "JPEG"))


def _unpack(data):
    pos, items = 0, []
    while True:
        n = struct.unpack(">I", data[pos:pos + 4])[0]
        pos += 4
        meta = json.loads(data[pos:pos + n].decode("utf-8"))
        pos += n
        if meta.get("end"):
            assert pos == len(data)
            return items, meta
        items.append((meta, data[pos:pos + meta["size"]]))
        pos += meta["size"]


def test_tc2_constants():
    assert not hasattr(compress_api, "MAX_ITEMS")
    assert not hasattr(compress_api, "ZIP_MAX_TOTAL_BYTES")
    assert compress_api.ZIP_MAX_ENTRY_BYTES == 256 * 1024 * 1024


def test_tc14_extract(client):
    a, b, _ = _imgs()
    z = _zip([("a.jpg", a), ("sub/b.png", b), ("__MACOSX/._a.jpg", b"x"), (".DS_Store", b"x"), ("note.txt", b"t")])
    r = _post_zip(client, z)
    assert r.status_code == 200
    assert r.headers["Content-Type"].startswith("application/octet-stream")
    assert r.headers["X-Image-Count"] == "2"
    items, end = _unpack(r.data)
    m = {meta["name"]: (meta, d) for meta, d in items}
    assert sorted(m) == ["a.jpg", "sub/b.png"]
    assert m["a.jpg"][1] == a and m["a.jpg"][0]["size"] == len(a) and m["a.jpg"][0]["mime"] == "image/jpeg"
    assert m["sub/b.png"][1] == b and m["sub/b.png"][0]["mime"] == "image/png"
    assert end["count"] == 2 and end["errors"] == []


def test_tc7_many_images(client):
    jpg = _bytes(_noise(8, 8), "JPEG")
    png = _bytes(_noise(8, 8), "PNG")
    entries = [(f"i{i}.jpg" if i % 2 == 0 else f"i{i}.png", jpg if i % 2 == 0 else png) for i in range(150)]
    entries += [("__MACOSX/._a.jpg", b"x"), (".DS_Store", b"x"), ("note.txt", b"t")]
    r = _post_zip(client, _zip(entries))
    assert r.status_code == 200 and r.headers["X-Image-Count"] == "150"
    assert r.headers["Content-Type"].startswith("application/octet-stream")
    items, end = _unpack(r.data)
    assert len(items) == 150
    orig = dict(entries)
    for meta, d in items:
        assert d == orig[meta["name"]] and meta["size"] == len(d)
        assert meta["mime"] == ("image/jpeg" if meta["name"].endswith(".jpg") else "image/png")
    assert end["count"] == 150 and end["errors"] == []


def test_tc8_names(client):
    a, b, c = _imgs()
    z = _zip([("ảnh 1.jpg", a), ("sub/b.png", b), ("../../evil.jpg", c)])
    items, _ = _unpack(_post_zip(client, z).data)
    names = [m["name"] for m, _ in items]
    assert names == ["ảnh 1.jpg", "sub/b.png", "evil.jpg"]
    assert all(".." not in n and not n.startswith("/") for n in names)


def test_tc9_entry_limit(client, monkeypatch):
    small1 = _bytes(_noise(8, 8), "JPEG")
    small2 = _bytes(_noise(8, 8), "PNG")
    big = _bytes(_noise(120, 120), "PNG")
    assert len(big) > len(small1) + 50 and len(big) > len(small2) + 50
    monkeypatch.setattr(compress_api, "ZIP_MAX_ENTRY_BYTES", max(len(small1), len(small2)) + 10)
    z = _zip([("s1.jpg", small1), ("big.png", big), ("s2.png", small2)])
    items, end = _unpack(_post_zip(client, z).data)
    assert sorted(m["name"] for m, _ in items) == ["s1.jpg", "s2.png"]
    assert end["count"] == 2
    assert any("big.png" in e for e in end["errors"])


def test_tc10_extract_rejects(client):
    a, _, _ = _imgs()
    rs = [client.post(BASE + "/extract-zip", data={}, content_type="multipart/form-data"),
          _post_zip(client, a, "a.jpg"),
          _post_zip(client, b"junk" * 20, "x.zip"),
          _post_zip(client, _zip([("note.txt", b"t")]))]
    for r in rs:
        assert r.status_code == 400 and "error" in r.get_json()


# ---- TC3/TC4/TC5 (format=original)
def test_tc3_original_jpg(client):
    data = _bytes(_noise(200, 200), "JPEG", quality=95)
    r = _post_convert(client, data, "a.jpg", format="original", quality="60")
    i = _info(r)
    assert r.status_code == 200 and i["format"] == "jpg" and i["name"].endswith(".jpg")
    assert r.headers["Content-Type"].startswith("image/jpeg")


def test_tc3_original_png_alpha(client):
    r = _post_convert(client, _transparent_png(), "a.png", format="original")
    assert _info(r)["format"] == "png" and r.headers["Content-Type"].startswith("image/png")
    assert "A" in Image.open(io.BytesIO(r.data)).mode


def test_tc3_original_webp(client):
    data = _bytes(_noise(100, 100), "WEBP", quality=95)
    r = _post_convert(client, data, "a.webp", format="original", quality="50")
    assert _info(r)["format"] == "webp" and r.headers["Content-Type"].startswith("image/webp")


@needs_avif
def test_tc3_original_avif(client):
    data = _bytes(_noise(64, 64), "AVIF", quality=90)
    r = _post_convert(client, data, "a.avif", format="original", quality="40")
    assert r.status_code == 200 and _info(r)["format"] == "avif"


@pytest.mark.parametrize("fmt,name", [("BMP", "a.bmp"), ("TIFF", "a.tiff")])
def test_tc3_original_other_to_jpg(client, fmt, name):
    r = _post_convert(client, _bytes(_noise(64, 64), fmt), name, format="original")
    i = _info(r)
    assert r.status_code == 200 and i["format"] == "jpg" and i["name"].endswith(".jpg")


def test_tc3_auto_same_as_original(client):
    data = _bytes(_noise(64, 64), "BMP")
    r1 = _post_convert(client, data, "a.bmp", format="auto")
    assert r1.status_code == 200 and _info(r1)["format"] == "jpg"
    assert compress_api.normalize_format("AUTO") == "original"
    assert compress_api.normalize_format("Original") == "original"


def test_tc3_gif_still_rejected(client):
    assert _post_convert(client, _transparent_png(), format="gif").status_code == 400


def test_tc4_keep_original_compress(client):
    data = _bytes(_noise(64, 64), "JPEG", quality=10)
    r = _post_convert(client, data, "orig.jpg", format="original", quality="100", max_width="0", max_height="0")
    i = _info(r)
    assert i["kept_original"] is True and r.data == data and i["name"] == "orig.jpg"


def test_tc5_original_avif_unsupported(monkeypatch):
    monkeypatch.setattr(compress_api, "_avif_supported", lambda: False)
    img = _noise(32, 32)
    # Ảnh có format AVIF khi máy chủ không ghi được AVIF: dùng trực tiếp convert_image
    try:
        monkeypatch.undo()
        if not compress_api._avif_supported():
            pytest.skip("không tạo được AVIF")
        data = _bytes(img, "AVIF")
    except Exception:
        pytest.skip("không tạo được AVIF")
    monkeypatch.setattr(compress_api, "_avif_supported", lambda: False)
    res = compress_api.convert_image(data, "a.avif", compress_api.ConvertOptions(fmt="original"))
    assert res.fmt == "jpg" and res.filename.endswith(".jpg")


# ---- TC18, TC19
def _bundle(client, files):
    data = {"files": [(io.BytesIO(d), n) for d, n in files]} if files else {}
    return client.post(BASE + "/bundle", data=data, content_type="multipart/form-data")


def test_tc18_bundle(client):
    b1, b2, b3 = b"one", b"two", b"three"
    r = _bundle(client, [(b1, "a.jpg"), (b2, "a.jpg"), (b3, "../x.png"), (b"t", "note.txt")])
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("application/zip")
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert set(z.namelist()) == {"a.jpg", "a_1.jpg", "x.png"}
    assert z.read("a.jpg") == b1 and z.read("a_1.jpg") == b2 and z.read("x.png") == b3
    assert all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist())


def test_tc19_bundle_rejects(client):
    assert _bundle(client, None).status_code == 400
    assert _bundle(client, [(b"t", "note.txt")]).status_code == 400


# ---- TC20..TC22
def _process(client, files, **form):
    data = {"files": [(io.BytesIO(d), n) for d, n in files]} if files else {}
    data.update(form)
    return client.post(BASE + "/process", data=data, content_type="multipart/form-data")


def test_tc20_legacy(client):
    big = _bytes(_noise(600, 600, "RGBA"), "PNG")
    jpg = _bytes(_noise(64, 64), "JPEG", quality=100)
    r = _process(client, [(big, "big.png"), (jpg, "p.jpg")])
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("application/zip")
    s = json.loads(r.headers["X-Compress-Stats"])
    for k in "total success failed kept_original original_size compressed_size saved_size saved_percent errors".split():
        assert k in s
    assert s["total"] == 2 and s["success"] == 2
    names = zipfile.ZipFile(io.BytesIO(r.data)).namelist()
    assert any(n.startswith("big") and n.endswith(".jpg") for n in names)


def test_tc21_legacy_keep(client):
    small = _bytes(Image.new("RGB", (8, 8), (10, 20, 30)), "PNG")
    r = _process(client, [(small, "s.png")])
    assert json.loads(r.headers["X-Compress-Stats"])["kept_original"] == 1
    assert zipfile.ZipFile(io.BytesIO(r.data)).namelist()[0].endswith(".png")
    r = _process(client, [(small, "s.png")], format="jpg")
    assert zipfile.ZipFile(io.BytesIO(r.data)).namelist()[0].endswith(".jpg")
    r = _process(client, [(small, "s.png")], format="webp")
    assert zipfile.ZipFile(io.BytesIO(r.data)).namelist()[0].endswith(".webp")


def test_tc22_legacy_rejects(client):
    png = _transparent_png()
    assert _process(client, None).status_code == 400
    assert _process(client, [(png, "a.png")], quality="abc").status_code == 400
    assert _process(client, [(png, "a.png")], format="gif").status_code == 400
    a, b, _ = _imgs()
    r = _process(client, [(_zip([("a.jpg", a), ("b.png", b)]), "in.zip")])
    assert r.status_code == 200 and json.loads(r.headers["X-Compress-Stats"])["total"] == 2
    r = _process(client, [(b"text", "x.txt")])
    assert r.status_code == 400 and "stats" in r.get_json()


def test_tc12_process_original_and_many(client, monkeypatch):
    png = _bytes(Image.new("RGB", (8, 8), (10, 20, 30)), "PNG")
    r = _process(client, [(png, "s.png")], format="original")
    assert r.status_code == 200
    assert zipfile.ZipFile(io.BytesIO(r.data)).namelist()[0].endswith(".png")
    jpg = _bytes(_noise(8, 8), "JPEG")
    r = _process(client, [(_zip([(f"i{i}.jpg", jpg) for i in range(150)]), "in.zip")])
    s = json.loads(r.headers["X-Compress-Stats"])
    assert s["total"] == 150 and s["success"] == 150
    big = _bytes(_noise(120, 120), "PNG")
    monkeypatch.setattr(compress_api, "ZIP_MAX_ENTRY_BYTES", len(jpg) + 10)
    r = _process(client, [(_zip([("s.jpg", jpg), ("big.png", big)]), "in.zip")])
    s = json.loads(r.headers["X-Compress-Stats"])
    assert s["failed"] == 1 and s["success"] == 1
    assert any("big.png" in e for e in s["errors"])


def _page(client, path):
    r = client.get(path)
    assert r.status_code == 200
    return r.get_data(as_text=True)


COMMON_IDS = ["file-input", "drop-area", "file-list", "quality", "quality-value", "max-width", "max-height",
              "strip-meta", "auto-orient", "btn-text", "file-label", "status", "error", "progress-bar",
              "stats-container", "stats-content"]


@pytest.mark.parametrize("path,p", [("/compress", "compress"), ("/convert", "convert")])
def test_tc13_pages(client, path, p):
    html = _page(client, path)
    assert f'id="workspace-{p}"' not in html
    panel = re.search(fr'<div\b[^>]*id="image-panel-{p}"[^>]*>', html).group(0)
    assert f'data-imgtool="{p}"' in panel and f'data-mode="{p}"' in panel
    assert 'role="tabpanel"' in panel and f'aria-labelledby="image-tab-{p}"' in panel
    assert panel.endswith(" hidden>") == (p == "convert")
    for i in COMMON_IDS:
        assert html.count(f'id="{p}-{i}"') == 1, i
    for i in ("process", "download-all", "clear"):
        assert html.count(f'id="btn-{p}-{i}"') == 1, i


def test_tc14_format_select(client):
    html = _page(client, "/compress")
    assert 'id="compress-format"' not in html
    html = _page(client, "/convert")
    assert re.search(r'<select[^>]*id="convert-format"', html)
    assert re.search(r'<option[^>]*value="jpg"[^>]*selected', html)
    def val(p):
        m = re.search(r'<input[^>]*id="%s-max-width"[^>]*>' % p, html)
        return re.search(r'value="(\d+)"', m.group(0)).group(1)
    assert val("convert") == "0"
    html = _page(client, "/compress")
    assert val("compress") == "1920"


def test_tc15_no_count_limit():
    for s in ("maxItems", "max_items", "Tối đa"):
        assert s not in JS
    low = HTML_SRC.lower()
    assert "tối đa 100" not in low and "100 ảnh" not in low


def test_tc16_static():
    assert "http://" not in JS and "https://" not in JS
    assert "http://" not in HTML_SRC and "https://" not in HTML_SRC
    assert "innerHTML +=" not in JS
    for m in re.finditer(r"\.innerHTML\s*=\s*([^;\n]*)", JS):
        rhs = m.group(1).strip()
        assert rhs in ("''", '""') or (
            re.fullmatch(r"(['\"]).*\1", rhs) and "${" not in rhs and "+" not in rhs), rhs
    for s in ("/convert", "/bundle", "/extract-zip", "/formats", "'original'", "createImageTool",
              "getUint32", "createObjectURL", "revokeObjectURL", "loading = 'lazy'"):
        assert s in JS, s
    assert "data-imgtool" in JS or "dataset.imgtool" in JS
    assert re.search(r"CONCURRENCY\s*=\s*3\b", JS)
    assert "b64ToBlob" not in JS and "atob" not in JS


# ---- TC26
def test_tc26_generic_500_and_log(client, monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("bi-mat-noi-bo-123")
    monkeypatch.setattr(compress_api, "convert_image", boom)
    with caplog.at_level(logging.ERROR, logger=compress_api.logger.name):
        r = _post_convert(client, _transparent_png(), "a.png")
    assert r.status_code == 500
    assert r.get_json()["error"] == "Lỗi máy chủ khi xử lý ảnh, vui lòng thử lại"
    assert "bi-mat-noi-bo-123" not in r.get_data(as_text=True)
    assert any(x.levelno >= logging.ERROR and x.exc_info for x in caplog.records)


# ---- TC27
def test_tc27_busy_adding():
    assert "let busyAdding = false" in JS
    assert "Đang xử lý, vui lòng chờ" in JS
    assert re.search(r"async function runConvert\(\)\s*\{\s*if\s*\(\s*processing\s*\|\|\s*busyAdding\s*\)\s*return", JS)
    assert re.search(r"btn\.disabled\s*=\s*[^;]*busyAdding", JS)
    assert re.search(r"finally\s*\{\s*busyAdding\s*=\s*false", JS)


# ---- TC28
def test_tc28_settings_change_only():
    assert re.search(r"addEventListener\(\s*['\"]input['\"]\s*,\s*onSettingsChanged", JS) is None
    assert "addEventListener('change', onSettingsChanged)" in JS
    assert re.search(r"addEventListener\(\s*['\"]input['\"][\s\S]{0,120}qualityValue\.textContent", JS)


# ---- RAR (gói 1: TC2, TC7)
RAR_DATA = ROOT / "tests/data/rar"

try:
    from unrar.cffi import unrarlib as _unrarlib  # noqa: F401
    _HAS_UNRAR = True
except (ImportError, OSError):
    _HAS_UNRAR = False
needs_unrar = pytest.mark.skipif(not _HAS_UNRAR, reason="chưa cài unrar2-cffi")


def _rar_images():
    return (RAR_DATA / "anh.rar").read_bytes(), (RAR_DATA / "anh.zip").read_bytes()


def _extracted(client, content, name):
    r = _post_zip(client, content, name)
    assert r.status_code == 200, r.data[:200]
    items, end = _unpack(r.data)
    assert end["errors"] == [] and end["count"] == len(items)
    return {m["name"]: (m["mime"], d) for m, d in items}


@needs_unrar
@pytest.mark.parametrize("name", ["x.rar", "x.RAR", "x.zip"])
def test_rar_tc7_extract_giong_zip(client, name):
    rar, zipped = _rar_images()
    expected = _extracted(client, zipped, "x.zip")
    assert sorted(expected) == ["a.jpg", "sub/b.png", "ảnh 2.png"]
    assert _extracted(client, rar, name) == expected


@needs_unrar
def test_rar_tc2_ruot_zip(client):
    _, zipped = _rar_images()
    assert _extracted(client, zipped, "x.rar") == _extracted(client, zipped, "x.zip")


def _processed(client, content, name, **form):
    r = _process(client, [(content, name)], **form)
    assert r.status_code == 200, r.data[:200]
    z = zipfile.ZipFile(io.BytesIO(r.data))
    return {n: z.read(n) for n in z.namelist()}, json.loads(r.headers["X-Compress-Stats"])


@needs_unrar
@pytest.mark.parametrize("name", ["in.rar", "in.zip"])
def test_rar_tc7_process_giong_zip(client, name):
    rar, zipped = _rar_images()
    want, want_stats = _processed(client, zipped, "in.zip", format="png")
    got, stats = _processed(client, rar, name, format="png")
    assert got == want and stats == want_stats and stats["success"] == 3


@needs_unrar
def test_rar_tc7_process_gioi_han_anh(client, monkeypatch):
    rar, zipped = _rar_images()
    with zipfile.ZipFile(io.BytesIO(zipped)) as z:
        sizes = {n: z.getinfo(n).file_size for n in z.namelist() if n != "note.txt"}
    monkeypatch.setattr(compress_api, "ZIP_MAX_ENTRY_BYTES", max(sizes.values()) - 1)
    _, want = _processed(client, zipped, "in.zip")
    _, got = _processed(client, rar, "in.zip")
    assert got == want and got["failed"] >= 1
    r = _post_zip(client, rar, "x.rar")
    _, end = _unpack(r.data)
    assert len(end["errors"]) == want["failed"]


@needs_unrar
@pytest.mark.parametrize("fixture,needle", [
    ("mat_khau.rar", "mật khẩu"), ("ma_hoa_tieu_de.rar", "mật khẩu"),
    ("chia.part1.rar", "chia nhiều phần"), ("thuong.rar", "Không tìm thấy hình ảnh"),
])
def test_rar_tc7_tu_choi(client, fixture, needle):
    data = (RAR_DATA / fixture).read_bytes()
    r = _post_zip(client, data, "x.rar")
    assert r.status_code == 400
    # Mục mật khẩu không phải ảnh bị bỏ qua: chỉ còn "không có ảnh".
    error = r.get_json()["error"]
    if fixture == "mat_khau.rar":
        assert "Không tìm thấy hình ảnh" in error
    else:
        assert needle in error
    r = _process(client, [(data, "x.rar")])
    assert r.status_code == 400
    assert any(e.startswith("x.rar: ") for e in r.get_json()["stats"]["errors"])


@needs_unrar
def test_rar_tc7_qua_lon(client, monkeypatch):
    from modules import archive
    rar, _ = _rar_images()
    monkeypatch.setattr(archive, "MAX_TOTAL_BYTES", 100)
    r = _post_zip(client, rar, "x.rar")
    assert r.status_code == 400 and "quá lớn" in r.get_json()["error"]
    r = _process(client, [(rar, "x.rar")])
    assert r.status_code == 400
    assert "quá lớn" in r.get_json()["stats"]["errors"][0]


def test_rar_tc7_convert_va_duoi_la(client):
    r = _post_convert(client, b"Rar!\x1a\x07\x01\x00", "x.rar")
    assert r.status_code == 400
    assert r.get_json()["error"] == "Tệp ZIP/RAR hãy gửi tới /api/compress/extract-zip"
    r = _post_zip(client, b"x", "x.7z")
    assert r.status_code == 400 and r.get_json()["error"] == "Tệp phải có đuôi .zip hoặc .rar"
