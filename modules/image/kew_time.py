"""Đọc / ghi / tính mốc thời gian trên thanh tiêu đề ảnh KEW 6315 (320x240)."""
import datetime as _dt
import os

import numpy as np
from PIL import Image, ImageDraw

from modules.image.image_api import (
    TIME_FIELDS, DIGIT_W, DIGIT_H, TIME_AREA_BOX, TIME_BLANK_RGB,  # noqa: F401
)

FIELD_LEN = {'dd': 2, 'mo': 2, 'yyyy': 4, 'hh': 2, 'mi': 2, 'ss': 2}
YEAR_MIN, YEAR_MAX = 2000, 2099
TIME_OCR_MAX_DIST = 10.0     # sai số trung bình tuyệt đối cho phép (0..255, RGB) giữa ô và mẫu tốt nhất
TIME_OCR_MIN_MARGIN = 10.0   # khoảng cách tối thiểu giữa mẫu tốt thứ 2 và mẫu tốt nhất

_FIELD_ORDER = ('dd', 'mo', 'yyyy', 'hh', 'mi', 'ss')
_TEMPLATE_CACHE = {}


def load_time_digit_templates(time_digits_dir):
    """Nạp 0.png..9.png (RGBA, 6x9). Thiếu file -> FileNotFoundError(tên file)."""
    key = os.path.abspath(time_digits_dir)
    cached = _TEMPLATE_CACHE.get(key)
    if cached is not None:
        return cached
    out = {}
    for d in '0123456789':
        path = os.path.join(key, f'{d}.png')
        if not os.path.isfile(path):
            raise FileNotFoundError(f'{d}.png')
        im = Image.open(path).convert('RGBA')
        if im.size != (DIGIT_W, DIGIT_H):
            im = im.resize((DIGIT_W, DIGIT_H), Image.NEAREST)
        out[d] = im
    _TEMPLATE_CACHE[key] = out
    return out


def time_background(img):
    """Màu RGB phổ biến nhất trong TIME_AREA_BOX (tính cả hai đầu)."""
    x0, y0, x1, y1 = TIME_AREA_BOX
    region = img.crop((x0, y0, x1 + 1, y1 + 1)).convert('RGB')
    a = np.asarray(region, dtype=np.uint32).reshape(-1, 3)
    keys = (a[:, 0] << 16) | (a[:, 1] << 8) | a[:, 2]
    uniq, first_idx, counts = np.unique(keys, return_index=True, return_counts=True)
    cand = np.flatnonzero(counts == counts.max())
    k = int(uniq[cand[np.argmin(first_idx[cand])]])
    return ((k >> 16) & 255, (k >> 8) & 255, k & 255)


def _cells(field):
    cfg = TIME_FIELDS[field]
    return [(cfg['x'] + i * DIGIT_W, cfg['y']) for i in range(FIELD_LEN[field])]


def _refs(templates, bg):
    refs = {}
    for d, tpl in templates.items():
        base = Image.new('RGB', (DIGIT_W, DIGIT_H), bg)
        base.paste(tpl.convert('RGB'), (0, 0), tpl.split()[3])
        refs[d] = np.asarray(base, dtype=np.int16)
    return refs


def _read_cells(img, time_digits_dir):
    """Trả về (datetime|None, [(dist, margin) cho từng ô đã nhận])."""
    if img.mode != 'RGB':
        raise ValueError('read_kew_time cần ảnh RGB')
    templates = load_time_digit_templates(time_digits_dir)
    bg = time_background(img)
    refs = _refs(templates, bg)
    arr = np.asarray(img, dtype=np.int16)
    stats = []
    parts = {}
    for field in _FIELD_ORDER:
        chars = ''
        for x, y in _cells(field):
            cell = arr[y:y + DIGIT_H, x:x + DIGIT_W]
            if cell.shape != (DIGIT_H, DIGIT_W, 3):
                return None, stats
            dists = sorted((float(np.abs(cell - ref).mean()), d) for d, ref in refs.items())
            best, second = dists[0][0], dists[1][0]
            if best > TIME_OCR_MAX_DIST or second - best < TIME_OCR_MIN_MARGIN:
                return None, stats
            stats.append((best, second - best))
            chars += dists[0][1]
        parts[field] = int(chars)
    if not (YEAR_MIN <= parts['yyyy'] <= YEAR_MAX):
        return None, stats
    try:
        dt = _dt.datetime(parts['yyyy'], parts['mo'], parts['dd'],
                          parts['hh'], parts['mi'], parts['ss'])
    except ValueError:
        return None, stats
    return dt, stats


def read_kew_time(img, time_digits_dir):
    """Đọc ngày giờ trên thanh tiêu đề. Không chắc chắn -> None (không bao giờ đoán)."""
    return _read_cells(img, time_digits_dir)[0]


def write_kew_time(img, dt, time_digits_dir, bg=None):
    """Ghi dt vào 6 vùng ô số của img (RGB), sửa trực tiếp và trả về img."""
    if not (YEAR_MIN <= dt.year <= YEAR_MAX):
        raise ValueError(f'Năm ngoài khoảng {YEAR_MIN}-{YEAR_MAX}: {dt.year}')
    templates = load_time_digit_templates(time_digits_dir)
    if bg is None:
        bg = time_background(img)
    values = {'dd': dt.day, 'mo': dt.month, 'yyyy': dt.year,
              'hh': dt.hour, 'mi': dt.minute, 'ss': dt.second}
    draw = ImageDraw.Draw(img)
    for field in _FIELD_ORDER:
        cells = _cells(field)
        x0, y = cells[0]
        draw.rectangle([x0, y, x0 + FIELD_LEN[field] * DIGIT_W - 1, y + DIGIT_H - 1], fill=bg)
        text = str(values[field]).zfill(FIELD_LEN[field])
        for (x, cy), ch in zip(cells, text):
            tpl = templates[ch]
            img.paste(tpl.convert('RGB'), (x, cy), tpl.split()[3])
    return img


def apply_time_edit(old, *, shift=None, set_fields=None):
    """Dời mốc (timedelta) hoặc đặt cố định các trường. Không hợp lệ -> None."""
    if (shift is None) == (set_fields is None):
        raise ValueError('Phải truyền đúng một trong hai: shift hoặc set_fields')
    try:
        if shift is not None:
            new = old + shift
        else:
            names = {'dd': 'day', 'mo': 'month', 'yyyy': 'year',
                     'hh': 'hour', 'mi': 'minute', 'ss': 'second'}
            kwargs = {names[k]: int(v) for k, v in set_fields.items()}
            new = old.replace(**kwargs)
    except (ValueError, OverflowError):
        return None
    if not (YEAR_MIN <= new.year <= YEAR_MAX):
        return None
    return new
