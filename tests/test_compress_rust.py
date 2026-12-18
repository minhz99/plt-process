"""Nghiệm thu lõi Rust nén ảnh (TC4, TC6..TC19). Nhóm Rust thật tự skip khi chưa có/đang tắt Rust."""
from __future__ import annotations

import io
import json
import logging
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from app import app
from modules.compress import compress_api, rust_backend

ROOT = Path(__file__).resolve().parent.parent
BASE = "/api/compress"
ENV = rust_backend.ENV_FLAG
ENV_MIN = rust_backend.ENV_MIN_PIXELS
ENV_FMT = rust_backend.ENV_FORMATS
ALL_FMTS = "jpg,png,webp,avif"
REAL_CORE = rust_backend._core  # lõi thật (có thể None)
EXT_ENV_ON = rust_backend.enabled()  # trạng thái Rust ở môi trường bên ngoài lúc nạp test


@pytest.fixture()
def client():
    app.config["TESTING"] = True
    return app.test_client()


# ---------------------------------------------------------------- helpers
def _bytes(img, fmt, **kw):
    b = io.BytesIO()
    img.save(b, fmt, **kw)
    return b.getvalue()


def _opts(**form):
    f = {k: str(v) for k, v in form.items()}
    return compress_api.parse_options(f)


def _gradient(w, h, mode="RGB"):
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        for x in range(w):
            px[x, y] = ((x * 255) // max(w - 1, 1), (y * 255) // max(h - 1, 1), (x + y) % 256)
    return img if mode == "RGB" else img.convert(mode)


def _rgba(w, h):
    img = _gradient(w, h).convert("RGBA")
    img.putalpha(Image.linear_gradient("L").resize((w, h)))
    return img


def _post_convert(client, data, name="a.png", **form):
    f = {"file": (io.BytesIO(data), name)}
    f.update(form)
    return client.post(BASE + "/convert", data=f, content_type="multipart/form-data")


class Spy:
    """Đếm số lần rust_backend.encode được gọi."""
    def __init__(self, monkeypatch):
        self.calls = 0
        real = rust_backend.encode

        def wrapper(*a, **k):
            self.calls += 1
            return real(*a, **k)
        monkeypatch.setattr(rust_backend, "encode", wrapper)


class Fake:
    def __init__(self, avif=True, exc=None):
        self.calls = []
        self.avif = avif
        self.exc = exc

    def convert(self, *a):
        self.calls.append(a)
        if self.exc is not None:
            raise self.exc
        raise AssertionError("Fake.convert không được dùng để sinh kết quả")

    def has_avif(self):
        return self.avif

    def version(self):
        return "fake"


@pytest.fixture()
def real(monkeypatch):
    if REAL_CORE is None:
        pytest.skip("chưa cài plt_imgcore")
    if not EXT_ENV_ON:
        pytest.skip("Rust bị tắt bằng biến môi trường bên ngoài")
    monkeypatch.setenv(ENV, "1")
    monkeypatch.setenv(ENV_MIN, "0")
    monkeypatch.setenv(ENV_FMT, ALL_FMTS)
    return Spy(monkeypatch)


@pytest.fixture()
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(rust_backend, "_core", f)
    monkeypatch.setenv(ENV, "1")
    monkeypatch.setenv(ENV_FMT, ALL_FMTS)
    monkeypatch.delenv(ENV_MIN, raising=False)
    return f


FMT_INFO = {"jpg": ("JPEG", "image/jpeg", "jpg"), "png": ("PNG", "image/png", "png"),
            "webp": ("WEBP", "image/webp", "webp"), "avif": ("AVIF", "image/avif", "avif")}


def _fmts():
    out = ["jpg", "png", "webp"]
    out.append(pytest.param("avif", marks=pytest.mark.skipif(
        not compress_api._avif_supported(), reason="Pillow không có AVIF")))
    return out


# ---------------------------------------------------------------- TC2
def test_tc2_status_available(real):
    st = rust_backend.status()
    assert st["available"] is True and st["enabled"] is True
    assert st["avif"] is True and REAL_CORE.has_avif() is True
    assert st["version"]


# ---------------------------------------------------------------- TC6
@pytest.mark.parametrize("fmt", _fmts())
@pytest.mark.parametrize("mode,size", [("RGB", (200, 150)), ("RGBA", (120, 80))])
def test_tc6_formats(real, fmt, mode, size):
    src = _gradient(*size) if mode == "RGB" else _rgba(*size)
    res = compress_api.convert_image(_bytes(src, "PNG"), "a.png", _opts(format=fmt, keep_policy="any"))
    assert real.calls == 1
    pil, mime, ext = FMT_INFO[fmt]
    assert res.kept_original is False
    assert res.mimetype == mime and res.filename == f"a.{ext}" and res.fmt == fmt
    out = Image.open(io.BytesIO(res.data))
    out.load()
    assert out.format == pil and out.size == size
    if mode == "RGBA" and fmt != "jpg":
        assert "A" in out.mode


# ---------------------------------------------------------------- TC7
def test_tc7_transparent_to_jpg_white(real):
    data = _bytes(Image.new("RGBA", (100, 100), (0, 0, 0, 0)), "PNG")
    res = compress_api.convert_image(data, "t.png", _opts(format="jpg"))
    assert real.calls == 1 and res.kept_original is False
    out = Image.open(io.BytesIO(res.data)).convert("RGB")
    assert all(c >= 250 for c in out.getpixel((50, 50)))


# ---------------------------------------------------------------- TC8
def _oriented_jpeg(orientation):
    img = Image.new("RGB", (80, 40), (0, 0, 255))
    img.paste((255, 0, 0), (0, 0, 16, 16))  # góc trên-trái đỏ
    ex = Image.Exif()
    ex[0x0112] = orientation
    return _bytes(img, "JPEG", quality=95, exif=ex.tobytes()), img


def _corner_colors(img):
    img = img.convert("RGB")
    w, h = img.size
    pts = {"tl": (4, 4), "tr": (w - 5, 4), "bl": (4, h - 5), "br": (w - 5, h - 5)}
    return {k: img.getpixel(p) for k, p in pts.items()}


def _is_red(c):
    return c[0] > 180 and c[1] < 90 and c[2] < 90


@pytest.mark.parametrize("orientation,size", [(6, (40, 80)), (3, (80, 40)), (8, (40, 80))])
def test_tc8_auto_orient(real, orientation, size):
    data, _ = _oriented_jpeg(orientation)
    res = compress_api.convert_image(data, "o.jpg", _opts(format="jpg", auto_orient="true"))
    assert real.calls == 1
    out = Image.open(io.BytesIO(res.data))
    assert out.size == size
    from PIL import ImageOps
    ref = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    assert ref.size == size
    got, exp = _corner_colors(out), _corner_colors(ref)
    assert {k for k, v in got.items() if _is_red(v)} == {k for k, v in exp.items() if _is_red(v)}
    assert sum(_is_red(v) for v in got.values()) == 1


def test_tc8_no_auto_orient(real):
    data, _ = _oriented_jpeg(6)
    res = compress_api.convert_image(data, "o.jpg", _opts(format="jpg", auto_orient="false"))
    assert real.calls == 1
    out = Image.open(io.BytesIO(res.data))
    assert out.size == (80, 40)
    assert _is_red(_corner_colors(out)["tl"])


# ---------------------------------------------------------------- TC9
THUMB_CASES = [
    (400, 300, 100, 0), (300, 400, 100, 100), (1000, 1, 10, 10), (50, 50, 100, 100),
    (333, 777, 100, 100), (1001, 999, 200, 150), (4000, 3, 100, 100), (3, 4000, 100, 100),
    (800, 600, 0, 200), (800, 600, 300, 0), (640, 480, 640, 480), (641, 480, 640, 480),
    (1920, 1080, 1280, 720), (777, 333, 250, 250), (500, 500, 77, 0), (123, 456, 0, 50),
    (100, 100, 99, 99), (4000, 3, 0, 1), (3, 4000, 1, 0),
]


def _pillow_thumb(w, h, mw, mh):
    img = Image.new("L", (w, h))
    tw = mw if mw > 0 else w
    th = mh if mh > 0 else h
    if w > tw or h > th:
        img.thumbnail((tw, th), Image.Resampling.LANCZOS)
    return img.size


@pytest.mark.parametrize("w,h,mw,mh", THUMB_CASES)
def test_tc9_thumbnail_size_matches_pillow(real, w, h, mw, mh):
    exp = _pillow_thumb(w, h, mw, mh)
    got = REAL_CORE.thumbnail_size(w, h, mw, mh)
    if exp == (w, h):
        assert got is None
    else:
        assert tuple(got) == exp


@pytest.mark.parametrize("w,h,mw,mh", THUMB_CASES)
def test_tc9_convert_size_matches_pillow(real, w, h, mw, mh):
    data = _bytes(Image.new("RGB", (w, h), (10, 120, 200)), "PNG")
    res = compress_api.convert_image(data, "s.png", _opts(format="jpg", max_width=mw, max_height=mh))
    assert real.calls == 1
    exp = _pillow_thumb(w, h, mw, mh)
    out = Image.open(io.BytesIO(res.data))
    assert out.size == exp and (res.width, res.height) == exp


# ---------------------------------------------------------------- TC10
def test_tc10_kept_original_same_format(real):
    noisy = Image.frombytes("RGB", (64, 64), os.urandom(64 * 64 * 3))
    data = _bytes(noisy, "JPEG", quality=10)
    res = compress_api.convert_image(data, "n.jpg", _opts(format="jpg", quality=100))
    assert real.calls == 1
    assert res.kept_original is True and res.data == data and res.filename == "n.jpg"
    res2 = compress_api.convert_image(data, "n.jpg", _opts(format="png", quality=100))
    assert res2.kept_original is False and res2.filename == "n.png"


def test_tc10_exif_stripped_not_kept(real):
    ex = Image.Exif()
    ex[0x010F] = "TestMaker"
    data = _bytes(_gradient(200, 200), "JPEG", quality=95, exif=ex.tobytes())
    res = compress_api.convert_image(data, "e.jpg", _opts(format="jpg", quality=60, strip_metadata="true"))
    assert real.calls == 1 and res.kept_original is False
    assert 0x010F not in Image.open(io.BytesIO(res.data)).getexif()


def test_tc10_process_keep_policy_any_png_to_jpg(real, client):
    # ảnh nhiễu RGBA: PNG rất lớn, JPG nhỏ hơn nhiều nên không giữ bản gốc
    png = _bytes(Image.frombytes("RGBA", (400, 400), os.urandom(400 * 400 * 4)), "PNG")
    r = client.post(BASE + "/process", data={"files": (io.BytesIO(png), "big.png")},
                    content_type="multipart/form-data")
    assert r.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(r.data)).namelist()
    assert names == ["big.jpg"]
    assert real.calls == 1


# ---------------------------------------------------------------- TC11
def _src_images():
    out = {}
    out["L"] = (_bytes(_gradient(60, 50).convert("L"), "PNG"), "l.png")
    out["LA"] = (_bytes(_gradient(60, 50).convert("LA"), "PNG"), "la.png")
    p = _gradient(60, 50).convert("P")
    out["P_transp"] = (_bytes(p, "PNG", transparency=0), "p.png")
    out["BMP"] = (_bytes(_gradient(60, 50), "BMP"), "b.bmp")
    out["TIFF"] = (_bytes(_gradient(60, 50), "TIFF"), "t.tif")
    return out


@pytest.mark.parametrize("key", ["L", "LA", "P_transp", "BMP", "TIFF"])
@pytest.mark.parametrize("fmt", ["jpg", "png", "webp"])
def test_tc11_source_modes(real, key, fmt):
    data, name = _src_images()[key]
    res = compress_api.convert_image(data, name, _opts(format=fmt, keep_policy="any"))
    out = Image.open(io.BytesIO(res.data))
    out.load()
    assert out.format == FMT_INFO[fmt][0] and out.size == (60, 50)
    assert real.calls == 1


def test_tc11_original_format(real):
    for key, name_ext in (("BMP", "jpg"), ("TIFF", "jpg")):
        data, name = _src_images()[key]
        res = compress_api.convert_image(data, name, _opts(format="original"))
        assert res.fmt == name_ext and Image.open(io.BytesIO(res.data)).format == "JPEG"
    wp = _bytes(_gradient(80, 60), "WEBP")
    res = compress_api.convert_image(wp, "w.webp", _opts(format="original", quality=30))
    assert res.fmt == "webp"
    assert Image.open(io.BytesIO(res.data)).format == "WEBP"
    assert real.calls == 3


# ---------------------------------------------------------------- TC12
def test_tc12_convert_endpoint(real, client):
    data = _bytes(_gradient(300, 200), "PNG")
    r = _post_convert(client, data, "x.png", format="webp")
    assert r.status_code == 200
    info = json.loads(r.headers["X-Convert-Result"])
    for k in ("name", "original_name", "format", "mime", "kept_original", "original_size",
              "output_size", "saved_size", "saved_percent", "width", "height"):
        assert k in info
    assert info["output_size"] == len(r.data) and info["format"] == "webp"
    assert real.calls == 1


def test_tc12_process_zip_20(real, client):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for i in range(20):
            z.writestr(f"i{i}.png", _bytes(_gradient(100, 100), "PNG"))
    r = client.post(BASE + "/process", data={"files": (io.BytesIO(b.getvalue()), "p.zip"), "format": "jpg"},
                    content_type="multipart/form-data")
    assert r.status_code == 200
    stats = json.loads(r.headers["X-Compress-Stats"])
    assert stats["success"] == 20 and stats["failed"] == 0
    assert real.calls == 20


# ---------------------------------------------------------------- TC13 (Fake core, biên: không đủ điều kiện)
def _check_valid(res, fmt_pil):
    assert Image.open(io.BytesIO(res.data)).format == fmt_pil


def _png(size=(100, 100), **kw):
    return _bytes(_gradient(*size), "PNG", **kw)


@pytest.mark.skipif(not compress_api.HEIF_SUPPORT, reason="thiếu pillow-heif")
def test_tc13_heic(fake):
    data = _bytes(_gradient(100, 100), "HEIF")
    res = compress_api.convert_image(data, "h.heic", _opts(format="jpg"))
    assert fake.calls == [] and res.fmt == "jpg"
    _check_valid(res, "JPEG")


def test_tc13_strip_metadata_false_keeps_exif(fake):
    ex = Image.Exif()
    ex[0x010F] = "TestMaker"
    data = _bytes(_gradient(100, 100), "JPEG", quality=95, exif=ex.tobytes())
    res = compress_api.convert_image(data, "e.jpg", _opts(format="jpg", strip_metadata="false"))
    assert fake.calls == []
    assert Image.open(io.BytesIO(res.data)).getexif().get(0x010F) == "TestMaker"


@pytest.mark.skipif(not compress_api._avif_supported(), reason="no AVIF")
def test_tc13_avif_source(fake):
    data = _bytes(_gradient(100, 100), "AVIF")
    res = compress_api.convert_image(data, "a.avif", _opts(format="jpg"))
    assert fake.calls == [] and res.fmt == "jpg"


def test_tc13_mpo_source(fake):
    try:
        data = _bytes(_gradient(100, 100), "MPO")
    except Exception:
        pytest.skip("Pillow không ghi được MPO")
    if Image.open(io.BytesIO(data)).format != "MPO":
        pytest.skip("không tạo được MPO")
    res = compress_api.convert_image(data, "m.jpg", _opts(format="png"))
    assert fake.calls == []
    _check_valid(res, "PNG")


def test_tc13_cmyk_jpeg(fake):
    data = _bytes(Image.new("CMYK", (100, 100), (10, 20, 30, 40)), "JPEG")
    res = compress_api.convert_image(data, "c.jpg", _opts(format="png"))
    assert fake.calls == []
    _check_valid(res, "PNG")


def test_tc13_icc_profile(fake):
    ImageCms = pytest.importorskip("PIL.ImageCms")
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    data = _png(icc_profile=icc)
    assert Image.open(io.BytesIO(data)).info.get("icc_profile")
    res = compress_api.convert_image(data, "i.png", _opts(format="jpg"))
    assert fake.calls == []
    _check_valid(res, "JPEG")


def test_tc13_multipage_tiff(fake):
    a, b = _gradient(100, 100), _gradient(100, 100).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    buf = io.BytesIO()
    a.save(buf, "TIFF", save_all=True, append_images=[b])
    res = compress_api.convert_image(buf.getvalue(), "m.tif", _opts(format="png"))
    assert fake.calls == []
    _check_valid(res, "PNG")


def test_tc13_below_min_pixels_threshold(fake, monkeypatch):
    # 64*64 = 4096 đủ điều kiện, 63*64 < 4096 thì không: đếm lời gọi encode
    spy = Spy(monkeypatch)
    res = compress_api.convert_image(_png((63, 64)), "s.png", _opts(format="jpg"))
    assert spy.calls == 0 and fake.calls == [] and res.fmt == "jpg"
    _check_valid(res, "JPEG")


def test_tc13_boundary_min_pixels_is_eligible(fake, monkeypatch):
    # đúng ngưỡng 4096 thì Rust được gọi (Fake ném RuntimeError -> fallback Pillow vẫn đúng)
    fake.exc = RuntimeError("boom")
    spy = Spy(monkeypatch)
    res = compress_api.convert_image(_png((64, 64)), "s.png", _opts(format="jpg"))
    assert spy.calls == 1 and len(fake.calls) == 1
    _check_valid(res, "JPEG")


def test_tc13_avif_target_without_rust_avif(monkeypatch):
    f = Fake(avif=False)
    monkeypatch.setattr(rust_backend, "_core", f)
    monkeypatch.setenv(ENV, "1")
    monkeypatch.setenv(ENV_MIN, "0")
    monkeypatch.setenv(ENV_FMT, ALL_FMTS)
    if not compress_api._avif_supported():
        pytest.skip("Pillow không có AVIF")
    spy = Spy(monkeypatch)
    res = compress_api.convert_image(_png(), "a.png", _opts(format="avif"))
    assert f.calls == [] and spy.calls == 0
    _check_valid(res, "AVIF")


def test_tc13_skip_reason_unit(monkeypatch):
    monkeypatch.setenv(ENV_FMT, ALL_FMTS)
    base = dict(img_format="PNG", mode="RGB", n_frames=1, has_icc=False, strip_metadata=True,
                fmt="jpg", width=100, height=100, min_px=4096)
    assert rust_backend.skip_reason(**base) is None
    assert rust_backend.skip_reason(**{**base, "width": 64, "height": 64}) is None
    assert rust_backend.skip_reason(**{**base, "width": 64, "height": 63}) is not None
    assert rust_backend.skip_reason(**{**base, "strip_metadata": False})
    assert rust_backend.skip_reason(**{**base, "img_format": "GIF"})
    assert rust_backend.skip_reason(**{**base, "mode": "CMYK"})
    assert rust_backend.skip_reason(**{**base, "n_frames": 2})
    assert rust_backend.skip_reason(**{**base, "has_icc": True})


# ---------------------------------------------------------------- Vòng 2: PLT_COMPRESS_RUST_FORMATS
def test_r2_default_only_png_calls_encode(monkeypatch):
    f = Fake(exc=RuntimeError("boom"))  # lỗi -> fallback Pillow, kết quả vẫn đúng
    monkeypatch.setattr(rust_backend, "_core", f)
    monkeypatch.setenv(ENV, "1")
    monkeypatch.setenv(ENV_MIN, "0")
    monkeypatch.delenv(ENV_FMT, raising=False)
    spy = Spy(monkeypatch)
    fmts = ["jpg", "png", "webp"] + (["avif"] if compress_api._avif_supported() else [])
    for fmt in fmts:
        before = spy.calls
        res = compress_api.convert_image(_png(), "a.png", _opts(format=fmt, keep_policy="any"))
        _check_valid(res, FMT_INFO[fmt][0])
        assert spy.calls - before == (1 if fmt == "png" else 0), fmt
    assert len(f.calls) == 1


def test_r2_default_real_core_png_only(real, monkeypatch):
    monkeypatch.delenv(ENV_FMT, raising=False)
    res = compress_api.convert_image(_png(), "a.png", _opts(format="png", keep_policy="any"))
    assert real.calls == 1
    _check_valid(res, "PNG")
    for fmt in ("jpg", "webp"):
        res = compress_api.convert_image(_png(), "a.png", _opts(format=fmt, keep_policy="any"))
        _check_valid(res, FMT_INFO[fmt][0])
    assert real.calls == 1


def test_r2_skip_reason_by_target_format(monkeypatch):
    base = dict(img_format="PNG", mode="RGB", n_frames=1, has_icc=False, strip_metadata=True,
                width=100, height=100, min_px=4096)
    monkeypatch.delenv(ENV_FMT, raising=False)
    assert rust_backend.skip_reason(**base, fmt="png") is None
    for fmt in ("jpg", "webp", "avif"):
        assert rust_backend.skip_reason(**base, fmt=fmt)
    monkeypatch.setenv(ENV_FMT, ALL_FMTS)
    monkeypatch.setattr(rust_backend, "_core", Fake())
    for fmt in ("jpg", "png", "webp", "avif"):
        assert rust_backend.skip_reason(**base, fmt=fmt) is None


@pytest.mark.parametrize("val,exp", [
    ("abc", {"png"}), ("", {"png"}), ("  ", {"png"}), (",,", {"png"}), ("gif,bmp", {"png"}),
    (" PNG , webp ", {"png", "webp"}), ("jpeg", {"jpg"}), ("JPEG,jpg", {"jpg"}),
    ("jpg,png,webp,avif", {"jpg", "png", "webp", "avif"}), ("abc,avif", {"avif"}),
])
def test_r2_rust_formats_parse(monkeypatch, val, exp):
    monkeypatch.setenv(ENV_FMT, val)
    assert rust_backend.rust_formats() == exp


def test_r2_rust_formats_unset_and_status(monkeypatch):
    monkeypatch.delenv(ENV_FMT, raising=False)
    assert rust_backend.rust_formats() == {"png"}
    assert rust_backend.DEFAULT_RUST_FORMATS == {"png"}
    monkeypatch.setenv(ENV_FMT, "webp,jpeg")
    assert rust_backend.status()["rust_formats"] == ["jpg", "webp"]


# ---------------------------------------------------------------- TC14
@pytest.mark.parametrize("val", ["0", "false", "OFF", "No", " off "])
def test_tc14_env_disables(monkeypatch, val):
    monkeypatch.setattr(rust_backend, "_core", Fake())
    monkeypatch.setenv(ENV, val)
    assert rust_backend.enabled() is False


@pytest.mark.parametrize("val", [None, "1", "true", ""])
def test_tc14_env_enables(monkeypatch, val):
    monkeypatch.setattr(rust_backend, "_core", Fake())
    if val is None:
        monkeypatch.delenv(ENV, raising=False)
    else:
        monkeypatch.setenv(ENV, val)
    assert rust_backend.enabled() is True


def test_tc14_not_available_never_enabled(monkeypatch):
    monkeypatch.setattr(rust_backend, "_core", None)
    monkeypatch.setenv(ENV, "1")
    assert rust_backend.available() is False and rust_backend.enabled() is False
    assert rust_backend.has_avif() is False


@pytest.mark.parametrize("val,exp", [("abc", 4096), ("-5", 0), ("0", 0), ("100", 100), ("", 4096), ("1.5", 4096)])
def test_tc14_min_pixels(monkeypatch, val, exp):
    monkeypatch.setenv(ENV_MIN, val)
    assert rust_backend.min_pixels() == exp


def test_tc14_min_pixels_default(monkeypatch):
    monkeypatch.delenv(ENV_MIN, raising=False)
    assert rust_backend.min_pixels() == 4096


# ---------------------------------------------------------------- TC4 (env tắt: encode không được gọi)
def test_tc4_env_off_never_calls_rust(monkeypatch):
    f = Fake()
    monkeypatch.setattr(rust_backend, "_core", f)
    monkeypatch.setenv(ENV, "0")
    monkeypatch.setenv(ENV_MIN, "0")
    calls = []
    monkeypatch.setattr(rust_backend, "encode", lambda *a, **k: calls.append(a))
    res = compress_api.convert_image(_png(), "a.png", _opts(format="jpg"))
    assert calls == [] and f.calls == []
    _check_valid(res, "JPEG")


def test_tc4_env_off_real_core(monkeypatch):
    if REAL_CORE is None:
        pytest.skip("chưa cài plt_imgcore")
    monkeypatch.setenv(ENV, "0")
    monkeypatch.setenv(ENV_MIN, "0")
    spy = Spy(monkeypatch)
    res = compress_api.convert_image(_png(), "a.png", _opts(format="webp"))
    assert spy.calls == 0
    _check_valid(res, "WEBP")


# ---------------------------------------------------------------- TC15
def test_tc15_core_none(monkeypatch):
    monkeypatch.setattr(rust_backend, "_core", None)
    monkeypatch.delenv(ENV, raising=False)
    assert rust_backend.available() is False
    res = compress_api.convert_image(_png(), "a.png", _opts(format="webp"))
    _check_valid(res, "WEBP")
    assert res.filename == "a.webp"


class PanicLike(BaseException):
    pass


@pytest.mark.parametrize("exc", [RuntimeError("rt"), ValueError("val"), PanicLike("panic")])
def test_tc15_core_errors_fall_back(fake, monkeypatch, caplog, exc):
    monkeypatch.setenv(ENV_MIN, "0")
    fake.exc = exc
    with caplog.at_level(logging.WARNING):
        res = compress_api.convert_image(_png(), "a.png", _opts(format="jpg"))
    assert len(fake.calls) == 1
    _check_valid(res, "JPEG")
    assert res.filename == "a.jpg" and res.kept_original is False
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_tc15_keyboard_interrupt_propagates(fake, monkeypatch):
    monkeypatch.setenv(ENV_MIN, "0")
    fake.exc = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        compress_api.convert_image(_png(), "a.png", _opts(format="jpg"))


# ---------------------------------------------------------------- TC16
def test_tc16_garbage_rejected_with_rust(real, client):
    r = _post_convert(client, b"garbage" * 10, "hong.jpg")
    assert r.status_code == 400
    assert r.get_json()["error"] == "Không đọc được ảnh (tệp hỏng hoặc không phải ảnh)"


def test_tc16_garbage_rejected_fake(fake, client):
    r = _post_convert(client, b"garbage" * 10, "hong.jpg")
    assert r.status_code == 400
    assert r.get_json()["error"] == "Không đọc được ảnh (tệp hỏng hoặc không phải ảnh)"


def test_tc16_heic_without_support(fake, client, monkeypatch):
    monkeypatch.setattr(compress_api, "HEIF_SUPPORT", False)
    r = _post_convert(client, b"x" * 100, "a.heic")
    assert r.status_code == 400 and "pillow-heif" in r.get_json()["error"]
    assert fake.calls == []


# ---------------------------------------------------------------- TC17
def test_tc17_api_surface():
    import inspect
    assert compress_api.ZIP_MAX_ENTRY_BYTES == 256 * 1024 * 1024
    assert not hasattr(compress_api, "MAX_ITEMS") and not hasattr(compress_api, "ZIP_MAX_TOTAL_BYTES")
    assert list(inspect.signature(compress_api.convert_image).parameters) == ["data", "filename", "opts"]
    assert callable(compress_api._convert_image_pillow) and callable(compress_api._build_result)
    src_pillow = inspect.getsource(compress_api._convert_image_pillow)
    src_rust = inspect.getsource(compress_api._convert_image_rust)
    assert "_build_result" in src_pillow and "_build_result" in src_rust


# ---------------------------------------------------------------- TC18
BENCH_COLS = ["Ảnh", "KT gốc", "Định dạng", "Pillow ms", "Rust ms", "x nhanh", "Pillow KB", "Rust KB"]


def _run_bench(env_extra):
    env = {**os.environ, **env_extra}
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "bench_compress.py"), "--repeat", "1",
                           "--formats", "jpg,png,webp"],
                          cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=300)


def test_tc18_bench_without_rust():
    p = _run_bench({ENV: "0"})
    assert p.returncode == 0, p.stderr[-2000:]
    for c in BENCH_COLS:
        assert c in p.stdout, c
    print(p.stdout)


def test_tc18_bench_with_rust(real):
    p = _run_bench({ENV: "1"})
    assert p.returncode == 0, p.stderr[-2000:]
    for c in BENCH_COLS + ["Δ%"]:
        assert c in p.stdout, c
    print(p.stdout)


# ---------------------------------------------------------------- TC19
def test_tc19_gitignore_and_requirements():
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "target/" in [l.strip() for l in gi]
    assert "rust/plt_imgcore/target/" in [l.strip() for l in gi]
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "imgcore" not in req and "maturin" not in req
