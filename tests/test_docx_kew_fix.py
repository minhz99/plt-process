"""Nghiệm thu 'Sửa toàn bộ ảnh KEW trong .docx' (TC1..TC11)."""
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

import docx

from modules.image import docx_kew_fix, image_api
from modules.image.image_api import (
    TIME_AREA_BOX,
    apply_text_to_image,
    clear_time_area,
    fix_ct_reversal_in_sd140_image,
    fix_ct_reversal_in_sd140_pil,
)
from modules.image.docx_kew_fix import fix_docx_kew_images
from modules.image.kew6315_layout import SCREENS
from modules.image.kew_screen_classifier import classify_kew_screen
from modules.image.ocr_kew import extract_overlay_value

ROOT = Path(__file__).resolve().parent.parent
KEW = ROOT / "tests" / "data" / "kew"
STATIC = ROOT / "static"
DIGITS = str(STATIC / "digits")
DIGITS_OCR = None
ICONS = STATIC / "time-icons"
BLANK = (182, 218, 255)
IDS = ["SD140", "SD141", "SD142", "SD143", "SD144", "SD145"]
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _load(sid, base=KEW):
    return Image.open(base / f"{sid}.bmp").convert("RGB")


def _draw(img, sid, values):
    d = ImageDraw.Draw(img)
    ovs = {o["id"]: o for o in SCREENS[sid]["overlays"]}
    for k, v in values.items():
        apply_text_to_image(img, d, ovs[k], v, DIGITS)
    return img


def _png(img):
    b = io.BytesIO()
    img.save(b, format="PNG")
    return b.getvalue()


def _sd140_neg():
    return _draw(_load("SD140"), "SD140",
                 {"P1": "-12.3", "Q1": "-5.0", "PF1": "-0.95", "P": "-30.1"})


def _sd141_neg():
    return _draw(_load("SD141"), "SD141", {"Vdeg2": "-120.2", "Adeg1": "-18.8"})


def _jpeg():
    b = io.BytesIO()
    Image.new("RGB", (200, 150), (200, 30, 30)).save(b, format="JPEG")
    return b.getvalue()


def _make_docx(images):
    """images: list[(tên, bytes)] -> docx bytes (python-docx rồi thay media)."""
    d = docx.Document()
    d.add_paragraph("Báo cáo thử")
    for name, data in images:
        d.add_picture(io.BytesIO(data))
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def fixture_docx():
    return _make_docx([("a", _png(_sd140_neg())), ("b", _png(_sd141_neg())), ("c", _jpeg())])


def _entries(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return [(i.filename, z.read(i)) for i in z.infolist()]


def _media_by_screen(data):
    res = {}
    for name, b in _entries(data):
        if name.startswith("word/media/"):
            try:
                im = Image.open(io.BytesIO(b))
                im.load()
            except Exception:
                continue
            sid = classify_kew_screen(im)[0] if im.size == (320, 240) else None
            res[name] = (sid, im, b)
    return res


def _power_values(img):
    arr = np.array(img.convert("RGB").convert("L"), dtype=np.float32)
    out = {}
    for ov in SCREENS["SD140"]["overlays"]:
        if ov["id"] in ("P1", "P2", "P3", "P", "Q1", "Q2", "Q3", "Q", "PF1", "PF2", "PF3", "PF"):
            out[ov["id"]] = extract_overlay_value(arr, ov)
    return out


# ---------------- TC1 ----------------
@pytest.mark.parametrize("sid", IDS)
def test_tc1_classify_static_and_tests(sid):
    assert classify_kew_screen(_load(sid, STATIC / "kew-screens"))[0] == sid
    assert classify_kew_screen(_load(sid))[0] == sid


@pytest.mark.parametrize("sid", IDS)
def test_tc1_static_bytes_equal(sid):
    assert (STATIC / "kew-screens" / f"{sid}.bmp").read_bytes() == (KEW / f"{sid}.bmp").read_bytes()


# ---------------- TC2 ----------------
@pytest.mark.parametrize("val", ["-12.3", "-0.95", "999.9"])
@pytest.mark.parametrize("ov", ["P1", "Q1", "PF1", "V1"])
def test_tc2_sd140_after_draw(ov, val):
    img = _draw(_load("SD140"), "SD140", {ov: val})
    assert classify_kew_screen(img)[0] == "SD140"


def test_tc2_sd140_after_clear_time():
    img = _load("SD140")
    clear_time_area(img, str(ICONS))
    assert classify_kew_screen(img)[0] == "SD140"


def test_tc2_sd141_after_clear_time_not_sd140():
    img = _load("SD141")
    clear_time_area(img, str(ICONS))
    assert classify_kew_screen(img)[0] == "SD141"


@pytest.mark.parametrize("sid", IDS[1:])
def test_tc2_quantize_png_roundtrip(sid):
    q = _load(sid).quantize(colors=64)
    b = io.BytesIO()
    q.save(b, format="PNG")
    back = Image.open(io.BytesIO(b.getvalue()))
    assert back.mode == "P"
    assert classify_kew_screen(back)[0] == sid


# ---------------- TC3 (từ chối) ----------------
def test_tc3_solid_and_noise_rejected():
    rng = np.random.default_rng(1234)
    noise = Image.fromarray(rng.integers(0, 256, (240, 320, 3), dtype=np.uint8), "RGB")
    for img in (Image.new("RGB", (320, 240), (255, 255, 255)),
                Image.new("RGB", (320, 240), (0, 0, 0)), noise):
        assert classify_kew_screen(img)[0] is None


def test_tc3_wrong_size():
    assert classify_kew_screen(Image.new("RGB", (321, 240), (255, 255, 255))) == (None, 0.0)
    assert classify_kew_screen(Image.new("RGB", (320, 239), (255, 255, 255))) == (None, 0.0)
    big = _load("SD140").resize((640, 480))
    assert classify_kew_screen(big) == (None, 0.0)
    padded = Image.new("RGB", (321, 240), (0, 0, 0))
    padded.paste(_load("SD140"), (0, 0))
    assert classify_kew_screen(padded) == (None, 0.0)


# ---------------- TC4 ----------------
def test_tc4_pil_equals_file_version(tmp_path):
    src = _sd140_neg()
    p = tmp_path / "x.bmp"
    src.save(p, format="BMP")
    pil = src.copy()
    assert fix_ct_reversal_in_sd140_pil(pil) is True
    assert fix_ct_reversal_in_sd140_image(str(p)) is True
    assert Image.open(p).convert("RGB").tobytes() == pil.tobytes()


def test_tc4_missing_file_false(tmp_path):
    assert fix_ct_reversal_in_sd140_image(str(tmp_path / "none.bmp")) is False


@pytest.mark.parametrize("mode", ["L", "RGBA", "P"])
def test_tc4_non_rgb_raises(mode):
    with pytest.raises(ValueError):
        fix_ct_reversal_in_sd140_pil(Image.new(mode, (320, 240)))


# ---------------- TC5 ----------------
def test_tc5_default_run(fixture_docx):
    out, st = fix_docx_kew_images(fixture_docx)
    assert _entries(out) == _entries(fixture_docx)
    assert (st.images_total, st.images_kew, st.ct_fixed, st.time_cleared) == (3, 2, 0, 0)
    assert st.time_changed == st.trend_cropped == 0


def test_tc5_explicit_ct_opt_in(fixture_docx):
    out, st = fix_docx_kew_images(fixture_docx, fix_ct=True)
    e_in, e_out = _entries(fixture_docx), _entries(out)
    assert [n for n, _ in e_in] == [n for n, _ in e_out]
    for (n, a), (_, b) in zip(e_in, e_out):
        if not n.startswith("word/media/"):
            assert a == b, n
    m_in, m_out = _media_by_screen(fixture_docx), _media_by_screen(out)
    for n, (sid, im, raw) in m_in.items():
        out_sid, out_im, out_raw = m_out[n]
        if sid is None:           # JPEG
            assert raw == out_raw
        elif sid == "SD141":
            assert raw == out_raw
        else:
            assert sid == "SD140"
            assert out_im.format == "PNG" and out_im.size == (320, 240)
            vals = _power_values(out_im)
            assert all(v is None or v >= 0 for v in vals.values()), vals
            # đầu vào thật sự có số âm
            assert any(v is not None and v < 0 for v in _power_values(im).values())
    assert (st.images_total, st.images_kew, st.ct_fixed, st.time_cleared) == (3, 2, 1, 0)
    assert st.by_screen == {"SD140": 1, "SD141": 1}


# ---------------- TC6 ----------------
def _expected_area():
    canvas = Image.new("RGB", (64, 20), BLANK)
    for name, rel in (("wifi.png", (9, 3)), ("bluetooth.png", (36, 2))):
        ic = Image.open(ICONS / name).convert("RGBA")
        canvas.paste(ic.convert("RGB"), rel, ic.split()[3])
    return canvas


def test_tc6_time_clear(fixture_docx):
    out, st = fix_docx_kew_images(fixture_docx, time_mode="clear")
    x0, y0, x1, y1 = TIME_AREA_BOX
    exp = _expected_area().tobytes()
    n_kew = 0
    for name, (_, im, raw) in _media_by_screen(out).items():
        if im.format == "JPEG":
            assert raw == _media_by_screen(fixture_docx)[name][2]
            continue
        n_kew += 1
        assert im.convert("RGB").crop((x0, y0, x1 + 1, y1 + 1)).tobytes() == exp
    assert n_kew == 2
    assert st.time_cleared == 2 and st.ct_fixed == 0


def test_tc6_no_ct_keeps_negative(fixture_docx):
    out, st = fix_docx_kew_images(fixture_docx, fix_ct=False, time_mode="clear")
    assert st.ct_fixed == 0 and st.time_cleared == 2
    sd140 = [im for sid, im, _ in _media_by_screen(out).values() if im.size == (320, 240)]
    found = False
    for im in sd140:
        vals = _power_values(im)
        if any(v is not None and v < 0 for v in vals.values()):
            found = True
    assert found


# ---------------- TC7 ----------------
def test_tc7_ct_called_only_for_sd140(monkeypatch):
    calls = []
    real = docx_kew_fix.fix_ct_reversal_in_sd140_pil
    monkeypatch.setattr(docx_kew_fix, "fix_ct_reversal_in_sd140_pil",
                        lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    others = _make_docx([(s, _png(_load(s))) for s in IDS[1:]])
    _, st = fix_docx_kew_images(others)
    assert calls == [] and st.images_kew == 5 and st.ct_fixed == 0
    only140 = _make_docx([("a", _png(_sd140_neg()))])
    _, st = fix_docx_kew_images(only140, fix_ct=True)
    assert len(calls) == 1 and st.ct_fixed == 1


# ---------------- TC8 / TC9 route ----------------
@pytest.fixture(scope="module")
def client():
    from app import app
    app.config["TESTING"] = True
    return app.test_client()


def _post(client, data, name="rep.docx", **form):
    payload = dict(form)
    if data is not None:
        payload["file"] = (io.BytesIO(data), name)
    return client.post("/api/image/fix-docx", data=payload, content_type="multipart/form-data")


def test_tc8_route_ok(client, fixture_docx):
    r = _post(client, fixture_docx)
    assert r.status_code == 200
    assert r.mimetype == DOCX_MIME
    assert "da sua" in r.headers["Content-Disposition"]
    assert r.headers["X-KEW-CT-Fixed"] == "0"
    assert r.headers["X-KEW-Images-Kew"] == "2"
    assert r.headers["X-KEW-Images-Total"] == "3"
    assert json.loads(r.headers["X-KEW-Stats"])["ct_fixed"] == 0
    assert _entries(r.data) == _entries(fixture_docx)
    assert "X-KEW-Stats" in r.headers["Access-Control-Expose-Headers"]
    docx.Document(io.BytesIO(r.data))


def test_tc8_route_explicit_ct_opt_in(client, fixture_docx):
    r = _post(client, fixture_docx, fix_ct="1")
    assert r.status_code == 200
    assert r.headers["X-KEW-CT-Fixed"] == "1"


def test_tc8_route_options(client, fixture_docx):
    r = _post(client, fixture_docx, time="clear")
    assert r.status_code == 200
    assert r.headers["X-KEW-CT-Fixed"] == "0"
    assert r.headers["X-KEW-Time-Cleared"] == "2"
    x0, y0, x1, y1 = TIME_AREA_BOX
    for n, (sid, before, _) in _media_by_screen(fixture_docx).items():
        if sid != "SD140":
            continue
        after = Image.open(io.BytesIO(_media_raw(r.data)[n])).convert("RGB")
        after.paste(before.convert("RGB").crop((x0, y0, x1 + 1, y1 + 1)), (x0, y0))
        assert after.tobytes() == before.convert("RGB").tobytes()


def test_tc8_uppercase_extension(client, fixture_docx):
    assert _post(client, fixture_docx, name="REP.DOCX").status_code == 200


def test_tc9_route_rejects(client, fixture_docx):
    cases = [
        _post(client, None),
        _post(client, b"hello", name="a.txt"),
        _post(client, b"not a zip", name="a.docx"),
        _post(client, fixture_docx, time="abc"),
    ]
    for r in cases:
        assert r.status_code == 400
        assert r.get_json()["error"]


def test_tc9_zip_without_document_xml(client):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("foo.txt", "x")
    assert _post(client, b.getvalue()).status_code == 400


def test_tc9_core_value_errors(fixture_docx):
    with pytest.raises(ValueError):
        fix_docx_kew_images(b"not zip")
    with pytest.raises(ValueError):
        fix_docx_kew_images(fixture_docx, time_mode="xyz")


# ---------------- TC10 CLI ----------------
def _cli(*args):
    return subprocess.run([sys.executable, "-m", "modules.image.docx_kew_fix", *args],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")


def test_tc10_cli_default_output(tmp_path, fixture_docx):
    src = tmp_path / "a.docx"
    src.write_bytes(fixture_docx)
    r = _cli(str(src))
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "a - da sua.docx").is_file()
    assert src.read_bytes() == fixture_docx
    assert json.loads(r.stdout)["ct_fixed"] == 0
    assert _entries((tmp_path / "a - da sua.docx").read_bytes()) == _entries(fixture_docx)
    r = _cli(str(src), "--fix-ct")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["ct_fixed"] == 1


def test_tc10_cli_refuses_overwrite(tmp_path, fixture_docx):
    src = tmp_path / "a.docx"
    src.write_bytes(fixture_docx)
    r = _cli(str(src), "-o", str(src))
    assert r.returncode != 0
    assert src.read_bytes() == fixture_docx


# ---------------- TC11 UI tĩnh ----------------
@pytest.fixture(scope="module")
def home_html(client):
    return client.get("/").get_data(as_text=True)


@pytest.mark.parametrize("i", ["ei-docx-input", "ei-docx-fixct", "ei-docx-time",
                               "ei-docx-btn", "ei-docx-stats", "ei-docx-error"])
def test_tc11_ids_unique(home_html, i):
    assert home_html.count(f'id="{i}"') == 1


def test_tc11_ui_details(home_html):
    import re
    assert 'onclick="fixDocxImages()"' in home_html
    assert "Sửa toàn bộ ảnh trong Word" in home_html
    checkbox = re.search(r'<input[^>]*id="ei-docx-fixct"[^>]*>', home_html)
    assert checkbox and not re.search(r"\bchecked\b", checkbox.group())
    assert re.search(r'<option value="keep"[^>]*\bselected\b', home_html)
    js = (STATIC / "js" / "image_editor.js").read_text(encoding="utf-8")
    assert "function fixDocxImages(" in js
    assert "'/api/image/fix-docx'" in js or '"/api/image/fix-docx"' in js


# =====================================================================
# VÒNG 2 (TC13..TC21)
# =====================================================================
import re
import zlib

import modules.image.ocr_kew as ocr_kew
from modules.image.ocr_kew import extract_overlay_text

POWER_IDS = ("P1", "P2", "P3", "P", "Q1", "Q2", "Q3", "Q", "PF1", "PF2", "PF3", "PF")
_TEXT_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def _gray(img):
    return np.array(img.convert("RGB").convert("L"), dtype=np.float32)


# ---------------- TC13 ----------------
@pytest.mark.parametrize("sid", IDS)
def test_tc13_value_equals_float_of_text(sid):
    arr = _gray(_load(sid))
    for ov in SCREENS[sid]["overlays"]:
        t = extract_overlay_text(arr, ov)
        exp = float(t) if t is not None else None
        assert extract_overlay_value(arr, ov) == exp, (sid, ov["id"], t)
        if t is not None:
            assert _TEXT_RE.match(t), (sid, ov["id"], t)


# ---------------- TC14b ----------------
_FAKE = {"Q3": "-13", "PF3": "-0.755", "P1": "-0.0", "Q1": "-5.0", "P2": "12", "PF2": "0.98"}


def _patch_fake(monkeypatch, table):
    monkeypatch.setattr(ocr_kew, "extract_overlay_text",
                        lambda arr, ov, *a, **k: table.get(ov["id"]))
    rec = []
    monkeypatch.setattr(image_api, "apply_text_to_image",
                        lambda img, d, ov, text, *a, **k: rec.append((ov["id"], text)))
    return rec


def test_tc14b_default_strips_minus_only(monkeypatch):
    rec = _patch_fake(monkeypatch, _FAKE)
    assert fix_ct_reversal_in_sd140_pil(_load("SD140")) is True
    assert dict(rec) == {"Q3": "13", "PF3": "0.755", "P1": "0.0", "Q1": "5.0"}
    assert len(rec) == 4


def test_tc14b_force_keeps_positive_strings(monkeypatch):
    rec = _patch_fake(monkeypatch, _FAKE)
    assert fix_ct_reversal_in_sd140_pil(_load("SD140"), force_fix_all_power=True) is True
    assert dict(rec) == {"Q3": "13", "PF3": "0.755", "P1": "0.0", "Q1": "5.0",
                         "P2": "12", "PF2": "0.98"}


def test_tc14b_all_positive_no_calls(monkeypatch):
    rec = _patch_fake(monkeypatch, {"P2": "12", "PF2": "0.98", "Q1": "0"})
    assert fix_ct_reversal_in_sd140_pil(_load("SD140")) is False
    assert rec == []


def test_tc14b_all_none_returns_false(monkeypatch):
    rec = _patch_fake(monkeypatch, {})
    assert fix_ct_reversal_in_sd140_pil(_load("SD140"), force_fix_all_power=True) is False
    assert rec == []


def test_tc14b_negative_zero_variants(monkeypatch):
    rec = _patch_fake(monkeypatch, {"P1": "-0", "P2": "-0.00"})
    assert fix_ct_reversal_in_sd140_pil(_load("SD140")) is True
    assert dict(rec) == {"P1": "0", "P2": "0.00"}


# ---------------- TC15 ----------------
def test_tc15_daklak_regression():
    vals = {"Q3": "-13", "PF3": "-0.755", "P1": "-12.3", "PF1": "-0.95"}
    src = _draw(_load("SD140"), "SD140", vals)
    ovs = {o["id"]: o for o in SCREENS["SD140"]["overlays"]}
    arr = _gray(src)
    unread = [k for k, v in vals.items() if extract_overlay_text(arr, ovs[k]) != v]
    assert not unread, f"OCR không đọc được ô tổng hợp trước khi fix: {unread}"
    assert fix_ct_reversal_in_sd140_pil(src) is True
    arr2 = _gray(src)
    got = {k: extract_overlay_text(arr2, ovs[k]) for k in vals}
    assert got == {"Q3": "13", "PF3": "0.755", "P1": "12.3", "PF1": "0.95"}
    # SD140.bmp gốc tự có Q1 = "-1" (OCR đọc được) nên fix cũng bỏ dấu "-" của Q1.
    ref = _draw(_load("SD140"), "SD140",
                {"Q3": "13", "PF3": "0.755", "P1": "12.3", "PF1": "0.95", "Q1": "1"})
    assert src.tobytes() == ref.tobytes()


# ---------------- TC16 ----------------
def test_tc16_force_keeps_strings():
    img = _load("SD140")
    ovs = [o for o in SCREENS["SD140"]["overlays"] if o["id"] in POWER_IDS]
    before = {o["id"]: extract_overlay_text(_gray(img), o) for o in ovs}
    fix_ct_reversal_in_sd140_pil(img, force_fix_all_power=True)
    after = {o["id"]: extract_overlay_text(_gray(img), o) for o in ovs}
    readable = {k: v for k, v in before.items() if v is not None}
    assert readable, "không ô power nào đọc được trên SD140 gốc"
    for k, v in readable.items():
        # chỉ bỏ đúng một "-" đầu chuỗi, còn lại y nguyên (không ".0", không làm tròn)
        assert after[k] == (v[1:] if v.startswith("-") else v), (k, v, after[k])


# ---------------- TC17 ----------------
def _is_media(name):
    n = name.filename if hasattr(name, "filename") else str(name)
    return n.startswith("word/media/")


@pytest.mark.parametrize("exc", [zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError])
def test_tc17_read_errors_core_and_route(monkeypatch, client, fixture_docx, exc):
    real = zipfile.ZipFile.read

    def fake(self, name, *a, **k):
        if _is_media(name):
            raise exc("boom")
        return real(self, name, *a, **k)

    monkeypatch.setattr(zipfile.ZipFile, "read", fake)
    with pytest.raises(ValueError):
        fix_docx_kew_images(fixture_docx)
    r = _post(client, fixture_docx)
    assert r.status_code == 400
    assert r.get_json()["error"]


def test_tc17_real_crc_corruption(client):
    png = _png(_sd141_neg())
    d = docx.Document()
    d.add_picture(io.BytesIO(png))
    buf = io.BytesIO()
    d.save(buf)
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for i in src.infolist():
            ct = zipfile.ZIP_STORED if i.filename.startswith("word/media/") else zipfile.ZIP_DEFLATED
            z.writestr(i.filename, src.read(i), compress_type=ct)
    raw = bytearray(out.getvalue())
    pos = bytes(raw).find(png)
    assert pos >= 0
    raw[pos + len(png) // 2] ^= 0xFF
    bad = bytes(raw)
    with pytest.raises(ValueError):
        fix_docx_kew_images(bad)
    r = _post(client, bad)
    assert r.status_code == 400
    assert r.get_json()["error"]


# ---------------- TC18 ----------------
def _swap_media(data, replacements):
    """Thay byte các entry word/media/* theo thứ tự (python-docx không nhận PNG cụt)."""
    zin = zipfile.ZipFile(io.BytesIO(data))
    names = sorted(i.filename for i in zin.infolist() if i.filename.startswith("word/media/"))
    rep = dict(zip(names, replacements))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i in zin.infolist():
            z.writestr(i.filename, rep.get(i.filename, zin.read(i)))
    return out.getvalue()


def _media_raw(data):
    return {n: b for n, b in _entries(data) if n.startswith("word/media/")}


def test_tc18_filter_before_load(monkeypatch):
    png = _png(_load("SD141").resize((321, 240)))
    png = png[: len(png) // 2]
    bmp = io.BytesIO()
    Image.new("RGB", (640, 480), (255, 255, 255)).save(bmp, format="BMP")
    src = _swap_media(_make_docx([("a", _png(_load("SD141").resize((321, 240)))),
                                  ("b", bmp.getvalue()), ("c", _jpeg())]),
                      [png, bmp.getvalue(), _jpeg()])
    calls = []
    monkeypatch.setattr(docx_kew_fix, "classify_kew_screen",
                        lambda *a, **k: (calls.append(1), (None, 0.0))[1])
    out, st = fix_docx_kew_images(src)
    assert calls == []
    assert _media_raw(out) == _media_raw(src)
    assert (st.images_error, st.images_total, st.images_kew) == (0, 3, 0)


# ---------------- TC19 ----------------
def _boom(*a, **k):
    raise RuntimeError("boom")


def test_tc19_one_image_error_isolated(monkeypatch, fixture_docx):
    monkeypatch.setattr(docx_kew_fix, "fix_ct_reversal_in_sd140_pil", _boom)
    out, st = fix_docx_kew_images(fixture_docx, fix_ct=True, time_mode="clear")
    m_in, m_out = _media_raw(fixture_docx), _media_raw(out)
    x0, y0, x1, y1 = TIME_AREA_BOX
    exp = _expected_area().tobytes()
    n_same = n_cleared = 0
    for n, raw in m_in.items():
        if m_out[n] == raw:
            n_same += 1
            continue
        im = Image.open(io.BytesIO(m_out[n]))
        assert im.crop((x0, y0, x1 + 1, y1 + 1)).tobytes() == exp
        n_cleared += 1
    assert (n_same, n_cleared) == (2, 1)   # SD140 + JPEG giữ nguyên, SD141 đã xoá giờ
    # SD140 cụ thể phải giống byte gốc
    for n, raw in m_in.items():
        im = Image.open(io.BytesIO(raw))
        if im.format == "PNG" and classify_kew_screen(im)[0] == "SD140":
            assert m_out[n] == raw
    assert (st.images_error, st.ct_fixed, st.time_cleared, st.images_kew, st.images_total) == (1, 0, 1, 2, 3)
    docx.Document(io.BytesIO(out))


def test_tc19_truncated_png_load_fails():
    png = _png(_load("SD141"))
    cut = png[: len(png) // 2]
    Image.open(io.BytesIO(cut))   # header hợp lệ
    src = _swap_media(_make_docx([("a", png)]), [cut])
    out, st = fix_docx_kew_images(src, time_mode="clear")
    assert _media_raw(out) == _media_raw(src)
    assert st.images_error == 1
    assert (st.images_kew, st.ct_fixed, st.time_cleared) == (0, 0, 0)
    docx.Document(io.BytesIO(out))


# ---------------- TC20 ----------------
def test_tc20_route_reports_error(monkeypatch, client, fixture_docx):
    monkeypatch.setattr(docx_kew_fix, "fix_ct_reversal_in_sd140_pil", _boom)
    r = _post(client, fixture_docx, fix_ct="1", time="clear")
    assert r.status_code == 200
    assert r.headers["X-KEW-Images-Error"] == "1"
    assert json.loads(r.headers["X-KEW-Stats"])["images_error"] == 1
    assert "X-KEW-Images-Error" in r.headers["Access-Control-Expose-Headers"]
    docx.Document(io.BytesIO(r.data))


def test_tc20_route_normal_zero(client, fixture_docx):
    r = _post(client, fixture_docx)
    assert r.status_code == 200
    assert r.headers["X-KEW-Images-Error"] == "0"


def test_tc20_stats_dict_and_js():
    assert docx_kew_fix.DocxFixStats().to_dict()["images_error"] == 0
    js = (STATIC / "js" / "image_editor.js").read_text(encoding="utf-8")
    assert "X-KEW-Images-Error" in js


# ---------------- TC21 ----------------
def test_tc21_missing_resources_raise(tmp_path, fixture_docx):
    with pytest.raises(FileNotFoundError):
        fix_docx_kew_images(fixture_docx, fix_ct=True, static_dir=str(tmp_path))
