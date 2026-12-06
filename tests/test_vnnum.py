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
