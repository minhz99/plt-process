"""Nghiệm thu logic nhận xét KEW v2: cảnh báo δU, ngưỡng TDD, MBA nhận xét ngắn."""
from __future__ import annotations

import inspect

import pytest

from modules.report import gen_word as gw
from modules.report import remark_templates as rt

SHORT_OK = "Đạt tiêu chuẩn, vận hành ổn định."
WARN = ("«Bơm 5»: độ lệch điện áp δU = -62,50% ÷ 0,00% vượt ±10%, "
        "kiểm tra lại điện áp danh định/số liệu đo.")
BASE = dict(u_min=390, u_max=405, delta_u=1, delta_i=4, thd=3, tdd=8, p=30, cos_phi=0.9, pdm=37)


def full(kind="device", name="Máy nén khí 1", raw_kind=None, **o):
    d = {**BASE, **o}
    return gw._compose_remarks_from_excel_fields(
        name=name, kind=kind, raw_kind=raw_kind, current_char="Ổn định",
        u_min=gw._parse_float_field(d["u_min"]), u_max=gw._parse_float_field(d["u_max"]),
        delta_u=gw._parse_float_field(d["delta_u"]), delta_i=gw._parse_float_field(d["delta_i"]),
        p_kw=gw._parse_float_field(d["p"]), cos_phi=gw._parse_pf_field(d["cos_phi"]),
        thd_max=gw._parse_float_field(d["thd"]), tdd_max=gw._parse_float_field(d["tdd"]),
        pdm_kva=gw._parse_float_field(d["pdm"]),
    )


def short(kind="device", name="Máy nén khí 1", raw_kind=None, **o):
    d = {**BASE, **o}
    return gw._compose_short_remark_for_table(
        name=name, kind=kind, raw_kind=raw_kind, cos_phi=d["cos_phi"], u_min=d["u_min"], u_max=d["u_max"],
        delta_u=d["delta_u"], delta_i=d["delta_i"], p_kw=d["p"], pdm_kva=d["pdm"],
        thd_max=d["thd"], tdd_max=d["tdd"],
    )


def assess(kind="device", name="Máy nén khí 1", raw_kind=None, **o):
    d = {**BASE, **o}
    return gw._assess_power_quality(
        name=name, kind=kind, raw_kind=raw_kind, u_min=d["u_min"], u_max=d["u_max"], delta_u=d["delta_u"],
        delta_i=d["delta_i"], p_kw=d["p"], cos_phi=d["cos_phi"], pdm=d["pdm"],
        thd_max=d["thd"], tdd_max=d["tdd"],
    )


# TC1
def test_tc1_nominal_and_text():
    assert gw._infer_nominal_voltage(150, 400) == 400.0
    t = gw._compose_remarks_from_excel_fields(
        name="Bơm 5", kind="device", current_char="Ổn định", u_min=150, u_max=400,
        delta_u=1, delta_i=3, cos_phi=0.9, thd_max=3, tdd_max=8)
    assert "-62,50%" in t and "0,00%" in t
    assert "-31,82%" not in t and "81,82%" not in t


# TC2, TC5, TC6
def test_tc2_warning_string():
    assert gw._voltage_deviation_warning("Bơm 5", 150, 400, 400.0) == WARN


@pytest.mark.parametrize("args", [
    (360, 440, 400.0), (None, 400, 400.0), (390, None, 400.0),
    (390, 405, None), (390, 405, 0), (390, 405, 400.0),
])
def test_tc5_no_warning(args):
    assert gw._voltage_deviation_warning("X", *args) is None


def test_tc5_nan():
    assert gw._voltage_deviation_warning("X", float("nan"), 400, 400.0) is None


def test_tc6_boundary_warns():
    assert "-10,03%" in gw._voltage_deviation_warning("X", 359.9, 400, 400.0)
    assert gw._voltage_deviation_warning("X", 390, 440.1, 400.0)


# TC3
def test_tc3_resolve_warns(tmp_path):
    w = []
    out = gw._resolve_remarks_field(
        kind="device", folder=tmp_path, name="Bơm 5", user_remarks="", nominal_voltage=None,
        excel_params={"current_char": "Ổn định", "u_min": 150, "u_max": 400}, warnings=w)
    assert w == [WARN]
    assert "vượt ±10%" not in out and "kiểm tra lại điện áp danh định" not in out


def test_tc5_resolve_default_warnings(tmp_path):
    out = gw._resolve_remarks_field(
        kind="device", folder=tmp_path, name="Bơm 5", user_remarks="", nominal_voltage=None,
        excel_params={"current_char": "Ổn định", "u_min": 150, "u_max": 400})
    assert isinstance(out, str) and out


# TC4
def test_tc4_build_report_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(gw, "auto_pick_device_images", lambda *a, **k: {})
    monkeypatch.setattr(gw, "merge_mba_device_docx", lambda *a, **k: None)
    root = tmp_path / "root"
    (root / "Bơm 5").mkdir(parents=True)
    devices = [{"name": "Bơm 5", "folder": "Bơm 5", "kind": "device",
                "excel_params": {"current_char": "Ổn định", "u_min": 150, "u_max": 400}}]
    res = gw.build_field_word_report(
        root, tmp_path / "o.docx",
        mba_template=gw.DEFAULT_MBA_TEMPLATE, device_template=gw.DEFAULT_DEVICE_TEMPLATE,
        devices=devices, chapter_filter="chapter5",
    )
    assert res[1].count(WARN) == 1


# TC7
@pytest.mark.parametrize("a,b,exp", [
    (150, 250, 220.0), (100, 158, 110.0), (None, 230, 220.0), (390, None, 400.0), (400, 150, 400.0),
])
def test_tc7(a, b, exp):
    assert gw._infer_nominal_voltage(a, b) == exp


# TC8-10
VFD = "Biến tần bơm 1"


def test_tc8_vfd_with_p():
    a = assess(name=VFD, raw_kind="vfd", p=30, tdd=18)
    assert a.cat == "vfd_inverter"
    assert a.tdd_lim == 20.0 and not a.bad("tdd")
    assert short(name=VFD, raw_kind="vfd", p=30, tdd=18) == SHORT_OK


@pytest.mark.parametrize("rk,cat", [
    ("vfd", "vfd_inverter"), ("vsd", "vsd_compressor"), ("chiller", "chiller_hvac")])
def test_tc9_motor_cat_missing_p(rk, cat):
    a = assess(name=VFD, raw_kind=rk, p=None, pdm=None, tdd=18)
    assert a.cat == cat
    assert a.tdd_lim == 20.0 and not a.bad("tdd")
    assert short(name=VFD, raw_kind=rk, p=None, pdm=None, tdd=18) == SHORT_OK


@pytest.mark.parametrize("rk,cat", [
    ("vfd", "vfd_inverter"), ("vsd", "vsd_compressor"), ("chiller", "chiller_hvac"),
    (None, None)])
def test_tc10_p60_exceeds(rk, cat):
    name = VFD if rk else "Thiết bị X"
    a = assess(name=name, raw_kind=rk, p=60, pdm=100, tdd=18)
    if cat:
        assert a.cat == cat
    assert a.tdd_lim == 12.0 and a.bad("tdd")
    s = short(name=name, raw_kind=rk, p=60, pdm=100, tdd=18)
    assert s != SHORT_OK and "sóng hài dòng điện ở mức cao" in s
    assert "18,00% >" in full(name=name, raw_kind=rk, p=60, pdm=100, tdd=18)


def test_tc10_p_boundary():
    assert assess(name="Thiết bị X", p=50, tdd=18).tdd_lim == 20.0
    assert assess(name="Thiết bị X", p=50.1, pdm=100, tdd=18).tdd_lim == 12.0


# TC11-12
MBA = dict(kind="mba", name="MBA T1 - 1600kVA", p=800, cos_phi=0.95, pdm=1600)


def test_tc11_mba_ok():
    assert short(**MBA, thd=9) == SHORT_OK
    assert short(**MBA, thd=3, tdd=40) == SHORT_OK
    assert assess(**MBA, thd=3, tdd=40).tdd_lim == 12.0


def test_tc12_overload_only():
    ex = "Chất lượng điện tốt; ghi nhận vận hành quá tải."
    m = dict(kind="mba", name="MBA T1 - 1600kVA", p=1000, cos_phi=0.5, pdm=1600)
    assert short(**m, thd=3, tdd=8) == ex
    assert short(**m, thd=15, tdd=8) == ex
    assert short(p=40, pdm=37) == ex


# TC13
def test_tc13_old_phrases_kept():
    assert short(delta_i=15).startswith("Chất lượng điện tương đối tốt; ghi nhận ")
    s = short(u_min=350, u_max=380, delta_u=6, delta_i=25)
    assert s.startswith("Chất lượng điện chưa đạt tối ưu:")
    m = short(**MBA, delta_i=12, thd=15)
    assert "độ lệch pha dòng điện cao" in m and "sóng hài" not in m


# TC14
def test_tc14_templates():
    t = rt.get_cause_gen_harm_templates()
    assert len(t) == 3 and len(set(t)) == 3
    for s in t:
        assert "có thể" in s
        assert "là đặc tính kỹ thuật của hệ thống sử dụng biến tần" not in s
        assert "phát sinh do hệ thống sử dụng biến tần" not in s


# TC15
def test_tc15_cleanup():
    assert not hasattr(gw, "_TDD_12_CATS")
    assert "ct_reversed_in_fields" not in inspect.getsource(gw._compose_remarks_from_excel_fields)
    assert short(p=-40, cos_phi=-0.9) == short(p=40, cos_phi=0.9)
    assert full(p=-40, cos_phi=-0.9) == full(p=40, cos_phi=0.9)


# TC16
def test_tc16_table63_unchanged():
    assert gw._t6_tdd_cell(None) == "> 100%"
    r = gw._t6_auto_nhan_xet(4, 0.95, 13, name=MBA["name"], kind="mba", p_kw=800, pdm=1600,
                             u_min=390, u_max=405, delta_u=1, thd=15)
    assert r == "Thiết bị vận hành ổn định"
