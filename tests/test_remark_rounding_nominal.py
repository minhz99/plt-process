"""Vòng 2: biên làm tròn 4,999/5,004 và nominal_voltage ở Bảng 6.3."""
from __future__ import annotations

import pytest

from modules.report import gen_word as gw
from modules.report import remark_templates as rt
from tests.test_remark_consistency import BASE, SHORT_OK, full, short, t6

# (khoá, giá trị hiển thị làm tròn về đúng ngưỡng) — hiển thị = ngưỡng => đạt
ROUND_OK = [
    dict(delta_u=4.999), dict(delta_u=5.004),
    dict(delta_i=9.999), dict(delta_i=10.004),
    dict(thd=7.999), dict(thd=8.004),
    dict(tdd=19.999), dict(tdd=20.004),
    dict(u_min=379.996, u_max=400), dict(u_min=379.984, u_max=400),   # δU = -5,00%
    dict(u_min=390, u_max=419.996), dict(u_min=390, u_max=420.016),   # δU = +5,00%
]
# làm tròn lên quá ngưỡng => vi phạm
ROUND_BAD = [
    dict(delta_u=5.006), dict(delta_i=10.006), dict(thd=8.006), dict(tdd=20.006),
    dict(u_min=379.9, u_max=400),
]


@pytest.mark.parametrize("over", ROUND_OK)
def test_rounding_boundary_not_violation(over):
    assert short(**over) == SHORT_OK
    assert t6(**over) in rt.T6_STABLE_REMARKS
    f = full(**over)
    assert "ở mức tốt" in f
    assert "tương đối tốt" not in f and "chưa thực sự tốt" not in f and "vượt" not in f


@pytest.mark.parametrize("over", ROUND_BAD)
def test_rounding_just_over_violates(over):
    assert short(**over) != SHORT_OK
    if "thd" in over or "tdd" in over:
        assert t6(**over) in rt.T6_STABLE_REMARKS   # Bảng 6.3 không nêu sóng hài
    else:
        assert t6(**over) not in rt.T6_STABLE_REMARKS
    f = full(**over)
    assert "mức tương đối tốt" in f or "chưa thực sự tốt" in f


@pytest.mark.parametrize("v", [4.999, 5.004])
def test_rounding_text_matches_conclusion(v):
    f = full(delta_u=v)
    assert "ΔU = 5,00% ≤ 5,0%" in f
    assert "5,00% > 5,0%" not in f


@pytest.mark.parametrize("v", [4.999, 5.004, 5.0, 4.0, 5.01, 5.5])
def test_cmp_op_consistent_with_display(v):
    shown = round(v, 2)
    expect = "≤" if shown == 5.0 else (gw._LT if shown < 5.0 else gw._GT)
    assert gw._cmp_op(v, 5.0) == expect


# ---------- nominal_voltage ở Bảng 6.3 ----------
def _t6_nom(nom, u_min, u_max):
    return gw._t6_auto_nhan_xet(
        BASE["delta_i"], BASE["cos_phi"], BASE["tdd"], name="Tủ điều khiển", kind="device",
        p_kw=BASE["p"], pdm=BASE["pdm"], u_min=u_min, u_max=u_max,
        delta_u=BASE["delta_u"], thd=BASE["thd"], nominal_voltage=nom,
    )


def test_t6_nominal_voltage_changes_conclusion():
    # 215-225 V: tự suy 220 V => đạt; khai báo 110 V => δU lệch rất lớn
    assert _t6_nom(None, 215, 225) in rt.T6_STABLE_REMARKS
    assert _t6_nom(220, 215, 225) in rt.T6_STABLE_REMARKS
    bad = _t6_nom(110, 215, 225)
    assert bad not in rt.T6_STABLE_REMARKS and gw._PQ_LABELS["du_dev"][1] in bad
    # ngược lại: 105-115 V với 110 V đạt, với 220 V vi phạm
    assert _t6_nom(110, 105, 115) in rt.T6_STABLE_REMARKS
    assert _t6_nom(220, 105, 115) not in rt.T6_STABLE_REMARKS


def test_t6_nominal_voltage_invalid_falls_back_to_inference():
    for nom in (None, 0, -5, "", "abc"):
        assert _t6_nom(nom, 215, 225) in rt.T6_STABLE_REMARKS


def _docx_text(path):
    from docx import Document
    d = Document(str(path))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for r in t.rows:
            parts.extend(c.text for c in r.cells)
    return "\n".join(parts)


def _dev(**o):
    d = dict(ten="Tủ điều khiển", I=10, delta_I=4, cos_phi=0.9, P=1, tdd=8, kind="device",
             pdm=5, u_min=215, u_max=225, delta_u=1, thd=3)
    d.update(o)
    return d


def test_generate_table6_docx_nominal_voltage_changes_remark(tmp_path):
    ok = gw.generate_table6_docx([_dev()], tmp_path / "ok.docx")
    nom110 = gw.generate_table6_docx([_dev(nominal_voltage=110)], tmp_path / "n110.docx")
    t_ok, t_110 = _docx_text(ok), _docx_text(nom110)
    assert any(s in t_ok for s in rt.T6_STABLE_REMARKS)
    assert not any(s in t_110 for s in rt.T6_STABLE_REMARKS)
    assert gw._PQ_LABELS["du_dev"][1] in t_110
