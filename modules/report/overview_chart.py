"""Tự vẽ đồ thị dòng điện 3 pha (ảnh tổng quan ``a.png``) từ file INPSxxxx.KEW.

Bố cục mô phỏng màn hình trend của phần mềm KEW để ``modules.image.kew_trend``
nhận diện và cắt được. Chỉ dùng Pillow + numpy/pandas, không giữ trạng thái
toàn cục thay đổi được (server đa luồng).

Mọi chữ trong ảnh phải là ASCII: font bitmap mặc định của Pillow không vẽ được
ký tự ngoài Latin-1.
"""

from __future__ import annotations

import math
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

from modules.kew.analyse_kew import parse_inps

__all__ = [
    "OverviewChartError",
    "CurrentSeries",
    "YAxis",
    "read_current_series",
    "y_axis",
    "x_positions",
    "y_to_px",
    "time_ticks",
    "format_number",
    "format_value",
    "draw_chart",
    "render_overview_chart",
]

IMG_SIZE = (1920, 865)
PLOT_X0, PLOT_X1 = 515, 1844
PLOT_Y0, PLOT_Y1 = 128, 801
BAND_Y = 64
PHASE_COLORS = {"A1": (230, 0, 18), "A2": (143, 195, 31), "A3": (0, 160, 233)}

_WHITE = (255, 255, 255)
_BLACK = (0, 0, 0)
_PANEL_GRAY = (240, 240, 240)
_BORDER_DARK = (100, 100, 100)
_GRID_GRAY = (170, 170, 170)
_CURSOR_RED = (230, 0, 18)

_TICK_COUNT = 6
_DENSE_POINTS = PLOT_X1 - PLOT_X0 + 1
_DENSE_LIMIT = 2 * _DENSE_POINTS  # quá số này thì gom theo cột pixel
_NICE_STEPS = (1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0)
_LABEL_GAP = 8

_REGULAR_FONTS = ("arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf")
_BOLD_FONTS = ("arialbd.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf")


class OverviewChartError(RuntimeError):
    """Không vẽ được đồ thị; thông báo tiếng Việt, ngắn."""


@dataclass(frozen=True)
class CurrentSeries:
    phases: dict[str, np.ndarray]  # "A1"/"A2"/"A3" -> float, NaN = thiếu số
    times: list[datetime] | None  # None = thời gian hỏng
    n: int


@dataclass(frozen=True)
class YAxis:
    top: float
    ticks: tuple[float, ...]  # 6 giá trị, 0..top
    decimals: int


# ── Đọc dữ liệu ─────────────────────────────────────────────────────

def _read_times(df: pd.DataFrame) -> list[datetime] | None:
    if "DATETIME" not in df.columns:
        return None
    col = df["DATETIME"]
    if not pd.api.types.is_datetime64_any_dtype(col) or col.isna().any():
        return None
    times = [t.to_pydatetime() for t in col]
    if any(b < a for a, b in zip(times, times[1:])):
        return None
    if len(times) < 2 or times[-1] == times[0]:
        return None
    return times


def read_current_series(inps_path: str | Path) -> CurrentSeries:
    """Đọc dòng điện trung bình A1/A2/A3 (toàn bộ bản ghi) từ file INPS."""
    _, df = parse_inps(str(inps_path))
    if df is None:
        raise OverviewChartError("không đọc được file INPS")

    columns = list(df.columns)
    phases: dict[str, np.ndarray] = {}
    for n in (1, 2, 3):
        name = f"AVG_A{n}[A]"
        if name not in columns:
            continue
        raw = df.iloc[:, columns.index(name)]
        values = pd.to_numeric(raw, errors="coerce").to_numpy(dtype=float, copy=True)
        values[~np.isfinite(values) | (values < 0)] = np.nan
        if np.isfinite(values).any():
            phases[f"A{n}"] = values

    if not phases:
        raise OverviewChartError("INPS không có số liệu dòng điện A1/A2/A3")
    if not any(np.isfinite(v).sum() >= 2 for v in phases.values()):
        raise OverviewChartError("INPS có dưới 2 điểm đo dòng điện")
    return CurrentSeries(phases=phases, times=_read_times(df), n=len(df))


# ── Trục và toạ độ ──────────────────────────────────────────────────

def _round_px(value: float) -> int:
    return math.floor(value + 0.5)


def _decimals_for(ticks: tuple[float, ...], top: float) -> int:
    for decimals in range(12):
        if all(abs(float(f"{t:.{decimals}f}") - t) <= top * 1e-9 for t in ticks):
            return decimals
    return 12


def y_axis(max_value: float) -> YAxis:
    """Trục Y 6 vạch từ 0 đến ``top`` theo giá trị lớn nhất của mọi pha."""
    if max_value >= 5:
        m = math.floor(max_value + 0.5)
        top = float((m * 11 + 5) // 10)
    elif max_value > 0.0001:
        target = max_value * 1.1 / 5
        exp = math.floor(math.log10(target))
        step = min(
            s
            for s in (base * 10.0 ** k for k in (exp, exp + 1) for base in _NICE_STEPS)
            if s >= target * (1 - 1e-12)
        )
        top = 5 * step
    else:
        top = 1.0
    ticks = tuple(top * i / (_TICK_COUNT - 1) for i in range(_TICK_COUNT))
    return YAxis(top=top, ticks=ticks, decimals=_decimals_for(ticks, top))


def y_to_px(value: float, top: float) -> int:
    return _round_px(PLOT_Y1 - value / top * (PLOT_Y1 - PLOT_Y0))


def _time_to_x(t: datetime, times: list[datetime]) -> int:
    ratio = (t - times[0]).total_seconds() / (times[-1] - times[0]).total_seconds()
    return _round_px(PLOT_X0 + ratio * (PLOT_X1 - PLOT_X0))


def x_positions(series: CurrentSeries) -> np.ndarray:
    """Toạ độ x nguyên của từng bản ghi (theo thời gian, không có thì theo thứ tự)."""
    if series.times is not None:
        return np.array([_time_to_x(t, series.times) for t in series.times], dtype=int)
    span = max(series.n - 1, 1)
    return np.array(
        [_round_px(PLOT_X0 + k / span * (PLOT_X1 - PLOT_X0)) for k in range(series.n)],
        dtype=int,
    )


def _is_uniform(times: list[datetime]) -> bool:
    diffs = np.array([(b - a).total_seconds() for a, b in zip(times, times[1:])])
    median = float(np.median(diffs))
    return bool((np.abs(diffs - median) <= max(1.0, 0.05 * median)).all())


def _time_label(t: datetime) -> tuple[str, str]:
    return f"{t.day:02d}/{t.month:02d}/{t.year:04d}", f"{t:%H:%M:%S}"


def time_ticks(series: CurrentSeries) -> list[tuple[int, str, str]]:
    """Các mốc trục thời gian ``(x, dòng 1, dòng 2)``."""
    times = series.times
    if times is not None and not _is_uniform(times):
        span = times[-1] - times[0]
        ticks: list[tuple[int, str, str]] = []
        seen: set[datetime] = set()
        for i in range(_TICK_COUNT):
            t = times[0] + span * i / (_TICK_COUNT - 1)
            t = (t + timedelta(microseconds=500_000)).replace(microsecond=0)
            if t in seen:
                continue
            seen.add(t)
            x = min(max(_time_to_x(t, times), PLOT_X0), PLOT_X1)
            ticks.append((x, *_time_label(t)))
        return ticks

    xs = x_positions(series)
    step = max(1, series.n // 5)
    if times is None:
        return [(int(xs[k]), f"#{k + 1}", "") for k in range(0, series.n, step)]
    return [(int(xs[k]), *_time_label(times[k])) for k in range(0, series.n, step)]


def format_number(value: float, decimals: int) -> str:
    return f"{value:.{decimals}f}".replace(".", ",")


def format_value(value: float) -> str:
    decimals = 3 if value < 100 else (2 if value < 1000 else 1)
    return format_number(value, decimals)


# ── Vẽ ──────────────────────────────────────────────────────────────

def _load_font(size: int, *, bold: bool = False):
    for name in _BOLD_FONTS if bold else _REGULAR_FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except (TypeError, OSError):
        pass
    try:
        return ImageFont.load_default()
    except OSError:
        # Pillow mới: load_default() cũng đi qua FreeType
        return ImageFont.load_default_imagefont()


def _text_width(draw: ImageDraw.ImageDraw, text: str, font) -> int:
    box = draw.textbbox((0, 0), text, font=font)
    return int(math.ceil(box[2] - box[0]))


def _text(draw: ImageDraw.ImageDraw, x: float, top: int, text: str, font,
          fill=_BLACK, align: str = "left") -> None:
    """Vẽ chữ với đỉnh chữ hoa/số nằm tại ``top``; không dùng anchor (font bitmap)."""
    ref_top = draw.textbbox((0, 0), "A0", font=font)[1]
    if align == "right":
        x -= _text_width(draw, text, font)
    elif align == "center":
        x -= _text_width(draw, text, font) / 2
    draw.text((int(round(x)), int(top - ref_top)), text, font=font, fill=fill)


def _runs(values: np.ndarray) -> list[np.ndarray]:
    """Chỉ số của từng đoạn liền (không NaN)."""
    idx = np.flatnonzero(np.isfinite(values))
    if idx.size == 0:
        return []
    return np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)


def _thin_run(run: np.ndarray, xs: np.ndarray, values: np.ndarray) -> list[int]:
    """Mỗi cột pixel giữ điểm đầu, nhỏ nhất, lớn nhất, cuối theo thứ tự bản ghi."""
    keep: list[int] = []
    cuts = np.flatnonzero(np.diff(xs[run])) + 1
    for column in np.split(run, cuts):
        col_values = values[column]
        picked = {
            int(column[0]),
            int(column[int(np.argmin(col_values))]),
            int(column[int(np.argmax(col_values))]),
            int(column[-1]),
        }
        keep.extend(sorted(picked))
    return keep


def _draw_phase(draw: ImageDraw.ImageDraw, xs: np.ndarray, values: np.ndarray,
                top: float, color) -> None:
    for run in _runs(values):
        indices = _thin_run(run, xs, values) if run.size > _DENSE_LIMIT else run
        points = [(int(xs[k]), y_to_px(float(values[k]), top)) for k in indices]
        if len(points) > 1:
            draw.line(points, fill=color, width=1)
        for x, y in points:
            draw.rectangle((x - 1, y - 1, x + 1, y + 1), fill=color)


def draw_chart(series: CurrentSeries) -> Image.Image:
    """Vẽ đồ thị, trả về ảnh RGB kích thước ``IMG_SIZE``."""
    width, height = IMG_SIZE
    img = Image.new("RGB", IMG_SIZE, _WHITE)
    draw = ImageDraw.Draw(img)

    f_top = _load_font(13)  # cả dải ngày giờ: chữ to hơn làm is_kew_trend trượt khi 9 mốc
    f_axis = _load_font(16)
    f_value = _load_font(22)
    f_name = _load_font(22, bold=True)
    f_head = _load_font(24, bold=True)

    max_value = max(float(np.nanmax(v)) for v in series.phases.values())
    axis = y_axis(max_value)
    xs = x_positions(series)
    ticks = time_ticks(series)

    # Nền xám: panel trái, mép phải, đáy
    draw.rectangle((0, 0, 349, height - 1), fill=_PANEL_GRAY)
    draw.rectangle((1892, 0, width - 1, height - 1), fill=_PANEL_GRAY)
    draw.rectangle((0, 828, width - 1, height - 1), fill=_PANEL_GRAY)

    # Dải ngày giờ
    if series.times is not None:
        first = " ".join(_time_label(series.times[0]))
        last = " ".join(_time_label(series.times[-1]))
    else:
        first, last = "#1", f"#{series.n}"
    _text(draw, 4, 3, first, f_top)
    _text(draw, width - 4, 3, last, f_top, align="right")
    draw.line((0, 16, width - 1, 16), fill=_BORDER_DARK, width=1)

    head = first if series.times is not None else f"{first} - {last}"
    _text(draw, 175, 31, head, f_head, align="center")
    prev_right: float | None = None
    for x, line1, line2 in ticks:
        label_width = max(_text_width(draw, line1, f_top), _text_width(draw, line2, f_top))
        left = x - label_width / 2
        if prev_right is not None and left < prev_right + _LABEL_GAP:
            continue
        prev_right = left + label_width
        _text(draw, x, 26, line1, f_top, align="center")
        if line2:
            _text(draw, x, 43, line2, f_top, align="center")

    # Viền
    draw.rectangle((0, BAND_Y, width - 1, BAND_Y + 1), fill=_BORDER_DARK)
    draw.line((350, 66, 350, 827), fill=_GRID_GRAY, width=1)
    draw.rectangle((1890, 66, 1891, 827), fill=_GRID_GRAY)
    draw.line((350, 827, 1891, 827), fill=_GRID_GRAY, width=1)

    # Lưới và nhãn trục Y
    for value in axis.ticks:
        y = y_to_px(value, axis.top)
        draw.line((500, y, PLOT_X1, y), fill=_GRID_GRAY, width=1)
        _text(draw, 497, y - 6, f"{format_number(value, axis.decimals)} A", f_axis, align="right")
    for x, _, _ in ticks:
        draw.line((x, PLOT_Y0, x, PLOT_Y1), fill=_GRID_GRAY, width=1)

    # Panel trái
    _text(draw, 24, 86, "Current(A)", f_head)
    row_y = 128
    for phase, color in PHASE_COLORS.items():
        values = series.phases.get(phase)
        if values is None:
            continue
        head_value = float(values[0])
        value_text = format_value(head_value) if math.isfinite(head_value) else "-"
        draw.rectangle((24, row_y - 2, 37, row_y + 20), fill=color)
        _text(draw, 50, row_y, phase, f_name)
        _text(draw, 290, row_y, value_text, f_value, align="right")
        _text(draw, 302, row_y, "A", f_value)
        row_y += 36

    # Số liệu, rồi vạch con trỏ đỏ đè lên trên
    for phase, color in PHASE_COLORS.items():
        values = series.phases.get(phase)
        if values is not None:
            _draw_phase(draw, xs, values, axis.top, color)
    draw.rectangle((514, 53, 516, 827), fill=_CURSOR_RED)

    return img


def render_overview_chart(inps_path: str | Path, dest: str | Path) -> Path:
    """Vẽ đồ thị dòng điện từ ``inps_path`` và ghi PNG vào ``dest`` (không ghi đè)."""
    dest = Path(dest)
    if dest.exists():
        raise OverviewChartError("file ảnh đã tồn tại, không ghi đè")
    img = draw_chart(read_current_series(inps_path))

    tmp: Path | None = None
    try:
        # Tên tạm không khớp mẫu ảnh tổng quan (a*.png)
        fd, tmp_name = tempfile.mkstemp(prefix="_overview_tmp", suffix=".png", dir=dest.parent)
        os.close(fd)
        tmp = Path(tmp_name)
        img.save(tmp, format="PNG")
        os.replace(tmp, dest)
    except OSError:
        raise OverviewChartError("không ghi được ảnh đồ thị") from None
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()
    return dest
