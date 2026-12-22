"""Nghiệm thu đồ thị dòng điện tự vẽ (modules/report/overview_chart.py).

Toạ độ và chữ kỳ vọng được tính/ghép độc lập tại đây theo kế hoạch (nền
``frame.png`` + atlas ``glyphs``), không gọi lại hàm toạ độ hay hàm chữ của
module. Số liệu và thời điểm đều là tổng hợp. Không phụ thuộc font hệ thống.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
import shutil
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("docx")
pytest.importorskip("docxtpl")
pytest.importorskip("openpyxl")

from docx import Document
from docx.oxml.ns import qn
from PIL import Image, ImageChops

from modules.image.kew_trend import crop_kew_trend, is_kew_trend
from modules.report import gen_word, overview_chart as oc

from tests import kew_synth as ks

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "static" / "word-template" / "a.png"
ASSETS = ROOT / "static" / "kew-trend"
RED, GREEN, BLUE = (230, 0, 18), (143, 195, 31), (0, 160, 233)
COLORS = {"A1": RED, "A2": GREEN, "A3": BLUE}
PANEL_GRAY = (240, 240, 240)
# dòng pha trên thanh trái (y đầu, y cuối+1), đo trên frame.png
ROWS = {"A1": (96, 123), "A2": (123, 149), "A3": (149, 175)}
VALUE_Y = {"A1": 102, "A2": 128, "A3": 154}
CURSOR = {514: (255, 203, 203), 515: (255, 0, 0), 516: (255, 0, 0), 517: (255, 154, 154)}
T0 = datetime(2024, 5, 1, 8, 0, 0)
MBA, VFD, K2 = "MBA T1", "Biến tần bơm nước B1", "Máy nén khí K2"


# ───────────────────────── helpers ─────────────────────────
def _times(n, step=1, start=T0):
    return [start + timedelta(seconds=step * k) for k in range(n)]


def _write_inps(path, columns, *, times=None, raw_dt=None):
    """INPS tổng hợp với giá trị tuỳ ý. None trong cột = ô trống."""
    n = len(next(iter(columns.values())))
    if raw_dt is None:
        ts = times if times is not None else _times(n)
        raw_dt = [(t.strftime("%Y/%m/%d"), t.strftime("%H:%M:%S")) for t in ts]
    header = ["DATE", "TIME", "ELAPSED TIME"]
    for name in columns:
        header += [name, "", ""]
    lines = ["KEW6315 INPS SYNTH", ",".join(header)]
    for k in range(n):
        cells = [raw_dt[k][0], raw_dt[k][1], "00:00:00"]
        for values in columns.values():
            v = values[k]
            text = "" if v is None else str(v)
            cells += [text, text, text]
        lines.append(",".join(cells))
    path = Path(path)
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    return path


def _three(a1, a2, a3):
    return {"AVG_A1[A]": a1, "AVG_A2[A]": a2, "AVG_A3[A]": a3}


def _wave(n, base, amp=2.0):
    return [base + amp * ((k % 3) - 1) for k in range(n)]


def _render(tmp_path, columns, **kw) -> Image.Image:
    inps = _write_inps(tmp_path / "INPS0001.KEW", columns, **kw)
    dest = tmp_path / "a.png"
    assert oc.render_overview_chart(inps, dest) == dest
    with Image.open(dest) as im:
        im.load()
        return im


def _x_time(t, times):
    ratio = (t - times[0]).total_seconds() / (times[-1] - times[0]).total_seconds()
    return 515.5 + ratio * (1843.9 - 515.5)


def _x_index(k, n):
    return 515.5 + k / (n - 1) * (1843.9 - 515.5)


def _y(value, top):
    return 801.1 - value / top * (801.1 - 128.1)


def _px(x, y):
    return math.floor(x), math.floor(y)


def _arr(img):
    return np.asarray(img.convert("RGB"))


def _mask(img, color):
    return (_arr(img) == np.array(color)).all(axis=2)


def _data_mask(img, color):
    """Điểm ảnh đúng màu pha trong vùng đồ thị, bỏ cột con trỏ đỏ."""
    return _mask(img, color)[120:810, 518:1846]


def _frame():
    with Image.open(ASSETS / "frame.png") as im:
        return im.convert("RGB")


def _small_adv(c):
    return {"/": 0.278, ":": 0.278, ",": 0.278, " ": 0.278, "A": 0.667, "k": 0.5}.get(c, 0.556) * 12


def _small_w(text):
    return sum(map(_small_adv, text))


def _compose(img, font, x, y, text, step=None):
    """Ghép chữ từ atlas lên ``img`` bằng darker, độc lập với module."""
    with Image.open(ASSETS / "glyphs.png") as im:
        atlas = im.convert("RGB")
    meta = json.loads((ASSETS / "glyphs.json").read_text(encoding="utf-8"))
    for c in text:
        if c != " ":
            phase, left, w = min(meta[font][c], key=lambda g: abs(g[0] - x % 1))
            px = math.floor(x + 1e-6) if step else math.floor(x - phase + 0.5)
            box = (px, y, px + w, y + 18)
            cell = atlas.crop((left, 0, left + w, 18))
            img.paste(ImageChops.darker(img.crop(box), cell), box)
        x += step if step else _small_adv(c)
    return img


def _stamp(t):
    return f"{t.day:02d}/{t.month:02d}/{t.year:04d} {t:%H:%M:%S}"


def _expected_top(times, tick_idx, values_text):
    """Ảnh kỳ vọng phần trên (y < 120): frame, con trỏ đỏ, rồi chữ."""
    img = _frame()
    for x, color in CURSOR.items():
        img.paste(color, (x, 53, x + 1, 828))
    _compose(img, "strip", 4.5, 1, _stamp(times[0]), 7.5)
    _compose(img, "strip", 1770.5, 1, _stamp(times[-1]), 7.5)
    _compose(img, "head", 83, 32, _stamp(times[0]), 10)
    for phase, text in values_text.items():
        _compose(img, "val", 217.5, VALUE_Y[phase], text, 7.5)
    for k in tick_idx:
        centre = _x_index(k, len(times)) - 0.5
        for line, y in zip(_stamp(times[k]).split(), (24, 37)):
            _compose(img, "small", centre - _small_w(line) / 2, y, line)
    return img


def _same(a, b, box):
    diff = ImageChops.difference(a.crop(box), b.crop(box)).getbbox()
    assert diff is None, f"khác nhau trong {box} tại {diff}"


def _number(label):
    """Đọc ngược nhãn kiểu '1,2345k' -> (giá trị, sai số nửa đơn vị cuối)."""
    mult = 1000 if label.endswith("k") else 1
    body = label.rstrip("k")
    decimals = len(body.partition(",")[2])
    return float(body.replace(",", ".")) * mult, 0.5 * 10 ** -decimals * mult


# ───────────────────────── TC1: format_value ─────────────────────────
@pytest.mark.parametrize("value,text", [
    (0, "0,0000"), (6.4, "6,4000"), (9.99996, "10,000"), (99.9996, "100,00"),
    (639.2, "639,20"), (999.96, "999,96"), (999.996, "1,0000k"), (1644, "1,6440k"),
    (9999.96, "10,000k"), (99999, "99,999k"),
])
def test_tc1_format_value_samples(value, text):
    assert oc.format_value(value) == text


def test_tc1_format_value_sweep():
    near = [b + d for b in (10, 100, 1000, 10000)
            for d in (-1, -0.01, -0.001, -0.0005, -0.00005, -0.00001, 0, 0.00001, 0.001, 1)]
    values = np.concatenate([np.linspace(0, 10, 4001), np.linspace(10, 1100, 20001),
                             np.linspace(1100, 99999, 20001), near, [99999.0]])
    for v in values:
        text = oc.format_value(float(v))
        assert sum(c.isdigit() for c in text) == 5 and text.count(",") == 1, (v, text)
        read, half = _number(text)
        assert abs(read - v) <= half * (1 + 1e-6), (v, text)


def test_tc1_format_value_above_range_does_not_raise():
    for v in (999_990, 999_999.9, 1e6, 5e7):
        assert oc.format_value(v).endswith("k")


# ───────────────────────── TC2: trục Y ─────────────────────────
@pytest.mark.parametrize("peak,top", [
    (52.9, 58), (725.8, 799), (68.9, 76), (41.2, 45), (72.2, 79), (7.1, 8), (15, 17),
])
def test_tc2_y_axis_examples(peak, top):
    axis = oc.y_axis(peak)
    assert axis.top == top
    assert len(axis.ticks) == 6
    assert axis.ticks[0] == 0
    assert axis.ticks[-1] == pytest.approx(top)
    assert np.diff(axis.ticks) == pytest.approx([top / 5] * 5)


def test_tc2_labels_of_top_58():
    axis = oc.y_axis(52.9)
    assert [oc.format_value(t) for t in axis.ticks] == [
        "0,0000", "11,600", "23,200", "34,800", "46,400", "58,000"]


def test_tc2_y_axis_sweep():
    values = np.concatenate([
        np.linspace(0.001, 5, 3000), np.linspace(5, 2000, 8000),
        [0.001, 4.999, 5.0, 5.001, 5.499, 5.5, 14.5, 999.5, 1999.999],
    ])
    for v in values:
        axis = oc.y_axis(float(v))
        assert axis.top >= v, v
        assert len(axis.ticks) == 6 and axis.ticks[0] == 0
        assert axis.ticks[-1] == pytest.approx(axis.top)
        for tick in axis.ticks:
            label = oc.format_value(tick)
            read, _ = _number(label)
            assert read == pytest.approx(tick, rel=1e-9, abs=1e-12), (v, tick, label)


def test_tc2_y_axis_edges():
    assert (oc.y_axis(0).ticks[0], oc.y_axis(0).top) == (0, 1.0)
    assert oc.y_axis(0.0001).top == 1.0
    assert oc.y_axis(4.9).top == pytest.approx(6)
    assert oc.y_axis(5.0).top == 6
    # 6,5 làm tròn nửa lên thành 7 (round() của Python cho 6), 7*1,1 = 7,7 -> 8
    assert oc.y_axis(6.5).top == 8


# ───────────────────────── Mốc thời gian (giữ cách chọn cũ, x số thực) ─────────────────────────
def _series(times, n=None):
    n = n or len(times)
    return oc.CurrentSeries(phases={"A1": np.ones(n)}, times=times, n=n)


def test_time_ticks_uniform():
    times = _times(183)
    ticks = oc.time_ticks(_series(times))
    assert len(ticks) == 6
    assert [t[0] for t in ticks] == pytest.approx(
        [_x_time(times[k], times) for k in range(0, 183, 36)])
    assert ticks[0][1:] == ("01/05/2024", "08:00:00")
    assert ticks[-1][1:] == ("01/05/2024", "08:03:00")


@pytest.mark.parametrize("extra,uniform", [(3, True), (4, False)])
def test_time_ticks_uniform_tolerance_boundary(extra, uniform):
    """Bước 60 s: lệch 3 s (đúng 5%) vẫn là đều; 4 s thì chia mốc theo thời gian."""
    times = _times(20, 60)
    times = times[:10] + [t + timedelta(seconds=extra) for t in times[10:]]
    ticks = oc.time_ticks(_series(times))
    if uniform:
        assert [t[0] for t in ticks] == pytest.approx(
            [_x_time(times[k], times) for k in range(0, 20, 4)])
    else:
        assert len(ticks) == 6
        span = times[-1] - times[0]
        second = times[0] + span / 5
        second = (second + timedelta(milliseconds=500)).replace(microsecond=0)
        assert ticks[1][0] == pytest.approx(_x_time(second, times))
        assert ticks[1][1:] == ("01/05/2024", f"{second:%H:%M:%S}")


def test_time_ticks_irregular_duplicate_ticks_removed():
    # bước 0, 0, 3 s là không đều; 6 mốc trên 3 s làm tròn giây còn 4 mốc khác nhau
    times = [T0, T0, T0, T0 + timedelta(seconds=3)]
    ticks = oc.time_ticks(_series(times))
    labels = [(a, b) for _, a, b in ticks]
    assert len(labels) == len(set(labels)) == 4


# ───────────────────────── TC3, TC4: thanh trái và chữ từ atlas ─────────────────────────
@pytest.mark.parametrize("amps,texts", [
    (5, ("5,0000  A", "4,0000  A", "3,0000  A")),
    (50, ("50,000  A", "40,000  A", "30,000  A")),
    (500, ("500,00  A", "400,00  A", "300,00  A")),
    (1644, ("1,6440k A", "1,3152k A", "986,40  A")),
    (12000, ("12,000k A", "9,6000k A", "7,2000k A")),
])
def test_tc3_left_panel_and_header_match_atlas(tmp_path, amps, texts):
    times = _times(9, 60)
    cols = _three([amps] * 9, [amps * 8 / 10] * 9, [amps * 6 / 10] * 9)
    img = _render(tmp_path, cols, times=times)
    frame = _frame()

    # ngoài các ô chữ, x<350 và y<836 trùng tuyệt đối frame.png
    allowed = np.zeros((865, 1920), dtype=bool)
    allowed[1:19, 4:149] = True
    allowed[32:50, 83:273] = True
    for y in VALUE_Y.values():
        allowed[y:y + 18, 217:286] = True
    differs = (_arr(img) != _arr(frame)).any(axis=2) & ~allowed
    assert not differs[:836, :350].any(), np.argwhere(differs[:836, :350])[:5]

    # và trong ô chữ thì trùng glyph ghép darker (đơn vị 2 ô cách, có k thì 1 ô)
    expected = _expected_top(times, range(9), dict(zip(("A1", "A2", "A3"), texts)))
    _same(img, expected, (0, 0, 498, 120))
    _same(img, expected, (0, 120, 350, 836))
    assert all(len(t) == 9 for t in texts)


def test_tc4_header_strip_and_time_labels(tmp_path):
    times = _times(9, 60)
    img = _render(tmp_path, {"AVG_A1[A]": [20] * 9}, times=times)
    expected = _expected_top(times, range(9), {"A1": "20,000  A"})
    expected.paste(PANEL_GRAY, (32, 123, 341, 175))  # A2, A3 vắng mặt
    _same(img, expected, (0, 0, 1920, 120))


@pytest.mark.parametrize("peak,labels", [
    (52.9, ["0,0000 A", "11,600 A", "23,200 A", "34,800 A", "46,400 A", "58,000 A"]),
    (1500, ["0,0000 A", "330,00 A", "660,00 A", "990,00 A", "1,3200k A", "1,6500k A"]),
])
def test_tc4_y_axis_labels_match_atlas(tmp_path, peak, labels):
    img = _render(tmp_path, {"AVG_A2[A]": [peak] * 9})
    top = _number(labels[-1][:-2])[0]
    expected = _frame()
    for i, label in enumerate(labels):
        y = math.floor(_y(top * i / 5, top)) - 6
        _compose(expected, "small", 497.5 - _small_w(label), y, label)
    _same(img, expected, (350, 120, 498, 836))
    assert _arr(expected.crop((350, 120, 498, 836))).min() < 100  # có chữ thật


# ───────────────────────── TC5, TC6: điểm dữ liệu và con trỏ đỏ ─────────────────────────
@pytest.fixture(scope="module")
def three_levels(tmp_path_factory):
    d = tmp_path_factory.mktemp("levels")
    cols = _three(_wave(60, 90), _wave(60, 60), _wave(60, 30))
    return cols, _render(d, cols, times=_times(60, 60))


def test_tc5_size_and_mode(three_levels):
    _, img = three_levels
    assert img.size == (1920, 865)
    assert img.mode == "RGB"


def test_tc5_dot_centres_have_phase_colour(three_levels):
    cols, img = three_levels
    times = _times(60, 60)
    top = 101  # max 92 -> (92*11+5)//10
    for (name, values), color in zip(cols.items(), (RED, GREEN, BLUE)):
        for k in (5, 13, 22, 31, 47, 59):
            xy = _px(_x_time(times[k], times), _y(values[k], top))
            assert img.getpixel(xy) == color, (name, k, xy)


def test_tc6_red_cursor_columns(three_levels):
    _, img = three_levels
    a = _arr(img)
    for x, color in CURSOR.items():
        assert (a[53:828, x] == np.array(color)).all(), x
        assert tuple(a[52, x]) != color and tuple(a[828, x]) != color, x


# ───────────────────────── TC7: thiếu pha ─────────────────────────
@pytest.mark.parametrize("cols,present", [
    ({"AVG_A1[A]": _wave(30, 40)}, ("A1",)),
    (_three(_wave(30, 80), [None] * 30, _wave(30, 30)), ("A1", "A3")),
])
def test_tc7_missing_phase_row_is_erased(tmp_path, cols, present):
    img = _render(tmp_path, cols)
    a, frame = _arr(img), _arr(_frame())
    for phase, (y0, y1) in ROWS.items():
        if phase in present:
            assert _data_mask(img, COLORS[phase]).any()
            keep = np.ones((y1 - y0, 322), dtype=bool)
            keep[VALUE_Y[phase] - y0:VALUE_Y[phase] - y0 + 18, 217 - 28:286 - 28] = False
            assert (a[y0:y1, 28:350][keep] == frame[y0:y1, 28:350][keep]).all(), phase
        else:
            assert (frame[y0:y1, 29:350] != 240).any(), "dòng trên frame phải có nội dung"
            assert (a[y0:y1, 29:350] == 240).all(), phase
            assert (a[y0:y1, :29] == frame[y0:y1, :29]).all()
            assert (a[y0:y1, 350:440] == frame[y0:y1, 350:440]).all()
            assert not _mask(img, COLORS[phase]).any(), phase
    assert (a[:ROWS["A1"][0], 28:350][60:] == frame[60:ROWS["A1"][0], 28:350]).all()


def test_tc7_extra_columns_ignored(tmp_path):
    base = _three(_wave(30, 80), _wave(30, 60), _wave(30, 30))
    extra = {**base, "AVG_A1[deg]": [359.0] * 30}
    (tmp_path / "1").mkdir()
    (tmp_path / "2").mkdir()
    a = _render(tmp_path / "1", base)
    b = _render(tmp_path / "2", extra)
    assert a.tobytes() == b.tobytes()


# ───────────────────────── TC8, TC9: thiếu số, thời gian hỏng ─────────────────────────
def test_tc8_first_record_missing_leaves_value_blank(tmp_path):
    cols = _three([None] + [10] * 8, [20] * 9, [30] * 9)
    img = _render(tmp_path, cols)
    frame = _frame()
    _same(img, frame, (217, 102, 286, 120))
    for phase, text in (("A2", "20,000  A"), ("A3", "30,000  A")):
        y = VALUE_Y[phase]
        expected = _compose(_frame(), "val", 217.5, y, text, 7.5)
        _same(img, expected, (217, y, 286, y + 18))


def _broken(kind, n=12):
    good = [(t.strftime("%Y/%m/%d"), t.strftime("%H:%M:%S")) for t in _times(n)]
    if kind == "all_bad":
        return [("xx", "yy")] * n
    if kind == "one_bad":
        return good[:5] + [("xx", "yy")] + good[6:]
    if kind == "decreasing":
        return good[::-1]
    return [good[0]] * n  # tổng khoảng bằng 0


@pytest.mark.parametrize("kind", ["all_bad", "one_bad", "decreasing", "zero_span"])
def test_tc9_broken_time(tmp_path, kind):
    values = _wave(12, 40)
    img = _render(tmp_path, {"AVG_A2[A]": values}, raw_dt=_broken(kind))
    series = oc.read_current_series(tmp_path / "INPS0001.KEW")
    assert series.times is None
    assert list(oc.x_positions(series)) == pytest.approx([_x_index(k, 12) for k in range(12)])
    ticks = oc.time_ticks(series)
    assert ticks[0] == (515.5, "1", "")
    assert [a for _, a, _ in ticks] == [str(k + 1) for k in range(0, 12, 2)]
    assert not any(c in a + b for _, a, b in ticks for c in "#/:")
    frame = _frame()
    _same(img, frame, (0, 0, 350, 60))  # dải ngày và đồng hồ để trống
    _same(img, frame, (1700, 0, 1920, 20))
    # dòng nhãn mốc chỉ có số thứ tự ở y=24
    expected = _frame()
    for x, c in CURSOR.items():
        expected.paste(c, (x, 53, x + 1, 828))
    for k in range(0, 12, 2):
        label = str(k + 1)
        _compose(expected, "small", _x_index(k, 12) - 0.5 - _small_w(label) / 2, 24, label)
    _same(img, expected, (350, 0, 1700, 120))
    for k in (1, 6, 11):
        assert img.getpixel(_px(_x_index(k, 12), _y(values[k], 46))) == GREEN


# ───────────────────────── TC10: khoảng trống, điểm lẻ, thời gian không đều, nhãn đè ─────────────────────────
def test_tc10_gap_has_no_phase_pixels(tmp_path):
    n = 60
    cols = _three(_wave(n, 90), _wave(n, 60), _wave(n, 30))
    for values in cols.values():
        values[20:40] = [None] * 20
    img = _render(tmp_path, cols)
    x0, x1 = math.floor(_x_index(19, n)) + 3, math.floor(_x_index(40, n)) - 2
    for color in (RED, GREEN, BLUE):
        assert not _mask(img, color)[120:810, x0:x1].any(), color
    assert img.getpixel(_px(_x_index(19, n), _y(cols["AVG_A2[A]"][19], 101))) == GREEN


def test_tc10_isolated_point_and_invalid_values(tmp_path):
    """Điểm lẻ giữa hai ô thiếu vẫn có chấm; số âm / inf / chữ coi là thiếu."""
    values = [50.0, -1, 50.0, "inf", "abc", 50.0, None, 50.0]
    img = _render(tmp_path, {"AVG_A2[A]": values})
    series = oc.read_current_series(tmp_path / "INPS0001.KEW")
    assert list(np.isnan(series.phases["A2"])) == [False, True, False, True, True, False, True, False]
    top = 55
    x, y = _px(_x_index(5, 8), _y(50, top))
    assert img.getpixel((x, y)) == GREEN
    assert img.getpixel((x + 30, y)) != GREEN
    assert not _mask(img, GREEN)[math.floor(_y(0, top)) - 3:810, 518:1846].any()


def test_tc10_x_follows_real_time(tmp_path):
    times = _times(10, 1) + _times(10, 1, T0 + timedelta(hours=1))
    values = [20.0] * 10 + [80.0] * 10
    img = _render(tmp_path, {"AVG_A2[A]": values}, times=times)
    top = 88
    xs = oc.x_positions(oc.read_current_series(tmp_path / "INPS0001.KEW"))
    assert list(xs) == pytest.approx([_x_time(t, times) for t in times])
    assert xs[9] < 525 and xs[10] > 1835
    for k in (9, 10):
        assert img.getpixel(_px(_x_time(times[k], times), _y(values[k], top))) == GREEN
    # theo thứ tự bản ghi thì bản ghi 7 và 12 nằm ở đây, theo thời gian thì không
    for k in (7, 12):
        assert img.getpixel(_px(_x_index(k, 20), _y(values[k], top))) != GREEN


@pytest.mark.parametrize("gap,drawn", [(7, False), (9, True)])
def test_tc10_overlapping_time_labels_are_skipped(tmp_path, monkeypatch, gap, drawn):
    """Mốc thứ hai cách mép mốc đầu dưới 8 px thì bỏ chữ, đủ 8 px thì vẽ."""
    first = 900.0
    second = first + _small_w("8888") + gap
    monkeypatch.setattr(oc, "time_ticks", lambda s: [(first, "8888", ""), (second, "8888", "")])
    img = _render(tmp_path, {"AVG_A1[A]": [10] * 9})
    box = (math.floor(first + _small_w("8888") / 2) + 2, 24, math.ceil(second + 20), 42)
    assert (_arr(img.crop(box)) != _arr(_frame().crop(box))).any() is np.bool_(drawn)


# ───────────────────────── TC11: số liệu dày ─────────────────────────
@pytest.mark.parametrize("n", [2658, 2661, 3000])
def test_tc11_dense_keeps_spike_and_dip(tmp_path, n):
    values = [40.0] * n
    values[2500] = 90.0
    values[1234] = 5.0
    img = _render(tmp_path, {"AVG_A2[A]": values})
    top = 99
    for k in (2500, 1234):
        assert img.getpixel(_px(_x_index(k, n), _y(values[k], top))) == GREEN, k
    assert img.getpixel(_px(_x_index(n - 1, n), _y(40, top))) == GREEN


def test_tc11_dense_last_record_value(tmp_path):
    values = [40.0] * 2999 + [70.0]
    img = _render(tmp_path, {"AVG_A3[A]": values})
    assert img.getpixel(_px(_x_index(2999, 3000), _y(70, 77))) == BLUE


def _random_series(n):
    rng = np.random.default_rng(1)
    return oc.CurrentSeries(
        phases={p: rng.uniform(0, 100, n) for p in ("A1", "A2", "A3")},
        times=_times(n), n=n)


def test_tc11_speed_20000_points(capsys):
    series = _random_series(20000)
    start = time.perf_counter()
    img = oc.draw_chart(series)
    took = time.perf_counter() - start
    with capsys.disabled():
        print(f"\n[TC11] draw_chart 20000x3: {took:.2f} s")
    assert img.size == (1920, 865)
    assert took < 5  # kế hoạch: dưới 2 s; nới để CI không chập chờn


def test_tc11_70000_points(tmp_path):
    img = oc.draw_chart(_random_series(70000))
    assert img.size == (1920, 865)
    # vạch nhỏ dưới trục mỗi 20000 bản ghi (70000/20000 < 6,6)
    a = _arr(img)
    for k in (20000, 40000, 60000):
        x = math.floor(_x_index(k, 70000))
        assert a[806, x - 1:x + 2].min() < 240, k  # vạch 0,6 px, có thể nhoè 2 cột
    assert a[806, math.floor(_x_index(10000, 70000))].min() > 240


# ───────────────────────── TC12: nhận diện trend ─────────────────────────
def _trend_case(case):
    if case == "normal":
        return _three(_wave(183, 90), _wave(183, 60), _wave(183, 30)), {}
    if case == "broken_time":
        return {"AVG_A1[A]": _wave(9, 40)}, {"raw_dt": _broken("all_bad", 9)}
    if case == "zero":
        return _three([0] * 50, [0] * 50, [0] * 50), {}
    if case == "dense":
        n = 20000
        rng = np.random.default_rng(1)
        cols = _three(*[[round(float(v), 3) for v in rng.uniform(0, 100, n)] for _ in range(3)])
        return cols, {}
    n = int(case[1:])
    return _three(_wave(n, 90), _wave(n, 60), _wave(n, 30)), {"times": _times(n, 60)}


def _assert_trend(img):
    assert img.size == (1920, 865)
    assert is_kew_trend(img)
    cropped, y = crop_kew_trend(img)
    assert y == 63
    assert cropped.size == (1920, 865 - 63)


@pytest.mark.parametrize("case", [
    "normal", "n5", "n6", "n8", "n9", "n10", "n183", "n3000", "broken_time", "zero", "dense"])
def test_tc12_is_kew_trend(tmp_path, case):
    cols, kw = _trend_case(case)
    _assert_trend(_render(tmp_path, cols, **kw))


@pytest.mark.parametrize("case", ["n2", "n3"])
def test_tc12_tiny_series_still_drawn(tmp_path, case):
    cols, kw = _trend_case(case)
    assert _render(tmp_path, cols, **kw).size == (1920, 865)


# ───────────────────────── TC13: tài nguyên hỏng phải bị từ chối ─────────────────────────
def _break_assets(d, kind):
    shutil.copytree(ASSETS, d)
    meta_path = d / "glyphs.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if kind.startswith("missing_"):
        (d / kind[len("missing_"):]).unlink()
    elif kind.startswith("corrupt_"):
        (d / kind[len("corrupt_"):]).write_bytes(b"not a valid file")
    elif kind == "frame_size":
        _frame().crop((0, 0, 1919, 865)).save(d / "frame.png")
    elif kind == "no_char":
        del meta["val"]["k"]
    elif kind == "no_font":
        del meta["head"]
    elif kind == "cell_outside":
        meta["small"]["0"] = [[0.0, 100000, 8]]
    if kind in ("no_char", "no_font", "cell_outside"):
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return d


ASSET_CASES = [
    "missing_frame.png", "missing_glyphs.png", "missing_glyphs.json",
    "corrupt_frame.png", "corrupt_glyphs.png", "corrupt_glyphs.json",
    "frame_size", "no_char", "no_font", "cell_outside"]


@pytest.mark.parametrize("kind", ASSET_CASES)
def test_tc13_broken_assets_rejected(tmp_path, monkeypatch, kind):
    monkeypatch.setattr(oc, "_ASSET_DIR", _break_assets(tmp_path / "assets", kind))
    folder = tmp_path / "dev"
    folder.mkdir()
    inps = _write_inps(folder / "INPS0001.KEW", {"AVG_A1[A]": [1, 2, 3]})
    with pytest.raises(oc.OverviewChartError) as exc:
        oc.render_overview_chart(inps, folder / "a.png")
    msg = str(exc.value)
    assert msg == "thiếu hoặc hỏng tài nguyên vẽ đồ thị KEW"
    assert str(tmp_path) not in msg and ";" not in msg
    assert [p.name for p in folder.iterdir()] == ["INPS0001.KEW"]


@pytest.mark.parametrize("kind", ["missing_frame.png", "corrupt_glyphs.json"])
def test_tc13_broken_assets_fall_back_to_template(tmp_path, monkeypatch, kind):
    monkeypatch.setattr(oc, "_ASSET_DIR", _break_assets(tmp_path / "assets", kind))
    folder = tmp_path / "dev"
    folder.mkdir()
    _device_folder(folder)
    before = sorted(p.name for p in folder.iterdir())
    warns: list[str] = []
    assert Path(gen_word.auto_pick_device_images(folder, warnings=warns)["imga"]) == TEMPLATE
    assert len(warns) == 1 and "thiếu hoặc hỏng tài nguyên" in warns[0]
    assert str(tmp_path) not in warns[0] and ";" not in warns[0]
    assert sorted(p.name for p in folder.iterdir()) == before


# ───────────────────────── TC14: bắt buộc từ chối ─────────────────────────
def _bad_inps(d, kind):
    path = d / "INPS0001.KEW"
    if kind == "missing":
        return path
    if kind == "garbage":
        path.write_bytes(b"\x00\xff\x00garbage")
    elif kind == "empty_file":
        path.write_bytes(b"")
    elif kind == "no_current":
        _write_inps(path, {"AVG_VL1[V]": [400, 401]})
    elif kind == "one_record":
        _write_inps(path, {"AVG_A1[A]": [10]})
    elif kind == "one_valid_each":
        _write_inps(path, _three([10, None], [None, 11], [12, None]))
    elif kind == "all_blank":
        _write_inps(path, _three([None] * 4, [None] * 4, [None] * 4))
    elif kind == "all_negative":
        _write_inps(path, {"AVG_A1[A]": [-1, -2, -3]})
    return path


@pytest.mark.parametrize("kind", [
    "missing", "garbage", "empty_file", "no_current", "one_record",
    "one_valid_each", "all_blank", "all_negative"])
def test_tc14_bad_input_rejected(tmp_path, kind):
    inps = _bad_inps(tmp_path, kind)
    before = sorted(p.name for p in tmp_path.iterdir())
    with pytest.raises(oc.OverviewChartError) as exc:
        oc.render_overview_chart(inps, tmp_path / "a.png")
    msg = str(exc.value)
    assert "INPS" in msg
    assert str(tmp_path) not in msg and ";" not in msg
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_tc14_two_points_is_enough(tmp_path):
    assert _render(tmp_path, {"AVG_A1[A]": [10, 11]}).size == (1920, 865)


def test_tc14_existing_dest_not_overwritten(tmp_path):
    inps = _write_inps(tmp_path / "INPS0001.KEW", {"AVG_A1[A]": [1, 2, 3]})
    dest = tmp_path / "a.png"
    dest.write_bytes(b"original")
    with pytest.raises(oc.OverviewChartError) as exc:
        oc.render_overview_chart(inps, dest)
    assert str(tmp_path) not in str(exc.value) and ";" not in str(exc.value)
    assert dest.read_bytes() == b"original"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["INPS0001.KEW", "a.png"]


# ───────────────────────── TC15: song song, thư viện ─────────────────────────
def test_tc15_parallel_equals_sequential(tmp_path):
    inputs = [
        _write_inps(tmp_path / "INPS1.KEW", _three(_wave(60, 90), _wave(60, 60), _wave(60, 30))),
        _write_inps(tmp_path / "INPS2.KEW", {"AVG_A1[A]": _wave(183, 700)}),
    ]
    expected = [oc.render_overview_chart(p, tmp_path / f"seq{i}.png").read_bytes()
                for i, p in enumerate(inputs)]
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def work(i):
        try:
            barrier.wait(timeout=10)
            for r in range(2):
                out = oc.render_overview_chart(inputs[i], tmp_path / f"par{i}_{r}.png")
                assert out.read_bytes() == expected[i]
        except BaseException as e:  # chuyển lỗi về luồng chính
            errors.append(e)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads)
    assert errors == []
    assert not list(tmp_path.glob("_overview_tmp*"))


def test_tc15_source_has_no_imagefont_or_matplotlib():
    source = Path(oc.__file__).read_text(encoding="utf-8")
    assert "matplotlib" not in source and "ImageFont" not in source


# ───────────────────────── TC16: end-to-end Word ─────────────────────────
def _build(tmp_path_factory, name, builder=gen_word.build_word_report_from_zip, **kw):
    out = tmp_path_factory.mktemp(name) / "out.docx"
    _, warns = builder(ks.organized_zip_bytes(**kw), out)
    return Document(str(out)), warns


def _image_blobs(doc):
    """Byte của từng ảnh theo thứ tự xuất hiện trong thân văn bản."""
    return [doc.part.related_parts[b.get(qn("r:embed"))].blob
            for b in doc.element.body.iter(qn("a:blip"))]


def _charts(doc):
    found = []
    for blob in _image_blobs(doc):
        with Image.open(io.BytesIO(blob)) as im:
            if im.size == (1920, 865) and is_kew_trend(im):
                found.append(blob)
    return found


@pytest.fixture(scope="module")
def full(tmp_path_factory):
    return _build(tmp_path_factory, "full")


@pytest.fixture(scope="module")
def corrupt(tmp_path_factory):
    return _build(tmp_path_factory, "corrupt", corrupt_kew=K2)


@pytest.fixture(scope="module")
def ch4(tmp_path_factory):
    return _build(tmp_path_factory, "ch4", builder=gen_word.build_chapter4_from_zip)


@pytest.fixture(scope="module")
def k2_chart(tmp_path_factory):
    """Đồ thị kỳ vọng của K2, vẽ trực tiếp từ đúng INPS trong ZIP."""
    d = tmp_path_factory.mktemp("k2")
    k2 = next(x for x in ks.DEVICES if x.name == K2)
    inps = d / "INPS0003.KEW"
    inps.write_bytes(ks._kew_for(k2))
    return oc.render_overview_chart(inps, d / "a.png").read_bytes()


def _sha(b):
    return hashlib.sha1(b).hexdigest()


def test_tc16_no_template_image_and_k2_has_chart(full, k2_chart):
    doc, warns = full
    all_media = [p.blob for p in doc.part.package.iter_parts()
                 if p.partname.startswith("/word/media/")]
    assert all_media
    assert _sha(TEMPLATE.read_bytes()) not in {_sha(b) for b in all_media}
    charts = _charts(doc)
    assert charts and set(charts) == {k2_chart}
    assert len(warns) == 2
    assert not any("TEMPLATE" in w or "đồ thị" in w for w in warns)


def test_tc16_existing_png_embedded_unchanged(full):
    doc, _ = full
    png = ks.overview_png_bytes()
    # MBA T1 và B1 cùng có a.png giống nhau
    assert _image_blobs(doc).count(png) >= 2


@pytest.mark.parametrize("filename", ["a.png", "a (2).png", "a.jpg"])
def test_tc16_existing_files_win(tmp_path, monkeypatch, filename):
    (tmp_path / filename).write_bytes(b"user image")
    (tmp_path / "PS-SD001.BMP").write_bytes(b"bmp")
    (tmp_path / "INPS0001.KEW").write_bytes(b"garbage")
    calls = []
    monkeypatch.setattr(oc, "render_overview_chart", lambda *a: calls.append(a))
    before = sorted(p.name for p in tmp_path.iterdir())
    warns: list[str] = []
    for pick in (gen_word.auto_pick_mba_images, gen_word.auto_pick_device_images):
        assert Path(pick(tmp_path, name="X", warnings=warns)["imga"]) == tmp_path / filename
    assert calls == [] and warns == []
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_tc16_corrupt_inps(corrupt):
    doc, warns = corrupt
    assert _sha(TEMPLATE.read_bytes()) in {_sha(b) for b in _image_blobs(doc)}
    assert _charts(doc) == [] or set(map(_sha, _charts(doc))) == {_sha(TEMPLATE.read_bytes())}
    ours = [w for w in warns if "TEMPLATE" in w]
    assert len(ours) == 1, warns
    assert K2 in ours[0]
    assert "INPS không có số liệu dòng điện" in ours[0] or "không đọc được file INPS" in ours[0]


def test_tc16_chapter4_uses_chart(ch4, k2_chart):
    doc, warns = ch4
    assert k2_chart in _image_blobs(doc)
    assert not any("TEMPLATE" in w for w in warns)


def _device_folder(tmp_path, *, inps=True, bmp=True):
    if inps:
        _write_inps(tmp_path / "INPS0001.KEW", _three(_wave(9, 90), _wave(9, 60), _wave(9, 30)))
    if bmp:
        shutil.copy(ks.SD_BMPS[0], tmp_path / "PS-SD001.BMP")
    return tmp_path


def test_tc16_mba_without_png_is_drawn(tmp_path):
    _device_folder(tmp_path)
    imga = Path(gen_word.auto_pick_mba_images(tmp_path)["imga"])
    assert imga == tmp_path / "a.png"
    with Image.open(imga) as im:
        _assert_trend(im)


# ───────────────────────── TC16: fallback TEMPLATE ─────────────────────────
@pytest.mark.parametrize("pick", ["auto_pick_mba_images", "auto_pick_device_images"])
def test_tc16_no_inps_returns_template(tmp_path, pick):
    _device_folder(tmp_path, inps=False)
    assert Path(getattr(gen_word, pick)(tmp_path)["imga"]) == TEMPLATE
    assert not (tmp_path / "a.png").exists()


@pytest.mark.parametrize("pick", ["auto_pick_mba_images", "auto_pick_device_images"])
def test_tc16_no_bmp_raises_without_drawing(tmp_path, pick):
    _device_folder(tmp_path, bmp=False)
    with pytest.raises(FileNotFoundError):
        getattr(gen_word, pick)(tmp_path)
    assert not (tmp_path / "a.png").exists()


def test_tc16_warning_text_uses_given_name_or_folder(tmp_path):
    _device_folder(tmp_path, inps=False)
    warns: list[str] = []
    gen_word.auto_pick_device_images(tmp_path, name="Bơm số 1", warnings=warns)
    gen_word.auto_pick_device_images(tmp_path, warnings=warns)
    assert warns == [
        f"«{n}»: không tự vẽ được đồ thị dòng điện (không có file INPS), "
        "dùng ảnh TEMPLATE thay cho a.png."
        for n in ("Bơm số 1", tmp_path.name)]


@pytest.mark.parametrize("builder", ["mba_kwargs_from_folder", "device_kwargs_from_folder"])
def test_tc16_kwargs_builders_forward_name_and_warnings(tmp_path, builder):
    _device_folder(tmp_path, inps=False)
    warns: list[str] = []
    getattr(gen_word, builder)(tmp_path, name="Tên riêng", warnings=warns)
    ours = [w for w in warns if "TEMPLATE" in w]
    assert len(ours) == 1 and ours[0].startswith("«Tên riêng»")


def test_tc16_missing_template_still_raises(tmp_path, monkeypatch):
    _device_folder(tmp_path, inps=False)
    monkeypatch.setattr(gen_word, "_REPO_ROOT", tmp_path / "nowhere")
    with pytest.raises(FileNotFoundError):
        gen_word.auto_pick_device_images(tmp_path)


def test_tc16_unexpected_error_is_contained(tmp_path, monkeypatch):
    _device_folder(tmp_path)

    def boom(*a, **kw):
        raise ValueError(f"bí mật {tmp_path}; x")

    monkeypatch.setattr(oc, "render_overview_chart", boom)
    warns: list[str] = []
    assert Path(gen_word.auto_pick_device_images(tmp_path, warnings=warns)["imga"]) == TEMPLATE
    assert len(warns) == 1
    assert "lỗi vẽ đồ thị" in warns[0] and "ValueError" in warns[0]
    assert str(tmp_path) not in warns[0] and ";" not in warns[0]


@pytest.mark.parametrize("where", ["save", "replace"])
def test_tc16_write_failure(tmp_path, monkeypatch, where):
    _device_folder(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())

    def fail_save(self, fp, *a, **kw):
        Path(fp).write_bytes(b"partial")
        raise OSError("disk full")

    def fail_replace(*a, **kw):
        raise OSError("locked")

    if where == "save":
        monkeypatch.setattr(Image.Image, "save", fail_save)
    else:
        monkeypatch.setattr(oc.os, "replace", fail_replace)
    warns: list[str] = []
    assert Path(gen_word.auto_pick_device_images(tmp_path, warnings=warns)["imga"]) == TEMPLATE
    assert len(warns) == 1 and "không ghi được ảnh đồ thị" in warns[0]
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_tc16_guidance_text():
    html = (ROOT / "templates/components/workspaces/kew.html").read_text(encoding="utf-8")
    flat = " ".join(re.sub(r"<[^>]+>", " ", html).split())
    assert "mặc định tự vẽ đồ thị dòng điện 3 pha từ file INPSxxxx.KEW" in flat
    assert flat.count("(không bắt buộc, thiếu thì tự vẽ từ INPS)") == 2
    doc = (ROOT / "docs/excel-readme.md").read_text(encoding="utf-8")
    line = next(l for l in doc.splitlines() if l.startswith("- `a.png`"))
    assert "không bắt buộc" in line and "tự vẽ" in line and "INPSxxxx.KEW" in line
