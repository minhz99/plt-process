"""Nhất quán giữa ba loại nhận xét KEW: đầy đủ (Word), ngắn (bảng MBA), Bảng 6.3."""
from __future__ import annotations

import math
import re

import pytest

from modules.report import gen_word as gw
from modules.report import remark_templates as rt

STABLE = "Thiết bị vận hành ổn định"
SHORT_OK = "Đạt tiêu chuẩn, vận hành ổn định."

BASE = dict(u_min=390, u_max=405, delta_u=1, delta_i=4, thd=3, tdd=8, p=30, cos_phi=0.9, pdm=37)


def full(kind="device", name="Máy nén khí 1", **o):
    d = {**BASE, **o}
    return gw._compose_remarks_from_excel_fields(
        name=name, kind=kind, current_char="Ổn định",
        u_min=gw._parse_float_field(d["u_min"]), u_max=gw._parse_float_field(d["u_max"]),
        delta_u=gw._parse_float_field(d["delta_u"]), delta_i=gw._parse_float_field(d["delta_i"]),
        p_kw=gw._parse_float_field(d["p"]), cos_phi=gw._parse_pf_field(d["cos_phi"]),
        thd_max=gw._parse_float_field(d["thd"]), tdd_max=gw._parse_float_field(d["tdd"]),
        pdm_kva=gw._parse_float_field(d["pdm"]),
    )


def short(kind="device", name="Máy nén khí 1", **o):
    d = {**BASE, **o}
    return gw._compose_short_remark_for_table(
        name=name, kind=kind, cos_phi=d["cos_phi"], u_min=d["u_min"], u_max=d["u_max"],
        delta_u=d["delta_u"], delta_i=d["delta_i"], p_kw=d["p"], pdm_kva=d["pdm"],
        thd_max=d["thd"], tdd_max=d["tdd"],
    )


def t6(kind="device", name="Máy nén khí 1", **o):
    d = {**BASE, **o}
    return gw._t6_auto_nhan_xet(
        d["delta_i"], d["cos_phi"], d["tdd"], name=name, kind=kind, p_kw=d["p"], pdm=d["pdm"],
        u_min=d["u_min"], u_max=d["u_max"], delta_u=d["delta_u"], thd=d["thd"],
    )


# ---------- TC2 ----------
def test_baseline_all_good():
    assert "ở mức tốt" in full()
    assert short() == SHORT_OK
    assert t6() in rt.T6_STABLE_REMARKS


CASES = [
    ("du_dev", dict(u_min=370), "vượt"),
    ("delta_u", dict(delta_u=6), "vượt"),
    ("delta_i", dict(delta_i=15), "vượt"),
    ("thd", dict(thd=9), "vượt"),
    ("tdd", dict(tdd=25), "vượt"),
    ("overload", dict(p=40), None),
]


@pytest.mark.parametrize("key,over,word", CASES)
def test_single_violation(key, over, word):
    short_txt, t6_txt = short(**over), t6(**over)
    short_label, t6_label = gw._PQ_LABELS[key]
    assert short_label in short_txt
    if key in ("thd", "tdd"):
        assert t6_txt in rt.T6_STABLE_REMARKS   # Bảng 6.3 không nêu sóng hài
    else:
        assert t6_label in t6_txt
    for other, (sl, tl) in gw._PQ_LABELS.items():
        if other != key:
            assert sl not in short_txt, (key, other, short_txt)
            assert tl not in t6_txt, (key, other, t6_txt)
    if key == "overload":
        # theo điều chỉnh điều phối: nhận xét đầy đủ không nói về quá tải, không hạ mức
        assert full(**over).count("quá tải") == full().count("quá tải")
        return
    f = full(**over)
    assert "tương đối tốt" in f and "ở mức tốt." not in f
    assert re.search(word + r"|chưa|nằm ngoài", f)


# ---------- TC3 ----------
def test_overload_units_device_kw_not_kva():
    o = dict(p=30, cos_phi=0.5, pdm=37)
    assert gw._PQ_LABELS["overload"][0] not in short(**o)
    assert t6(**o) in rt.T6_STABLE_REMARKS


def test_overload_mba_uses_kva():
    o = dict(kind="mba", name="MBA T1", p=1000, cos_phi=0.5, pdm=1600, thd=3, tdd=8)
    assert gw._PQ_LABELS["overload"][0] in short(**o)
    assert gw._PQ_LABELS["overload"][1] in t6(**o)
    o2 = {**o, "cos_phi": 0.9}
    assert short(**o2) == SHORT_OK and t6(**o2) in rt.T6_STABLE_REMARKS


def test_overload_mba_missing_cosphi_uses_p():
    o = dict(kind="mba", name="MBA T1", p=1700, cos_phi=None, pdm=1600)
    assert gw._PQ_LABELS["overload"][0] in short(**o)
    assert gw._PQ_LABELS["overload"][1] in t6(**o)
    a = gw._assess_power_quality(name="MBA T1", kind="mba", p_kw=1700, pdm=1600)
    assert a.load_basis == "P_as_S" and a.bad("overload")
    a = gw._assess_power_quality(name="MBA T1", kind="mba", p_kw=1000, cos_phi=0.5, pdm=1600)
    assert a.load_basis == "S" and a.s_kva == pytest.approx(2000.0)


def test_overload_does_not_lower_full_quality():
    assert "ở mức tốt" in full(p=40)


# ---------- TC4 MBA ----------
MBA = dict(kind="mba", name="MBA T1 - 1600kVA", p=800, cos_phi=0.95, pdm=1600)


def test_mba_no_harmonics_in_full():
    f = full(**MBA, thd=15, tdd=40)
    assert "ở mức tốt" in f
    for w in ("sóng hài", "THD", "TDD"):
        assert w not in f


def test_mba_short_t6_keep_harmonics_per_coordinator():
    # Kế hoạch (5): MBA không nêu sóng hài ở nhận xét ngắn, giống Word và Bảng 6.3
    assert short(**MBA, thd=15, tdd=3) == SHORT_OK
    assert t6(**MBA, thd=3, tdd=13) in rt.T6_STABLE_REMARKS   # Bảng 6.3 không nêu sóng hài
    assert t6(**MBA, thd=15, tdd=3) in rt.T6_STABLE_REMARKS
    assert short(**MBA, thd=8, tdd=12) == SHORT_OK
    assert t6(**MBA, thd=8, tdd=12) in rt.T6_STABLE_REMARKS


def test_mba_delta_i_all_three():
    assert gw._PQ_LABELS["delta_i"][0] in short(**MBA, delta_i=12)
    assert gw._PQ_LABELS["delta_i"][1] in t6(**MBA, delta_i=12)
    f = full(**MBA, delta_u=1, delta_i=12)
    assert "độ lệch pha điện áp ở mức thấp" in f
    assert "độ lệch pha dòng điện ở mức cao" in f


# ---------- TC5 biên ----------
@pytest.mark.parametrize("over", [
    dict(delta_u=5.0), dict(delta_i=10.0), dict(thd=8.0), dict(tdd=20.0),
    dict(p=37, pdm=37), dict(u_min=380, u_max=400),  # δU = -5,00%
])
def test_boundary_not_violation(over):
    assert short(**over) == SHORT_OK
    assert t6(**over) in rt.T6_STABLE_REMARKS
    assert "ở mức tốt" in full(**over)
    assert "5,00% < 5,0%" not in full(**over)


def test_boundary_le_wording():
    assert "ΔU = 5,00% ≤ 5,0%" in full(delta_u=5.0)
    assert "ΔI = 10,00% ≤ 10,0%" in full(delta_i=10.0)
    assert "5,00% < 5,0%" not in full(delta_u=5.0)


@pytest.mark.parametrize("over", [
    dict(delta_u=5.01), dict(delta_i=10.01), dict(thd=8.01), dict(tdd=20.01), dict(p=37.1),
])
def test_just_above_threshold_violates(over):
    assert short(**over) != SHORT_OK
    if "thd" in over or "tdd" in over:
        assert t6(**over) in rt.T6_STABLE_REMARKS   # Bảng 6.3 không nêu sóng hài
    else:
        assert t6(**over) not in rt.T6_STABLE_REMARKS


# ---------- TC6 thiếu số liệu ----------
def test_missing_data_no_violation():
    assert gw._t6_auto_nhan_xet(5, 0.95, None) in rt.T6_STABLE_REMARKS
    f = full(tdd=None)
    assert "TDDmax" not in f and "100%" not in f
    assert short(tdd=None) == SHORT_OK and t6(tdd=None) in rt.T6_STABLE_REMARKS


def test_vfd_missing_tdd_no_harmonic_cause():
    f = full(name="Biến tần VFD bơm", tdd=None, thd=3)
    assert "Nguyên nhân sóng hài" not in f and "sóng hài dòng điện" not in f.lower().replace("sóng hài điện áp", "")


def test_mba_missing_delta_u_not_high():
    f = full(**MBA, delta_u=None, delta_i=4)
    assert "độ lệch pha điện áp ở mức cao" not in f


def test_mba_missing_delta_i_no_unbalance_cause():
    f = full(**MBA, delta_u=1, delta_i=None)
    assert "Nguyên nhân" not in f


# ---------- TC7 ----------
def test_quality_not_really_good():
    o = dict(u_min=350, u_max=380, delta_u=6, delta_i=25)
    assert "chưa thực sự tốt" in full(**o)
    s = short(**o)
    assert s.startswith("Chất lượng điện chưa đạt tối ưu:") and "; " in s


# ---------- TC8 ----------
def test_tdd_threshold_consistent():
    nop = dict(p=None, pdm=None)
    assert gw._t6_auto_nhan_xet(4, 0.9, 14) in rt.T6_STABLE_REMARKS
    assert gw._t6_auto_nhan_xet(4, 0.9, 21) in rt.T6_STABLE_REMARKS   # Bảng 6.3 không nêu sóng hài
    assert t6(**nop, name="Thiết bị X", kind=None, tdd=14) in rt.T6_STABLE_REMARKS
    assert t6(p=60, pdm=None, name="Thiết bị X", kind=None, tdd=14) in rt.T6_STABLE_REMARKS
    # đầy đủ / ngắn / Bảng 6.3 cùng kết luận
    for tdd, p in ((14, 60), (14, 30), (21, 30), (12, 60), (20, 30)):
        o = dict(p=p, pdm=None, tdd=tdd, name="Thiết bị X")
        viol = gw._assess_power_quality(name="Thiết bị X", kind="device", p_kw=p, tdd_max=tdd).bad("tdd")
        assert (short(**o) != SHORT_OK) == viol
        assert t6(**o, kind="device") in rt.T6_STABLE_REMARKS   # Bảng 6.3 không nêu sóng hài
        assert ("TDDmax" in full(**o) and f"{tdd:.2f}".replace(".", ",") + "% >" in full(**o)) == viol


# ---------- TC9 cosφ ----------
def test_cosphi_irrelevant():
    assert short(cos_phi=0.3) == short(cos_phi=0.95) == SHORT_OK
    assert t6(cos_phi=0.3) == t6(cos_phi=0.95)
    assert "cos" not in short(cos_phi=0.3, delta_i=15).lower()
    assert "cos" not in t6(cos_phi=0.3, delta_i=15).lower()


# ---------- TC10 mẫu câu ----------
BANNED = ["độ lệch chuẩn", "≤ δ ≤", "(-5% ≤", "liên tụcĐồ"]
BANNED_RE = [re.compile(r"\d ?[-–] ?\d+(?:,\d)? ?V\b"), re.compile(r"từ \d[\d,]* ÷")]


def _all_templates():
    for n in dir(rt):
        if n.startswith("get_") and callable(getattr(rt, n)):
            yield n


def test_templates_no_banned_phrases():
    import inspect
    src = inspect.getsource(rt)
    for b in BANNED:
        assert b not in src, b
    for b in ("từ {umin_s} ÷", "} - {umax_s}", "} – {umax_s}"):
        assert b not in src and b not in open(gw.__file__, encoding="utf-8").read(), b


@pytest.mark.parametrize("over", [{}] + [c[1] for c in CASES] + [dict(u_min=350, u_max=380, delta_u=6, delta_i=25)])
def test_generated_text_clean(over):
    texts = [full(**over), full(**over, kind="mba", name="MBA T1"), short(**over), t6(**over)]
    for t in texts:
        for b in BANNED:
            assert b not in t, (b, t)
        for r in BANNED_RE:
            assert not r.search(t), (r.pattern, t)
        assert "  " not in t


def test_cause_templates_cautious():
    import inspect
    checked = 0
    for n in dir(rt):
        if n.startswith("get_cause_") and callable(getattr(rt, n)):
            fn = getattr(rt, n)
            lst = fn(*["12,0"] * len(inspect.signature(fn).parameters))
            for s in lst:
                if s.startswith("Nguyên nhân"):
                    checked += 1
                if s.startswith("Nguyên nhân") or re.search(
                        r"là (?:nguyên nhân chính|nguồn gốc chính|nguồn phát sinh chính)", s):
                    assert "có thể" in s, (n, s)
    assert checked >= 5


def test_wave_no_glued_sentences():
    for n in dir(rt):
        if "wave" in n and callable(getattr(rt, n)):
            try:
                res = getattr(rt, n)()
            except TypeError:
                continue
            blob = repr(res)
            assert "liên tụcĐồ" not in blob and "liên tụcDòng" not in blob


def test_new_templates():
    for lst in (rt.get_overload_dev_templates("40,0", "37,0"),
                rt.get_overload_mba_templates("S = 2000,0 kVA", "1600,0"),
                rt.get_mba_volt_bad_templates("-12,00", "3,00")):
        assert lst and len(set(lst)) == len(lst)
        assert all("{" not in s and "}" not in s for s in lst)


# ---------- TC11 đầu vào thô ----------
def test_raw_inputs_equal_numeric():
    raw = dict(delta_i="18,4", p="4,2", cos_phi=912, thd="4,4", tdd="35,2", u_min="214,5", u_max="229,8",
               delta_u="1,1", pdm="")
    num = dict(delta_i=18.4, p=4.2, cos_phi=0.912, thd=4.4, tdd=35.2, u_min=214.5, u_max=229.8,
               delta_u=1.1, pdm=None)
    assert short(**raw, name="Chuyền may 3") == short(**num, name="Chuyền may 3")
    assert t6(**raw, name="Chuyền may 3") == t6(**num, name="Chuyền may 3")


def test_nan_inputs_no_error():
    nan = float("nan")
    o = dict(delta_i=nan, p=nan, cos_phi=nan, thd=nan, tdd=nan, u_min=nan, u_max=nan, delta_u=nan, pdm=nan)
    assert short(**o) == SHORT_OK
    assert t6(**o) in rt.T6_STABLE_REMARKS


def test_negative_ct_same_as_positive():
    assert short(p=-40, cos_phi=-0.9) == short(p=40, cos_phi=0.9)
    assert t6(p=-40, cos_phi=-0.9) == t6(p=40, cos_phi=0.9)


# ---------- TC12 Bảng 6.3 từ Excel ----------
def test_table6_from_excel_rows_use_kind_and_voltage():
    import inspect
    src = inspect.getsource(gw.generate_table6_from_zip)
    for key in ('"kind"', '"pdm"', '"u_min"', '"u_max"', '"delta_u"', '"thd"'):
        assert key in src
    # dựng dòng như generate_table6_docx: MBA TDD 40 vẫn nêu theo ngoại lệ điều phối; kiểm qua hàm chung
    assert gw._PQ_LABELS["du_dev"][1] in gw._t6_auto_nhan_xet(
        4, 0.9, 5, name="Tủ", kind="device", u_min=330, u_max=395, delta_u=1, thd=3, p_kw=10, pdm=37)
