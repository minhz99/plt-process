"""Phần B, C: biến thể mẫu câu mới và câu nguyên nhân δU (thiết bị)."""
from __future__ import annotations

import inspect
import re

import pytest

from modules.report import gen_word as gw
from modules.report import remark_templates as rt

SUFFIX = "(-5,0% ≤ δU ≤ 5,0%)"


def _dev(u, nv=400, name="Máy nén khí 1", kind="device", cur="Ổn định", raw_kind=None, **kw):
    return gw._compose_remarks_from_excel_fields(
        name=name, kind=kind, current_char=cur, u_min=u[0], u_max=u[1],
        delta_u=1.2, delta_i=4.5, p_kw=30, cos_phi=0.85, thd_max=3, tdd_max=8,
        nominal_voltage=nv, raw_kind=raw_kind, **kw,
    )


def _sents(t):
    return [s.strip() for s in re.split(r"(?<=\.) ", t) if s.strip()]


def _n_cause(t):
    return {k: sum(1 for s in _sents(t) if s in set(getattr(rt, f"get_volt_cause_{k}_templates")()))
            for k in ("low", "high", "both")}


# ---- B ----
def test_b1_unb_both_ok():
    out = rt.get_unb_both_ok_templates("V")
    assert "Độ lệch pha điện áp và dòng điện đều ở mức khuyến cáo (V)." in out
    assert "Hệ thống duy trì độ đối xứng pha tốt, độ lệch pha điện áp và dòng điện đều ở mức khuyến cáo (V)." in out
    assert len(out) == len(set(out)) and all("V" in s for s in out)


def test_b2_verdicts():
    ok, bad = rt.get_volt_verdict_ok_templates(), rt.get_volt_verdict_bad_templates()
    assert f"thuộc ngưỡng tiêu chuẩn điện áp {SUFFIX}" in ok
    assert f"hiện nằm trong ngưỡng tiêu chuẩn {SUFFIX}" in ok
    assert f"chưa đạt tiêu chuẩn {SUFFIX}" in bad
    assert all(s.endswith(SUFFIX) for s in ok + bad)
    assert len(ok) == len(set(ok)) and len(bad) == len(set(bad))


def test_b3_volt_templates():
    out = rt.get_volt_templates("380,0", "395,0", "-5,00", "-1,25", "VERDICT")
    assert ("Thông số điện áp dao động từ 380,0 đến 395,0 V, độ lệch điện áp δU = "
            "-5,00% ÷ -1,25%, VERDICT.") in out
    assert not any("từ 380,0 ÷" in s for s in out)


@pytest.mark.parametrize("u, nv", [((390, 405), 400), ((370, 395), 400), ((405, 430), 400),
                                    ((104, 118), 110), ((380, 395), 400)])
def test_b4_forbidden_terms(u, nv):
    import modules.report.remark_templates as m
    src = inspect.getsource(m)
    assert "độ lệch chuẩn" not in src and "δU (=" not in src
    for i in range(20):
        t = _dev(u, nv=nv, name=f"Thiết bị số {i}")
        assert "độ lệch chuẩn" not in t and "δU (=" not in t


# TC-B5 biên -5,00%
def test_b5_boundary_minus5_is_ok():
    t = _dev((380, 395))
    assert any(f"δU = -5,00% ÷ -1,25%" in s for s in _sents(t))
    assert any(v in t for v in rt.get_volt_verdict_ok_templates())
    assert not any(v in t for v in rt.get_volt_verdict_bad_templates())
    assert _n_cause(t) == {"low": 0, "high": 0, "both": 0}


# ---- C ----
def test_c1_low_cause_position():
    t = _dev((370, 395))
    assert _n_cause(t) == {"low": 1, "high": 0, "both": 0}
    ss = _sents(t)
    iu = next(i for i, s in enumerate(ss) if "δU =" in s)
    assert ss[iu + 1] in rt.get_volt_cause_low_templates()
    assert "ΔU" in ss[iu + 2]


def test_c2_high():
    t = _dev((405, 430))
    assert _n_cause(t) == {"low": 0, "high": 1, "both": 0}


def test_c3_both():
    assert _n_cause(_dev((104, 118), nv=110)) == {"low": 0, "high": 0, "both": 1}


@pytest.mark.parametrize("u", [(390, 405), (400, 400), (380, 420)])
def test_c4_in_range_no_cause(u):
    assert _n_cause(_dev(u)) == {"low": 0, "high": 0, "both": 0}


def test_c5_ten_percent_boundary():
    assert _n_cause(_dev((360, 400)))["low"] == 1
    for u in ((340, 400), (150, 400)):
        t = _dev(u)
        assert _n_cause(t) == {"low": 0, "high": 0, "both": 0}
    w = gw._voltage_deviation_warning("X", 340, 400, 400)
    assert w and "vượt ±10%" in w
    assert gw._voltage_deviation_warning("X", 360, 400, 400) is None


def test_c6_soft_wording():
    for fn in (rt.get_volt_cause_low_templates, rt.get_volt_cause_high_templates,
               rt.get_volt_cause_both_templates):
        out = fn()
        assert out and len(out) == len(set(out))
        assert all("có thể" in s and "độ lệch chuẩn" not in s for s in out)


@pytest.mark.parametrize("cur", ["Ổn định", "biến đổi liên tục"])
@pytest.mark.parametrize("raw_kind", [None, "vfd", "vsd"])
def test_c7_no_contradiction(cur, raw_kind):
    causes = set(rt.get_volt_cause_low_templates())
    for i in range(30):
        t = _dev((370, 395), name=f"Thiết bị loại {i}", cur=cur, raw_kind=raw_kind)
        assert "không ghi nhận sự kiện quá tải hay sụt áp bất thường" not in t
        for s in _sents(t):
            if "sụt áp" in s:
                assert s in causes, s


def test_c8_in_range_wave_not_filtered():
    for i in range(30):
        name = f"Thiết bị {i}"
        t = _dev((390, 405), name=name)
        cat = gw._detect_equipment_category(name, kind="device")
        wave = gw._wave_phrase_from_char("Ổn định")
        cands = rt.get_wave_dev_by_category(cat, wave)
        assert any(c in t for c in cands)
    # biểu đồ "sụt áp" vẫn xuất hiện ở đâu đó khi trong ngưỡng
    assert any("sụt áp" in _dev((390, 405), name=f"Thiết bị {i}") for i in range(60))


def test_c9_mba_unchanged():
    t = gw._compose_remarks_from_excel_fields(
        name="MBA T1", kind="mba", current_char="Ổn định", u_min=370, u_max=395,
        delta_u=0.8, delta_i=6.2, p_kw=820, cos_phi=0.96, thd_max=2.5, tdd_max=6.1,
        pdm_kva=1600, nominal_voltage=400)
    assert "nằm ngoài ngưỡng tiêu chuẩn" in t
    assert _n_cause(t) == {"low": 0, "high": 0, "both": 0}


def test_c10_repeat_category_still_has_cause():
    assert _n_cause(_dev((370, 395), is_repeat_category=True))["low"] == 1


def test_c11_short_and_table6():
    s = gw._compose_short_remark_for_table(
        name="Máy nén khí 1", cos_phi=0.85, u_min=370, u_max=395, delta_u=1.2,
        delta_i=4.5, p_kw=30, thd_max=3, tdd_max=8, nominal_voltage=400)
    assert s == "Chất lượng điện tương đối tốt; ghi nhận độ lệch điện áp δU vượt ngưỡng cho phép."
    assert gw._t6_auto_nhan_xet(4.5, 0.85, 8, name="Máy nén khí 1", kind="device", p_kw=30,
                                u_min=370, u_max=395, nominal_voltage=400) in \
        rt.get_t6_issue_templates("Độ lệch điện áp δU vượt ngưỡng cho phép")
