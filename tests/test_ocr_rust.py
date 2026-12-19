"""Lõi Rust quét chữ số (plt_imgcore.scan_digits) là đường duy nhất; kết quả khoá bằng golden.

Golden được sinh từ bản Python cũ (`_scan_digits_rtl_py` + `_match_score`, nay đã xoá; mã gốc
nằm ở mục "Mã đã xoá" trong .bangiao/thay-doi.md) với đúng bộ ca bên dưới.
"""
import numpy as np
import pytest
from PIL import Image, ImageDraw

from modules.compress.rust_backend import ImgcoreMissingError, OCR_UNAVAILABLE_MSG
from modules.image import ocr_kew as o
from modules.image.image_api import apply_text_to_image
from modules.image.kew6315_layout import SCREENS

needs_rust = pytest.mark.skipif(
    not hasattr(o._core, "scan_digits"), reason="chưa cài plt_imgcore >= 0.3.0 (scan_digits)")

_IDS = {i for _, ids, _ in o.FIELD_SCREEN_MAP.values() for i in ids}
_OVERLAYS = [ov for sid in ("SD140", "SD141", "SD144", "SD145")
             for ov in SCREENS[sid]["overlays"] if ov.get("id") in _IDS]

# 112 ca render (overlay x 4, nửa số ca có nhiễu) + 50 ROI ngẫu nhiên (đều None).
GOLDEN = [
    "75.9", "-82.9", "80.1", "87.6", "97.4", "73.1", "18.9", "31.0", "30.4", "63.7",
    "65.8", "-43.6", "46.2", "2.5", "54.4", "94.4", "-28.3", "-38.7", "81.9", "47.1",
    "77.8", "80.6", "14.8", "-92.8", "-34.7", "82.5", "-26.8", "90.6", "40.6", "-74.7",
    "0.6", "91.7", "-18.6", "50.9", "66.7", "35.0", "-19.4", "55.0", "6.2", "-37.8",
    "-31.9", "90.3", "66.7", "75.6", "98.8", "-67.6", "20.1", "41.4", "20.8", "56.2",
    "-41.6", "-3.6", "0.7", "64.7", "13.3", "1.3", "75.5", "-52.8", "-17.7", "31.0",
    "-96.2", "32.1", "-39.4", "80.7", "88.2", "37.2", "-86.6", "20.6", "-40.2", "6.2",
    "-57.1", "86.4", "40.6", "-89.4", "91.6", "54.3", "0.6", "23.5", "-84.2", "77.2",
    "39.8", "63.3", "36.4", "43.1", "-5.7", "84.0", "48.9", "7.1", "60.2", "95.9",
    "-54.7", "90.5", "-0.0", "47.7", "38.2", "38.2", "35.3", "41.0", "65.7", "90.2",
    "62.3", "73.2", "29.6", "26.4", "-64.1", "61.1", "28.5", "10.5", "10.0", "75.9",
    "-12.9", "56.4", None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None,
]
_N_RENDER = 112


def _render(ov, text):
    bg = (255, 255, 255) if ov.get("bg", "w") == "w" else (200, 255, 200)
    img = Image.new("RGB", (320, 240), bg)
    apply_text_to_image(img, ImageDraw.Draw(img), ov, text, "static/digits")
    return np.array(img.convert("L"), dtype=np.float32)


def _cases():
    rng = np.random.default_rng(1)
    cases = []
    for n, ov in enumerate(_OVERLAYS * 4):
        text = f"{'-' if rng.random() < 0.3 else ''}{rng.integers(0, 100)}.{rng.integers(0, 10)}"
        arr = _render(ov, text)
        if n % 2:
            arr = np.clip(arr + rng.integers(-60, 60, arr.shape), 0, 255).astype(np.float32)
        cases.append((arr, ov))
    for _ in range(50):
        ov = {"x": 200, "y": 100, "w_clear": int(rng.integers(1, 90)), "bg": "w"}
        cases.append((rng.integers(0, 256, (240, 320)).astype(np.float32), ov))
    return cases


@needs_rust
def test_golden_tu_ban_python_cu():
    cases = _cases()
    assert len(cases) == len(GOLDEN)
    got = [o.extract_overlay_text(a, ov) for a, ov in cases]
    assert got == GOLDEN
    assert None in got
    assert any(g and g.startswith("-") for g in got)
    assert any(g and "." in g for g in got)


def test_golden_cau_truc():
    assert len(_OVERLAYS) * 4 == _N_RENDER
    assert all(g is not None for g in GOLDEN[:_N_RENDER])
    assert all(g is None for g in GOLDEN[_N_RENDER:])


@needs_rust
def test_moi_overlay_doc_dung_4_7():
    for ov in _OVERLAYS:
        assert o.extract_overlay_text(_render(ov, "4.7"), ov) == "4.7", ov["id"]


@needs_rust
@pytest.mark.parametrize("text", ["-12.5", "0", "123"])
def test_chuoi_khac_doc_dung(text):
    # các chuỗi này bản Python cũ đọc đúng trên mọi overlay (xác nhận khi sinh golden)
    for ov in _OVERLAYS:
        assert o.extract_overlay_text(_render(ov, text), ov) == text, ov["id"]


# ---- Bắt buộc fail: thiếu lõi ----
@pytest.mark.parametrize("fake", [None, object()], ids=["none", "loi_cu"])
def test_thieu_loi_nem_loi(monkeypatch, fake):
    monkeypatch.setattr(o, "_core", fake)
    ov = _OVERLAYS[0]
    with pytest.raises(ImgcoreMissingError) as ei:
        o.extract_overlay_text(_render(ov, "4.7"), ov)
    msg = str(ei.value)
    assert msg == OCR_UNAVAILABLE_MSG
    for s in ("plt-imgcore", "0.3.0", "START.cmd"):
        assert s in msg
    assert issubclass(ImgcoreMissingError, RuntimeError)
    assert o.ImgcoreMissingError is ImgcoreMissingError


def test_thieu_loi_roi_rong_hoac_khong_template_van_none(monkeypatch, tmp_path):
    monkeypatch.setattr(o, "_core", None)
    ov = _OVERLAYS[0]
    assert o.extract_overlay_text(np.zeros((0, 0), np.float32), ov) is None
    assert o.extract_overlay_text(_render(ov, "4.7"), ov, digits_dir=str(tmp_path)) is None
