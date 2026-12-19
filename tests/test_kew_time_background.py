"""Nghiệm thu Pillow 14: `time_background` không dùng `getdata` (TC3.x)."""
from __future__ import annotations

import warnings
from collections import Counter
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from modules.image.image_api import TIME_AREA_BOX
from modules.image.kew_time import time_background

ROOT = Path(__file__).resolve().parent.parent
KEW = ROOT / "tests" / "data" / "kew"


def _reference(img):
    """Bản tham chiếu: Counter theo thứ tự quét hàng, dựng từ tobytes() (không gọi getdata)."""
    x0, y0, x1, y1 = TIME_AREA_BOX
    region = img.crop((x0, y0, x1 + 1, y1 + 1)).convert("RGB")
    raw = region.tobytes()
    px = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)]
    return Counter(px).most_common(1)[0][0]


def test_tc3_1_no_getdata_in_sources():
    files = list((ROOT / "modules").rglob("*.py")) + [ROOT / "app.py"]
    hits = [str(f.relative_to(ROOT)) for f in files
            if "getdata(" in f.read_text(encoding="utf-8")]
    assert not hits, hits


@pytest.mark.parametrize("name", [f"SD14{i}" for i in range(6)])
def test_tc3_2_real_images(name):
    img = Image.open(KEW / f"{name}.bmp")
    assert time_background(img) == _reference(img)


@pytest.mark.parametrize("seed", range(24))
def test_tc3_2_random_images(seed):
    rng = np.random.default_rng(seed)
    k = int(rng.integers(2, 5))
    palette = rng.integers(0, 256, size=(k, 3), dtype=np.uint8)
    idx = rng.integers(0, k, size=(240, 320))
    img = Image.fromarray(palette[idx], "RGB")
    assert time_background(img) == _reference(img)


def test_tc3_2_small_image_and_modes():
    small = Image.new("RGB", (100, 10), (5, 6, 7))  # nhỏ hơn hộp, crop đệm 0
    assert time_background(small) == _reference(small)
    rgba = Image.new("RGBA", (320, 240), (9, 8, 7, 255))
    assert time_background(rgba) == (9, 8, 7) == _reference(rgba)
    pal = Image.new("P", (320, 240), 3)
    assert time_background(pal) == _reference(pal)


def _two_color_image(first, second):
    x0, y0, x1, y1 = TIME_AREA_BOX
    w, h = x1 - x0 + 1, y1 - y0 + 1
    assert (w * h) % 2 == 0
    img = Image.new("RGB", (320, 240), (0, 0, 0))
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    flat = arr.reshape(-1, 3)
    half = (w * h) // 2
    flat[:half] = first
    flat[half:] = second
    img.paste(Image.fromarray(arr, "RGB"), (x0, y0))
    return img


def test_tc3_3_tie_break_first_in_scan_order():
    A, B = (200, 10, 10), (10, 10, 200)
    assert time_background(_two_color_image(A, B)) == A
    assert time_background(_two_color_image(B, A)) == B
    # màu có giá trị số lớn hơn xuất hiện trước vẫn thắng (không phải theo giá trị)
    assert time_background(_two_color_image((255, 255, 255), (0, 0, 1))) == (255, 255, 255)
    assert time_background(_two_color_image((0, 0, 1), (255, 255, 255))) == (0, 0, 1)


def test_tc3_3_off_by_one_majority():
    """Hơn 1 pixel thì màu đông hơn thắng, bất kể thứ tự."""
    x0, y0, x1, y1 = TIME_AREA_BOX
    img = Image.new("RGB", (320, 240), (1, 2, 3))
    img.putpixel((x0, y0), (9, 9, 9))  # đầu tiên theo quét hàng nhưng chỉ 1 pixel
    assert time_background(img) == (1, 2, 3)


def test_tc3_4_types_and_no_warnings():
    img = Image.open(KEW / "SD140.bmp")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        r = time_background(img)
    assert isinstance(r, tuple) and len(r) == 3
    assert all(type(v) is int for v in r)
