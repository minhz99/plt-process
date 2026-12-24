"""Hồ sơ dự án: TC11-TC14."""
from __future__ import annotations

import copy
import json
import os

import pytest

from modules.baocao_ktnl import ho_so


@pytest.fixture()
def du_an(tmp_path):
    folder = tmp_path / "da"
    ho_so.tao(str(folder))
    return folder


def test_tc14_tao_thu_muc_va_khoa_day_du(du_an):
    for sub in ("nguon", "anh", "ra"):
        assert (du_an / sub).is_dir()
    h = ho_so.doc(str(du_an))
    assert h == ho_so.rong()
    assert h["phien_ban"] == 1 and h["nganh"] is None and h["thiet_bi"] == [] and h["van_ban"] == {}
    assert len(ho_so.HE_THONG) == 14      # vòng sửa 2: thêm mã lanh
    assert ho_so.kiem(h) == []


def test_tc14_tao_de_bi_tu_choi_va_khong_de(du_an):
    path = du_an / "ho-so.json"
    path.write_text('{"nganh_nghe": "giữ nguyên"}', encoding="utf-8")
    with pytest.raises(ho_so.HoSoError):
        ho_so.tao(str(du_an))
    assert path.read_text(encoding="utf-8") == '{"nganh_nghe": "giữ nguyên"}'


def test_tc13_khoa_la_giu_va_tieng_viet_khong_escape(du_an):
    h = ho_so.doc(str(du_an))
    h["khoa_cua_thread_khac"] = {"a": [1, 2]}
    h["thong_tin_chung"]["khoa_la"] = "thử"
    h["nganh_nghe"] = "chế biến thủy sản"
    ho_so.ghi(str(du_an), h)
    raw = (du_an / "ho-so.json").read_text(encoding="utf-8")
    assert "chế biến thủy sản" in raw and "\\u" not in raw
    again = ho_so.doc(str(du_an))
    assert again["khoa_cua_thread_khac"] == {"a": [1, 2]}
    assert again["thong_tin_chung"]["khoa_la"] == "thử"
    assert ho_so.kiem(again) == []


def test_tc13_ghi_hong_giu_file_cu(du_an, monkeypatch):
    before = (du_an / "ho-so.json").read_bytes()
    names = sorted(os.listdir(du_an))
    monkeypatch.setattr(ho_so.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("đĩa đầy")))
    h = ho_so.rong()
    h["nganh_nghe"] = "mới"
    with pytest.raises(OSError):
        ho_so.ghi(str(du_an), h)
    assert (du_an / "ho-so.json").read_bytes() == before
    assert sorted(os.listdir(du_an)) == names


def test_doc_bom_bu_khoa(du_an):
    (du_an / "ho-so.json").write_text('{"thong_tin_chung": {"ten": "X"}}', encoding="utf-8-sig")
    h = ho_so.doc(str(du_an))
    assert h["thong_tin_chung"]["ten"] == "X" and h["thong_tin_chung"]["dia_chi"] is None
    assert h["anh"] == []


@pytest.mark.parametrize("noi_dung", ['{\n"a": ', "[1]", '{"phien_ban": 2}'])
def test_doc_hong_bi_tu_choi(du_an, noi_dung):
    (du_an / "ho-so.json").write_text(noi_dung, encoding="utf-8")
    with pytest.raises(ho_so.HoSoError) as exc:
        ho_so.doc(str(du_an))
    assert "ho-so.json" in str(exc.value)


@pytest.mark.parametrize("duong_dan", [
    "../x", "a/../../x", "a\\..\\..\\x", "/etc/passwd", "C:\\x", "C:/x", "c:x",
    "\\\\may\\x", "//may/x", "\\x", "", "   ", "a\x00b",
])
def test_tc11_duong_dan_ngoai_bi_tu_choi(du_an, duong_dan):
    with pytest.raises(ho_so.HoSoError):
        ho_so.duong_dan_trong(str(du_an), duong_dan)


def test_tc11_symlink_ra_ngoai_bi_tu_choi(du_an, tmp_path):
    outside = tmp_path / "ngoai"
    outside.mkdir()
    try:
        os.symlink(outside, du_an / "lien_ket", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("hệ thống không cho tạo symlink")
    with pytest.raises(ho_so.HoSoError):
        ho_so.duong_dan_trong(str(du_an), "lien_ket/x.png")


def test_tc11_duong_dan_hop_le(du_an):
    assert ho_so.duong_dan_trong(str(du_an), "nguon\\a.xlsx") == os.path.realpath(
        os.path.join(str(du_an), "nguon", "a.xlsx"))


@pytest.mark.parametrize("vi_tri, gia_tri", [
    (("thiet_bi",), [{"p_do_kw": "mười"}]),
    (("thiet_bi",), [{"p_do_kw": float("nan")}]),
    (("thiet_bi",), [{"p_do_kw": float("inf")}]),
    (("thiet_bi",), [{"so_luong": True}]),
    (("thiet_bi",), [{"so_luong": -1}]),
    (("thiet_bi",), [{"he_thong": "la_lung"}]),
    (("thiet_bi",), [{"gio_ngay": 25}]),
    (("thiet_bi",), [{"ngay_nam": 367}]),
    (("thiet_bi",), [{"he_so_su_dung": 1.01}]),
    (("thiet_bi",), ["chuỗi"]),
    (("qlnl", "chinh_sach"), 5),
    (("qlnl", "chinh_sach"), 1.5),
    (("thong_tin_chung", "ngay_bao_cao"), "20/11/2026"),
    (("thong_tin_chung", "ngay_bao_cao"), "2026-02-30"),
    (("thong_tin_chung",), []),
    (("anh",), [{"file": "anh/a.png", "muc": "cho_la"}]),
    (("anh",), [{"muc": "bia"}]),
    (("anh",), [{"file": "../a.png", "muc": "bia"}]),
    (("tep", "dlnl"), "/etc/passwd"),
    (("nganh",), "truong_hoc"),
    (("pham_vi",), "một chuỗi"),
    (("van_ban",), {"ch6.han-che": 3}),
    (("van_ban",), {"ch6.han-che": "a" * 200_000}),
])
def test_tc14_kiem_bao_loi(vi_tri, gia_tri):
    h = ho_so.rong()
    target = h
    for key in vi_tri[:-1]:
        target = target[key]
    target[vi_tri[-1]] = gia_tri
    errors = ho_so.kiem(h)
    assert errors and vi_tri[0] in errors[0], errors


@pytest.mark.parametrize("gia_tri", [["bom"], {"ma": "bom"}])
def test_tc14_he_thong_sai_kieu_bao_loi_khong_nem(gia_tri):
    h = ho_so.rong()
    h["thiet_bi"] = [{"ten": "x", "he_thong": gia_tri}]
    errors = ho_so.kiem(h)
    assert errors and "thiet_bi[0].he_thong" in errors[0]


def test_tc14_nguong_hop_le():
    h = ho_so.rong()
    h["thiet_bi"] = [{"gio_ngay": 24, "ngay_nam": 366, "he_so_su_dung": 1, "so_luong": 0}]
    h["qlnl"]["dau_tu"] = 4
    h["qlnl"]["chinh_sach"] = 0
    h["thong_tin_chung"].update(ngay_khao_sat_tu="2026-01-01", ngay_khao_sat_den="2026-01-01")
    assert ho_so.kiem(h) == []
    h["thong_tin_chung"]["ngay_khao_sat_tu"] = "2026-01-02"
    assert ho_so.kiem(h)


def test_tc14_kiem_file_thieu(du_an):
    h = ho_so.rong()
    h["tep"]["dlnl"] = "nguon/khong-co.xlsx"
    assert ho_so.kiem(h) == []
    assert "khong-co.xlsx" in ho_so.kiem(h, str(du_an))[0]


def test_tc12_gop_dien_cho_trong_khong_de():
    h = ho_so.rong()
    h["thong_tin_chung"]["ten"] = "Cũ"
    h["thiet_bi"] = [{"ten": "Bơm 1", "khu_vuc": "A", "p_do_kw": 5, "so_luong": None}]
    h["pham_vi"] = ["Hệ thống điện"]
    moi = {"phien_ban": 9, "nganh": "nha_may",
           "thong_tin_chung": {"ten": "Mới", "dia_chi": "Đ", "email": None},
           "thiet_bi": [{"ten": " bơm  1 ", "khu_vuc": "a", "p_do_kw": 7, "so_luong": 2},
                        {"ten": "Bơm 1", "khu_vuc": "B"}],
           "pham_vi": ["hệ thống  điện", "Khí nén"]}
    before, before_moi = copy.deepcopy(h), copy.deepcopy(moi)
    out, conflicts = ho_so.gop(h, moi, "tệp-a")
    assert h == before and moi == before_moi
    assert out["nganh"] == "nha_may" and out["phien_ban"] == 1
    assert out["thong_tin_chung"]["ten"] == "Cũ" and out["thong_tin_chung"]["dia_chi"] == "Đ"
    assert out["thiet_bi"][0]["p_do_kw"] == 5 and out["thiet_bi"][0]["so_luong"] == 2
    assert [t["khu_vuc"] for t in out["thiet_bi"]] == ["A", "B"]
    assert out["pham_vi"] == ["Hệ thống điện", "Khí nén"]
    by_key = {c["khoa"]: c for c in conflicts}
    assert by_key["thong_tin_chung.ten"] == {"khoa": "thong_tin_chung.ten", "cu": "Cũ", "moi": "Mới",
                                             "nguon": "tệp-a"}
    assert by_key["thiet_bi[0].p_do_kw"]["moi"] == 7


def test_tc12_gop_khac_kieu_la_xung_dot():
    h = ho_so.rong()
    out, conflicts = ho_so.gop(h, {"pham_vi": "chữ"}, "n")
    assert out["pham_vi"] == [] or out["pham_vi"] == "chữ"
    h["pham_vi"] = ["a"]
    out, conflicts = ho_so.gop(h, {"pham_vi": "chữ"}, "n")
    assert out["pham_vi"] == ["a"] and conflicts[0]["khoa"] == "pham_vi"
    json.dumps(conflicts)
