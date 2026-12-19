"""plt_imgcore.page_has_color là đường duy nhất; kết quả khoá bằng golden, kể cả sát ngưỡng.

Golden sinh từ bản numpy cũ (`_analyze_image_color_py`, nay đã xoá; mã gốc ở mục "Mã đã xoá"
trong .bangiao/thay-doi.md) trên đúng các ca của `_cases()`. '1' = có màu, '0' = không.
"""
import numpy as np
import pytest
from PIL import Image

from modules.compress.rust_backend import ImgcoreMissingError, PDF_COLOR_UNAVAILABLE_MSG
from modules.pdf import pdf_api as p

needs_rust = pytest.mark.skipif(
    not hasattr(p._core, "page_has_color"), reason="chưa cài plt_imgcore >= 0.3.0 (page_has_color)")

GOLDEN = (
    "011111100010000111111111111111111111111111111111111111111111"
    "1111111111111111111111111111101111111111101111111111111"
)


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


@needs_rust
def test_nguong_sat_bien():
    f = p.analyze_image_color
    assert f(_page()) is False
    assert [f(_page((n, (128, 100, 100)))) for n in (14, 15, 16)] == [True] * 3
    assert f(_page((14, (128, 100, 100)), (19000, (0, 0, 0)))) is False
    assert [f(_page((n, (118, 100, 100)), (19000, (0, 0, 0)))) for n in (39, 40)] == [True, True]
    assert [f(_page((10, (118, 100, 100)), (b, (0, 0, 0)), size=(200, 60)))
            for b in (9990, 9991)] == [True, False]
    got = {rgb: f(_page((100, rgb))) for rgb in
           ((117, 100, 100), (25, 0, 0), (26, 0, 0), (255, 250, 250), (255, 249, 249),
            (240, 240, 240), (240, 240, 239))}
    assert got == {(117, 100, 100): False, (25, 0, 0): False, (26, 0, 0): True,
                   (255, 250, 250): False, (255, 249, 249): False,
                   (240, 240, 240): False, (240, 240, 239): False}


@needs_rust
def test_golden_tu_ban_numpy_cu():
    got = "".join("1" if p.analyze_image_color(img) else "0" for img in _cases())
    assert got == GOLDEN
    assert set(GOLDEN) == {"0", "1"}


@needs_rust
def test_anh_xam_va_rgba():
    # golden từ bản cũ: L -> False, RGBA -> True
    assert p.analyze_image_color(_page((100, (200, 0, 0))).convert("L")) is False
    assert p.analyze_image_color(_page((100, (200, 0, 0))).convert("RGBA")) is True


# ---- Bắt buộc fail: thiếu lõi ----
@pytest.mark.parametrize("fake", [None, object()], ids=["none", "loi_cu"])
def test_thieu_loi_nem_loi(monkeypatch, fake):
    monkeypatch.setattr(p, "_core", fake)
    with pytest.raises(ImgcoreMissingError) as ei:
        p.analyze_image_color(_page((100, (200, 0, 0))))
    assert str(ei.value) == PDF_COLOR_UNAVAILABLE_MSG
    for s in ("plt-imgcore", "0.3.0", "START.cmd"):
        assert s in str(ei.value)
