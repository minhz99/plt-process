# -*- coding: utf-8 -*-
import pytest
from modules.ktnl.vnnum import vn_num, vn_pct, vn_int, half_up


def test_tc1_neg_small_one_decimal():
    assert vn_num(-0.04, 1) == '0,0'


def test_tc2_neg_small_int():
    assert vn_num(-0.4) == '0'


def test_tc3_negative_zero():
    assert vn_num(-0.0) == '0'
    assert vn_num(-0.0, 2) == '0,00'


def test_tc4_pct_int():
    assert vn_pct(-0.04) == '0,0%'
    assert vn_int(-0.4) == '0'


@pytest.mark.parametrize("args,exp", [
    ((-0.05, 1), '-0,1'),
    ((-1234.5,), '-1.235'),
    ((-2412.446, 1), '-2.412,4'),
])
def test_tc5_boundary_keeps_sign(args, exp):
    assert vn_num(*args) == exp


def test_tc5_int_boundary():
    assert vn_int(-0.5) == '-1'


def test_tc6_no_regression():
    assert vn_num(15313600) == '15.313.600'
    assert vn_num(2412.446, 1) == '2.412,4'
    assert vn_num(0.04, 1) == '0,0'


def test_tc7_missing_values():
    assert vn_num(None) == '-'
    assert vn_num(float('nan')) == '-'
    assert vn_num(True) == '-'
    assert vn_num('abc', missing='') == ''
    assert vn_pct(None) == '-'


def test_tc8_half_up_unchanged():
    assert half_up(-0.04, 1) == 0
    assert half_up(-0.05, 1) == -0.1


# ───────── auto_decimals ─────────
from modules.ktnl.vnnum import auto_decimals  # noqa: E402


@pytest.mark.parametrize("vals,kw,exp", [
    ([156.56], {}, 2), ([12.3], {}, 2), ([1.0], {}, 2),
    ([0.999], {}, 3), ([0.1], {}, 3), ([0.0999], {}, 4), ([0.0285], {}, 4),
    ([0.01], {}, 4), ([0.00999], {}, 5), ([0.00002], {}, 6),
    ([0.00002], {"max_dec": 7}, 7), ([156.0], {"min_dec": 3}, 3),
    ([-0.0285], {}, 4),
])
def test_auto_decimals_table(vals, kw, exp):
    assert auto_decimals(vals, **kw) == exp


def test_auto_decimals_edge_empty_and_dirty():
    assert auto_decimals([]) == 2
    assert auto_decimals([0, None, float('nan'), float('inf'), True, "abc"]) == 2


def test_auto_decimals_median_not_outlier():
    assert auto_decimals([0.0285] * 11 + [150.0]) == 4


@pytest.mark.parametrize("kw", [
    {"min_dec": -1}, {"min_dec": 5, "max_dec": 4}, {"sig": 0},
])
def test_auto_decimals_bad_config(kw):
    with pytest.raises(ValueError):
        auto_decimals([1], **kw)
