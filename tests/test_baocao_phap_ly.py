"""Căn cứ pháp lý, hệ số phát thải, câu mẫu và lọc từ: TC9, TC10."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from modules.baocao_ktnl import mau_cau, phap_ly


def _ids(ngay, dung_cho="can_cu"):
    return {v["id"] for v in phap_ly.chon(dt.date.fromisoformat(ngay), dung_cho)}


def test_tc9_thong_tu_kiem_toan_dung_nguong():
    assert "tt-25-2020" in _ids("2026-11-19") and "tt-64-2026" not in _ids("2026-11-19")
    assert "tt-64-2026" in _ids("2026-11-20") and "tt-25-2020" not in _ids("2026-11-20")


def test_tc9_dinh_muc_va_nghi_dinh():
    assert "tt-70-2026" not in _ids("2026-12-15") and "tt-70-2026" in _ids("2026-12-16")
    assert "nd-21-2011" in _ids("2026-01-20") and "nd-30-2026" not in _ids("2026-01-20")
    assert "nd-30-2026" in _ids("2026-01-21") and "nd-21-2011" not in _ids("2026-01-21")


def test_tc9_chat_luong_dien_thay_the():
    assert _ids("2025-01-31", "chat_luong_dien") == {"tt-39-2015", "tt-30-2019"}
    assert _ids("2025-02-01", "chat_luong_dien") == {"tt-05-2025"}


def test_tc9_he_so_luoi():
    assert phap_ly.he_so_luoi(dt.date(2026, 9, 29))["gia_tri"] == 0.6592
    new = phap_ly.he_so_luoi(dt.date(2026, 9, 30))
    assert new["gia_tri"] == 0.6187 and new["so_hieu"] == "11232/BNNMT-BĐKH"


def test_ngay_ap_dung():
    assert phap_ly.ngay_ap_dung({"thong_tin_chung": {"ngay_bao_cao": "2026-11-19"}}) == dt.date(2026, 11, 19)
    assert phap_ly.ngay_ap_dung({"thong_tin_chung": {}}) == dt.date.today()


def _excel(value, attr):
    return SimpleNamespace(**{attr: {"co2": {"điện": value}}})


@pytest.mark.parametrize("value", [0.6592, 0.0006592, 659.2])
def test_tc10_he_so_lech_co_canh_bao(value):
    d = dt.date(2026, 12, 1)
    out = phap_ly.canh_bao_he_so(d, _excel(value, "factors"), _excel(value, "constants"))
    assert len(out) == 2
    assert all("0,6592" in w and "0,6187" in w and "giữ nguyên" in w for w in out)


@pytest.mark.parametrize("value", [0.6187, 0.0006187, 618.7])
def test_tc10_he_so_dung_khong_canh_bao(value):
    d = dt.date(2026, 12, 1)
    assert phap_ly.canh_bao_he_so(d, _excel(value, "factors"), _excel(value, "constants")) == []
    assert phap_ly.canh_bao_he_so(d, None, None) == []


@pytest.mark.parametrize("nganh", ["benh_vien", "toa_nha", None])
def test_tc16_loc_tu_on_dinh_va_giu_ten_rieng(nganh):
    loc = mau_cau.LocTu(nganh, [mau_cau.TU_NGANH["benh_vien"]["co_so"] + " Ví dụ", "Công ty Tư vấn Ví dụ"], [])
    text = ("Công ty Công ty Tư vấn Ví dụ hỗ trợ Công ty; CÔNG TY và công ty; "
            "Công ty Bệnh viện Ví dụ. Kế hoạch: hoạt động sản xuất kinh doanh.")
    once = loc(text)
    assert loc(once) == once
    assert "Công ty Tư vấn Ví dụ" in once
    assert "Công ty" not in once.replace("Công ty Tư vấn Ví dụ", "")
    assert "công ty" not in once


def test_dien_thieu_thanh_giu_cho_va_khong_bia():
    text, missing = mau_cau.dien("ch2.co-so", None, {})
    assert missing == ["ten", "dia_chi"] and text.count("[Cần bổ sung:") == 2
    text, missing = mau_cau.dien("ch1.gioi-thieu", "benh_vien",
                                 {"ten": "{dia_chi}", "dia_chi": "B", "nganh_nghe": "C"})
    assert missing == [] and text.startswith("{dia_chi} có địa chỉ tại B") and "Bệnh viện" in text
