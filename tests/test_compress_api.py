"""Nghiệm thu nâng cấp nén & chuyển đổi ảnh (TC1..TC24)."""
from __future__ import annotations

import base64
import io
import json
import logging
import re
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from app import app
from modules.compress import compress_api

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "static/js/image_compress.js").read_text(encoding="utf-8")
HTML_SRC = (ROOT / "templates/components/workspaces/compress.html").read_text(encoding="utf-8")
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
    assert j["default"] == "jpg" and j["max_items"] == 100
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


def test_tc14_extract(client):
    a, b, _ = _imgs()
    z = _zip([("a.jpg", a), ("sub/b.png", b), ("__MACOSX/._a.jpg", b"x"), (".DS_Store", b"x"), ("note.txt", b"t")])
    r = _post_zip(client, z)
    assert r.status_code == 200
    j = r.get_json()
    assert sorted(i["name"] for i in j["items"]) == ["a.jpg", "sub/b.png"]
    m = {i["name"]: i for i in j["items"]}
    assert base64.b64decode(m["a.jpg"]["data"]) == a and m["a.jpg"]["size"] == len(a)
    assert base64.b64decode(m["sub/b.png"]["data"]) == b and m["sub/b.png"]["size"] == len(b)
    assert j["truncated"] is False


def test_tc15_limits(client, monkeypatch):
    a, b, c = _imgs()
    z = _zip([("1.jpg", a), ("2.png", b), ("3.jpg", c)])
    monkeypatch.setattr(compress_api, "MAX_ITEMS", 2)
    j = _post_zip(client, z).get_json()
    assert len(j["items"]) == 2 and j["truncated"] is True and j["errors"]
    monkeypatch.setattr(compress_api, "MAX_ITEMS", 100)
    monkeypatch.setattr(compress_api, "ZIP_MAX_TOTAL_BYTES", len(a) + 1)
    j = _post_zip(client, z).get_json()
    assert j["truncated"] is True


def test_tc16_extract_rejects(client):
    a, _, _ = _imgs()
    assert client.post(BASE + "/extract-zip", data={}, content_type="multipart/form-data").status_code == 400
    assert _post_zip(client, a, "a.jpg").status_code == 400
    assert _post_zip(client, b"junk" * 20, "x.zip").status_code == 400
    assert _post_zip(client, _zip([("note.txt", b"t")])).status_code == 400


def test_tc17_safe_name(client):
    a, _, _ = _imgs()
    j = _post_zip(client, _zip([("../../evil.jpg", a)])).get_json()
    names = [i["name"] for i in j["items"]]
    assert names == ["evil.jpg"]
    assert all(".." not in n and not n.startswith("/") for n in names)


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


# ---- TC23, TC24
def test_tc23_html(client):
    html = client.get("/compress").get_data(as_text=True)
    ids = ["compress-format", "btn-compress-process", "btn-compress-download-all", "btn-compress-clear",
           "compress-file-list", "compress-progress-bar", "compress-stats-container", "compress-quality",
           "compress-max-width", "compress-max-height", "compress-strip-meta", "compress-auto-orient"]
    for i in ids:
        assert f'id="{i}"' in html, i
    assert re.search(r'<option[^>]*value="jpg"[^>]*selected', html)
    js_ids = set(re.findall(r"['\"]((?:btn-)?compress-[\w-]+)['\"]", JS))
    assert len(js_ids) >= 15, sorted(js_ids)
    for i in sorted(js_ids):
        assert f'id="{i}"' in html, i


def test_tc24_static():
    assert "http://" not in JS and "https://" not in JS
    assert "http://" not in HTML_SRC and "https://" not in HTML_SRC
    assert "innerHTML +=" not in JS
    for m in re.finditer(r"\.innerHTML\s*=\s*([^;\n]*)", JS):
        rhs = m.group(1).strip()
        assert rhs in ("''", '""') or (
            re.fullmatch(r"(['\"]).*\1", rhs) and "${" not in rhs and "+" not in rhs), rhs
    assert "/convert" in JS and "/bundle" in JS and "/extract-zip" in JS and "/formats" in JS
    assert re.search(r"CONCURRENCY\s*=\s*[23]\b", JS)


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
