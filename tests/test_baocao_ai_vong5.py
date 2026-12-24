"""Đợt 2, vòng sửa 5 và 6: tái hiện các lỗi reviewer nêu (dữ liệu tổng hợp)."""
from __future__ import annotations

import datetime
import random
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.baocao_ktnl import (dan_chung, du_kien, ghep, ho_so, nguon, trich_xuat, viec, viet)
from tests.baocao_mau import du_an_ai, muc_trich


def _kew(h, ten, p):
    result = viec.ApDung()
    trich_xuat._ghi_kew(h, {"name": ten, "excel_params": {"p": p}}, result)
    return result


def _du_an(tmp_path, dong):
    folder = du_an_ai(tmp_path / "p", dong)
    nguon.quet(folder)
    return folder


def _ap(folder, *muc, nhom="thiet-bi"):
    goi = next(g for g in viec.goi_viec(folder, "trich", tat_ca=True) if g.nhom == nhom)
    return viec.ap_dung(folder, goi, {"muc": list(muc)})


def _tb(ma, ten, quote_ten, p, quote_p):
    return {"khoa": "thiet_bi", "gia_tri": {"ten": ten, "p_dinh_muc_kw": p}, "dan_chung": [
        {"truong": "ten", "nguon": ma, "trich_dan": quote_ten},
        {"truong": "p_dinh_muc_kw", "nguon": ma, "trich_dan": quote_p}]}


def _doi_nguon(folder, dong):
    Path(folder, "nguon", "tai-lieu.txt").write_text("\n".join(dong), encoding="utf-8")
    nguon.quet(folder)
    return trich_xuat.don_nguon(folder)


# A: vết KEW của hàng mới

def test_a_nap_lai_so_do_moi_thay_duoc():
    h = ho_so.rong()
    _kew(h, "Bơm A", 10)
    assert all(viec.la_may(h, k) for k in h["vet"])
    viec.cap_nhat_vet(h)
    _kew(h, "Bơm A", 12)
    assert h["thiet_bi"][0]["p_do_kw"] == 12


def test_a_vet_rong_da_lo_ghi_van_nhan():
    h = ho_so.rong()
    _kew(h, "Bơm A", 10)
    for entry in h["vet"].values():
        entry["hang"] = ["", ""]
    assert viec.la_may(h, "thiet_bi[0].p_do_kw")


# B: chỉ coi là dời khi cả đoạn cũ có ở mã khác

@pytest.mark.parametrize("co_bam", [True, False])
def test_b_trich_dan_ngan_o_dong_khac_khong_phai_dong_doi(tmp_path, co_bam):
    dong = ["Máy bơm A công suất 15 kW", "Máy bơm B công suất 15 kW"]
    folder = _du_an(tmp_path, dong)
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 15, "15 kW"))
    if not co_bam:
        h = ho_so.doc(folder)
        for entry in h["vet"].values():
            entry.pop("doan", None)
        ho_so.ghi(folder, h)
    _doi_nguon(folder, ["Máy bơm A công suất 18 kW", dong[1]])
    h = ho_so.doc(folder)
    assert h["thiet_bi"] == [{"ten": "Máy bơm A"}]


def test_b_dong_doi_lien_tiep_khong_nhay_day_chuyen(tmp_path):
    dong = ["Máy bơm A công suất 15 kW", "Máy bơm B công suất 22 kW"]
    folder = _du_an(tmp_path, dong)
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 15, "15 kW"),
        _tb("T01#d2", "Máy bơm B", "Máy bơm B", 22, "22 kW"))
    assert _doi_nguon(folder, ["Dòng mới", *dong]) == []
    h = ho_so.doc(folder)
    assert [h["vet"][f"thiet_bi[{i}].ten"]["nguon"] for i in (0, 1)] == ["T01#d2", "T01#d3"]
    assert sorted(r["nguon"] for v in h["da_nap"]["ai"].values() for r in v) == \
        ["T01#d2", "T01#d3"]


def test_b_dong_chen_tren_van_tim_dung_dong_cu(tmp_path):
    dong = ["Máy bơm A công suất 15 kW"]
    folder = _du_an(tmp_path, dong)
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 15, "15 kW"))
    _doi_nguon(folder, ["Máy quạt C công suất 15 kW", *dong])
    assert ho_so.doc(folder)["vet"]["thiet_bi[0].p_dinh_muc_kw"]["nguon"] == "T01#d2"


# C: trùng tên khác dòng

def test_c_hai_goi_trung_ten_khac_dong_deu_duoc_nap(tmp_path):
    dong = ["Động cơ băng tải công suất 15 kW", "Động cơ băng tải công suất 22 kW"]
    folder = _du_an(tmp_path, dong)
    for i, p in enumerate((15, 22)):
        _ap(folder, _tb(f"T01#d{i + 1}", "Động cơ băng tải", "Động cơ băng tải", p, dong[i]))
    assert [r["p_dinh_muc_kw"] for r in ho_so.doc(folder)["thiet_bi"]] == [15, 22]


def test_c_hang_da_xoa_roi_dong_doi_cho_khong_quay_lai(tmp_path):
    dong = ["Máy bơm A công suất 15 kW"]
    folder = _du_an(tmp_path, dong)
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 15, "15 kW"))
    h = ho_so.doc(folder)
    h["thiet_bi"] = []
    ho_so.ghi(folder, h)
    _doi_nguon(folder, ["Dòng mới", *dong])
    _ap(folder, _tb("T01#d2", "Máy bơm A", "Máy bơm A", 15, "15 kW"))
    assert ho_so.doc(folder)["thiet_bi"] == []


# D: đơn vị đứng sau số trong số liệu

@pytest.mark.parametrize("cau", [
    "Máy chạy 8 giờ/ngày, 300 ngày/năm.", "Trạm nhận điện 22 kV, hạ xuống 0,4 kV và 400 V.",
])
def test_d_so_trung_voi_so_khac_van_dung(cau):
    ng = SimpleNamespace(ho_so={
        "thiet_bi": [{"ten": "Bơm", "he_thong": "bom", "p_dinh_muc_kw": 8, "gio_ngay": 8,
                      "ngay_nam": 300}],
        "chieu_sang_do": [{"khu_vuc": "Xưởng", "lux_do": 300}],
        "may_bien_ap": [{"ten": "T1", "s_kva": 22, "dien_ap_vao": "22", "dien_ap_ra": 0.4},
                        {"ten": "T2", "s_kva": 400, "dien_ap_ra": "400"}]},
        gp=None, can_bang=None)
    facts = du_kien.he_thong(ng, "bom") + du_kien.he_thong(ng, "chieu_sang") \
        + du_kien.nguon_dien(ng)
    goi = SimpleNamespace(rieng={"toi_thieu": 1, "toi_da": 500, "facts": facts, "chu": ""})
    assert viet.kiem_chu(goi, cau, "nha_may", datetime.date(2026, 1, 1)) == []


# E: ô người xoá trống

def test_e_o_xoa_trong_khong_dien_lai_du_trich_dan_khac_chu(tmp_path):
    dong = ["Máy bơm A công suất 15 kW"]
    folder = _du_an(tmp_path, dong)
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 15, dong[0]))
    h = ho_so.doc(folder)
    h["thiet_bi"][0]["p_dinh_muc_kw"] = None
    ho_so.ghi(folder, h)
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 15, "15 kW"))
    assert ho_so.doc(folder)["thiet_bi"][0]["p_dinh_muc_kw"] is None


def test_e_gia_tri_doi_tai_dong_cu_van_dien_lai(tmp_path):
    dong = ["Máy bơm A công suất 15 kW"]
    folder = _du_an(tmp_path, dong)
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 15, dong[0]))
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 15, "15 kW"))
    _doi_nguon(folder, ["Máy bơm A công suất 18 kW"])
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 18, "18 kW"))
    assert ho_so.doc(folder)["thiet_bi"][0]["p_dinh_muc_kw"] == 18


# F, G: tên riêng

def test_f_tu_chung_va_viet_tat():
    chu = ("Đề nghị Ban, Phòng, Tổ, Khu, Xưởng, Kho, Trạm, Bộ, Tủ, Máy theo dõi PV, VFD, HP, "
           "LNG, KPI, PDCA, EnPI, ESCO, HVAC, UPS.")
    assert dan_chung.ten_la(chu, "") == []


def test_g_don_vi_khong_phai_ma():
    assert dan_chung.ten_la("Diện tích tính theo m² và m³, bơm 15kW.", "bơm 15 kW") == []
    assert dan_chung.ten_la("Sàn 200m² có máy GA37.", "sàn 200 m2") == ["GA37"]


# H: da_nap không làm đổi bản nháp

def test_h_da_nap_khong_vao_khoa_nhap_va_chu_giu(tmp_path):
    folder = du_an_ai(tmp_path / "p")
    khoa = ghep._khoa_nhap(folder)
    h = ho_so.doc(folder)
    h["da_nap"] = {"ai": {"x": [{"nguon": "T01#d1", "o": {"ten": "Công ty"}}]}}
    ho_so.ghi(folder, h)
    assert ghep._khoa_nhap(folder) == khoa
    assert ghep._chu_giu(SimpleNamespace(ho_so=h)) == ghep._chu_giu(
        SimpleNamespace(ho_so={k: v for k, v in h.items() if k != "da_nap"}))


# I: điền khu vực không làm mất vết

def test_i_khu_vuc_trong_thanh_co_van_cung_hang():
    h = ho_so.rong()
    _kew(h, "Bơm A", 10)
    h["thiet_bi"][0]["khu_vuc"] = "Xưởng 1"
    assert viec.la_may(h, "thiet_bi[0].p_do_kw")


# J: dòng khảo sát đã xoá

def test_j_dong_khao_sat_da_xoa_khong_quay_lai(tmp_path):
    dong = ["Khảo sát hiện trạng: đường ống khí nén bị rò"]
    folder = _du_an(tmp_path, dong)
    muc = muc_trich("khao_sat", {"noi_dung": "đường ống khí nén bị rò"}, "T01#d1", dong[0])
    _ap(folder, muc, nhom="danh-gia")
    h = ho_so.doc(folder)
    assert h["khao_sat"]
    h["khao_sat"] = []
    ho_so.ghi(folder, h)
    _ap(folder, muc, nhom="danh-gia")
    assert ho_so.doc(folder)["khao_sat"] == []
    _doi_nguon(folder, ["Dòng mới", *dong])
    _ap(folder, muc_trich("khao_sat", {"noi_dung": "đường ống khí nén bị rò"}, "T01#d2",
                          dong[0]), nhom="danh-gia")
    assert ho_so.doc(folder)["khao_sat"] == []


# K: cụm số trọn trong đoạn gốc

@pytest.mark.parametrize("gia_tri,quote,doan,dat", [
    ("0909 123", "DĐ 0909 123", "DĐ 0909 123 456", False),
    ("0909 123 456", "DĐ 0909 123 456", "DĐ 0909 123 456", True),
    ("02773764688", "02773764688", "02773764688 0909123456", True),
])
def test_k_cum_so_tron_trong_doan(gia_tri, quote, doan, dat):
    r = dan_chung.kiem_truong("thong_tin_chung", "dien_thoai", "x", gia_tri,
                              [{"truong": "dien_thoai", "nguon": "T01#d1", "trich_dan": quote}],
                              {"T01#d1": doan})
    assert (r.loi is None) is dat


# L: nguồn cấp

@pytest.mark.parametrize("ten", ["Tủ MSB", "Tủ LV 1", "Tủ hạ thế", "Trạm điện"])
def test_l_nguon_cap_khong_tinh_can_bang(ten):
    h = ho_so.rong()
    _kew(h, ten, 10)
    assert h["thiet_bi"][0].get("tinh_can_bang") is False


# Vòng 6

# M: cột STT được đánh lại khi chèn dòng

def _bom_c(ma, p):
    return _tb(ma, "Bơm C", "Tên: Bơm C", p, f"Công suất (kW): {p}")


def _stt(n, ten, p):
    return f"STT: {n} | Tên: {ten} | Công suất (kW): {p}"


@pytest.mark.parametrize("p_moi", [15, 18])
def test_m_danh_lai_stt_khong_them_hang(tmp_path, p_moi):
    folder = _du_an(tmp_path, [_stt(1, "Bơm A", 11), _stt(2, "Bơm C", 15)])
    _ap(folder, _bom_c("T01#d2", 15))
    h = ho_so.doc(folder)
    h["thiet_bi"][0]["so_luong"] = 2
    ho_so.ghi(folder, h)
    _doi_nguon(folder, [_stt(1, "Bơm A", 11), _stt(2, "Bơm B", 7), _stt(3, "Bơm C", p_moi)])
    assert ho_so.doc(folder)["vet"]["thiet_bi[0].ten"]["nguon"] == "T01#d3"
    _ap(folder, _bom_c("T01#d3", p_moi))
    h = ho_so.doc(folder)
    assert h["thiet_bi"] == [{"ten": "Bơm C", "p_dinh_muc_kw": p_moi, "so_luong": 2}]
    # băm đoạn đã cập nhật: lần sau dời nguyên dòng vẫn theo được
    assert _doi_nguon(folder, ["Ghi chú", _stt(1, "Bơm A", 11), _stt(2, "Bơm B", 7),
                               _stt(3, "Bơm C", p_moi)]) == []
    assert ho_so.doc(folder)["vet"]["thiet_bi[0].ten"]["nguon"] == "T01#d4"


# N: hai dòng giống hệt nhau cùng dời

@pytest.mark.parametrize("truoc,sau,ma", [
    (["{d}", "{d}"], ["Dòng mới", "{d}", "{d}"], ["T01#d2", "T01#d3"]),
    (["{d}", "Ghi chú", "{d}"], ["Dòng mới", "{d}", "Ghi chú", "{d}"], ["T01#d2", "T01#d4"]),
])
def test_n_hai_dong_giong_nhau_cung_doi(tmp_path, truoc, sau, ma):
    d = "Máy bơm A công suất 15 kW"
    folder = _du_an(tmp_path, [x.format(d=d) for x in truoc])
    cu = [f"T01#d{i + 1}" for i, x in enumerate(truoc) if x == "{d}"]
    muc = [_tb(c, "Máy bơm A", "Máy bơm A", 15, "15 kW") for c in cu]
    _ap(folder, *muc)
    assert len(ho_so.doc(folder)["thiet_bi"]) == 2
    _doi_nguon(folder, [x.format(d=d) for x in sau])
    h = ho_so.doc(folder)
    assert [h["vet"][f"thiet_bi[{i}].ten"]["nguon"] for i in (0, 1)] == ma
    assert sorted(r["nguon"] for v in h["da_nap"]["ai"].values() for r in v) == ma
    _ap(folder, *[_tb(c, "Máy bơm A", "Máy bơm A", 15, "15 kW") for c in ma])
    assert len(ho_so.doc(folder)["thiet_bi"]) == 2


# O: điện áp vào ghi trần

@pytest.mark.parametrize("vao,ra,cau", [
    ("110", "22", "110 kV"), ("110", "0,4", "110 kV"), ("220", "400", "220"),
    ("220", None, "220"), ("22", "0,4", "22 kV"), ("22000", "0,4", "22000"),
])
def test_o_dien_ap_vao_khong_chac_thi_khong_gan_don_vi(vao, ra, cau):
    out = du_kien._co_don_vi_ap({"dien_ap_vao": vao, "dien_ap_ra": ra})
    assert out["dien_ap_vao"] == cau


# P: gỡ giá trị thì quên theo mã đoạn và tên, dù người đã điền khu vực

def test_p_dien_khu_vuc_roi_nguon_doi_van_dien_lai(tmp_path):
    dong = ["Máy bơm A công suất 15 kW"]
    folder = _du_an(tmp_path, dong)
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 15, dong[0]))
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 15, "15 kW"))
    h = ho_so.doc(folder)
    h["thiet_bi"][0]["khu_vuc"] = "Xưởng 1"
    ho_so.ghi(folder, h)
    _doi_nguon(folder, ["Máy bơm A công suất 18 kW"])
    _ap(folder, _tb("T01#d1", "Máy bơm A", "Máy bơm A", 18, "18 kW"))
    assert ho_so.doc(folder)["thiet_bi"] == [
        {"ten": "Máy bơm A", "p_dinh_muc_kw": 18, "khu_vuc": "Xưởng 1"}]


# Vòng 7: dời theo cả hàng

def _dong(n, ten, p, stt):
    goc = f"Tên: {ten} | Công suất (kW): {p}"
    return f"STT: {n} | {goc}" if stt else goc


def _bang(ds, stt):
    return [_dong(n, ten, p, stt) for n, (ten, p) in enumerate(ds, 1)]


def _nap(folder, ds):
    if ds:
        _ap(folder, *[_tb(f"T01#d{n}", ten, f"Tên: {ten}", p, f"Công suất (kW): {p}")
                      for n, (ten, p) in enumerate(ds, 1)])


def _cap(h):
    return sorted(((r.get("ten"), r.get("p_dinh_muc_kw")) for r in h["thiet_bi"]), key=str)


def _danh_dau(folder, chi_so):
    h = ho_so.doc(folder)
    for i in chi_so:
        h["thiet_bi"][i]["so_luong"] = 100 + i
    ho_so.ghi(folder, h)


_QUAT = [("Bơm A", 11), ("Quạt hút", 15), ("Quạt hút", 22)]


@pytest.mark.parametrize("sau", [
    [("Bơm B", 7), *_QUAT],                       # chèn trên
    [("Quạt hút", 22), *_QUAT],                   # chèn trùng công suất với dòng dưới
    _QUAT[1:],                                    # xoá trên
    [_QUAT[0], _QUAT[2]],                         # xoá một quạt
])
@pytest.mark.parametrize("nguoi", [(), (1, 2)])
@pytest.mark.parametrize("stt", [True, False])
def test_q_doi_ca_hang(tmp_path, sau, nguoi, stt):
    folder = _du_an(tmp_path, _bang(_QUAT, stt))
    _nap(folder, _QUAT)
    _danh_dau(folder, nguoi)
    _doi_nguon(folder, _bang(sau, stt))
    _nap(folder, sau)
    h = ho_so.doc(folder)
    mat = [_QUAT[i] for i in nguoi if _QUAT[i] not in sau]     # hàng người giữ dù mất dòng
    assert _cap(h) == sorted([*sau, *mat], key=str)
    for i in nguoi:
        row = next(r for r in h["thiet_bi"] if r.get("so_luong") == 100 + i)
        assert (row["ten"], row["p_dinh_muc_kw"]) == _QUAT[i]


def test_r_xoa_mot_trong_hai_dong_giong_het(tmp_path):
    ds = [("Bơm A", 15), ("Bơm A", 15)]
    folder = _du_an(tmp_path, _bang(ds, False))
    _nap(folder, ds)
    out = _doi_nguon(folder, _bang(ds[:1], False))
    assert [m["loai"] for m in out] == ["can_xem"]
    _nap(folder, ds[:1])
    assert _cap(ho_so.doc(folder)) == ds[:1]


@pytest.mark.parametrize("vao,ra,cau", [("380", "24", ("380", "24")), ("220", "24", ("220", "24")),
                                        ("22", "0,4", ("22 kV", "0,4 kV"))])
def test_s_may_bien_ap_dieu_khien_khong_gan_kv(vao, ra, cau):
    out = du_kien._co_don_vi_ap({"dien_ap_vao": vao, "dien_ap_ra": ra})
    assert (out["dien_ap_vao"], out["dien_ap_ra"]) == cau


# T: ngẫu nhiên, seed cố định

def _ngau_nhien(rng):
    return (rng.choice(["Bơm A", "Quạt hút", "Máy nén"]), rng.choice([11, 15, 22]))


def test_t_bat_bien_khi_chen_xoa_doi_cho(tmp_path):
    loi = []
    for ca in range(200):
        rng = random.Random(ca)
        stt, co_nguoi = ca % 2 == 0, ca % 4 >= 2
        ds = [_ngau_nhien(rng) for _ in range(rng.randint(2, 6))]
        folder = _du_an(tmp_path / str(ca), _bang(ds, stt))
        _nap(folder, ds)
        dau = {}
        if co_nguoi:
            chon = rng.sample(range(len(ds)), rng.randint(1, 2))
            _danh_dau(folder, chon)
            dau = {100 + i: ds[i] for i in chon}
        lich_su = [list(ds)]
        for _buoc in range(2):
            for _op in range(rng.randint(1, 3)):
                op = rng.choice(["chen", "xoa", "doi"])
                if op == "chen":
                    ds.insert(rng.randint(0, len(ds)), _ngau_nhien(rng))
                elif op == "xoa" and len(ds) > 1:
                    del ds[rng.randrange(len(ds))]
                elif len(ds) > 1:
                    i, j = rng.sample(range(len(ds)), 2)
                    ds[i], ds[j] = ds[j], ds[i]
            lich_su.append(list(ds))
            _doi_nguon(folder, _bang(ds, stt))
            _nap(folder, ds)
        h = ho_so.doc(folder)
        con = {r["so_luong"]: (r.get("ten"), r.get("p_dinh_muc_kw")) for r in h["thiet_bi"]
               if r.get("so_luong")}
        thieu = Counter(ds) - Counter(_cap(h))
        dung = set(con) == set(dau) and all(con[k][0] == dau[k][0] for k in dau)
        if not co_nguoi:
            dung = dung and _cap(h) == sorted(ds, key=str)
        else:
            dung = dung and not thieu and len(h["thiet_bi"]) <= len(ds) + len(dau)
        if not dung:
            loi.append((ca, stt, lich_su, dau, _cap(h), con))
    assert not loi, f"{len(loi)} ca: {loi[:4]}"
