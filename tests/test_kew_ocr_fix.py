"""Nghiệm thu các sửa OCR KEW6315: tách dấu chấm, THD >= 100%, chọn ảnh theo màn, cặp màn dễ nhầm.

Ảnh tổng hợp từ ``static/kew-screens`` + ``apply_text_to_image``, không dùng ảnh thật.
"""
import hashlib
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from modules.compress.rust_backend import ImgcoreMissingError, OCR_UNAVAILABLE_MSG
from modules.image import kew_screen_classifier as clf
from modules.image import ocr_kew as o
from modules.image.image_api import apply_text_to_image
from modules.image.kew6315_layout import SCREENS
from tests import test_ocr_rust

ROOT = Path(__file__).resolve().parents[1]
DIGITS = str(ROOT / "static" / "digits")
SCREEN_DIR = ROOT / "static" / "kew-screens"

needs_rust = pytest.mark.skipif(
    not hasattr(o._core, "scan_digits"), reason="chưa cài plt_imgcore >= 0.3.0 (scan_digits)")

CELLS = {(sid, ov["id"]): ov
         for sid, ids, _ in o.FIELD_SCREEN_MAP.values()
         for ov in SCREENS[sid]["overlays"] if ov["id"] in ids}
THD = {k: v for k, v in CELLS.items() if k[0] in ("SD144", "SD145")}


def _template(sid):
    with Image.open(SCREEN_DIR / f"{sid}.bmp") as im:
        return im.convert("RGB")


def _draw(img, ov, text):
    apply_text_to_image(img, ImageDraw.Draw(img), ov, text, DIGITS)


def _gray(img):
    return np.array(img.convert("L"), dtype=np.float32)


def _plain(ov):
    bg = (255, 255, 255) if ov.get("bg", "w") == "w" else (200, 255, 200)
    return Image.new("RGB", (320, 240), bg)


def _wrong(cells, text):
    """Các ô đọc sai `text`, trên cả nền trơn lẫn ảnh màn mẫu."""
    bad = []
    for (sid, ov_id), ov in cells.items():
        for bg, img in (("tron", _plain(ov)), ("mau", _template(sid))):
            _draw(img, ov, text)
            got = o.extract_overlay_text(_gray(img), ov)
            if got != text:
                bad.append((sid, ov_id, bg, got))
    return bad


# ── TC1, TC2 (lỗi A) ─────────────────────────────────────────────────────────
@needs_rust
@pytest.mark.parametrize("text", ["48", "427", "470", "44", "343", "43.44", "3.4", "34.3"])
def test_tc1_chu_so_3_4_doc_du(text):
    assert _wrong(CELLS, text) == []


@needs_rust
@pytest.mark.parametrize("text", ["-12.5", "-43.4", "0", "4.7"])
def test_tc2_so_am_va_so_ngan(text):
    assert _wrong(CELLS, text) == []


@pytest.mark.parametrize("text", ["0", "48", "427", "111", "-7"])
def test_tc2_so_nguyen_khong_co_dau_cham(text):
    for ov in CELLS.values():
        img = _plain(ov)
        _draw(img, ov, text)
        x, y = ov["x"], ov["y"]
        assert o._find_dot(_gray(img)[y - 14:y + 1, x - 49:x + 1]) is None


@pytest.mark.parametrize("width,row,found", [(5, 10, True), (6, 10, False), (5, 9, False)],
                         ids=["dung_nguong", "rong_hon_1", "cao_hon_1"])
def test_tc2_nguong_dau_cham(width, row, found):
    roi = np.full((15, 30), 255, np.float32)
    roi[row:, 10:10 + width] = 0
    assert o._find_dot(roi) == ((10, 10 + width) if found else None)


@needs_rust
@pytest.mark.parametrize("level", [255, 200, 150])
def test_tc2_roi_chi_co_nen(level):
    ov = CELLS[("SD140", "P")]
    assert o.extract_overlay_text(np.full((240, 320), level, np.float32), ov) is None


# ── TC3 ──────────────────────────────────────────────────────────────────────
def test_tc3_golden_khong_doi():
    digest = hashlib.sha256(repr(test_ocr_rust.GOLDEN).encode()).hexdigest()
    assert len(test_ocr_rust.GOLDEN) == 162
    assert digest == "b08856d835629ca39052ffed580d56cd221d7a82e2802d58bf0d69e3380b28e3"


# ── TC4, TC5 (lỗi B) ─────────────────────────────────────────────────────────
@needs_rust
@pytest.mark.parametrize("text", ["100.00", "244.33", "999.99", "99.99", "2.5", "43.44"])
def test_tc4_thd(text):
    assert len(THD) == 6
    assert _wrong(THD, text) == []


def test_tc5_khoa_ocr_chi_o_6_o_thd():
    with_keys = {}
    for sid, screen in SCREENS.items():
        for ov in screen["overlays"]:
            if "ocr_dx" in ov or "ocr_w" in ov:
                with_keys[(sid, ov["id"])] = ov
    assert set(with_keys) == set(THD)
    for (_, ov_id), ov in with_keys.items():
        assert (ov["ocr_dx"], ov["ocr_w"]) == (2, 55)
        assert ov["x"] == (76, 136, 196)[int(ov_id[-1]) - 1]
        assert "w_clear" not in ov


# ── Bộ ảnh cho lỗi C ─────────────────────────────────────────────────────────
VALUES = {
    "SD140": {"P": "427", "PF": "0.94", "A1": "43", "A2": "48", "A3": "44",
              "V1": "397", "V2": "401", "V3": "404"},
    "SD141": {"V_unb": "0.4", "A_unb": "3.4"},
    "SD142": {},
    "SD143": {},
    "SD144": {"THDV1": "2.3", "THDV2": "3.4", "THDV3": "2.8"},
    "SD145": {"THDA1": "34.3", "THDA2": "100.00", "THDA3": "43.4"},
}
EXPECTED = {"p": 427.0, "cos_phi": 0.94, "i_max": 48.0, "u_min": 397.0, "u_max": 404.0,
            "delta_u": 0.4, "delta_i": 3.4, "thd": 3.4, "tdd": 100.0}
NEW_WARNINGS = ("Thứ tự ảnh", "ảnh màn")
STD = ["SD140", "SD141", "SD142", "SD143", "SD144", "SD145"]
ALT = ("SD140", {**VALUES["SD140"], "P": "343"})  # ảnh SD140 thứ hai, số khác


def _screen(sid, values=None):
    img = _template(sid)
    values = VALUES[sid] if values is None else values
    for ov in SCREENS[sid]["overlays"]:
        if ov["id"] in values:
            _draw(img, ov, values[ov["id"]])
    return img


def _device(tmp_path, spec, start=100):
    """spec: 'SD14x' | (sid, values) | ảnh PIL. Trả (bmp_indices, bmp_map)."""
    bmp_map = {}
    for i, item in enumerate(spec):
        if isinstance(item, str):
            img = _screen(item)
        elif isinstance(item, tuple):
            img = _screen(*item)
        else:
            img = item
        path = tmp_path / f"PS-SD{start + i:03d}.BMP"
        img.save(path, format="BMP")
        bmp_map[start + i] = str(path)
    return list(bmp_map), bmp_map


def _new(warnings):
    return [w for w in warnings if any(k in w for k in NEW_WARNINGS)]


# ── TC6..TC9 ─────────────────────────────────────────────────────────────────
@needs_rust
def test_tc6_day_chuan(tmp_path):
    result, warnings = o.read_device_ocr(*_device(tmp_path, STD))
    assert result == EXPECTED
    assert warnings == []


@needs_rust
@pytest.mark.parametrize("spec,used,p", [
    ([ALT, "SD140"] + STD[1:], "PS-SD101.BMP", 427.0),
    (STD + [ALT], "PS-SD100.BMP", 427.0),
    (STD + [Image.new("RGB", (320, 240), (90, 90, 90)), ALT], "PS-SD100.BMP", 427.0),
], ids=["thua_dau", "thua_cuoi", "trend_roi_140"])
def test_tc7_hai_anh_sd140(tmp_path, spec, used, p):
    result, warnings = o.read_device_ocr(*_device(tmp_path, spec))
    assert result == EXPECTED and result["p"] == p
    dup = [w for w in warnings if w.startswith("Có 2 ảnh màn SD140")]
    assert len(dup) == 1 and dup[0].endswith(f"dùng {used}.")
    assert not any("Thiếu ảnh" in w for w in warnings)


@needs_rust
def test_tc8_dao_thu_tu(tmp_path):
    result, warnings = o.read_device_ocr(*_device(tmp_path, ["SD141", "SD140"] + STD[2:]))
    assert result == EXPECTED
    assert _new(warnings) == [
        "Thứ tự ảnh khác chuẩn SD140→SD145, đã chọn ảnh theo màn nhận diện được: "
        "SD140 ← PS-SD101.BMP, SD141 ← PS-SD100.BMP."]


@needs_rust
def test_tc9_thieu_sd145_khong_doc_bua(tmp_path):
    result, warnings = o.read_device_ocr(*_device(tmp_path, STD[:5] + [ALT]))
    assert result["tdd"] is None
    assert result == {**EXPECTED, "tdd": None}
    assert "Thiếu ảnh màn SD145, để trống các giá trị của màn này." in warnings


# ── TC10, TC11 ───────────────────────────────────────────────────────────────
@needs_rust
def test_tc10_anh_khong_nhan_dien_van_doc_theo_vi_tri(tmp_path):
    img = Image.new("RGB", (320, 240), (255, 255, 255))
    ovs = {ov["id"]: ov for ov in SCREENS["SD141"]["overlays"]}
    for ov_id, text in VALUES["SD141"].items():
        ov = ovs[ov_id]
        img.paste(_plain(ov).crop((0, 0, 60, 15)), (ov["x"] - 52, ov["y"] - 14))
        _draw(img, ov, text)
    assert clf.classify_kew_screen(img)[0] is None
    result, warnings = o.read_device_ocr(*_device(tmp_path, ["SD140", img] + STD[2:]))
    assert result == EXPECTED
    assert warnings == []


@needs_rust
@pytest.mark.parametrize("case", ["hong", "none", "ngoai_map", "mat_file", "rong", "ngan"])
def test_tc10_dau_vao_xau_khong_nem_loi(tmp_path, case):
    idx, bmp_map = _device(tmp_path, STD)
    if case == "hong":
        Path(bmp_map[100]).write_bytes(b"khong phai bmp")
    elif case == "none":
        idx[0] = None
    elif case == "ngoai_map":
        del bmp_map[100]
    elif case == "mat_file":
        Path(bmp_map[100]).unlink()
    elif case == "rong":
        idx = []
    else:
        idx = idx[:2]
    result, warnings = o.read_device_ocr(idx, bmp_map)
    assert set(result) == set(EXPECTED)
    if case in ("rong", "ngan"):
        assert result["thd"] is None and result["tdd"] is None
        assert any("Thiếu ảnh màn SD145" in w for w in warnings)
    else:
        assert result["p"] is None
        assert result["tdd"] == EXPECTED["tdd"]
        assert any("'p'" in w for w in warnings)


@pytest.mark.parametrize("sids,expected", [
    (STD, [0, 1, 4, 5]),
    ([None] * 6, [0, 1, 4, 5]),
    (["SD140", "SD140"] + STD[1:], [1, 2, 5, 6]),
    (STD + ["SD140"], [0, 1, 4, 5]),
    (["SD140", None, "SD140"], [0, 1, None, None]),
    (["SD141", None], [None, 0, None, None]),
], ids=["chuan", "toan_none", "thua_dau", "thua_cuoi", "hoa", "vi_tri_la_man_khac"])
def test_tc10_chon_vi_tri(sids, expected):
    picked = o._pick_screen_positions(sids)
    assert [picked[s] for s in ("SD140", "SD141", "SD144", "SD145")] == expected


@needs_rust
def test_tc11_moi_anh_phan_loai_dung_mot_lan(tmp_path, monkeypatch):
    idx, bmp_map = _device(tmp_path, [ALT] + STD)
    calls = []
    real = o.classify_kew_screen
    monkeypatch.setattr(o, "classify_kew_screen",
                        lambda im, *a: calls.append(Path(im.filename).name) or real(im, *a))
    o.read_device_ocr(idx + [None, 999], bmp_map)
    assert sorted(calls) == sorted(Path(p).name for p in bmp_map.values())


# ── TC12, TC13 (lỗi D) ───────────────────────────────────────────────────────
@pytest.mark.parametrize("base,label", [
    ("SD144", "SD145"), ("SD145", "SD144"), ("SD142", "SD143"), ("SD143", "SD142")])
def test_tc12_phan_dinh_theo_nhan(base, label):
    pair = tuple(sorted((base, label)))
    img, src = _template(base), _template(label)
    for x0, y0, x1, y1 in clf.PAIR_LABEL_BOXES[pair]:
        box = (x0, y0, x1 + 1, y1 + 1)
        img.paste(src.crop(box), box[:2])
    sid, score = clf.classify_kew_screen(img)
    assert sid == label
    assert score >= clf.KEW_MIN_SCORE


@pytest.mark.parametrize("sid", STD)
def test_tc13_anh_mau_dung_man(sid):
    got, score = clf.classify_kew_screen(_template(sid))
    assert got == sid and score >= 0.85


@pytest.mark.parametrize("img", [
    Image.new("RGB", (320, 240), (255, 255, 255)),
    Image.new("RGB", (320, 240), (0, 0, 0)),
    Image.fromarray(np.random.default_rng(7).integers(0, 256, (240, 320, 3), dtype=np.uint8)),
    Image.new("RGB", (319, 240)),
    Image.new("RGB", (640, 480)),
], ids=["trang", "den", "nhieu", "hep_1px", "gap_doi"])
def test_tc13_anh_khong_phai_kew(img):
    assert clf.classify_kew_screen(img)[0] is None


# ── TC14 (bắt buộc fail) ─────────────────────────────────────────────────────
@pytest.mark.parametrize("fake", [None, object()], ids=["none", "loi_cu"])
@pytest.mark.parametrize("text", ["427", "43.44"], ids=["khong_cham", "co_cham"])
def test_tc14_thieu_loi(monkeypatch, tmp_path, fake, text):
    ov = CELLS[("SD140", "P")]
    img = _plain(ov)
    _draw(img, ov, text)
    idx, bmp_map = _device(tmp_path, [("SD140", {"P": text})] + STD[1:])
    monkeypatch.setattr(o, "_core", fake)
    for call in (lambda: o.extract_overlay_text(_gray(img), ov),
                 lambda: o.read_device_ocr(idx, bmp_map)):
        with pytest.raises(ImgcoreMissingError) as ei:
            call()
        assert str(ei.value) == OCR_UNAVAILABLE_MSG
    assert o.extract_overlay_text(np.zeros((0, 0), np.float32), ov) is None
    assert o.extract_overlay_text(_gray(img), ov, digits_dir=str(tmp_path / "khong_co")) is None
