"""Khoá hành vi quy đổi đơn vị của _mba_extract (TC1-TC4)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

pd = pytest.importorskip("pandas")

from modules.report.gen_excel_mba import _mba_extract


def _run(col, val):
    out, _ = _mba_extract(pd.DataFrame({col: [val]}))
    return out[col].iloc[0]


@pytest.mark.parametrize("col", ["AVG_P[W]", "AVG_Q[var]", "AVG_S[VA]"])
def test_tc1_light_load_not_scaled(col):
    assert _run(col, 500) == 0.5


def test_tc2_below_threshold_scaled():
    assert _run("AVG_A1[A]", 5) == 5000.0
    assert _run("AVG_P[W]", 5) == 5.0
    assert _run("AVG_Q[var]", -5) == -5.0


@pytest.mark.parametrize("val,exp", [(10, 10.0), (9.99, 9990.0), (50, 50.0)])
def test_tc3_threshold_edges(val, exp):
    assert _run("AVG_A1[A]", val) == pytest.approx(exp)


@pytest.mark.parametrize("val", ["---", None, "nan"])
def test_tc3_na_stays_na(val):
    assert pd.isna(_run("AVG_A1[A]", val))


def test_tc4_no_1000_branch_and_comment():
    src = (Path(__file__).resolve().parent.parent / "modules/report/gen_excel_mba.py").read_text(encoding="utf-8")
    assert not re.search(r"abs\(x\)\s*<\s*1000", src)
    assert "MỌI cột" in src or "mọi cột" in src.lower()
