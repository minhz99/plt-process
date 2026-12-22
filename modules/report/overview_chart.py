"""Tự vẽ đồ thị dòng điện 3 pha (ảnh tổng quan ``a.png``) từ file INPSxxxx.KEW.

Nền và chữ lấy từ ảnh chụp phần mềm KEW (``static/kew-trend``) để ảnh giống màn
hình trend thật và ``modules.image.kew_trend`` nhận diện, cắt được. Chỉ dùng
Pillow + numpy/pandas, không giữ trạng thái toàn cục thay đổi được (server đa
luồng).
"""

from __future__ import annotations

import itertools
import json
import math
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageChops, ImageDraw

from modules.image.kew_trend import is_kew_trend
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
    "format_value",
    "draw_chart",
    "render_overview_chart",
]

IMG_SIZE = (1920, 865)
PLOT_X0, PLOT_X1 = 515.5, 1843.9
PLOT_Y0, PLOT_Y1 = 128.1, 801.1
PHASE_COLORS = {"A1": (230, 0, 18), "A2": (143, 195, 31), "A3": (0, 160, 233)}

_ASSET_DIR = Path(__file__).resolve().parents[2] / "static" / "kew-trend"
_ASSET_ERROR = "thiếu hoặc hỏng tài nguyên vẽ đồ thị KEW"
_GLYPH_H = 18
_FONT_CHARS = {
    "strip": "0123456789/:",
    "head": "0123456789/:",
    "val": "0123456789,Ak",
    "small": "0123456789,/:Ak",
}
# Bề rộng chữ của font "small" (tỉ lệ), theo đơn vị cỡ chữ
_SMALL_SIZE = 12.0
_SMALL_WIDTHS = {"/": 0.278, ":": 0.278, ",": 0.278, " ": 0.278, "A": 0.667, "k": 0.5}

_WHITE = (255, 255, 255)
_PANEL_GRAY = (240, 240, 240)
_GRID_GRAY = (160, 160, 160)

# Dòng pha trên thanh trái: (y đầu, y cuối) để xoá khi thiếu pha
_PANEL_ROWS = {"A1": (96, 123), "A2": (123, 149), "A3": (149, 175)}
_PANEL_X = (32, 341)
_VALUE_Y = {"A1": 102, "A2": 128, "A3": 154}

# Vùng đồ thị vẽ ở độ phân giải gấp _SCALE rồi thu nhỏ
_SCALE = 4
_AREA_X, _AREA_Y = 498, 120
_AREA_W, _AREA_H = 1352, 692
_CURSOR = ((514, (255, 203, 203)), (515, (255, 0, 0)),
           (516, (255, 0, 0)), (517, (255, 154, 154)))

_TICK_COUNT = 6
_DENSE_LIMIT = 2660  # quá số này (~2 điểm mỗi cột pixel) thì gom theo cột
_NICE_STEPS = (1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0)
_LABEL_GAP = 8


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


@dataclass(frozen=True)
class _Assets:
    frame: Image.Image
    atlas: Image.Image
    glyphs: dict  # font -> ký tự -> [(pha x, vị trí trong atlas, bề rộng)]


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

def _round_half_up(value: float) -> int:
    return math.floor(value + 0.5)


def y_axis(max_value: float) -> YAxis:
    """Trục Y 6 vạch từ 0 đến ``top`` theo giá trị lớn nhất của mọi pha."""
    if max_value >= 5:
        m = _round_half_up(max_value)
        top = float((m * 11 + 5) // 10)
    elif max_value > 0.0001:
        target = max_value * 1.1 / 5
        if target < 0.001:
            # nhãn chỉ có 4 số lẻ: bước phải là bội của 0,0001
            step = math.ceil(target / 0.0001) * 0.0001
        else:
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
    return YAxis(top=top, ticks=ticks)


def y_to_px(value: float, top: float) -> float:
    return PLOT_Y1 - value / top * (PLOT_Y1 - PLOT_Y0)


def _time_to_x(t: datetime, times: list[datetime]) -> float:
    ratio = (t - times[0]).total_seconds() / (times[-1] - times[0]).total_seconds()
    return PLOT_X0 + ratio * (PLOT_X1 - PLOT_X0)


def x_positions(series: CurrentSeries) -> np.ndarray:
    """Toạ độ x (số thực) của từng bản ghi: theo thời gian, không có thì theo thứ tự."""
    if series.times is not None:
        return np.array([_time_to_x(t, series.times) for t in series.times], dtype=float)
    span = max(series.n - 1, 1)
    return np.array(
        [PLOT_X0 + k / span * (PLOT_X1 - PLOT_X0) for k in range(series.n)], dtype=float
    )


def _is_uniform(times: list[datetime]) -> bool:
    diffs = np.array([(b - a).total_seconds() for a, b in zip(times, times[1:])])
    median = float(np.median(diffs))
    return bool((np.abs(diffs - median) <= max(1.0, 0.05 * median)).all())


def _time_label(t: datetime) -> tuple[str, str]:
    return f"{t.day:02d}/{t.month:02d}/{t.year:04d}", f"{t:%H:%M:%S}"


def time_ticks(series: CurrentSeries) -> list[tuple[float, str, str]]:
    """Các mốc trục thời gian ``(x, dòng 1, dòng 2)``."""
    times = series.times
    if times is not None and not _is_uniform(times):
        span = times[-1] - times[0]
        ticks: list[tuple[float, str, str]] = []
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
        return [(float(xs[k]), str(k + 1), "") for k in range(0, series.n, step)]
    return [(float(xs[k]), *_time_label(times[k])) for k in range(0, series.n, step)]


def format_value(value: float) -> str:
    """Số 5 chữ số kiểu KEW (không gồm " A"); từ 1000 trở lên thêm ``k``."""
    for scaled, suffix in ((value, ""), (value / 1000, "k")):
        for decimals in (4, 3, 2):
            text = f"{scaled:.{decimals}f}"
            if len(text) == 6:  # 5 chữ số + dấu thập phân, tính sau khi làm tròn
                return text.replace(".", ",") + suffix
    return f"{value / 1000:.0f}k"


# ── Tài nguyên và chữ ───────────────────────────────────────────────

def _load_assets() -> _Assets:
    try:
        with Image.open(_ASSET_DIR / "frame.png") as im:
            frame = im.convert("RGB")
        with Image.open(_ASSET_DIR / "glyphs.png") as im:
            atlas = im.convert("RGB")
        meta = json.loads((_ASSET_DIR / "glyphs.json").read_text(encoding="utf-8"))
        if frame.size != IMG_SIZE or atlas.height < _GLYPH_H:
            raise ValueError("sai kích thước")
        glyphs: dict = {}
        for font, chars in _FONT_CHARS.items():
            glyphs[font] = {}
            for char in chars:
                variants = [(float(p), int(x), int(w)) for p, x, w in meta[font][char]]
                if not variants or any(
                    x < 0 or w <= 0 or x + w > atlas.width for _, x, w in variants
                ):
                    raise ValueError("ô chữ sai")
                glyphs[font][char] = variants
    except Exception:  # thiếu file, PNG/JSON hỏng, sai cấu trúc
        raise OverviewChartError(_ASSET_ERROR) from None
    return _Assets(frame=frame, atlas=atlas, glyphs=glyphs)


def _small_advance(char: str) -> float:
    return _SMALL_WIDTHS.get(char, 0.556) * _SMALL_SIZE


def _small_width(text: str) -> float:
    return sum(map(_small_advance, text))


def _text(img: Image.Image, assets: _Assets, font: str, x: float, y: int, text: str,
          advance: float | None = None) -> None:
    """Ghép chữ từ atlas lên ảnh; ``advance=None`` là chữ tỉ lệ (font "small")."""
    for char in text:
        if char != " ":
            phase, left, width = min(
                assets.glyphs[font][char], key=lambda g: abs(g[0] - x % 1)
            )
            if advance is None:
                px = math.floor(x - phase + 0.5)
            else:
                px = math.floor(x + 1e-6)
            cell = assets.atlas.crop((left, 0, left + width, _GLYPH_H))
            box = (px, y, px + width, y + _GLYPH_H)
            img.paste(ImageChops.darker(img.crop(box), cell), box)
        x += _small_advance(char) if advance is None else advance


# ── Vẽ ──────────────────────────────────────────────────────────────

def _runs(values: np.ndarray) -> list[np.ndarray]:
    """Chỉ số của từng đoạn liền (không NaN)."""
    idx = np.flatnonzero(np.isfinite(values))
    if idx.size == 0:
        return []
    return np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)


def _thin_run(run: np.ndarray, xs: np.ndarray, values: np.ndarray) -> list[int]:
    """Mỗi cột pixel giữ điểm đầu, nhỏ nhất, lớn nhất, cuối theo thứ tự bản ghi."""
    keep: list[int] = []
    cuts = np.flatnonzero(np.diff(np.floor(xs[run]))) + 1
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


def _sub(value: float, origin: int) -> float:
    """Toạ độ ảnh -> toạ độ trên lớp vẽ phóng to."""
    return (value - origin) * _SCALE


def _line_start(centre: float, width: float, origin: int) -> tuple[int, int]:
    """(điểm con đầu tiên, số điểm con) của một vạch rộng ``width`` px."""
    size = max(1, round(width * _SCALE))
    return round(_sub(centre - width / 2, origin)), size


def _vline(draw: ImageDraw.ImageDraw, x: float, y0: float, y1: float, width: float,
           fill, *, crisp: bool = False) -> None:
    start, size = _line_start(x, width, _AREA_X)
    if crisp and size == _SCALE and start % _SCALE == _SCALE // 2:
        start += 1  # rơi đều hai cột thì quá nhạt: dịch 0,25 px
    draw.rectangle(
        (start, round(_sub(y0, _AREA_Y)), start + size - 1, round(_sub(y1, _AREA_Y)) - 1),
        fill=fill,
    )


def _hline(draw: ImageDraw.ImageDraw, y: float, x0: float, x1: float, width: float,
           fill) -> None:
    start, size = _line_start(y, width, _AREA_Y)
    draw.rectangle(
        (round(_sub(x0, _AREA_X)), start, round(_sub(x1, _AREA_X)) - 1, start + size - 1),
        fill=fill,
    )


def _minor_step(n: int) -> int:
    """Số nhỏ nhất trong dãy 1-2-5 sao cho ``n / step < 6,6``."""
    for exp in itertools.count():
        for base in (1, 2, 5):
            step = base * 10 ** exp
            if n / step < 6.6:
                return step


def _draw_phase(draw: ImageDraw.ImageDraw, xs: np.ndarray, values: np.ndarray,
                top: float, color) -> None:
    for run in _runs(values):
        indices = _thin_run(run, xs, values) if run.size > _DENSE_LIMIT else run
        points = [
            (_sub(float(xs[k]), _AREA_X), _sub(y_to_px(float(values[k]), top), _AREA_Y))
            for k in indices
        ]
        if len(points) > 1:
            draw.line(points, fill=color, width=5)
        for x, y in points:
            draw.ellipse((x - 7.5, y - 7.5, x + 7.5, y + 7.5), fill=color)


def _plot_area(series: CurrentSeries, axis: YAxis, xs: np.ndarray,
               ticks: list[tuple[float, str, str]]) -> Image.Image:
    big = Image.new("RGB", (_AREA_W * _SCALE, _AREA_H * _SCALE), _WHITE)
    draw = ImageDraw.Draw(big)

    for value in axis.ticks:
        _hline(draw, y_to_px(value, axis.top), 500.2, 1844.4, 0.9, _GRID_GRAY)
    for x, _, _ in ticks[1:]:  # mốc đầu trùng vạch đỏ
        _vline(draw, x, PLOT_Y0, PLOT_Y1, 0.9, _GRID_GRAY, crisp=True)
    step = _minor_step(series.n)
    for k in range(step, series.n, step):
        _vline(draw, float(xs[k]), PLOT_Y1, 809, 0.6, _GRID_GRAY)

    for phase, color in PHASE_COLORS.items():
        values = series.phases.get(phase)
        if values is not None:
            _draw_phase(draw, xs, values, axis.top, color)
    return big.resize((_AREA_W, _AREA_H), Image.BOX)


def draw_chart(series: CurrentSeries) -> Image.Image:
    """Vẽ đồ thị, trả về ảnh RGB kích thước ``IMG_SIZE``."""
    assets = _load_assets()
    img = assets.frame.copy()

    max_value = max(float(np.nanmax(v)) for v in series.phases.values())
    axis = y_axis(max_value)
    xs = x_positions(series)
    ticks = time_ticks(series)

    img.paste(_plot_area(series, axis, xs, ticks), (_AREA_X, _AREA_Y))
    draw = ImageDraw.Draw(img)
    for x, color in _CURSOR:
        draw.line((x, 53, x, 827), fill=color)

    # Dải ngày giờ và đồng hồ: thời gian hỏng thì để trống
    if series.times is not None:
        first = " ".join(_time_label(series.times[0]))
        last = " ".join(_time_label(series.times[-1]))
        _text(img, assets, "strip", 4.5, 1, first, 7.5)
        _text(img, assets, "strip", 1770.5, 1, last, 7.5)
        _text(img, assets, "head", 83, 32, first, 10)

    # Thanh trái
    for phase, (y0, y1) in _PANEL_ROWS.items():
        values = series.phases.get(phase)
        if values is None:
            draw.rectangle((_PANEL_X[0], y0, _PANEL_X[1] - 1, y1 - 1), fill=_PANEL_GRAY)
        elif math.isfinite(values[0]):
            number = format_value(float(values[0]))
            unit = " A" if number.endswith("k") else "  A"
            _text(img, assets, "val", 217.5, _VALUE_Y[phase], number + unit, 7.5)

    # Mốc thời gian
    prev_right: float | None = None
    for x, line1, line2 in ticks:
        label_width = max(_small_width(line1), _small_width(line2))
        left = x - label_width / 2
        if prev_right is not None and left < prev_right + _LABEL_GAP:
            continue
        prev_right = left + label_width
        for line, y in ((line1, 24), (line2, 37)):
            _text(img, assets, "small", x - 0.5 - _small_width(line) / 2, y, line)

    # Nhãn trục Y
    for value in axis.ticks:
        label = f"{format_value(value)} A"
        _text(img, assets, "small", 497.5 - _small_width(label),
              math.floor(y_to_px(value, axis.top)) - 6, label)

    # Số liệu che mất lưới dọc thì tô lại để kew_trend vẫn nhận ra
    if not is_kew_trend(img):
        for x, _, _ in ticks[1:]:
            column = math.floor(x)
            draw.line((column, 128, column, 801), fill=_GRID_GRAY)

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
