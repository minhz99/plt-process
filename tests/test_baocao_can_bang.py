"""Cân bằng điện năng: TC15."""
from __future__ import annotations

import pytest

from modules.baocao_ktnl import can_bang


def _tb(**kw):
    base = {"ten": "Bơm", "he_thong": "bom", "so_luong": 1, "p_do_kw": 1.0, "gio_ngay": 10,
            "ngay_nam": 100}
    base.update(kw)
    return base


@pytest.mark.parametrize("tong, canh_bao", [(799, True), (800, False), (801, False)])
def test_tc15_nguong_80(tong, canh_bao):
    kq = can_bang.tinh([_tb(p_do_kw=tong / 1000)], 1000.0)
    assert bool(kq.canh_bao) is canh_bao
    if canh_bao:
        assert "79,9%" in kq.canh_bao[0] and "80%" in kq.canh_bao[0]


def test_tc15_sat_nguong_khong_hien_80_0():
    kq = can_bang.tinh([_tb(p_do_kw=0.79999)], 1000.0)
    assert kq.canh_bao and "80,00%" in kq.canh_bao[0] and "80,0% " not in kq.canh_bao[0]


def test_tc15_p_do_he_so_1_va_p_dinh_muc_can_he_so():
    assert can_bang.dien_nam(_tb(p_do_kw=2, p_dinh_muc_kw=100, he_so_su_dung=0.1))[0] == 2000
    assert can_bang.dien_nam(_tb(p_do_kw=0))[0] == 0
    value, missing = can_bang.dien_nam(_tb(p_do_kw=None, p_dinh_muc_kw=10, he_so_su_dung=0.5))
    assert value == 5000 and missing == []
    kq = can_bang.tinh([_tb(p_do_kw=None, p_dinh_muc_kw=10), _tb(so_luong=None)], 10000.0)
    assert kq.tong_uoc_tinh == 0 and kq.khop is None
    assert [t.khoa for t in kq.thieu] == ["thiet_bi[0].he_so_su_dung", "thiet_bi[1].so_luong"]


def test_tc15_khong_tinh_hai_lan():
    kq = can_bang.tinh([_tb(), _tb(tinh_can_bang=False, p_do_kw=500)], 2000.0)
    assert kq.tong_uoc_tinh == 1000 and kq.thieu == [] and kq.theo_he_thong == {"bom": 1000.0}


def test_tc15_vuot_hoa_don_khong_co_so():
    kq = can_bang.tinh([_tb(p_do_kw=2)], 1000.0)
    assert kq.tong_uoc_tinh == 2000 and kq.chenh == -1000 and kq.khop == 0.5
    assert any("vượt" in w for w in kq.canh_bao)


def test_rong_hoac_khong_co_dlnl():
    assert can_bang.tinh([], 1000.0).khop is None
    assert can_bang.tinh([_tb()], None).khop is None
    assert can_bang.tinh([_tb()], 0).khop is None
