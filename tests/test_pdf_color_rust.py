"""plt_imgcore.page_has_color phải cho kết quả y hệt bản numpy, kể cả ở sát ngưỡng."""
import numpy as np
import pytest
from PIL import Image

from modules.pdf import pdf_api as p

needs_rust = pytest.mark.skipif(
    not hasattr(p._core, "page_has_color"), reason="chưa cài plt_imgcore >= 0.3.0 (page_has_color)")


def _page(*spots, size=(200, 100)):
    """Trang trắng với các cụm (số pixel, màu)."""
    arr = np.full((size[1] * size[0], 3), 255, np.uint8)
    at = 0
    for n, rgb in spots:
        arr[at:at + n] = rgb
        at += n
    return Image.fromarray(arr.reshape(size[1], size[0], 3))


def _cases():
    yield _page()
    for n in (14, 15, 16):                                  # vivid >= 15
        yield _page((n, (128, 100, 100)))                   # diff = 28
    for n in (39, 40):                                      # chromatic >= 40
        yield _page((n, (118, 100, 100)), (19000, (0, 0, 0)))
    for black in (9990, 9991):                              # tỉ lệ 0.1%
        yield _page((10, (118, 100, 100)), (black, (0, 0, 0)), size=(200, 60))
    for rgb in ((117, 100, 100), (25, 0, 0), (26, 0, 0), (255, 250, 250), (255, 249, 249),
                (240, 240, 240), (240, 240, 239)):
        yield _page((100, rgb))
    rng = np.random.default_rng(3)
    for _ in range(100):
        base = int(rng.integers(0, 256))
        noise = rng.integers(-20, 21, (40, 50, 3))
        yield Image.fromarray(np.clip(base + noise, 0, 255).astype(np.uint8))


def test_nguong_ban_numpy():
    assert p._analyze_image_color_py(_page((15, (128, 100, 100)))) is True
    assert p._analyze_image_color_py(_page((14, (128, 100, 100)), (19000, (0, 0, 0)))) is False


@needs_rust
def test_rust_giong_numpy():
    results = set()
    for i, img in enumerate(_cases()):
        got = p.analyze_image_color(img)
        assert got == p._analyze_image_color_py(img), i
        results.add(got)
    assert results == {True, False}


@needs_rust
def test_anh_xam_va_rgba():
    for mode in ("L", "RGBA"):
        img = _page((100, (200, 0, 0))).convert(mode)
        assert p.analyze_image_color(img) == p._analyze_image_color_py(img)
