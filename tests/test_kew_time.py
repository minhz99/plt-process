"""Nghiệm thu 'Dời / đặt mốc thời gian trên ảnh KEW' (TC1..TC15)."""
import datetime as dt
import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

import docx

from modules.image import docx_kew_fix
from modules.image.docx_kew_fix import (
    DocxFixStats, fix_docx_kew_images, parse_time_options,
)
from modules.image.image_api import (
    DIGIT_H, DIGIT_W, TIME_AREA_BOX, TIME_FIELDS, clear_time_area, fix_ct_reversal_in_sd140_pil,
)
from modules.image.kew6315_layout import SCREENS
from modules.image.image_api import apply_text_to_image
from modules.image.kew_time import (
    FIELD_LEN, apply_time_edit, read_kew_time, write_kew_time, _cells, time_background,
)

ROOT = Path(__file__).resolve().parent.parent
KEW = ROOT / "tests" / "data" / "kew"
STATIC = ROOT / "static"
TD = str(STATIC / "time-digits")
ICONS = STATIC / "time-icons"
DIGITS = str(STATIC / "digits")
IDS = ["SD140", "SD141", "SD142", "SD143", "SD144", "SD145"]

ORIGINAL = {
    "SD140": dt.datetime(2026, 5, 19, 16, 20, 53),
    "SD141": dt.datetime(2026, 5, 19, 16, 21, 18),
    "SD142": dt.datetime(2026, 5, 19, 16, 21, 38),
    "SD143": dt.datetime(2026, 5, 19, 16, 21, 51),
    "SD144": dt.datetime(2026, 5, 19, 16, 22, 4),
    "SD145": dt.datetime(2026, 5, 19, 16, 22, 17),
}


def _load(sid):
    return Image.open(KEW / f"{sid}.bmp").convert("RGB")


def _png(img):
    b = io.BytesIO()
    img.save(b, format="PNG")
    return b.getvalue()


def _jpeg():
    b = io.BytesIO()
    Image.new("RGB", (200, 150), (200, 30, 30)).save(b, format="JPEG")
    return b.getvalue()


def _make_docx(images):
    d = docx.Document()
    d.add_paragraph("Báo cáo thử")
    for data in images:
        d.add_picture(io.BytesIO(data))
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _entries(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


def _media(data):
    return {n: b for n, b in _entries(data).items() if n.startswith("word/media/")}


def _stamped(sid, when):
    return write_kew_time(_load(sid), when, TD)


T1 = dt.datetime(2026, 7, 31, 23, 59, 30)
T2 = dt.datetime(2026, 1, 1, 0, 10, 0)


@pytest.fixture(scope="module")
def src_docx():
    return _make_docx([_png(_stamped("SD140", T1)), _png(_stamped("SD143", T2)), _jpeg()])


def _read_media_times(data):
    """Trả về {tên: datetime|None} cho các ảnh KEW (PNG 320x240) trong docx."""
    out = {}
    for n, b in _media(data).items():
        im = Image.open(io.BytesIO(b))
        if im.format == "PNG" and im.size == (320, 240):
            out[n] = read_kew_time(im.convert("RGB"), TD)
    return out


def _png_names(data):
    names = []
    for n, b in _media(data).items():
        im = Image.open(io.BytesIO(b))
        if im.format == "PNG" and im.size == (320, 240):
            names.append(n)
    return sorted(names)


# ---------------- TC1 khứ hồi ----------------
@pytest.mark.parametrize("when", [
    dt.datetime(2026, 7, 31, 10, 1, 54),
    dt.datetime(2025, 12, 9, 0, 0, 0),
    dt.datetime(2099, 1, 1, 23, 59, 59),
])
@pytest.mark.parametrize("sid", IDS)
def test_tc1_roundtrip(sid, when):
    img = _load(sid)
    write_kew_time(img, when, TD)
    assert read_kew_time(img, TD) == when


# ---------------- TC2 giữ pixel ----------------
@pytest.mark.parametrize("sid", IDS)
def test_tc2_pixels_outside_fields_unchanged(sid):
    before = np.asarray(_load(sid)).copy()
    img = _load(sid)
    write_kew_time(img, dt.datetime(2031, 12, 28, 21, 43, 15), TD)
    after = np.asarray(img)
    mask = np.zeros(before.shape[:2], dtype=bool)
    for f in TIME_FIELDS:
        x0, y = _cells(f)[0]
        mask[y:y + DIGIT_H, x0:x0 + FIELD_LEN[f] * DIGIT_W] = True
    assert np.array_equal(before[~mask], after[~mask])
    assert not np.array_equal(before[mask], after[mask])


# ---------------- TC3 ảnh gốc ----------------
@pytest.mark.parametrize("sid", IDS)
def test_tc3_original_images(sid):
    assert read_kew_time(_load(sid), TD) == ORIGINAL[sid]


# ---------------- TC4 dời mốc ----------------
def test_tc4_shift_cases():
    r = apply_time_edit(dt.datetime(2026, 7, 31, 23, 59, 30),
                        shift=dt.timedelta(days=1, minutes=1))
    assert r == dt.datetime(2026, 8, 2, 0, 0, 30)
    r = apply_time_edit(dt.datetime(2026, 1, 1, 0, 10, 0),
                        shift=dt.timedelta(days=-1, minutes=-15))
    assert r == dt.datetime(2025, 12, 30, 23, 55, 0)
    r = apply_time_edit(dt.datetime(2028, 2, 28, 12, 0, 0), shift=dt.timedelta(days=1))
    assert r == dt.datetime(2028, 2, 29, 12, 0, 0)


# ---------------- TC5 đặt cố định ----------------
def test_tc5_set_cases():
    old = dt.datetime(2026, 7, 31, 10, 1, 54)
    assert apply_time_edit(old, set_fields={"hh": 8}) == dt.datetime(2026, 7, 31, 8, 1, 54)
    assert apply_time_edit(old, set_fields={"mo": 2}) is None
    assert apply_time_edit(old, set_fields={"dd": 1, "mo": 2}) == dt.datetime(2026, 2, 1, 10, 1, 54)


def test_tc5_year_range_boundaries():
    assert apply_time_edit(dt.datetime(2099, 12, 31, 23, 0, 0), shift=dt.timedelta(days=1)) is None
    assert apply_time_edit(dt.datetime(2000, 1, 1, 0, 0, 0), shift=dt.timedelta(seconds=-1)) is None
    assert apply_time_edit(dt.datetime(2000, 1, 1, 0, 0, 0), shift=dt.timedelta(days=1)) is not None
    assert apply_time_edit(dt.datetime(2026, 1, 1), shift=dt.timedelta(days=3650 * 20)) is None
    assert apply_time_edit(dt.datetime(2026, 1, 1), shift=dt.timedelta(days=-365 * 27)) is None


def test_tc5_requires_exactly_one_arg():
    old = dt.datetime(2026, 1, 1)
    with pytest.raises(ValueError):
        apply_time_edit(old)
    with pytest.raises(ValueError):
        apply_time_edit(old, shift=dt.timedelta(days=1), set_fields={"hh": 1})


def test_tc5_overflow_returns_none():
    assert apply_time_edit(dt.datetime(9999, 12, 31), shift=dt.timedelta(days=1)) is None


# ---------------- TC6 từ chối OCR ----------------
@pytest.mark.parametrize("sid", IDS)
def test_tc6_cleared_unreadable(sid):
    img = _load(sid)
    clear_time_area(img, ICONS)
    assert read_kew_time(img, TD) is None


def _cell_box(field, i):
    x, y = _cells(field)[i]
    return x, y, x + DIGIT_W, y + DIGIT_H


@pytest.mark.parametrize("field,i", [("dd", 0), ("yyyy", 3), ("ss", 1)])
def test_tc6_noise_cell(field, i):
    img = _load("SD140")
    assert read_kew_time(img, TD) is not None
    x0, y0, x1, y1 = _cell_box(field, i)
    rng = np.random.default_rng(1234)
    arr = np.asarray(img).copy()
    arr[y0:y1, x0:x1] = rng.integers(0, 256, (DIGIT_H, DIGIT_W, 3), dtype=np.uint8)
    assert read_kew_time(Image.fromarray(arr), TD) is None


@pytest.mark.parametrize("field,i", [("dd", 1), ("hh", 0), ("mi", 1)])
def test_tc6_background_cell(field, i):
    img = _load("SD141")
    x0, y0, x1, y1 = _cell_box(field, i)
    arr = np.asarray(img).copy()
    arr[y0:y1, x0:x1] = time_background(img)
    assert read_kew_time(Image.fromarray(arr), TD) is None


def test_tc6_non_rgb_raises():
    with pytest.raises(ValueError):
        read_kew_time(_load("SD140").convert("L"), TD)


def test_tc6_write_year_out_of_range():
    with pytest.raises(ValueError):
        write_kew_time(_load("SD140"), dt.datetime(2100, 1, 1), TD)
    with pytest.raises(ValueError):
        write_kew_time(_load("SD140"), dt.datetime(1999, 1, 1), TD)


def test_tc6_missing_template_file(tmp_path):
    d = tmp_path / "td"
    shutil.copytree(TD, d)
    (d / "7.png").unlink()
    with pytest.raises(FileNotFoundError):
        read_kew_time(_load("SD140"), str(d))


# ---------------- TC7 docx shift ----------------
def test_tc7_docx_shift(src_docx):
    out, st = fix_docx_kew_images(src_docx, fix_ct=False, time_mode="shift",
                                  time_shift=dt.timedelta(days=1, minutes=1))
    assert st.time_changed == 2
    assert st.time_unreadable == st.time_invalid == st.images_error == 0
    times = sorted(_read_media_times(out).values())
    assert times == sorted([dt.datetime(2026, 8, 2, 0, 0, 30), dt.datetime(2026, 1, 2, 0, 11, 0)])
    m_in, m_out = _media(src_docx), _media(out)
    jpeg_in = [b for b in m_in.values() if b[:2] == b"\xff\xd8"]
    jpeg_out = [b for b in m_out.values() if b[:2] == b"\xff\xd8"]
    assert jpeg_in == jpeg_out and len(jpeg_in) == 1
    e_in, e_out = _entries(src_docx), _entries(out)
    assert set(e_in) == set(e_out)
    for n in e_in:
        if not n.startswith("word/media/"):
            assert e_in[n] == e_out[n], n


def test_tc7_shift_default_ct_untouched_values(src_docx):
    out, st = fix_docx_kew_images(src_docx, time_mode="shift",
                                  time_shift=dt.timedelta(hours=-1))
    assert st.time_changed == 2 and st.images_error == 0
    assert sorted(_read_media_times(out).values()) == sorted(
        [dt.datetime(2026, 7, 31, 22, 59, 30), dt.datetime(2025, 12, 31, 23, 10, 0)])


# ---------------- TC8 docx set ----------------
def test_tc8_docx_set(src_docx):
    out, st = fix_docx_kew_images(src_docx, fix_ct=False, time_mode="set",
                                  time_set={"hh": 7, "mi": 5})
    assert st.time_changed == 2 and st.time_invalid == 0 and st.images_error == 0
    assert sorted(_read_media_times(out).values()) == sorted(
        [dt.datetime(2026, 7, 31, 7, 5, 30), dt.datetime(2026, 1, 1, 7, 5, 0)])


def test_tc8_docx_set_invalid_date(src_docx):
    out, st = fix_docx_kew_images(src_docx, fix_ct=False, time_mode="set",
                                  time_set={"dd": 31, "mo": 2})
    assert st.time_invalid == 2 and st.time_changed == 0 and st.images_error == 0
    assert _media(out) == _media(src_docx)


def test_tc8_set_same_value_not_counted(src_docx):
    out, st = fix_docx_kew_images(src_docx, fix_ct=False, time_mode="set", time_set={"ss": 0})
    # SD140 có ss=30 -> đổi; SD143 có ss=0 -> không đổi
    assert st.time_changed == 1
    assert st.time_invalid == 0 and st.time_unreadable == 0


# ---------------- TC9 không đọc được ----------------
def test_tc9_unreadable_keeps_bytes():
    img = _stamped("SD143", T2)
    clear_time_area(img, ICONS)
    src = _make_docx([_png(img)])
    out, st = fix_docx_kew_images(src, fix_ct=False, time_mode="shift",
                                  time_shift=dt.timedelta(days=1))
    assert st.time_unreadable == 1 and st.time_changed == 0 and st.images_error == 0
    assert _media(out) == _media(src)


def _sd140_neg_unreadable():
    img = _load("SD140")
    ovs = {o["id"]: o for o in SCREENS["SD140"]["overlays"]}
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    for k, v in {"P1": "-12.3", "Q1": "-5.0", "PF1": "-0.95", "P": "-30.1"}.items():
        apply_text_to_image(img, d, ovs[k], v, DIGITS)
    clear_time_area(img, ICONS)
    return img


def test_tc9_ct_fixed_despite_unreadable_time():
    orig = _sd140_neg_unreadable()
    src = _make_docx([_png(orig)])
    out, st = fix_docx_kew_images(src, fix_ct=True, time_mode="shift",
                                  time_shift=dt.timedelta(days=1))
    assert st.ct_fixed == 1
    assert st.time_unreadable == 1 and st.time_changed == 0 and st.images_error == 0
    (name, data), = _media(out).items()
    res = Image.open(io.BytesIO(data)).convert("RGB")
    x0, y0, x1, y1 = TIME_AREA_BOX
    a = np.asarray(res)[y0:y1 + 1, x0:x1 + 1]
    b = np.asarray(orig)[y0:y1 + 1, x0:x1 + 1]
    assert np.array_equal(a, b)
    assert data != list(_media(src).values())[0]


# ---------------- TC10 khứ hồi hỏng ----------------
def test_tc10_roundtrip_failure_isolated(monkeypatch):
    src = _make_docx([_png(_stamped("SD140", T1))])
    monkeypatch.setattr(docx_kew_fix, "write_kew_time", lambda *a, **k: None)
    out, st = fix_docx_kew_images(src, fix_ct=False, time_mode="shift",
                                  time_shift=dt.timedelta(days=1))
    assert st.images_error == 1 and st.time_changed == 0
    assert _media(out) == _media(src)


def test_tc10_wrong_write_isolated(monkeypatch):
    src = _make_docx([_png(_stamped("SD140", T1))])
    real = docx_kew_fix.write_kew_time
    monkeypatch.setattr(docx_kew_fix, "write_kew_time",
                        lambda img, d, td, *a, **k: real(img, d + dt.timedelta(seconds=1), td))
    out, st = fix_docx_kew_images(src, fix_ct=False, time_mode="shift",
                                  time_shift=dt.timedelta(days=1))
    assert st.images_error == 1 and st.time_changed == 0
    assert _media(out) == _media(src)


# ---------------- TC11 / TC12 / TC13 route ----------------
@pytest.fixture(scope="module")
def client():
    from app import app
    app.config["TESTING"] = True
    return app.test_client()


def _post(client, data, **form):
    payload = dict(form)
    if data is not None:
        payload["file"] = (io.BytesIO(data), "rep.docx")
    return client.post("/api/image/fix-docx", data=payload, content_type="multipart/form-data")


def test_tc11_route_shift_ok(client, src_docx):
    r = _post(client, src_docx, time="shift", shift_days="1", shift_minutes="1", fix_ct="0")
    assert r.status_code == 200
    assert r.headers["X-KEW-Time-Changed"] == "2"
    assert r.headers["X-KEW-Time-Unreadable"] == "0"
    assert r.headers["X-KEW-Time-Invalid"] == "0"
    expose = r.headers["Access-Control-Expose-Headers"]
    for h in ("X-KEW-Time-Changed", "X-KEW-Time-Unreadable", "X-KEW-Time-Invalid"):
        assert h in expose
    assert json.loads(r.headers["X-KEW-Stats"])["time_changed"] == 2
    assert sorted(_read_media_times(r.data).values()) == sorted(
        [dt.datetime(2026, 8, 2, 0, 0, 30), dt.datetime(2026, 1, 2, 0, 11, 0)])


def test_tc11_route_set_ok(client, src_docx):
    r = _post(client, src_docx, time="set", set_hh="7", fix_ct="0")
    assert r.status_code == 200
    assert r.headers["X-KEW-Time-Changed"] == "2"
    assert sorted(_read_media_times(r.data).values()) == sorted(
        [dt.datetime(2026, 7, 31, 7, 59, 30), dt.datetime(2026, 1, 1, 7, 10, 0)])


def test_tc11_route_set_invalid_counted(client, src_docx):
    r = _post(client, src_docx, time="set", set_dd="31", set_mo="2")
    assert r.status_code == 200
    assert r.headers["X-KEW-Time-Invalid"] == "2"
    assert r.headers["X-KEW-Time-Changed"] == "0"


def test_tc11_route_keep_clear_unchanged(client, src_docx):
    r = _post(client, src_docx, fix_ct="0", time="clear")
    assert r.status_code == 200
    assert r.headers["X-KEW-Time-Cleared"] == "2"
    assert r.headers["X-KEW-Time-Changed"] == "0"
    r = _post(client, src_docx, shift_days="abc")  # keep: bỏ qua field khác
    assert r.status_code == 200


BAD_FORMS = [
    dict(time="shift"),
    dict(time="shift", shift_days="0", shift_hours="0", shift_minutes="0"),
    dict(time="shift", shift_days="1", shift_hours="-24"),  # tổng = 0
    dict(time="shift", shift_days=""),
    dict(time="shift", shift_days="abc"),
    dict(time="shift", shift_days="1.5"),
    dict(time="shift", shift_days="99999"),
    dict(time="shift", shift_days="3651"),
    dict(time="shift", shift_days="-3651"),
    dict(time="shift", shift_days="12345678"),
    dict(time="shift", shift_hours="x"),
    dict(time="set"),
    dict(time="set", set_dd="", set_mo=" "),
    dict(time="set", set_mo="13"),
    dict(time="set", set_dd="0"),
    dict(time="set", set_dd="32"),
    dict(time="set", set_hh="24"),
    dict(time="set", set_mi="60"),
    dict(time="set", set_yyyy="1999"),
    dict(time="set", set_yyyy="2100"),
    dict(time="set", set_yyyy="26"),
    dict(time="set", set_ss="x"),
    dict(time="set", set_ss="-1"),
    dict(time="set", set_ss="123"),
    dict(time="bogus"),
]


@pytest.mark.parametrize("form", BAD_FORMS, ids=[json.dumps(f) for f in BAD_FORMS])
def test_tc12_route_rejects(client, src_docx, form):
    r = _post(client, src_docx, **form)
    assert r.status_code == 400
    assert r.get_json()["error"]


@pytest.mark.parametrize("form", [f for f in BAD_FORMS if f["time"] in ("shift", "set")],
                         ids=lambda f: json.dumps(f))
def test_tc12_parse_raises(form):
    f = dict(form)
    mode = f.pop("time")
    with pytest.raises(ValueError):
        parse_time_options(mode, f)


def test_tc12_parse_boundaries_accepted():
    assert parse_time_options("shift", {"shift_days": "3650"}) == (dt.timedelta(days=3650), None)
    assert parse_time_options("shift", {"shift_days": "-3650"})[0] == dt.timedelta(days=-3650)
    with pytest.raises(ValueError):
        parse_time_options("shift", {"shift_days": "3650", "shift_minutes": "1"})
    assert parse_time_options("shift", {"shift_days": " +2 ", "shift_hours": "-3", "shift_minutes": None}) \
        == (dt.timedelta(days=2, hours=-3), None)
    assert parse_time_options("set", {"set_dd": "1", "set_mo": "12", "set_yyyy": "2000",
                                       "set_hh": "0", "set_mi": "59", "set_ss": "00"}) == (
        None, {"dd": 1, "mo": 12, "yyyy": 2000, "hh": 0, "mi": 59, "ss": 0})
    assert parse_time_options("set", {"set_yyyy": "2099"})[1] == {"yyyy": 2099}
    assert parse_time_options("keep", {"shift_days": "abc"}) == (None, None)
    assert parse_time_options("clear", {}) == (None, None)


def test_tc12_core_value_errors(src_docx):
    with pytest.raises(ValueError):
        fix_docx_kew_images(src_docx, time_mode="shift")
    with pytest.raises(ValueError):
        fix_docx_kew_images(src_docx, time_mode="shift", time_shift=dt.timedelta(0))
    with pytest.raises(ValueError):
        fix_docx_kew_images(src_docx, time_mode="set")
    with pytest.raises(ValueError):
        fix_docx_kew_images(src_docx, time_mode="set", time_set={})


def test_tc12_stats_dict_has_new_keys():
    d = DocxFixStats().to_dict()
    for k in ("time_changed", "time_unreadable", "time_invalid", "images_error", "time_cleared"):
        assert d[k] == 0


# ---------------- TC13 thiếu tài nguyên ----------------
def _static_without_time_digits(tmp_path):
    dst = tmp_path / "static"
    dst.mkdir()
    for name in ("digits", "digits-ocr", "time-icons", "kew-screens"):
        p = STATIC / name
        if p.exists():
            shutil.copytree(p, dst / name)
    return dst


def test_tc13_missing_time_digits_core(tmp_path, src_docx):
    dst = _static_without_time_digits(tmp_path)
    with pytest.raises(FileNotFoundError):
        fix_docx_kew_images(src_docx, time_mode="shift", time_shift=dt.timedelta(days=1),
                            static_dir=str(dst))
    with pytest.raises(FileNotFoundError):
        fix_docx_kew_images(src_docx, time_mode="set", time_set={"hh": 1}, static_dir=str(dst))
    out, st = fix_docx_kew_images(src_docx, time_mode="keep", static_dir=str(dst))
    assert st.images_kew == 2


def test_tc13_missing_time_digits_route(tmp_path, client, src_docx):
    from app import app
    dst = _static_without_time_digits(tmp_path)
    old = app.static_folder
    app.static_folder = str(dst)
    try:
        r = _post(client, src_docx, time="shift", shift_days="1")
        assert r.status_code == 500
        r2 = _post(client, src_docx, time="keep")
        assert r2.status_code == 200
    finally:
        app.static_folder = old


# ---------------- TC14 CLI ----------------
def _cli(*args):
    return subprocess.run([sys.executable, "-m", "modules.image.docx_kew_fix", *args],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")


def test_tc14_cli_shift_negative(tmp_path, src_docx):
    src = tmp_path / "a.docx"
    src.write_bytes(src_docx)
    dst = tmp_path / "o.docx"
    r = _cli(str(src), "-o", str(dst), "--no-ct", "--time=shift", "--shift-days=-1")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["time_changed"] == 2
    assert sorted(_read_media_times(dst.read_bytes()).values()) == sorted(
        [dt.datetime(2026, 7, 30, 23, 59, 30), dt.datetime(2025, 12, 31, 0, 10, 0)])


def test_tc14_cli_set_ok(tmp_path, src_docx):
    src = tmp_path / "a.docx"
    src.write_bytes(src_docx)
    dst = tmp_path / "o.docx"
    r = _cli(str(src), "-o", str(dst), "--no-ct", "--time", "set", "--set-hh", "7")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["time_changed"] == 2


@pytest.mark.parametrize("args", [
    ["--time=set"],
    ["--time=shift"],
    ["--time=shift", "--shift-days=abc"],
    ["--time=set", "--set-mo=13"],
])
def test_tc14_cli_rejects_no_output(tmp_path, src_docx, args):
    src = tmp_path / "a.docx"
    src.write_bytes(src_docx)
    dst = tmp_path / "o.docx"
    r = _cli(str(src), "-o", str(dst), *args)
    assert r.returncode != 0
    assert not dst.exists()


# ---------------- TC15 UI tĩnh ----------------
@pytest.fixture(scope="module")
def home_html(client):
    return client.get("/").get_data(as_text=True)


@pytest.mark.parametrize("i", [
    "ei-docx-shift-box", "ei-docx-set-box",
    "ei-docx-shift-days", "ei-docx-shift-hours", "ei-docx-shift-minutes",
    "ei-docx-set-dd", "ei-docx-set-mo", "ei-docx-set-yyyy",
    "ei-docx-set-hh", "ei-docx-set-mi", "ei-docx-set-ss",
])
def test_tc15_ids_once(home_html, i):
    assert home_html.count(f'id="{i}"') == 1


def test_tc15_options_and_js(home_html):
    assert '<option value="shift"' in home_html
    assert '<option value="set"' in home_html
    assert re.search(r'<option value="keep"[^>]*\bselected\b', home_html)
    js = (STATIC / "js" / "image_editor.js").read_text(encoding="utf-8")
    assert "function toggleDocxTimeMode(" in js
    assert "X-KEW-Time-Changed" in js
    assert "shift_days" in js
    assert "set_dd" in js
