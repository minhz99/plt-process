"""Lõi Rust quét chữ số (plt_imgcore.scan_digits) phải cho kết quả y hệt bản Python."""
import numpy as np
import pytest
from PIL import Image, ImageDraw

from modules.image import ocr_kew as o
from modules.image.image_api import apply_text_to_image
from modules.image.kew6315_layout import SCREENS

needs_rust = pytest.mark.skipif(
    not hasattr(o._core, "scan_digits"), reason="chưa cài plt_imgcore >= 0.3.0 (scan_digits)")

_IDS = {i for _, ids, _ in o.FIELD_SCREEN_MAP.values() for i in ids}
_OVERLAYS = [ov for sid in ("SD140", "SD141", "SD144", "SD145")
             for ov in SCREENS[sid]["overlays"] if ov.get("id") in _IDS]


def _render(ov, text):
    bg = (255, 255, 255) if ov.get("bg", "w") == "w" else (200, 255, 200)
    img = Image.new("RGB", (320, 240), bg)
    apply_text_to_image(img, ImageDraw.Draw(img), ov, text, "static/digits")
    return np.array(img.convert("L"), dtype=np.float32)


def test_python_doc_dung_chu_da_ve(monkeypatch):
    monkeypatch.setattr(o, "_core", None)
    for ov in _OVERLAYS:
        assert o.extract_overlay_text(_render(ov, "4.7"), ov) == "4.7", ov["id"]


@needs_rust
def test_rust_giong_python(monkeypatch):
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

    rust = [o.extract_overlay_text(a, ov) for a, ov in cases]
    monkeypatch.setattr(o, "_core", None)
    assert rust == [o.extract_overlay_text(a, ov) for a, ov in cases]
