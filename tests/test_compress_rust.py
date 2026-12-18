"""Nghiệm thu lõi Rust mã hoá PNG plt_imgcore 0.2.0 (PNG luôn qua Rust; JPG/WebP/AVIF luôn Pillow).

Nhóm "lõi thật" tự skip khi plt_imgcore thật không có/không đủ API (convert_png, encode_png).
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageOps

from app import app
from modules.compress import compress_api, rust_backend

ROOT = Path(__file__).resolve().parent.parent
BASE = "/api/compress"
REAL_CORE = rust_backend._core  # lõi thật (có thể None)
REAL_OK = REAL_CORE is not None and rust_backend.available()
NO_CORE_MSG = "Máy chủ thiếu gói plt-imgcore để xuất PNG, chạy lại START.cmd"
BAD_IMG_MSG = "Không đọc được ảnh (tệp hỏng hoặc không phải ảnh)"
SRV_ERR_MSG = "Lỗi máy chủ khi xử lý ảnh, vui lòng thử lại"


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
    return compress_api.parse_options({k: str(v) for k, v in form.items()})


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


def _png(size=(100, 100), **kw):
    return _bytes(_gradient(*size), "PNG", **kw)


def _post_convert(client, data, name="a.png", **form):
    f = {"file": (io.BytesIO(data), name)}
    f.update(form)
    return client.post(BASE + "/convert", data=f, content_type="multipart/form-data")


def _check_valid(res, fmt_pil):
    assert Image.open(io.BytesIO(res.data)).format == fmt_pil


class Spy:
    """Bọc lõi thật, đếm lời gọi convert_png / encode_png."""
    def __init__(self, monkeypatch):
        self.convert_png_calls = 0
        self.encode_png_calls = 0
        self._real = rust_backend._core
        monkeypatch.setattr(rust_backend, "_core", self)

    @property
    def total(self):
        return self.convert_png_calls + self.encode_png_calls

    def convert_png(self, *a):
        self.convert_png_calls += 1
        return self._real.convert_png(*a)

    def encode_png(self, *a):
        self.encode_png_calls += 1
        return self._real.encode_png(*a)

    def thumbnail_size(self, *a):
        return self._real.thumbnail_size(*a)

    def version(self):
        return self._real.version()


class Fake:
    """Lõi giả: convert_png ném `exc` (hoặc AssertionError nếu không đặt exc);
    encode_png sinh PNG bằng Pillow (chỉ trong test) và đếm lời gọi."""
    def __init__(self, exc=None, encode_exc=None):
        self.convert_calls = []
        self.encode_calls = []
        self.exc = exc
        self.encode_exc = encode_exc

    def convert_png(self, *a):
        self.convert_calls.append(a)
        if self.exc is not None:
            raise self.exc
        raise AssertionError("Fake.convert_png không được dùng để sinh kết quả")

    def encode_png(self, raw, w, h, channels, icc=None, exif=None):
        self.encode_calls.append((len(raw), w, h, channels, icc, exif))
        if self.encode_exc is not None:
            raise self.encode_exc
        img = Image.frombytes("RGBA" if channels == 4 else "RGB", (w, h), bytes(raw))
        return _bytes(img, "PNG")

    def thumbnail_size(self, *a):
        return None

    def version(self):
        return "fake"


@pytest.fixture()
def real(monkeypatch):
    if not REAL_OK:
        pytest.skip("chưa cài plt_imgcore >= 0.2.0 (convert_png/encode_png)")
    return Spy(monkeypatch)


@pytest.fixture()
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(rust_backend, "_core", f)
    return f


@pytest.fixture()
def nocore(monkeypatch):
    monkeypatch.setattr(rust_backend, "_core", None)


class Old010:
    """Giả lập lõi 0.1.0 cũ: chỉ có convert, has_avif, version."""
    def convert(self, *a):
        raise AssertionError("không được gọi")

    def has_avif(self):
        return True

    def version(self):
        return "0.1.0"


FMT_INFO = {"jpg": ("JPEG", "image/jpeg", "jpg"), "png": ("PNG", "image/png", "png"),
            "webp": ("WEBP", "image/webp", "webp"), "avif": ("AVIF", "image/avif", "avif")}


def _non_png_fmts():
    out = ["jpg", "webp"]
    out.append(pytest.param("avif", marks=pytest.mark.skipif(
        not compress_api._avif_supported(), reason="Pillow không có AVIF")))
    return out


# ---------------------------------------------------------------- TC1 (cargo)
def test_tc1_cargo_files():
    cargo = (ROOT / "rust/plt_imgcore/Cargo.toml").read_text(encoding="utf-8")
    pyproj = (ROOT / "rust/plt_imgcore/pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'^version\s*=\s*"0\.3\.0"', cargo, re.M)
    for s in ("jpeg-encoder", "webp =", "ravif", "rgb =", "avif"):
        assert s not in cargo and s not in pyproj, s
    lock = (ROOT / "rust/plt_imgcore/Cargo.lock").read_text(encoding="utf-8")
    assert not re.search(r"ravif|jpeg-encoder|libwebp", lock)


@pytest.mark.skipif(shutil.which("cargo") is None, reason="không có cargo")
def test_tc1_cargo_test():
    p = subprocess.run(["cargo", "test", "--no-default-features", "--locked"],
                       cwd=str(ROOT / "rust/plt_imgcore"), capture_output=True, text=True, timeout=590)
    assert p.returncode == 0, (p.stdout + p.stderr)[-3000:]


# ---------------------------------------------------------------- TC2
def test_tc2_core_api():
    if REAL_CORE is None:
        pytest.skip("chưa cài plt_imgcore")
    assert REAL_CORE.version() in ("0.2.0", "0.3.0")
    for n in ("convert_png", "encode_png", "thumbnail_size", "version"):
        assert hasattr(REAL_CORE, n), n
    assert not hasattr(REAL_CORE, "convert") and not hasattr(REAL_CORE, "has_avif")


def test_tc2_status_available(real):
    st = rust_backend.status()
    assert st == {"available": True, "version": REAL_CORE.version(), "import_error": None}


# ---------------------------------------------------------------- TC3
@pytest.mark.parametrize("name", ["ENV_FLAG", "ENV_FORMATS", "ENV_MIN_PIXELS", "enabled",
                                  "min_pixels", "rust_formats", "has_avif", "encode"])
def test_tc3_removed_attrs(name):
    assert not hasattr(rust_backend, name)


def test_tc3_status_keys(monkeypatch):
    for core in (None, Fake(), Old010()):
        monkeypatch.setattr(rust_backend, "_core", core)
        assert set(rust_backend.status()) == {"available", "version", "import_error"}


def test_tc3_env_off_does_not_change_path(real, monkeypatch):
    monkeypatch.setenv("PLT_COMPRESS_RUST", "0")
    monkeypatch.setenv("PLT_COMPRESS_RUST_FORMATS", "jpg")
    monkeypatch.setenv("PLT_COMPRESS_RUST_MIN_PIXELS", "999999")
    res = compress_api.convert_image(_png((16, 16)), "a.png", _opts(format="png"))
    assert real.convert_png_calls == 1
    _check_valid(res, "PNG")
    assert rust_backend.available() is True


# ---------------------------------------------------------------- TC4 / TC5
@pytest.mark.parametrize("fmt", _non_png_fmts())
def test_tc4_non_png_zero_rust_calls(real, fmt):
    res = compress_api.convert_image(_png(), "a.png", _opts(format=fmt))
    _check_valid(res, FMT_INFO[fmt][0])
    assert real.total == 0


def test_tc4_no_pillow_png_save_in_source():
    src = (ROOT / "modules/compress/compress_api.py").read_text(encoding="utf-8")
    assert "format='PNG'" not in src and 'format="PNG"' not in src
    assert "save_kwargs['optimize'] = True" not in src
    assert "rust_backend.encode_png" in src and "rust_backend.convert_png" in src


def test_tc4_png_always_hits_rust_even_when_pillow_would_work(real):
    for name, data in (("a.png", _png()), ("b.png", _bytes(_rgba(40, 30), "PNG"))):
        before = real.total
        compress_api.convert_image(data, name, _opts(format="png"))
        assert real.total - before >= 1


TC5_COMBOS = {"PNG": ["RGB", "RGBA", "L", "LA", "P"], "JPEG": ["RGB", "L"],
              "WEBP": ["RGB", "RGBA", "L", "LA", "P"], "BMP": ["RGB", "L", "P"],
              "TIFF": ["RGB", "RGBA", "L"]}


@pytest.mark.parametrize("src_fmt,mode", [(f, m) for f, ms in TC5_COMBOS.items() for m in ms])
@pytest.mark.parametrize("size", [(8, 8), (60, 50)])
def test_tc5_fast_path_sources(real, src_fmt, mode, size):
    base = _rgba(*size) if mode in ("RGBA", "LA") else _gradient(*size)
    img = base.convert(mode)
    kw = {"transparency": 0} if (mode == "P" and src_fmt == "PNG") else {}
    try:
        data = _bytes(img, src_fmt, **kw)
    except Exception:
        pytest.skip(f"Pillow không ghi được {src_fmt}/{mode}")
    res = compress_api.convert_image(data, "s.x", _opts(format="png"))
    assert real.convert_png_calls == 1 and real.encode_png_calls == 0
    out = Image.open(io.BytesIO(res.data))
    out.load()
    assert out.format == "PNG" and out.size == size
    has_alpha = mode in ("RGBA", "LA") or (mode == "P" and bool(kw))
    if has_alpha and Image.open(io.BytesIO(data)).mode in ("RGBA", "LA", "P"):
        assert "A" in out.mode or "transparency" in out.info


# ---------------------------------------------------------------- TC6
def _oriented_jpeg(orientation):
    img = Image.new("RGB", (80, 40), (0, 0, 255))
    img.paste((255, 0, 0), (0, 0, 16, 16))
    ex = Image.Exif()
    ex[0x0112] = orientation
    return _bytes(img, "JPEG", quality=95, exif=ex.tobytes())


def _corner_colors(img):
    img = img.convert("RGB")
    w, h = img.size
    pts = {"tl": (4, 4), "tr": (w - 5, 4), "bl": (4, h - 5), "br": (w - 5, h - 5)}
    return {k: img.getpixel(p) for k, p in pts.items()}


def _is_red(c):
    return c[0] > 180 and c[1] < 90 and c[2] < 90


@pytest.mark.parametrize("orientation,size", [(6, (40, 80)), (3, (80, 40)), (8, (40, 80))])
def test_tc6_auto_orient(real, orientation, size):
    data = _oriented_jpeg(orientation)
    res = compress_api.convert_image(data, "o.jpg", _opts(format="png", auto_orient="true"))
    assert real.convert_png_calls == 1
    out = Image.open(io.BytesIO(res.data))
    assert out.format == "PNG" and out.size == size
    ref = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    assert ref.size == size
    got, exp = _corner_colors(out), _corner_colors(ref)
    assert {k for k, v in got.items() if _is_red(v)} == {k for k, v in exp.items() if _is_red(v)}
    assert sum(_is_red(v) for v in got.values()) == 1


def test_tc6_no_auto_orient(real):
    res = compress_api.convert_image(_oriented_jpeg(6), "o.jpg", _opts(format="png", auto_orient="false"))
    out = Image.open(io.BytesIO(res.data))
    assert out.size == (80, 40) and _is_red(_corner_colors(out)["tl"])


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
def test_tc6_thumbnail_size_matches_pillow(real, w, h, mw, mh):
    exp = _pillow_thumb(w, h, mw, mh)
    got = REAL_CORE.thumbnail_size(w, h, mw, mh)
    if exp == (w, h):
        assert got is None
    else:
        assert tuple(got) == exp


@pytest.mark.parametrize("w,h,mw,mh", THUMB_CASES)
def test_tc6_convert_size_matches_pillow(real, w, h, mw, mh):
    data = _bytes(Image.new("RGB", (w, h), (10, 120, 200)), "PNG")
    res = compress_api.convert_image(data, "s.png", _opts(format="png", max_width=mw, max_height=mh))
    assert real.convert_png_calls == 1
    exp = _pillow_thumb(w, h, mw, mh)
    out = Image.open(io.BytesIO(res.data))
    assert out.size == exp and (res.width, res.height) == exp


# ---------------------------------------------------------------- TC7 (không đủ điều kiện đường nhanh)
def _ineligible_cases():
    cases = []
    cases.append(("cmyk", _bytes(Image.new("CMYK", (100, 100), (10, 20, 30, 40)), "JPEG"), "c.jpg", {}))
    a = _gradient(100, 100)
    b = a.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    buf = io.BytesIO()
    a.save(buf, "TIFF", save_all=True, append_images=[b])
    cases.append(("multipage", buf.getvalue(), "m.tif", {}))
    try:
        from PIL import ImageCms
        icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        cases.append(("icc", _png(icc_profile=icc), "i.png", {}))
    except Exception:
        pass
    cases.append(("strip_false", _png(), "s.png", {"strip_metadata": "false"}))
    return cases


@pytest.mark.parametrize("idx", range(4))
def test_tc7_ineligible_uses_encode_png_fake(fake, idx):
    cases = _ineligible_cases()
    if idx >= len(cases):
        pytest.skip("không tạo được ca này")
    key, data, name, extra = cases[idx]
    res = compress_api.convert_image(data, name, _opts(format="png", **extra))
    assert fake.convert_calls == [], key
    assert len(fake.encode_calls) == 1, key
    _check_valid(res, "PNG")


@pytest.mark.parametrize("idx", range(4))
def test_tc7_ineligible_real_core(real, idx):
    cases = _ineligible_cases()
    if idx >= len(cases):
        pytest.skip("không tạo được ca này")
    key, data, name, extra = cases[idx]
    res = compress_api.convert_image(data, name, _opts(format="png", **extra))
    assert real.convert_png_calls == 0 and real.encode_png_calls == 1, key
    out = Image.open(io.BytesIO(res.data))
    out.load()
    assert out.format == "PNG" and out.size == (100, 100)


@pytest.mark.skipif(not compress_api.HEIF_SUPPORT, reason="thiếu pillow-heif")
def test_tc7_heic(fake):
    data = _bytes(_gradient(100, 100), "HEIF")
    res = compress_api.convert_image(data, "h.heic", _opts(format="png"))
    assert fake.convert_calls == [] and len(fake.encode_calls) == 1
    _check_valid(res, "PNG")


@pytest.mark.skipif(not compress_api._avif_supported(), reason="no AVIF")
def test_tc7_avif_source(fake):
    data = _bytes(_gradient(100, 100), "AVIF")
    res = compress_api.convert_image(data, "a.avif", _opts(format="png"))
    assert fake.convert_calls == [] and len(fake.encode_calls) == 1
    _check_valid(res, "PNG")


def test_tc7_mpo_source(fake):
    try:
        data = _bytes(_gradient(100, 100), "MPO")
    except Exception:
        pytest.skip("Pillow không ghi được MPO")
    if Image.open(io.BytesIO(data)).format != "MPO":
        pytest.skip("không tạo được MPO")
    res = compress_api.convert_image(data, "m.jpg", _opts(format="png"))
    assert fake.convert_calls == [] and len(fake.encode_calls) == 1
    _check_valid(res, "PNG")


def test_tc7_skip_reason_unit():
    base = dict(img_format="PNG", mode="RGB", n_frames=1, has_icc=False, strip_metadata=True)
    assert rust_backend.skip_reason(**base) is None
    assert rust_backend.skip_reason(**{**base, "strip_metadata": False})
    assert rust_backend.skip_reason(**{**base, "img_format": "GIF"})
    assert rust_backend.skip_reason(**{**base, "img_format": "MPO"})
    assert rust_backend.skip_reason(**{**base, "mode": "CMYK"})
    assert rust_backend.skip_reason(**{**base, "mode": "I;16"})
    assert rust_backend.skip_reason(**{**base, "n_frames": 2})
    assert rust_backend.skip_reason(**{**base, "has_icc": True})
    with pytest.raises(TypeError):
        rust_backend.skip_reason(**base, fmt="png", width=1, height=1, min_px=0)


# ---------------------------------------------------------------- TC8
def test_tc8_encode_png_rgba_lossless(real):
    w, h = 17, 9
    raw = os.urandom(w * h * 4)
    out = rust_backend.encode_png(raw, w, h, 4)
    im = Image.open(io.BytesIO(out))
    im.load()
    assert im.format == "PNG" and im.mode == "RGBA" and im.size == (w, h)
    assert im.tobytes() == raw


def test_tc8_encode_png_rgb_lossless(real):
    w, h = 17, 9
    raw = os.urandom(w * h * 3)
    out = rust_backend.encode_png(raw, w, h, 3)
    im = Image.open(io.BytesIO(out))
    im.load()
    assert im.mode == "RGB" and im.tobytes() == raw


def test_tc8_encode_png_1x1_boundary(real):
    out = rust_backend.encode_png(bytes([1, 2, 3, 4]), 1, 1, 4)
    assert Image.open(io.BytesIO(out)).convert("RGBA").getpixel((0, 0)) == (1, 2, 3, 4)


@pytest.mark.parametrize("args", [
    (b"\x00" * (17 * 9 * 4 - 1), 17, 9, 4),   # thiếu 1 byte
    (b"\x00" * (17 * 9 * 4 + 1), 17, 9, 4),   # thừa 1 byte
    (b"\x00" * (17 * 9 * 3), 17, 9, 4),       # channels không khớp
    (b"\x00" * (17 * 9 * 2), 17, 9, 2),       # channels=2
    (b"\x00" * (17 * 9), 17, 9, 1),           # channels=1
    (b"", 0, 9, 4),                           # rộng 0
    (b"", 17, 0, 3),                          # cao 0
])
def test_tc8_encode_png_rejects_bad_input(real, args):
    with pytest.raises(RuntimeError):
        rust_backend.encode_png(*args)


# ---------------------------------------------------------------- TC9 / TC10 (metadata)
def _srgb_icc():
    ImageCms = pytest.importorskip("PIL.ImageCms")
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def test_tc9_icc_preserved_when_not_stripped(real):
    icc = _srgb_icc()
    data = _png((64, 64), icc_profile=icc)
    assert Image.open(io.BytesIO(data)).info.get("icc_profile") == icc
    res = compress_api.convert_image(data, "i.png", _opts(format="png", strip_metadata="false"))
    out = Image.open(io.BytesIO(res.data))
    out.load()
    assert out.info.get("icc_profile") == icc
    assert real.encode_png_calls == 1


def test_tc9_icc_dropped_when_stripped(real):
    icc = _srgb_icc()
    res = compress_api.convert_image(_png((64, 64), icc_profile=icc), "i.png",
                                     _opts(format="png", strip_metadata="true"))
    out = Image.open(io.BytesIO(res.data))
    out.load()
    assert "icc_profile" not in out.info


def test_tc10_exif_preserved_when_not_stripped(real):
    ex = Image.Exif()
    ex[0x010F] = "TestMaker"
    data = _bytes(_gradient(200, 200), "JPEG", quality=95, exif=ex.tobytes())
    res = compress_api.convert_image(data, "e.jpg", _opts(format="png", strip_metadata="false"))
    out = Image.open(io.BytesIO(res.data))
    out.load()
    assert out.getexif().get(0x010F) == "TestMaker"


def test_tc10_exif_stripped_not_kept(real):
    ex = Image.Exif()
    ex[0x010F] = "TestMaker"
    data = _bytes(_gradient(200, 200), "JPEG", quality=95, exif=ex.tobytes())
    res = compress_api.convert_image(data, "e.jpg", _opts(format="png", strip_metadata="true"))
    out = Image.open(io.BytesIO(res.data))
    out.load()
    assert 0x010F not in out.getexif() and res.kept_original is False


def test_tc10_kept_original_same_format(real):
    noisy = Image.frombytes("RGB", (64, 64), os.urandom(64 * 64 * 3))
    data = _bytes(noisy, "JPEG", quality=10)
    res = compress_api.convert_image(data, "n.jpg", _opts(format="jpg", quality=100))
    assert real.total == 0
    assert res.kept_original is True and res.data == data and res.filename == "n.jpg"
    res2 = compress_api.convert_image(data, "n.jpg", _opts(format="png", quality=100))
    assert res2.kept_original is False and res2.filename == "n.png" and real.total == 1


def test_tc10_process_keep_policy_any_png_to_jpg(real, client):
    png = _bytes(Image.frombytes("RGBA", (400, 400), os.urandom(400 * 400 * 4)), "PNG")
    r = client.post(BASE + "/process", data={"files": (io.BytesIO(png), "big.png")},
                    content_type="multipart/form-data")
    assert r.status_code == 200
    assert zipfile.ZipFile(io.BytesIO(r.data)).namelist() == ["big.jpg"]
    assert real.total == 0


# ---------------------------------------------------------------- TC11 (jpg/webp/avif giữ Pillow)
def test_tc11_alpha_to_jpg_white(real):
    data = _bytes(Image.new("RGBA", (100, 100), (0, 0, 0, 0)), "PNG")
    res = compress_api.convert_image(data, "t.png", _opts(format="jpg"))
    assert real.total == 0 and res.kept_original is False
    assert all(c >= 250 for c in Image.open(io.BytesIO(res.data)).convert("RGB").getpixel((50, 50)))


@pytest.mark.parametrize("key", ["L", "LA", "P_transp", "BMP", "TIFF"])
@pytest.mark.parametrize("fmt", ["jpg", "png", "webp"])
def test_tc11_source_modes(real, key, fmt):
    srcs = {
        "L": (_bytes(_gradient(60, 50).convert("L"), "PNG"), "l.png"),
        "LA": (_bytes(_gradient(60, 50).convert("LA"), "PNG"), "la.png"),
        "P_transp": (_bytes(_gradient(60, 50).convert("P"), "PNG", transparency=0), "p.png"),
        "BMP": (_bytes(_gradient(60, 50), "BMP"), "b.bmp"),
        "TIFF": (_bytes(_gradient(60, 50), "TIFF"), "t.tif"),
    }
    data, name = srcs[key]
    res = compress_api.convert_image(data, name, _opts(format=fmt))
    out = Image.open(io.BytesIO(res.data))
    out.load()
    assert out.format == FMT_INFO[fmt][0] and out.size == (60, 50)
    assert real.total == (1 if fmt == "png" else 0)


def test_tc11_original_format(real):
    for src, name in ((_bytes(_gradient(60, 50), "BMP"), "b.bmp"), (_bytes(_gradient(60, 50), "TIFF"), "t.tif")):
        res = compress_api.convert_image(src, name, _opts(format="original"))
        assert res.fmt == "jpg" and Image.open(io.BytesIO(res.data)).format == "JPEG"
    wp = _bytes(_gradient(80, 60), "WEBP")
    res = compress_api.convert_image(wp, "w.webp", _opts(format="original", quality=30))
    assert res.fmt == "webp" and Image.open(io.BytesIO(res.data)).format == "WEBP"
    assert real.total == 0
    res = compress_api.convert_image(_png(), "p.png", _opts(format="original"))
    assert res.fmt == "png" and Image.open(io.BytesIO(res.data)).format == "PNG"
    assert real.total == 1


def test_tc11_exif_kept_jpg_strip_false(real):
    ex = Image.Exif()
    ex[0x010F] = "TestMaker"
    data = _bytes(_gradient(100, 100), "JPEG", quality=95, exif=ex.tobytes())
    res = compress_api.convert_image(data, "e.jpg", _opts(format="jpg", strip_metadata="false"))
    assert real.total == 0
    assert Image.open(io.BytesIO(res.data)).getexif().get(0x010F) == "TestMaker"


def test_tc11_convert_endpoint_webp(real, client):
    r = _post_convert(client, _bytes(_gradient(300, 200), "PNG"), "x.png", format="webp")
    assert r.status_code == 200
    info = json.loads(r.headers["X-Convert-Result"])
    for k in ("name", "original_name", "format", "mime", "kept_original", "original_size",
              "output_size", "saved_size", "saved_percent", "width", "height"):
        assert k in info
    assert info["output_size"] == len(r.data) and info["format"] == "webp"
    assert real.total == 0


def test_tc11_process_zip_20_png(real, client):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for i in range(20):
            z.writestr(f"i{i}.png", _bytes(_gradient(100, 100), "PNG"))
    r = client.post(BASE + "/process", data={"files": (io.BytesIO(b.getvalue()), "p.zip"), "format": "png"},
                    content_type="multipart/form-data")
    assert r.status_code == 200
    stats = json.loads(r.headers["X-Compress-Stats"])
    assert stats["success"] == 20 and stats["failed"] == 0
    assert real.convert_png_calls == 20 and real.encode_png_calls == 0


# ---------------------------------------------------------------- TC12
class PanicLike(BaseException):
    pass


@pytest.mark.parametrize("exc", [RuntimeError("rt"), ValueError("val"), PanicLike("panic")])
def test_tc12_core_errors_fall_back_to_encode_png(fake, caplog, exc):
    src = _bytes(_gradient(64, 48), "JPEG")  # nguồn JPEG: byte ra chỉ có thể do encode_png sinh
    produced = []
    orig = fake.encode_png

    def capture(*a, **k):
        out = orig(*a, **k)
        produced.append(out)
        return out
    fake.encode_png = capture
    with caplog.at_level(logging.WARNING):
        res = compress_api.convert_image(src, "a.jpg", _opts(format="png"))
    assert len(fake.convert_calls) == 1 and len(fake.encode_calls) == 1
    assert len(produced) == 1 and res.data == produced[0] and res.data != src
    assert res.data[:8] == b"\x89PNG\r\n\x1a\n"
    _check_valid(res, "PNG")
    assert res.filename == "a.png"
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_tc12_keyboard_interrupt_propagates(fake):
    fake.exc = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        compress_api.convert_image(_png(), "a.png", _opts(format="png"))
    assert fake.encode_calls == []


# ---------------------------------------------------------------- TC13
def test_tc13_encode_png_value_error_becomes_runtime_error(monkeypatch):
    monkeypatch.setattr(rust_backend, "_core", Fake(encode_exc=ValueError("bad")))
    with pytest.raises(RuntimeError):
        rust_backend.encode_png(b"\x00" * 12, 2, 2, 3)


def test_tc13_convert_endpoint_500(monkeypatch, client):
    monkeypatch.setattr(rust_backend, "_core", Fake(encode_exc=ValueError("bad")))
    data = _bytes(Image.new("CMYK", (50, 50), (10, 20, 30, 40)), "JPEG")
    r = _post_convert(client, data, "c.jpg", format="png")
    assert r.status_code == 500
    assert r.get_json()["error"] == SRV_ERR_MSG


# ---------------------------------------------------------------- TC14 (thiếu lõi)
def test_tc14_formats_hides_png(nocore, client):
    r = client.get(BASE + "/formats")
    assert r.status_code == 200
    ids = json.dumps(r.get_json())
    assert '"png"' not in ids
    assert '"jpg"' in ids and '"webp"' in ids


def test_tc14_formats_has_png_with_core(real, client):
    assert '"png"' in json.dumps(client.get(BASE + "/formats").get_json())


def test_tc14_convert_png_rejected(nocore, client):
    r = _post_convert(client, _png(), "a.png", format="png")
    assert r.status_code == 400 and r.get_json()["error"] == NO_CORE_MSG


def test_tc14_process_png_rejected(nocore, client):
    r = client.post(BASE + "/process", data={"files": (io.BytesIO(_png()), "a.png"), "format": "png"},
                    content_type="multipart/form-data")
    assert r.status_code == 400 and r.get_json()["error"] == NO_CORE_MSG


def test_tc14_original_png_source_rejected(nocore):
    with pytest.raises(ValueError) as ei:
        compress_api.convert_image(_png(), "a.png", _opts(format="original"))
    assert str(ei.value) == NO_CORE_MSG


def test_tc14_process_default_still_works(nocore, client):
    files = [("files", (io.BytesIO(_png()), "a.png")),
             ("files", (io.BytesIO(_bytes(_gradient(50, 50), "JPEG")), "b.jpg"))]
    r = client.post(BASE + "/process", data=dict(files=[f[1] for f in files]),
                    content_type="multipart/form-data")
    assert r.status_code == 200
    assert json.loads(r.headers["X-Compress-Stats"])["success"] == 2


@pytest.mark.parametrize("fmt", ["jpg", "webp"])
def test_tc14_other_formats_ok(nocore, client, fmt):
    r = _post_convert(client, _png(), "a.png", format=fmt)
    assert r.status_code == 200


# ---------------------------------------------------------------- TC15 (lõi 0.1.0 cũ)
def test_tc15_old_core(monkeypatch, client):
    monkeypatch.setattr(rust_backend, "_core", Old010())
    assert rust_backend.available() is False
    assert "quá cũ" in rust_backend.status()["import_error"]
    r = _post_convert(client, _png(), "a.png", format="png")
    assert r.status_code == 400 and r.get_json()["error"] == NO_CORE_MSG
    assert '"png"' not in json.dumps(client.get(BASE + "/formats").get_json())
    assert _post_convert(client, _png(), "a.png", format="webp").status_code == 200


# ---------------------------------------------------------------- TC16
@pytest.mark.parametrize("which", ["real", "fake", "none"])
def test_tc16_garbage_rejected(monkeypatch, client, which):
    if which == "real":
        if not REAL_OK:
            pytest.skip("chưa có lõi thật")
        r = _post_convert(client, b"garbage" * 10, "hong.jpg")
    else:
        monkeypatch.setattr(rust_backend, "_core", Fake() if which == "fake" else None)
        r = _post_convert(client, b"garbage" * 10, "hong.jpg", format="jpg")
    assert r.status_code == 400 and r.get_json()["error"] == BAD_IMG_MSG


def test_tc16_heic_without_support(fake, client, monkeypatch):
    monkeypatch.setattr(compress_api, "HEIF_SUPPORT", False)
    r = _post_convert(client, b"x" * 100, "a.heic")
    assert r.status_code == 400 and "pillow-heif" in r.get_json()["error"]
    assert fake.convert_calls == [] and fake.encode_calls == []


# ---------------------------------------------------------------- TC17
def test_tc17_api_surface():
    import inspect
    assert list(inspect.signature(compress_api.convert_image).parameters) == ["data", "filename", "opts"]
    assert callable(compress_api._convert_image_pillow) and callable(compress_api._build_result)
    assert "min_px" not in inspect.signature(compress_api._convert_image_rust).parameters
    assert "_build_result" in inspect.getsource(compress_api._convert_image_pillow)
    assert "_build_result" in inspect.getsource(compress_api._convert_image_rust)


# ---------------------------------------------------------------- TC18
BENCH_COLS = ["Ảnh", "KT gốc", "Đường", "Pillow ms", "Rust ms", "x nhanh", "Pillow KB", "Rust KB", "Δ%"]


def _run_bench(*extra):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "bench_compress.py"), *extra],
                          cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=500)


def test_tc18_bench_with_rust(real):
    p = _run_bench("--repeat", "1")
    assert p.returncode == 0, p.stderr[-2000:]
    for c in BENCH_COLS:
        assert c in p.stdout, c
    assert "TỔNG" in p.stdout
    rows = [l for l in p.stdout.splitlines() if "|" in l and re.match(r"\s*\w+_\d+x\d+", l)]
    assert rows
    for l in rows:
        cells = [c.strip() for c in l.split("|")]
        assert re.search(r"\d+\.\d+", cells[4])  # cột Rust ms có số
        if cells[7] == "giữ gốc":  # dòng giữ gốc: không có Δ% âm giả
            assert cells[8] == "-"
        else:
            assert re.fullmatch(r"\d+\.\d+", cells[7])
    for l in p.stdout.splitlines():
        if l.startswith("TỔNG"):
            assert re.search(r"-?\d+\.\d+", l.split("|")[8])


@pytest.mark.parametrize("flag", [["--formats", "jpg,png"], ["--rust-formats", "png"]])
def test_tc18_bench_rejects_removed_flags(flag):
    p = _run_bench(*flag)
    assert p.returncode == 2


# ---------------------------------------------------------------- TC19
WHEEL_RE = re.compile(
    r"^plt-imgcore @ https://github\.com/minhz99/plt-process/releases/download/imgcore-v0\.3\.0/"
    r"plt_imgcore-0\.3\.0-cp39-abi3-\S+\.whl ;")


@pytest.mark.parametrize("fname", ["requirements.txt", "requirements-dev.txt"])
def test_tc19_requirements(fname):
    text = (ROOT / fname).read_text(encoding="utf-8")
    lines = [l for l in text.splitlines() if l.startswith("plt-imgcore")]
    assert len(lines) == 2 and all(WHEEL_RE.match(l) for l in lines)
    assert sum('sys_platform == "win32"' in l and 'platform_machine == "AMD64"' in l for l in lines) == 1
    assert sum('sys_platform == "linux"' in l and 'platform_machine == "x86_64"' in l for l in lines) == 1
    assert "maturin" not in text.lower()


def test_tc19_gitignore():
    gi = [l.strip() for l in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()]
    assert "target/" in gi and "rust/plt_imgcore/target/" in gi


# ---------------------------------------------------------------- TC20
def test_tc20_workflow():
    yaml = pytest.importorskip("yaml")
    path = ROOT / ".github/workflows/build-imgcore-wheels.yml"
    wf = yaml.safe_load(path.read_text(encoding="utf-8"))
    on = wf.get("on", wf.get(True))
    assert "workflow_dispatch" in on
    assert on["push"]["branches"] == ["main"] and "rust/**" in on["push"]["paths"]
    assert wf["permissions"]["contents"] == "read"
    oses = {i["os"] for i in wf["jobs"]["build"]["strategy"]["matrix"]["include"]}
    assert {"windows-latest", "ubuntu-latest"} <= oses
    rel = wf["jobs"]["release"]
    assert rel["needs"] == "build" or rel["needs"] == ["build"]
    assert rel["permissions"]["contents"] == "write"
    assert rel["if"].replace(" ", "") == "github.ref=='refs/heads/main'"
    chk = [st for st in rel["steps"] if "Cargo.toml" in (st.get("run") or "") and "IMGCORE_TAG" in (st.get("run") or "")]
    assert chk and "exit 1" in chk[0]["run"]
    assert rel["steps"].index(chk[0]) < next(i for i, st in enumerate(rel["steps"])
                                              if "action-gh-release" in st.get("uses", ""))
    assert "contents" not in (wf["jobs"]["build"].get("permissions") or {}) or \
        wf["jobs"]["build"]["permissions"]["contents"] != "write"
    text = path.read_text(encoding="utf-8")
    assert "softprops/action-gh-release@v2" in text and "--locked" in text
    assert "imgcore-v0.3.0" in text


# ---------------------------------------------------------------- TC21
def test_tc21_start_cmd():
    lines = (ROOT / "START.cmd").read_text(encoding="utf-8", errors="replace").splitlines()
    low = [l.strip().lower() for l in lines]
    wait = [i for i, l in enumerate(lines) if "waitress-serve" in l and "app:app" in l]
    imp = [i for i, l in enumerate(lines) if "import plt_imgcore" in l]
    full = [i for i, l in enumerate(lines) if "pip install -r requirements.txt" in l]
    core = [i for i, l in enumerate(lines) if "pip install -r" in l and "plt-req-core" in l]
    filt = [l for l in lines if "findstr" in l and "plt-imgcore" in l and "/v" in l]
    assert wait and imp and full and core and filt and wait[0] > imp[0] > full[0] > core[0]
    # bước core: lỗi -> exit
    assert any(l.startswith("exit") for l in low[core[0]:full[0]])
    # bước cài plt-imgcore (full) trở đi: không exit nào trước khi khởi động server
    assert not any(l.startswith("exit") for l in low[full[0]:wait[0]])


# ---------------------------------------------------------------- TC22
def test_tc22_no_env_vars_read():
    names = ("PLT_COMPRESS_RUST_FORMATS", "PLT_COMPRESS_RUST_MIN_PIXELS", "PLT_COMPRESS_RUST")
    for p in list((ROOT / "modules").rglob("*.py")) + list((ROOT / "scripts").rglob("*.py")) + \
            [ROOT / "app.py", ROOT / "START.cmd"]:
        if p.exists():
            t = p.read_text(encoding="utf-8", errors="replace")
            assert not any(n in t for n in names), p
    for doc in (ROOT / "README.md", ROOT / "docs/huong-dan-rust-compress.md"):
        for line in doc.read_text(encoding="utf-8").splitlines():
            if any(n in line for n in names):
                assert re.search(r"xoá|xóa|bỏ|không còn", line), f"{doc.name}: {line}"
