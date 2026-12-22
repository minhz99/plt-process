"""Nghiệm thu đồ thị dòng điện tự vẽ (modules/report/overview_chart.py).

Toạ độ kỳ vọng được tính độc lập tại đây theo công thức trong kế hoạch, không
gọi lại hàm toạ độ của module. Không phụ thuộc font cụ thể.
"""
from __future__ import annotations

import hashlib
import io
import math
import re
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("docx")
pytest.importorskip("docxtpl")
pytest.importorskip("openpyxl")

from docx import Document
from docx.oxml.ns import qn
from PIL import Image, ImageDraw, ImageFont

from modules.image.kew_trend import crop_kew_trend, is_kew_trend
from modules.report import gen_word, overview_chart as oc

from tests import kew_synth as ks

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "static" / "word-template" / "a.png"
RED, GREEN, BLUE = (230, 0, 18), (143, 195, 31), (0, 160, 233)
COLORS = {"A1": RED, "A2": GREEN, "A3": BLUE}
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
    return math.floor(515 + ratio * 1329 + 0.5)


def _x_index(k, n):
    return math.floor(515 + k / (n - 1) * 1329 + 0.5)


def _y(value, top):
    return math.floor(801 - value / top * 673 + 0.5)


def _mask(img, color):
    return (np.asarray(img.convert("RGB")) == np.array(color)).all(axis=2)


def _data_mask(img, color):
    """Điểm ảnh đúng màu pha trong vùng đồ thị, bỏ cột con trỏ đỏ 514..516."""
    return _mask(img, color)[120:810, 518:1846]


def _drawn_texts(monkeypatch):
    texts: list[str] = []
    real = ImageDraw.ImageDraw.text

    def spy(self, xy, text, *a, **kw):
        texts.append(text)
        return real(self, xy, text, *a, **kw)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    return texts


# ───────────────────────── TC1, TC2: trục Y ─────────────────────────
@pytest.mark.parametrize("peak,top", [
    (52.9, 58), (725.8, 799), (68.9, 76), (41.2, 45), (72.2, 79), (7.1, 8), (15, 17),
])
def test_tc1_y_axis_examples(peak, top):
    axis = oc.y_axis(peak)
    assert axis.top == top
    assert len(axis.ticks) == 6
    assert axis.ticks[0] == 0
    assert axis.ticks[-1] == pytest.approx(top)
    assert np.diff(axis.ticks) == pytest.approx([top / 5] * 5)


def test_tc1_labels_of_top_58():
    axis = oc.y_axis(52.9)
    assert [oc.format_number(t, axis.decimals) for t in axis.ticks] == [
        "0,0", "11,6", "23,2", "34,8", "46,4", "58,0"]


def test_tc2_y_axis_sweep():
    values = np.concatenate([
        np.linspace(0.001, 5, 3000), np.linspace(5, 2000, 8000),
        [0.000101, 4.999, 5.0, 5.001, 5.499, 5.5, 14.5, 999.5, 1999.999],
    ])
    for v in values:
        axis = oc.y_axis(float(v))
        assert axis.top >= v, v
        assert len(axis.ticks) == 6 and axis.ticks[0] == 0
        assert axis.ticks[-1] == pytest.approx(axis.top)
        labels = [oc.format_number(t, axis.decimals) for t in axis.ticks]
        for label, tick in zip(labels, axis.ticks):
            assert float(label.replace(",", ".")) == pytest.approx(tick, abs=axis.top * 1e-9), (v, labels)
        if v >= 5:
            assert axis.decimals <= 1, v


def test_tc2_y_axis_edges():
    assert (oc.y_axis(0).ticks[0], oc.y_axis(0).top) == (0, 1.0)
    assert oc.y_axis(0.0001).top == 1.0
    assert oc.y_axis(4.9).top == pytest.approx(6)
    assert oc.y_axis(5.0).top == 6
    # 6,5 làm tròn nửa lên thành 7 (round() của Python cho 6), 7*1,1 = 7,7 -> 8
    assert oc.y_axis(6.5).top == 8


@pytest.mark.parametrize("value,text", [
    (0, "0,000"), (99.999, "99,999"), (100, "100,00"), (999.99, "999,99"), (1000, "1000,0"),
])
def test_format_value_thresholds(value, text):
    assert oc.format_value(value) == text


# ───────────────────────── TC3: mốc thời gian ─────────────────────────
def _series(times, n=None):
    n = n or len(times)
    return oc.CurrentSeries(phases={"A1": np.ones(n)}, times=times, n=n)


def test_tc3_time_ticks_uniform():
    times = _times(183)
    ticks = oc.time_ticks(_series(times))
    assert len(ticks) == 6
    assert [t[0] for t in ticks] == [_x_time(times[k], times) for k in range(0, 183, 36)]
    assert ticks[0][1:] == ("01/05/2024", "08:00:00")
    assert ticks[-1][1:] == ("01/05/2024", "08:03:00")


@pytest.mark.parametrize("extra,uniform", [(3, True), (4, False)])
def test_tc3_uniform_tolerance_boundary(extra, uniform):
    """Bước 60 s: lệch 3 s (đúng 5%) vẫn là đều; 4 s thì chia mốc theo thời gian."""
    times = _times(20, 60)
    times = times[:10] + [t + timedelta(seconds=extra) for t in times[10:]]
    ticks = oc.time_ticks(_series(times))
    if uniform:
        assert [t[0] for t in ticks] == [_x_time(times[k], times) for k in range(0, 20, 4)]
    else:
        assert len(ticks) == 6
        span = times[-1] - times[0]
        second = times[0] + span / 5
        second = (second + timedelta(milliseconds=500)).replace(microsecond=0)
        assert ticks[1] == (_x_time(second, times), "01/05/2024", f"{second:%H:%M:%S}")


def test_tc3_irregular_duplicate_ticks_removed():
    # bước 0, 0, 3 s là không đều; 6 mốc trên 3 s làm tròn giây còn 4 mốc khác nhau
    times = [T0, T0, T0, T0 + timedelta(seconds=3)]
    ticks = oc.time_ticks(_series(times))
    labels = [(a, b) for _, a, b in ticks]
    assert len(labels) == len(set(labels)) == 4


# ───────────────────────── TC4: ảnh và điểm ảnh ─────────────────────────
@pytest.fixture(scope="module")
def three_levels(tmp_path_factory):
    d = tmp_path_factory.mktemp("levels")
    cols = _three(_wave(60, 90), _wave(60, 60), _wave(60, 30))
    return cols, _render(d, cols, times=_times(60, 60))


def test_tc4_size_and_mode(three_levels):
    _, img = three_levels
    assert img.size == (1920, 865)
    assert img.mode == "RGB"


def test_tc4_pixels_at_computed_positions(three_levels):
    cols, img = three_levels
    times = _times(60, 60)
    top = (int(math.floor(92 + 0.5)) * 11 + 5) // 10  # 101
    for (name, values), color in zip(cols.items(), (RED, GREEN, BLUE)):
        for k in (5, 13, 22, 31, 47, 59):
            xy = (_x_time(times[k], times), _y(values[k], top))
            assert img.getpixel(xy) == color, (name, k, xy)


def test_tc4_red_cursor_column(three_levels):
    _, img = three_levels
    assert _mask(img, RED)[128:802, 515].all()


# ───────────────────────── TC5: số liệu dày ─────────────────────────
@pytest.mark.parametrize("n", [2658, 2661, 3000])
def test_tc5_dense_keeps_spike_and_dip(tmp_path, n):
    values = [40.0] * n
    values[2500] = 90.0
    values[1234] = 5.0
    img = _render(tmp_path, {"AVG_A2[A]": values})
    top = 99
    for k in (2500, 1234):
        x = math.floor(515 + k / (n - 1) * 1329 + 0.5)
        assert img.getpixel((x, _y(values[k], top))) == GREEN, k
    assert img.getpixel((1844, _y(40, top))) == GREEN


def test_tc5_dense_last_record_value(tmp_path):
    values = [40.0] * 2999 + [70.0]
    img = _render(tmp_path, {"AVG_A3[A]": values})
    assert img.getpixel((1844, _y(70, 77))) == BLUE


# ───────────────────────── TC6: thời gian không đều ─────────────────────────
def test_tc6_x_follows_real_time(tmp_path):
    times = _times(10, 1) + _times(10, 1, T0 + timedelta(hours=1))
    values = [20.0] * 10 + [80.0] * 10
    img = _render(tmp_path, {"AVG_A2[A]": values}, times=times)
    top = 88
    xs = oc.x_positions(oc.read_current_series(tmp_path / "INPS0001.KEW"))
    assert list(xs) == [_x_time(t, times) for t in times]
    assert xs[9] < 525 and xs[10] > 1835
    for k in (9, 10):
        assert img.getpixel((_x_time(times[k], times), _y(values[k], top))) == GREEN
    # theo thứ tự bản ghi thì bản ghi 7 và 12 nằm ở đây, theo thời gian thì không
    for k in (7, 12):
        assert img.getpixel((_x_index(k, 20), _y(values[k], top))) != GREEN


# ───────────────────────── TC7: thời gian hỏng ─────────────────────────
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
def test_tc7_broken_time(tmp_path, monkeypatch, kind):
    texts = _drawn_texts(monkeypatch)
    values = _wave(12, 40)
    img = _render(tmp_path, {"AVG_A2[A]": values}, raw_dt=_broken(kind))
    series = oc.read_current_series(tmp_path / "INPS0001.KEW")
    assert series.times is None
    assert list(oc.x_positions(series)) == [_x_index(k, 12) for k in range(12)]
    ticks = oc.time_ticks(series)
    assert ticks[0] == (515, "#1", "")
    assert not any(c in a + b for _, a, b in ticks for c in "/:")
    assert not any(re.search(r"\d/\d|\d:\d", t) for t in texts), texts
    for k in (1, 6, 11):
        assert img.getpixel((_x_index(k, 12), _y(values[k], 46))) == GREEN


# ───────────────────────── TC8: thiếu số ─────────────────────────
def test_tc8_gap_has_no_phase_pixels(tmp_path):
    n = 60
    cols = _three(_wave(n, 90), _wave(n, 60), _wave(n, 30))
    for values in cols.values():
        values[20:40] = [None] * 20
    img = _render(tmp_path, cols)
    x0, x1 = _x_index(19, n) + 2, _x_index(40, n) - 1
    for color in (RED, GREEN, BLUE):
        assert not _mask(img, color)[120:810, x0:x1].any(), color
    assert img.getpixel((_x_index(19, n), _y(cols["AVG_A2[A]"][19], 101))) == GREEN


def test_tc8_isolated_point_and_invalid_values(tmp_path):
    """Điểm lẻ giữa hai ô thiếu vẫn có chấm; số âm / inf / chữ coi là thiếu."""
    values = [50.0, -1, 50.0, "inf", "abc", 50.0, None, 50.0]
    img = _render(tmp_path, {"AVG_A2[A]": values})
    series = oc.read_current_series(tmp_path / "INPS0001.KEW")
    assert list(np.isnan(series.phases["A2"])) == [False, True, False, True, True, False, True, False]
    top = 55
    assert img.getpixel((_x_index(5, 8), _y(50, top))) == GREEN
    assert img.getpixel((_x_index(5, 8) + 30, _y(50, top))) != GREEN
    assert not _mask(img, GREEN)[_y(0, top) - 3:810, 518:1846].any()


def test_first_record_missing_shows_dash(tmp_path, monkeypatch):
    texts = _drawn_texts(monkeypatch)
    _render(tmp_path, {"AVG_A1[A]": [None, 10, 11]})
    assert "-" in texts


def test_all_text_is_ascii(tmp_path, monkeypatch):
    texts = _drawn_texts(monkeypatch)
    _render(tmp_path, _three(_wave(10, 90), _wave(10, 60), _wave(10, 30)))
    assert "Current(A)" in texts
    assert all(t.isascii() for t in texts), texts


# ───────────────────────── TC9: thiếu pha ─────────────────────────
def test_tc9_only_a1(tmp_path):
    img = _render(tmp_path, {"AVG_A1[A]": _wave(30, 40)})
    assert _data_mask(img, RED).any()
    assert not _mask(img, GREEN).any() and not _mask(img, BLUE).any()


def test_tc9_a1_a3_with_blank_a2(tmp_path):
    img = _render(tmp_path, _three(_wave(30, 80), [None] * 30, _wave(30, 30)))
    assert _data_mask(img, RED).any() and _data_mask(img, BLUE).any()
    assert not _mask(img, GREEN).any()


def test_tc9_extra_columns_ignored(tmp_path):
    base = _three(_wave(30, 80), _wave(30, 60), _wave(30, 30))
    extra = {**base, "AVG_A1[deg]": [359.0] * 30}
    (tmp_path / "1").mkdir()
    (tmp_path / "2").mkdir()
    a = _render(tmp_path / "1", base)
    b = _render(tmp_path / "2", extra)
    assert a.tobytes() == b.tobytes()


# ───────────────────────── TC10, TC11: nhận diện trend, font ─────────────────────────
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
    assert y == 64
    assert cropped.size == (1920, 865 - 64)


@pytest.mark.parametrize("case", [
    "normal", "n2", "n5", "n6", "n8", "n9", "n10", "broken_time", "zero", "dense"])
def test_tc10_is_kew_trend(tmp_path, case):
    cols, kw = _trend_case(case)
    _assert_trend(_render(tmp_path, cols, **kw))


@pytest.mark.parametrize("case", ["normal", "n9"])
def test_tc11_without_truetype(tmp_path, monkeypatch, case):
    def boom(*a, **kw):
        raise OSError("no font")

    monkeypatch.setattr(ImageFont, "truetype", boom)
    cols, kw = _trend_case(case)
    _assert_trend(_render(tmp_path, cols, **kw))


# ───────────────────────── TC12: bắt buộc từ chối ─────────────────────────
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
def test_tc12_bad_input_rejected(tmp_path, kind):
    inps = _bad_inps(tmp_path, kind)
    before = sorted(p.name for p in tmp_path.iterdir())
    with pytest.raises(oc.OverviewChartError) as exc:
        oc.render_overview_chart(inps, tmp_path / "a.png")
    msg = str(exc.value)
    assert "INPS" in msg
    assert str(tmp_path) not in msg and ";" not in msg
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_tc12_two_points_is_enough(tmp_path):
    assert _render(tmp_path, {"AVG_A1[A]": [10, 11]}).size == (1920, 865)


def test_tc12_existing_dest_not_overwritten(tmp_path):
    inps = _write_inps(tmp_path / "INPS0001.KEW", {"AVG_A1[A]": [1, 2, 3]})
    dest = tmp_path / "a.png"
    dest.write_bytes(b"original")
    with pytest.raises(oc.OverviewChartError) as exc:
        oc.render_overview_chart(inps, dest)
    assert str(tmp_path) not in str(exc.value) and ";" not in str(exc.value)
    assert dest.read_bytes() == b"original"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["INPS0001.KEW", "a.png"]


# ───────────────────────── TC13..TC16: end-to-end ─────────────────────────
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


def test_tc13_no_template_image_and_k2_has_chart(full, k2_chart):
    doc, warns = full
    all_media = [p.blob for p in doc.part.package.iter_parts()
                 if p.partname.startswith("/word/media/")]
    assert all_media
    assert _sha(TEMPLATE.read_bytes()) not in {_sha(b) for b in all_media}
    charts = _charts(doc)
    assert charts and set(charts) == {k2_chart}
    assert len(warns) == 2
    assert not any("TEMPLATE" in w or "đồ thị" in w for w in warns)


def test_tc14_existing_png_embedded_unchanged(full):
    doc, _ = full
    png = ks.overview_png_bytes()
    # MBA T1 và B1 cùng có a.png giống nhau
    assert _image_blobs(doc).count(png) >= 2


@pytest.mark.parametrize("filename", ["a.png", "a (2).png", "a.jpg"])
def test_tc14_existing_files_win(tmp_path, monkeypatch, filename):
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


def test_tc15_corrupt_inps(corrupt):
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


# ───────────────────────── TC17, TC18: fallback ─────────────────────────
@pytest.mark.parametrize("pick", ["auto_pick_mba_images", "auto_pick_device_images"])
def test_tc17_no_inps_returns_template(tmp_path, pick):
    _device_folder(tmp_path, inps=False)
    assert Path(getattr(gen_word, pick)(tmp_path)["imga"]) == TEMPLATE
    assert not (tmp_path / "a.png").exists()


@pytest.mark.parametrize("pick", ["auto_pick_mba_images", "auto_pick_device_images"])
def test_tc17_no_bmp_raises_without_drawing(tmp_path, pick):
    _device_folder(tmp_path, bmp=False)
    with pytest.raises(FileNotFoundError):
        getattr(gen_word, pick)(tmp_path)
    assert not (tmp_path / "a.png").exists()


def test_tc17_warning_text_uses_given_name_or_folder(tmp_path):
    _device_folder(tmp_path, inps=False)
    warns: list[str] = []
    gen_word.auto_pick_device_images(tmp_path, name="Bơm số 1", warnings=warns)
    gen_word.auto_pick_device_images(tmp_path, warnings=warns)
    assert warns == [
        f"«{n}»: không tự vẽ được đồ thị dòng điện (không có file INPS), "
        "dùng ảnh TEMPLATE thay cho a.png."
        for n in ("Bơm số 1", tmp_path.name)]


@pytest.mark.parametrize("builder", ["mba_kwargs_from_folder", "device_kwargs_from_folder"])
def test_tc17_kwargs_builders_forward_name_and_warnings(tmp_path, builder):
    _device_folder(tmp_path, inps=False)
    warns: list[str] = []
    getattr(gen_word, builder)(tmp_path, name="Tên riêng", warnings=warns)
    ours = [w for w in warns if "TEMPLATE" in w]
    assert len(ours) == 1 and ours[0].startswith("«Tên riêng»")


def test_tc17_missing_template_still_raises(tmp_path, monkeypatch):
    _device_folder(tmp_path, inps=False)
    monkeypatch.setattr(gen_word, "_REPO_ROOT", tmp_path / "nowhere")
    with pytest.raises(FileNotFoundError):
        gen_word.auto_pick_device_images(tmp_path)


def test_tc17_unexpected_error_is_contained(tmp_path, monkeypatch):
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
def test_tc18_write_failure(tmp_path, monkeypatch, where):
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


# ───────────────────────── TC19, TC20 ─────────────────────────
def test_tc19_parallel_equals_sequential(tmp_path):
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


def test_tc19_no_matplotlib():
    assert "matplotlib" not in Path(oc.__file__).read_text(encoding="utf-8")


def test_tc20_guidance_text():
    html = (ROOT / "templates/components/workspaces/kew.html").read_text(encoding="utf-8")
    flat = " ".join(re.sub(r"<[^>]+>", " ", html).split())
    assert "mặc định tự vẽ đồ thị dòng điện 3 pha từ file INPSxxxx.KEW" in flat
    assert flat.count("(không bắt buộc, thiếu thì tự vẽ từ INPS)") == 2
    doc = (ROOT / "docs/excel-readme.md").read_text(encoding="utf-8")
    line = next(l for l in doc.splitlines() if l.startswith("- `a.png`"))
    assert "không bắt buộc" in line and "tự vẽ" in line and "INPSxxxx.KEW" in line
