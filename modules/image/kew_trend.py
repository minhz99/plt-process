"""Nhận diện và cắt dải ngày giờ của ảnh trend KEW Windows (hàm thuần, PIL + numpy)."""
import numpy as np
from PIL import Image

TREND_W_RANGE = (1600, 2200)       # bề rộng chấp nhận
TREND_H_RANGE = (500, 1100)        # chiều cao chấp nhận
TREND_ASPECT_RANGE = (1.8, 3.0)    # w / h
TREND_BAND_Y_RANGE = (20, 80)      # đường viền dưới dải ngày phải nằm trong khoảng y này

# Đường viền ngang
LINE_COVER_MIN = 0.90      # tỉ lệ bề rộng gần đồng màu với màu trung vị của hàng
LINE_COLOR_TOL = 16        # dung sai độ sáng quanh trung vị
LINE_MAX_GRAY = 215        # đường viền phải tối hơn mức này
LINE_MIN_STEP = 30         # hàng ngay trên phải sáng hơn đường viền ít nhất mức này

# (b) Dải ngày giờ: nền sáng, có chữ tối
STRIP_PAD_TOP = 4          # bỏ vài hàng viền cửa sổ trên cùng
STRIP_PAD_BOTTOM = 3
STRIP_MEAN_MIN = 225       # độ sáng trung bình tối thiểu
STRIP_DARK_LEVEL = 110     # điểm ảnh tối hơn mức này là "chữ"
STRIP_DARK_FRAC = (0.003, 0.08)

# (c) Panel trái (dưới đường viền): xám nhạt (240,240,240)
LEFT_X = (8, 340)
LEFT_Y_PAD = (10, 20)      # bỏ y_line+10 đầu và 20 hàng cuối
LEFT_COLOR = (240, 240, 240)
LEFT_COLOR_TOL = 6
LEFT_FRAC_MIN = 0.80

# (d) Đường đỏ dọc (con trỏ) và lưới
BODY_PAD = 5
RED_MIN = (200, 60, 60)    # R > 200, G < 60, B < 60
RED_COL_FRAC = 0.85        # cột có ≥85% điểm đỏ
GRID_GRAY = (170, 30)      # độ sáng 170 ± 30, gần như xám (ptp < GRID_PTP)
GRID_PTP = 14
GRID_COL_FRAC = 0.60
GRID_COLS_MIN = 3


def _as_rgb_array(img):
    return np.asarray(img.convert("RGB"), dtype=np.int16)


def _find_band_bottom(a):
    h = a.shape[0]
    g = a.mean(axis=2)
    lo, hi = TREND_BAND_Y_RANGE
    for y in range(max(lo, 1), min(hi, h)):
        row = g[y]
        med = float(np.median(row))
        if med >= LINE_MAX_GRAY:
            continue
        if float((np.abs(row - med) <= LINE_COLOR_TOL).mean()) < LINE_COVER_MIN:
            continue
        if float(np.median(g[y - 1])) - med < LINE_MIN_STEP:
            continue
        return y
    return None


def find_trend_band_bottom(img):
    """y của hàng trên cùng của đường viền ngang dưới dải ngày giờ, hoặc None."""
    try:
        return _find_band_bottom(_as_rgb_array(img))
    except Exception:
        return None


def _is_trend(a):
    h, w = a.shape[:2]
    if not (TREND_W_RANGE[0] <= w <= TREND_W_RANGE[1]
            and TREND_H_RANGE[0] <= h <= TREND_H_RANGE[1]):
        return None
    if not (TREND_ASPECT_RANGE[0] <= w / h <= TREND_ASPECT_RANGE[1]):
        return None
    # (a) đường viền ngang
    y = _find_band_bottom(a)
    if y is None:
        return None
    # (b) dải ngày giờ
    strip = a[STRIP_PAD_TOP:y - STRIP_PAD_BOTTOM].mean(axis=2)
    if strip.size == 0 or strip.mean() < STRIP_MEAN_MIN:
        return None
    dark = float((strip < STRIP_DARK_LEVEL).mean())
    if not (STRIP_DARK_FRAC[0] <= dark <= STRIP_DARK_FRAC[1]):
        return None
    # (c) panel trái xám nhạt
    left = a[y + LEFT_Y_PAD[0]:h - LEFT_Y_PAD[1], LEFT_X[0]:LEFT_X[1]]
    if left.size == 0:
        return None
    near = (np.abs(left - np.array(LEFT_COLOR, dtype=np.int16)) <= LEFT_COLOR_TOL).all(axis=2)
    if float(near.mean()) < LEFT_FRAC_MIN:
        return None
    # (d) đường đỏ dọc và lưới
    body = a[y + BODY_PAD:h - BODY_PAD]
    red = (body[..., 0] > RED_MIN[0]) & (body[..., 1] < RED_MIN[1]) & (body[..., 2] < RED_MIN[2])
    if not (red.mean(axis=0) >= RED_COL_FRAC).any():
        return None
    gray = body.mean(axis=2)
    grid = (np.abs(gray - GRID_GRAY[0]) < GRID_GRAY[1]) & (np.ptp(body, axis=2) < GRID_PTP)
    if int((grid.mean(axis=0) >= GRID_COL_FRAC).sum()) < GRID_COLS_MIN:
        return None
    return y


def is_kew_trend(img):
    try:
        return _is_trend(_as_rgb_array(img)) is not None
    except Exception:
        return False


def crop_kew_trend(img):
    """(ảnh đã cắt, y_line) hoặc None. Giữ đường viền làm mép trên; mode ảnh gốc."""
    try:
        y = _is_trend(_as_rgb_array(img))
    except Exception:
        return None
    if y is None:
        return None
    w, h = img.size
    return img.crop((0, y, w, h)), y
