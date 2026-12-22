"""Nghiệm thu sửa ảnh KEW 6315: 3 font chữ số, ô trống '_', thời gian, HTTP, fix_ct."""
import io
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from modules.image import image_api
from modules.image.image_api import (
    apply_text_to_image,
    fix_ct_reversal_in_sd140_image,
    get_digit_img,
    _parse_timestamp_values,
    clear_time_area,
    TIME_AREA_BOX,
    TIME_ICONS,
)
from modules.image.kew6315_layout import SCREENS

ROOT = Path(__file__).resolve().parent.parent
KEW = ROOT / "tests" / "data" / "kew"
STATIC = ROOT / "static"
DIGITS = str(STATIC / "digits")
DIGITS_B = str(STATIC / "digits-b")
DIGITS_DEG = str(STATIC / "digits-deg")
BLANK = (182, 218, 255)

SCREEN_NAMES = ["SD140", "SD141", "SD142", "SD143", "SD144", "SD145"]

SD140_VALUES = {
    "V1": "396.3", "V2": "394.6", "V3": "394.1",
    "A1": "4", "A2": "0", "A3": "5",
    "P1": "0", "P2": "0", "P3": "0",
    "Q1": "-1", "Q2": "0", "Q3": "-1",
    "S1": "1", "S2": "0", "S3": "1",
    "PF1": "-0.079", "PF2": "0.418", "PF3": "-0.001",
    "P": "0", "freq": "50.17", "Q": "2", "S": "2", "PF": "0.055",
}
SD141_VALUES = {
    "V1": "396.3", "Vdeg1": "-0.0", "V2": "394.6", "Vdeg2": "-120.2",
    "V3": "394.1", "Vdeg3": "120.0",
    "A1": "4", "Adeg1": "-18.8", "A2": "0", "Adeg2": "-18.8",
    "A3": "5", "Adeg3": "-18.8",
    "freq": "50.17", "V_unb": "0.2", "A_unb": "100.0",
}
SD142_VALUES = {
    "V1": "396.3", "V2": "394.6", "V3": "394.1",
    "A1": "4", "A2": "0", "A3": "5",
}
SD143_VALUES = dict(SD142_VALUES)
SD144_VALUES = {
    "V1": "396.3", "V2": "394.6", "V3": "394.1",
    "THDV1": "1.33", "THDV2": "1.24", "THDV3": "1.26",
}
SD145_VALUES = {"A1": "4", "A2": "0", "A3": "5"}

ROUNDTRIP = {
    0: SD140_VALUES, 1: SD141_VALUES, 2: SD142_VALUES, 3: SD143_VALUES,
    4: SD144_VALUES, 5: SD145_VALUES,
}


def _screen(idx):
    return SCREENS[SCREEN_NAMES[idx]]


def _overlay(idx, oid):
    for o in _screen(idx)["overlays"]:
        if o["id"] == oid:
            return o
    raise KeyError(oid)


def _load(idx):
    return Image.open(KEW / f"{SCREEN_NAMES[idx]}.bmp").convert("RGB")


def _diff_count(a, b):
    assert a.size == b.size
    pa, pb = a.load(), b.load()
    n = 0
    for yy in range(a.height):
        for xx in range(a.width):
            r1, g1, b1 = pa[xx, yy]
            r2, g2, b2 = pb[xx, yy]
            if abs(r1 - r2) + abs(g1 - g2) + abs(b1 - b2) > 60:
                n += 1
    return n


def _render(idx, oid, text):
    img = _load(idx)
    draw = ImageDraw.Draw(img)
    apply_text_to_image(img, draw, _overlay(idx, oid), text, DIGITS)
    return img


def _crop_equal(a, b, x0, x1, y0, y1):
    """Hai ảnh giống hệt nhau trong [x0..x1]x[y0..y1] (bao gồm hai đầu)."""
    pa, pb = a.load(), b.load()
    return all(pa[x, y] == pb[x, y] for x in range(x0, x1 + 1) for y in range(y0, y1 + 1))


def _changed_pixels(a, b):
    pa, pb = a.load(), b.load()
    return {(x, y) for y in range(a.height) for x in range(a.width) if pa[x, y] != pb[x, y]}


@pytest.fixture(scope="module")
def client():
    from app import app
    app.config["TESTING"] = True
    return app.test_client()


def _post_process(client, idx, params, raw_params=None):
    data = {
        "file": (io.BytesIO((KEW / f"{SCREEN_NAMES[idx]}.bmp").read_bytes()), "x.bmp"),
        "screenIdx": str(idx),
        "parameters": raw_params if raw_params is not None else json.dumps(params),
    }
    return client.post("/api/image/process", data=data, content_type="multipart/form-data")


def _post_ts(client, fields, with_file=True, idx=0):
    data = dict(fields)
    if with_file:
        data["file"] = (io.BytesIO((KEW / f"{SCREEN_NAMES[idx]}.bmp").read_bytes()), "x.bmp")
    return client.post("/api/image/apply-timestamp", data=data, content_type="multipart/form-data")


# ── TC1 ───────────────────────────────────────────────────────────────────────
_TC1 = [(idx, oid, val) for idx, vals in ROUNDTRIP.items() for oid, val in vals.items()]


@pytest.mark.parametrize("idx,oid,val", _TC1, ids=[f"{SCREEN_NAMES[i]}-{o}" for i, o, _ in _TC1])
def test_tc1_roundtrip_per_cell(idx, oid, val):
    out = _render(idx, oid, val)
    assert _diff_count(out, _load(idx)) == 0


# ── TC2 ───────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("idx", sorted(ROUNDTRIP))
def test_tc2_http_roundtrip(client, idx):
    resp = _post_process(client, idx, ROUNDTRIP[idx])
    assert resp.status_code == 200
    assert resp.mimetype == "image/bmp"
    out = Image.open(io.BytesIO(resp.data)).convert("RGB")
    assert out.size == (320, 240)
    assert _diff_count(out, _load(idx)) == 0


def test_tc2_http_sd140_alias_f(client):
    params = dict(SD140_VALUES)
    params["f"] = params.pop("freq")
    resp = _post_process(client, 0, params)
    assert resp.status_code == 200
    out = Image.open(io.BytesIO(resp.data)).convert("RGB")
    assert _diff_count(out, _load(0)) == 0


# ── TC3 ───────────────────────────────────────────────────────────────────────
def test_tc3_timestamp_roundtrip(client):
    resp = _post_ts(client, {"timestamp": "19/05/2026 16:20:53"})
    assert resp.status_code == 200
    out = Image.open(io.BytesIO(resp.data)).convert("RGB")
    assert out.size == (320, 240)
    assert _diff_count(out, _load(0)) == 0


# ── TC4 ───────────────────────────────────────────────────────────────────────
def test_tc4_layout_sd140():
    ovs = {o["id"]: o for o in _screen(0)["overlays"]}
    assert all(o.get("font", "a") == "a" for o in ovs.values())
    assert ovs["P"]["w_clear"] == 63 and ovs["PF"]["w_clear"] == 63
    for k in ("PF1", "PF2", "PF3"):
        assert ovs[k]["w_clear"] == 55
    assert (ovs["V1"]["x"], ovs["V1"]["y"]) == (94, 54)
    assert ovs["freq"]["alias"] == "f"
    assert len(ovs) == 24


def test_tc4_layout_sd141():
    ovs = {o["id"]: o for o in _screen(1)["overlays"]}
    for k in ("Vdeg1", "Vdeg2", "Vdeg3", "Adeg1", "Adeg2", "Adeg3"):
        assert ovs[k]["font"] == "deg" and ovs[k]["w_clear"] == 42
    for k, o in ovs.items():
        if "deg" not in k:
            assert o["font"] == "b", k
    assert (ovs["Vdeg2"]["x"], ovs["Vdeg2"]["y"]) == (121, 52)
    assert ovs["freq"]["alias"] == "f"
    assert ovs["V_unb"]["alias"] == "V%"
    assert ovs["A_unb"]["alias"] == "A%"


@pytest.mark.parametrize("idx", [2, 3, 4, 5])
def test_tc4_layout_font_b(idx):
    assert _screen(idx)["overlays"]
    assert all(o.get("font") == "b" for o in _screen(idx)["overlays"])


def test_tc4_layout_positions_sd145():
    ovs = {o["id"]: o for o in _screen(5)["overlays"]}
    assert (ovs["THDA3"]["x"], ovs["THDA3"]["y"]) == (196, 63)


# ── TC5 ───────────────────────────────────────────────────────────────────────
_NAMES = [f"{c}{col}.bmp" for c in list("0123456789") + ["dot", "minus"] for col in "wg"]


@pytest.mark.parametrize("folder,size", [("digits", (9, 15)), ("digits-b", (9, 15)), ("digits-deg", (7, 12)),
                                         ("digits-b-dim", (9, 15))])
def test_tc5_font_resources(folder, size):
    d = STATIC / folder
    assert len(_NAMES) == 24
    for name in _NAMES:
        p = d / name
        assert p.is_file(), p
        with Image.open(p) as im:
            assert im.size == size, f"{p} {im.size}"
        asset = ROOT / ".bangiao" / "assets" / folder / name
        if asset.is_file():
            assert asset.read_bytes() == p.read_bytes(), name


def test_tc5_digits_ocr_untouched():
    if shutil.which("git") is None:
        pytest.skip("không có git")
    out = subprocess.run(
        ["git", "status", "--porcelain", "--", "static/digits-ocr"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert out.returncode == 0
    assert out.stdout.strip() == ""


# ── TC6 ───────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("order", [(DIGITS, DIGITS_B), (DIGITS_B, DIGITS)])
def test_tc6_cache_per_font(order):
    imgs = [get_digit_img("3", "w", d) for d in order]
    assert all(i is not None for i in imgs)
    assert imgs[0].tobytes() != imgs[1].tobytes()
    # gọi lại sau khi cả hai đã vào cache vẫn không bị lẫn
    again = [get_digit_img("3", "w", d) for d in order]
    assert again[0].tobytes() == imgs[0].tobytes()
    assert again[1].tobytes() == imgs[1].tobytes()


# ── TC7 ───────────────────────────────────────────────────────────────────────
def test_tc7_blank_whole_cell_sd140_v1():
    orig = _load(0)
    out = _render(0, "V1", "_")
    x, y = 94, 54
    bg = orig.getpixel((x - 49, y))
    po = out.load()
    for yy in range(y - 14, y + 1):
        for xx in range(x - 49, x + 1):
            assert po[xx, yy] == bg, (xx, yy)
    changed = _changed_pixels(orig, out)
    assert all(x - 49 <= cx <= x and y - 14 <= cy <= y for cx, cy in changed)


def test_tc7_blank_whole_cell_sd141_vdeg2():
    orig = _load(1)
    out = _render(1, "Vdeg2", "___")
    x, y = 121, 52
    bg = orig.getpixel((x - 41, y))
    po = out.load()
    for yy in range(y - 11, y + 1):
        for xx in range(x - 41, x + 1):
            assert po[xx, yy] == bg, (xx, yy)
    # hàng trên vùng xoá và cột nhãn "v" không đổi
    assert _crop_equal(orig, out, 0, 319, y - 14, y - 12)
    assert _crop_equal(orig, out, x - 44, x - 42, y - 14, y)
    changed = _changed_pixels(orig, out)
    assert all(x - 41 <= cx <= x and y - 11 <= cy <= y for cx, cy in changed)


# ── TC8 ───────────────────────────────────────────────────────────────────────
def _glyph_matches(out, name, x, y, k):
    g = Image.open(STATIC / "digits" / name).convert("RGB")
    left = x - 9 * k - 7
    top = y - 14
    for j in range(15):
        for i in range(9):
            if out.getpixel((left + i, top + j)) != g.getpixel((i, j)):
                return False
    return True


@pytest.mark.parametrize("text", ["39_.1", "39 .1"])
def test_tc8_blank_in_middle(text):
    orig = _load(0)
    out = _render(0, "V1", text)
    x, y = 94, 54
    bg = orig.getpixel((x - 49, y))
    po = out.load()
    for yy in range(y - 14, y + 1):
        for xx in range(x - 25, x - 16):
            assert po[xx, yy] == bg, (xx, yy)
    assert _glyph_matches(out, "1w.bmp", x, y, 0)
    assert _glyph_matches(out, "dotw.bmp", x, y, 1)
    assert _glyph_matches(out, "9w.bmp", x, y, 3)
    assert _glyph_matches(out, "3w.bmp", x, y, 4)


def test_tc8_space_equals_underscore():
    a = _render(0, "V1", "39_.1")
    b = _render(0, "V1", "39 .1")
    assert a.tobytes() == b.tobytes()


# ── TC9 ───────────────────────────────────────────────────────────────────────
def _glyph_b_at(out, name, left, y):
    g = Image.open(STATIC / "digits-b" / name).convert("RGB")
    top = y - 14
    for j in range(15):
        for i in range(9):
            if out.getpixel((left + i, top + j)) != g.getpixel((i, j)):
                return False
    return True


def test_tc9_anchor_len4():
    out = _render(4, "THDV1", "1.33")
    assert _glyph_b_at(out, "3g.bmp", 76 - 1 - 7, 63)


def test_tc9_anchor_len6():
    out = _render(4, "THDV1", "12.345")
    assert _glyph_b_at(out, "5g.bmp", 76 + 1 - 7, 63)


def test_tc9_anchor_len5_unchanged():
    out = _render(4, "THDV1", "12.34")
    assert _glyph_b_at(out, "4g.bmp", 76 - 7, 63)


# ── TC10 ──────────────────────────────────────────────────────────────────────
def test_tc10_label_not_cleared_vdeg():
    orig = _load(1)
    out = _render(1, "Vdeg2", "-120.2")
    assert _crop_equal(orig, out, 77, 79, 52 - 14, 52)


@pytest.mark.parametrize("oid,y", [("P", 153), ("PF", 201)])
def test_tc10_label_not_cleared_sd140(oid, y):
    orig = _load(0)
    out = _render(0, oid, "123")
    assert _crop_equal(orig, out, 30, 31, y - 14, y)


# ── TC11 ──────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("form,key,expected", [
    ({"dd": "_"}, "dd", "__"),
    ({"yyyy": "2_"}, "yyyy", "__2_"),
    ({"dd": "5"}, "dd", "05"),
    ({"dd": "__"}, "dd", "__"),
    ({"dd": ""}, "dd", ""),
    ({"dd": "nan"}, "dd", ""),
])
def test_tc11_parse_fields(form, key, expected):
    assert _parse_timestamp_values(form)[key] == expected


def test_tc11_parse_timestamp_string():
    r = _parse_timestamp_values({"timestamp": "__/05/2026 16:20:53"})
    assert r == {"dd": "__", "mo": "05", "yyyy": "2026", "hh": "16", "mi": "20", "ss": "53"}


# ── TC12 ──────────────────────────────────────────────────────────────────────
def test_tc12_time_blank_dd(client):
    resp = _post_ts(client, {"dd": "__"})
    assert resp.status_code == 200
    out = Image.open(io.BytesIO(resp.data)).convert("RGB")
    orig = _load(0)
    po = out.load()
    for yy in range(1, 10):
        for xx in range(258, 270):
            assert po[xx, yy] == BLANK, (xx, yy)
    changed = _changed_pixels(orig, out)
    assert all(258 <= cx <= 269 and 1 <= cy <= 9 for cx, cy in changed)


def test_tc12_time_blank_ss_partial(client):
    resp = _post_ts(client, {"ss": "5_"})
    assert resp.status_code == 200
    out = Image.open(io.BytesIO(resp.data)).convert("RGB")
    orig = _load(0)
    po = out.load()
    for yy in range(11, 20):
        for xx in range(306, 312):
            assert po[xx, yy] == BLANK, (xx, yy)
    # ô 300..305 khớp chữ số 5.png dán lên ảnh gốc
    glyph = Image.open(STATIC / "time-digits" / "5.png").convert("RGBA")
    expected = orig.convert("RGBA")
    expected.paste(glyph, (300, 11), glyph.split()[3])
    expected = expected.convert("RGB")
    assert _crop_equal(out, expected, 300, 305, 11, 19)
    # ngoài hai ô, không đổi
    changed = _changed_pixels(orig, out)
    assert all(300 <= cx <= 311 and 11 <= cy <= 19 for cx, cy in changed)


# ── TC13 ──────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("fields", [
    {"timestamp": "abc"}, {"dd": "1a"}, {"yyyy": "20265"},
])
def test_tc13_timestamp_rejected(client, fields):
    resp = _post_ts(client, fields)
    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_tc13_timestamp_missing_file(client):
    assert _post_ts(client, {"timestamp": "19/05/2026 16:20:53"}, with_file=False).status_code == 400


def test_tc13_process_missing_file(client):
    resp = client.post("/api/image/process", data={"screenIdx": "0", "parameters": "{}"},
                       content_type="multipart/form-data")
    assert resp.status_code == 400


def test_tc13_process_bad_json(client):
    assert _post_process(client, 0, None, raw_params="not json").status_code == 400


def test_tc13_process_garbage_value_ok(client):
    resp = _post_process(client, 0, {"V1": "abc"})
    assert resp.status_code == 200


# ── TC14 ──────────────────────────────────────────────────────────────────────
def test_tc14_fix_ct_compat(tmp_path):
    dst = tmp_path / "SD140.bmp"
    shutil.copyfile(KEW / "SD140.bmp", dst)
    res = fix_ct_reversal_in_sd140_image(str(dst))
    assert isinstance(res, bool)
    out = Image.open(dst).convert("RGB")
    assert out.size == (320, 240)
    orig = _load(0)
    covered = set()
    for o in _screen(0)["overlays"]:
        if o["id"] in {"P1", "P2", "P3", "P", "Q1", "Q2", "Q3", "Q", "PF1", "PF2", "PF3", "PF"}:
            wc = o.get("w_clear", 50)
            for yy in range(o["y"] - 14, o["y"] + 1):
                for xx in range(o["x"] - wc + 1, o["x"] + 2):
                    covered.add((xx, yy))
    changed = _changed_pixels(orig, out)
    assert not (changed - covered)


def test_tc14_import_organize_field_zip():
    import modules.kew.organize_field_zip  # noqa: F401


# ── Xoá thời gian (checkbox) ──────────────────────────────────────────────────
_ALL_CELLS = (
    [(x, y, 12) for x, y in ((258, 1), (276, 1))] + [(294, 1, 24)]
    + [(x, 11, 12) for x in (264, 282, 300)]
)


def test_clear_tc6_all_blank_digits_only(client):
    resp = _post_ts(client, {"timestamp": "__/__/____ __:__:__"})
    assert resp.status_code == 200
    out = Image.open(io.BytesIO(resp.data)).convert("RGB")
    orig = _load(0)
    po = out.load()
    cells = [(258, 269, 1, 9), (276, 287, 1, 9), (294, 317, 1, 9),
             (264, 275, 11, 19), (282, 293, 11, 19), (300, 311, 11, 19)]
    for x0, x1, y0, y1 in cells:
        for yy in range(y0, y1 + 1):
            for xx in range(x0, x1 + 1):
                assert po[xx, yy] == BLANK, (xx, yy)
    changed = _changed_pixels(orig, out)
    assert all(any(x0 <= cx <= x1 and y0 <= cy <= y1 for x0, x1, y0, y1 in cells)
               for cx, cy in changed)
    # dấu phân cách giữ nguyên
    assert _crop_equal(out, orig, 270, 275, 1, 9)
    assert _crop_equal(out, orig, 276, 281, 11, 19)
    assert _crop_equal(out, orig, 294, 299, 11, 19)


def test_clear_tc7_parse_all_blank():
    assert _parse_timestamp_values({"timestamp": "__/__/____ __:__:__"}) == {
        "dd": "__", "mo": "__", "yyyy": "____", "hh": "__", "mi": "__", "ss": "__"}


@pytest.mark.parametrize("fields", [
    {"timestamp": "abc"}, {"dd": "1a"}, {"yyyy": "20265"},
    {"timestamp": "__/__/_____ __:__:__"},
])
def test_clear_tc8_still_rejected(client, fields):
    assert _post_ts(client, fields).status_code == 400


# ── Xoá thời gian + icon Wi-Fi/Bluetooth ──────────────────────────────────────
ICONS = STATIC / "time-icons"
ICON_BLUE = (36, 72, 170)


def _count_color(img, box, color):
    x0, y0, x1, y1 = box
    px = img.load()
    return sum(1 for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) if px[x, y] == color)


def _expected_area():
    canvas = Image.new("RGB", (64, 20), BLANK)
    for name, rel in (("wifi.png", (9, 3)), ("bluetooth.png", (36, 2))):
        ic = Image.open(ICONS / name).convert("RGBA")
        canvas.paste(ic.convert("RGB"), rel, ic.split()[3])
    return canvas


def _clear_via_http(client, fields):
    resp = _post_ts(client, fields)
    assert resp.status_code == 200
    return resp, Image.open(io.BytesIO(resp.data)).convert("RGB")


def test_clear_new_tc1_icon_files():
    for name, size in (("wifi.png", (18, 15)), ("bluetooth.png", (12, 16))):
        ic = Image.open(ICONS / name)
        assert ic.mode == "RGBA" and ic.size == size
        px = ic.load()
        n = sum(1 for y in range(ic.height) for x in range(ic.width) if px[x, y] == ICON_BLUE + (255,))
        assert n >= 10, name


@pytest.mark.parametrize("idx", range(6), ids=SCREEN_NAMES)
def test_clear_new_tc2_area_identical(idx):
    img = _load(idx)
    clear_time_area(img, str(ICONS))
    x0, y0, x1, y1 = TIME_AREA_BOX
    assert img.crop((x0, y0, x1 + 1, y1 + 1)).tobytes() == _expected_area().tobytes()


def test_clear_new_tc3_meaningful_sd140():
    orig = _load(0)
    assert _count_color(orig, TIME_AREA_BOX, BLANK) < 64 * 20
    px = orig.load()
    non_blank = sum(1 for y in range(20) for x in range(256, 320) if px[x, y] != BLANK)
    assert non_blank >= 20
    assert any(px[x, y] != BLANK for x in range(270, 276) for y in range(1, 10))


@pytest.mark.parametrize("idx", range(6), ids=SCREEN_NAMES)
def test_clear_new_tc4_outside_unchanged(idx):
    orig = _load(idx)
    out = _load(idx)
    clear_time_area(out, str(ICONS))
    x0, y0, x1, y1 = TIME_AREA_BOX
    changed = _changed_pixels(orig, out)
    assert all(x0 <= x <= x1 and y0 <= y <= y1 for x, y in changed)
    assert _crop_equal(orig, out, 0, orig.width - 1, 20, orig.height - 1)
    assert _crop_equal(orig, out, 233, 253, 0, 19)
    assert _crop_equal(orig, out, 0, 255, 0, 19)


@pytest.mark.parametrize("idx", range(6), ids=SCREEN_NAMES)
def test_clear_new_tc5_icon_boxes(idx):
    out = _load(idx)
    clear_time_area(out, str(ICONS))
    assert _count_color(out, (265, 3, 282, 17), ICON_BLUE) >= 10
    assert _count_color(out, (292, 2, 303, 17), ICON_BLUE) >= 10
    assert [pos for _, pos in TIME_ICONS] == [(265, 3), (292, 2)]


def test_clear_new_tc6_rgb_rgba_and_identity():
    a = _load(0)
    ret = clear_time_area(a, str(ICONS))
    assert ret is a
    b = _load(0).convert("RGBA")
    ret_b = clear_time_area(b, str(ICONS))
    assert ret_b is b
    assert b.mode == "RGBA"
    assert b.convert("RGB").tobytes() == a.tobytes()


def test_clear_new_tc7_http_clear(client):
    resp, out = _clear_via_http(client, {"clear": "1"})
    assert resp.mimetype == "image/bmp"
    exp = _load(0)
    clear_time_area(exp, str(ICONS))
    assert out.tobytes() == exp.tobytes()


@pytest.mark.parametrize("fields", [
    {"clear": "1", "timestamp": "abc"},
    {"clear": "true"},
    {"clear": "on", "timestamp": "abc"},
    {"clear": "YES"},
])
def test_clear_new_tc8_timestamp_ignored(client, fields):
    _, out = _clear_via_http(client, fields)
    exp = _load(0)
    clear_time_area(exp, str(ICONS))
    assert out.tobytes() == exp.tobytes()


def test_clear_new_tc9_clear0_old_behaviour(client):
    _, out = _clear_via_http(client, {"clear": "0", "timestamp": "__/__/____ __:__:__"})
    orig = _load(0)
    assert _crop_equal(out, orig, 270, 275, 1, 9)
    assert _count_color(out, (265, 3, 282, 17), ICON_BLUE) == 0


def test_clear_new_tc10_no_file(client):
    assert _post_ts(client, {"clear": "1"}, with_file=False).status_code == 400


def test_clear_new_tc11_missing_icons_dir(client, monkeypatch, tmp_path):
    monkeypatch.setattr(image_api, "_time_icons_dir", lambda: str(tmp_path / "khong-co" / "time-icons"))
    resp = _post_ts(client, {"clear": "1"})
    assert resp.status_code == 500
    assert "time-icons" in resp.get_json()["error"]


def test_clear_new_tc12_missing_icon_file(tmp_path):
    shutil.copy(ICONS / "wifi.png", tmp_path / "wifi.png")
    img = _load(0)
    before = img.copy()
    with pytest.raises(FileNotFoundError):
        clear_time_area(img, str(tmp_path))
    assert img.tobytes() == before.tobytes()


# ── Chữ số xám ở hàng mờ (SD142 / SD143) ──────────────────────────────────────
DIM = STATIC / "digits-b-dim"
GRAY = (182, 182, 170)
BTN_V, BTN_A = (275, 108), (275, 128)
BLUE = (0, 0, 255)
COLS = (76, 136, 196)
ROW = {"V": (47, "w"), "A": (63, "g")}
DIM_ROW = {2: "A", 3: "V"}                    # SD142: hàng A xám; SD143: hàng V xám
NEW_TEXTS = ("012.3", "456.7", "-89.0")       # đủ 0-9, '.', '-'


def _other(row):
    return "A" if row == "V" else "V"


def _ids(row):
    return [f"{row}{i}" for i in (1, 2, 3)]


def _apply(img, idx, params):
    draw = ImageDraw.Draw(img)
    for oid, text in params.items():
        apply_text_to_image(img, draw, _overlay(idx, oid), text, DIGITS)
    return img


def _expected_paste(img, folder, row, x, text):
    """Dán tay glyph theo neo len5 (độc lập với code đang kiểm tra), trên nền đã xoá."""
    y, colour = ROW[row]
    bg = img.getpixel((x - 49, y))
    ImageDraw.Draw(img).rectangle([x - 49, y - 14, x, y], fill=bg)
    x_eff = x + len(text) - 5
    for k, ch in enumerate(reversed(text)):
        name = {".": "dot", "-": "minus"}.get(ch, ch)
        with Image.open(folder / f"{name}{colour}.bmp") as g:
            img.paste(g.convert("RGB"), (x_eff - 9 * k - 7, y - 14))
    return img


def _cell_pixels(img, row, x):
    y = ROW[row][0]
    return [img.getpixel((xx, yy))[:3] for yy in range(y - 14, y + 1) for xx in range(x - 49, x + 1)]


def _has_black(pixels):
    return any(max(p) < 128 for p in pixels)


@pytest.mark.parametrize("idx", [2, 3], ids=["SD142", "SD143"])
@pytest.mark.parametrize("oid", list(SD142_VALUES))
def test_dim_tc1_cell_exact(idx, oid):
    out = _apply(_load(idx), idx, {oid: SD142_VALUES[oid]})
    assert _changed_pixels(_load(idx), out) == set()


@pytest.mark.parametrize("idx", [2, 3], ids=["SD142", "SD143"])
def test_dim_tc1_http_exact(client, idx):
    resp = _post_process(client, idx, SD142_VALUES)
    assert resp.status_code == 200
    out = Image.open(io.BytesIO(resp.data)).convert("RGB")
    assert _changed_pixels(_load(idx), out) == set()


@pytest.mark.parametrize("idx", [2, 3], ids=["SD142", "SD143"])
def test_dim_tc2_new_values_gray(client, idx):
    dim = DIM_ROW[idx]
    lit = _other(dim)
    params = dict(zip(_ids(dim), NEW_TEXTS))
    params.update(zip(_ids(lit), NEW_TEXTS))
    resp = _post_process(client, idx, params)
    assert resp.status_code == 200
    out = Image.open(io.BytesIO(resp.data)).convert("RGB")
    exp = _load(idx)
    for x, text in zip(COLS, NEW_TEXTS):
        _expected_paste(exp, DIM, dim, x, text)
        _expected_paste(exp, STATIC / "digits-b", lit, x, text)
    for x in COLS:
        cell = _cell_pixels(out, dim, x)
        assert not _has_black(cell)
        assert GRAY in cell
        assert _has_black(_cell_pixels(out, lit, x))
    assert _changed_pixels(exp, out) == set()


@pytest.mark.parametrize("photo,screen_idx", [(3, 2), (2, 3)], ids=["SD143-as-2", "SD142-as-3"])
def test_dim_tc3_wrong_screen_order(client, photo, screen_idx):
    dim = DIM_ROW[photo]
    data = {
        "file": (io.BytesIO((KEW / f"{SCREEN_NAMES[photo]}.bmp").read_bytes()), "x.bmp"),
        "screenIdx": str(screen_idx),
        "parameters": json.dumps(dict(zip(_ids(dim), NEW_TEXTS))),
    }
    resp = client.post("/api/image/process", data=data, content_type="multipart/form-data")
    assert resp.status_code == 200
    out = Image.open(io.BytesIO(resp.data)).convert("RGB")
    exp = _load(photo)
    for x, text in zip(COLS, NEW_TEXTS):
        _expected_paste(exp, DIM, dim, x, text)
    assert _changed_pixels(exp, out) == set()


@pytest.mark.parametrize("idx", [2, 3], ids=["SD142", "SD143"])
def test_dim_tc4_repair_black_digits(idx):
    dim = DIM_ROW[idx]
    img = _load(idx)
    for oid, x in zip(_ids(dim), COLS):
        _expected_paste(img, STATIC / "digits-b", dim, x, SD142_VALUES[oid])
    assert all(_has_black(_cell_pixels(img, dim, x)) for x in COLS)
    _apply(img, idx, {oid: SD142_VALUES[oid] for oid in _ids(dim)})
    assert _changed_pixels(_load(idx), img) == set()


def _assert_both_rows_black(img, idx):
    exp = img.copy()
    params = {}
    for row in ("V", "A"):
        for oid, x, text in zip(_ids(row), COLS, NEW_TEXTS):
            _expected_paste(exp, STATIC / "digits-b", row, x, text)
            params[oid] = text
    _apply(img, idx, params)
    assert _changed_pixels(exp, img) == set()


@pytest.mark.parametrize("idx", [2, 3], ids=["SD142", "SD143"])
@pytest.mark.parametrize("colour", [(255, 255, 255), (0, 0, 254), (1, 0, 255)])
def test_dim_tc5_no_button_selected_is_black(idx, colour):
    img = _load(idx)
    img.putpixel(BTN_V, colour)
    img.putpixel(BTN_A, colour)
    _assert_both_rows_black(img, idx)


@pytest.mark.parametrize("idx", [2, 3], ids=["SD142", "SD143"])
@pytest.mark.parametrize("size", [(640, 480), (260, 100), (321, 240), (319, 240), (320, 241), (320, 239)])
def test_dim_tc6_other_sizes_are_black(idx, size):
    img = Image.new("RGB", size, (255, 255, 255))
    img.paste(_load(idx), (0, 0))
    for px in (BTN_V, BTN_A):
        if px[0] < size[0] and px[1] < size[1]:
            img.putpixel(px, BLUE)
    _assert_both_rows_black(img, idx)


@pytest.mark.parametrize("idx", [2, 3], ids=["SD142", "SD143"])
def test_dim_tc6_rgba_still_gray(idx):
    dim = DIM_ROW[idx]
    img = _load(idx).convert("RGBA")
    _apply(img, idx, dict(zip(_ids(dim), NEW_TEXTS)))
    assert all(not _has_black(_cell_pixels(img, dim, x)) for x in COLS)


def test_dim_tc7_glyph_set():
    assert sorted(p.name for p in DIM.iterdir()) == sorted(_NAMES)
    for name in _NAMES:
        with Image.open(DIM / name) as im:
            assert im.size == (9, 15), name
            rgb = im.convert("RGB")
            assert not _has_black([rgb.getpixel((x, y)) for y in range(15) for x in range(9)]), name


def test_dim_tc8_only_sd142_sd143_have_dim_when():
    for name, screen in SCREENS.items():
        for o in screen["overlays"]:
            if name in ("SD142", "SD143"):
                assert o["dim_when"] == ("A" if o["id"].startswith("V") else "V"), (name, o["id"])
            else:
                assert "dim_when" not in o, (name, o["id"])


@pytest.mark.parametrize("button", [BTN_V, BTN_A], ids=["btnV", "btnA"])
@pytest.mark.parametrize("idx", [0, 1, 4, 5], ids=["SD140", "SD141", "SD144", "SD145"])
def test_dim_tc8_other_screens_unaffected(idx, button):
    plain, marked = _load(idx), _load(idx)
    plain.putpixel(button, (255, 255, 255))
    marked.putpixel(button, BLUE)
    params = {o["id"]: "12.3" for o in _screen(idx)["overlays"]}
    _apply(plain, idx, params)
    _apply(marked, idx, params)
    assert _changed_pixels(plain, marked) <= {button}
