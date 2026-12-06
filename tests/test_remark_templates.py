"""Hồi quy cho kho mẫu câu remark_templates: không rỗng, không trùng, chèn đúng tham số."""
from __future__ import annotations

import inspect

import pytest

from modules.report import remark_templates as rt

MARK = "⟦X⟧"  # giá trị đánh dấu để kiểm tra tham số được chèn vào câu


def _list_fns():
    return [
        (name, fn)
        for name, fn in inspect.getmembers(rt, inspect.isfunction)
        if name.startswith("get_") and fn.__module__ == rt.__name__
        and name not in {"get_wave_mba_map", "get_wave_dev_by_category",
                         "get_pf_mba_templates", "get_pf_dev_templates", "get_load_dev_templates"}
    ]


@pytest.mark.parametrize("name, fn", _list_fns(), ids=[n for n, _ in _list_fns()])
def test_template_lists_are_valid(name, fn):
    params = inspect.signature(fn).parameters
    out = fn(*[MARK] * len(params))
    assert isinstance(out, list) and out, f"{name} trả về rỗng"
    assert all(isinstance(s, str) and s.strip() for s in out)
    assert len(out) == len(set(out)), f"{name} có mẫu câu trùng lặp"
    assert not any("{" in s or "}" in s for s in out), f"{name} còn placeholder chưa format"


@pytest.mark.parametrize("fn", [
    rt.get_unb_both_ok_templates, rt.get_harm_both_ok_templates,
    rt.get_load_mba_templates, rt.get_inst_power_val_templates,
])
def test_single_value_is_embedded_in_every_sentence(fn):
    assert all(MARK in s for s in fn(MARK))


def test_openings_embed_name_and_quality():
    for fn in (rt.get_mba_openings, rt.get_device_openings):
        for s in fn("máy nén khí 1", "tương đối tốt"):
            assert "máy nén khí 1" in s and "tương đối tốt" in s


def test_volt_templates_embed_all_values():
    for s in rt.get_volt_templates("380,0", "395,0", "-5,00", "-1,25", "VERDICT"):
        for part in ("380,0", "395,0", "-5,00%", "-1,25%", "VERDICT"):
            assert part in s


@pytest.mark.parametrize("abs_pf, n_expected_nonzero", [(0.95, True), (0.9, True), (0.89, False), (0.5, False)])
def test_pf_mba_threshold(abs_pf, n_expected_nonzero):
    out = rt.get_pf_mba_templates("cao", abs_pf)
    assert bool(out) is n_expected_nonzero
    assert all("cao" in s for s in out)


@pytest.mark.parametrize("abs_pf, has", [(0.99, True), (0.9, True), (0.8, True), (0.79, False), (0.3, False)])
def test_pf_dev_threshold(abs_pf, has):
    out = rt.get_pf_dev_templates("PF", abs_pf)
    assert bool(out) is has
    assert all("PF" in s for s in out)
    assert not any("thấp" in s for s in out)


@pytest.mark.parametrize("pct, marker", [
    (30.0, "tải nhẹ"),
    (75.0, None),
    (95.0, "gần đầy tải"),
])
def test_load_dev_bands(pct, marker):
    out = rt.get_load_dev_templates(pct, "PCT", "P", "PDM")
    assert out and all("PCT" in s for s in out)
    if marker:
        assert any(marker in s for s in out)


def test_load_dev_overload_band_not_empty():
    # Dải > 100 %: có câu chỉ nêu P (cố ý không nhắc % quá tải).
    out = rt.get_load_dev_templates(130.0, "130,0", "P_KW", "PDM")
    assert out and all("P_KW" in s for s in out)


def test_wave_mba_map_has_aliases():
    m = rt.get_wave_mba_map("ổn định")
    assert m["ổn định nhưng có biến đổi"] is m["ổn định nhưng có sự biến đổi trong quá trình đo"]
    assert m["dao động quanh ngưỡng"] is m["dao động liên tục quanh ngưỡng nhất định"]
    assert all(v for v in m.values())


@pytest.mark.parametrize("cat", [
    "vsd_compressor", "servo_sewing", "lighting", "vfd_inverter", "building_commercial",
    "chiller_hvac", "ups_datacenter", "solar_inverter", "welding_furnace", "general", "mba",
])
@pytest.mark.parametrize("wave", ["ổn định", "biến đổi nhẹ", "dao động liên tục"])
def test_wave_dev_by_category_never_empty(cat, wave):
    out = rt.get_wave_dev_by_category(cat, wave)
    assert out and all(isinstance(s, str) and s.strip() for s in out)
