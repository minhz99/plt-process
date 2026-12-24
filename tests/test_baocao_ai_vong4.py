"""Đợt 2, vòng sửa 4: tái hiện các lỗi reviewer nêu (dữ liệu tổng hợp)."""
from __future__ import annotations

import datetime
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest

from modules.baocao_ktnl import anh, dan_chung, ho_so, nguon, trich_xuat, viec, viet
from tests.baocao_mau import anh_van, du_an_ai, muc_trich


def _kiem(truong, kieu, gia_tri, quote, doan=None, ds="thong_tin_chung"):
    return dan_chung.kiem_truong(ds, truong, kieu, gia_tri,
                                 [{"truong": truong, "nguon": "T01#d1", "trich_dan": quote}],
                                 {"T01#d1": doan or quote})


# 1: chép nguyên văn phải trọn từ, trọn số

@pytest.mark.parametrize("truong,kieu,gia_tri,quote", [
    ("ten", "s", "Bơm 1", "Bơm 15"),
    ("loai", "s", "2 kV", "cấp 22 kV"),
    ("ma_hieu", "x", "GA3", "máy GA37"),
    ("ma_hieu", "x", "GA", "máy GA37"),
    ("dien_thoai", "x", "0123456789", "Số 0123, phòng 456789"),
    ("ma_so_thue", "x", "0300111222", "MST 03001112229"),
    ("so_chung_chi", "x", "12", "chứng chỉ 12/2020"),
])
def test_1_cat_giua_tu_hay_so_bi_loai(truong, kieu, gia_tri, quote):
    assert _kiem(truong, kieu, gia_tri, quote).loi


@pytest.mark.parametrize("truong,kieu,gia_tri,quote", [
    ("ten", "s", "Bơm 15", "Bơm 15 (dự phòng)"),
    ("loai", "s", "22kV", "cấp 22 kV."),
    ("ma_hieu", "x", "GA 37", "máy GA37"),
    ("don_vi", "s", "lít", "20lít"),
    ("dien_thoai", "x", "02773764688", "ĐT: 02773.764.688 - Fax: 02773.764.689"),
    ("dien_thoai", "x", "0909 123 456", "Tel (028) 3822.1234, DĐ 0909 123 456"),
    ("dien_thoai", "x", "02773764688", "02773764688 0909123456"),
    ("so_chung_chi", "x", "KTV-012/2020", "Số: KTV-012/2020."),
])
def test_1_nguyen_van_van_nhan(truong, kieu, gia_tri, quote):
    assert _kiem(truong, kieu, gia_tri, quote).loi is None


# 2: chữ tự do

def test_2_chu_tu_do_kiem_ten_va_danh_dau_dien_dat_lai():
    doan = "Công ty sản xuất thức ăn chăn nuôi từ năm 2007"
    bia = _kiem("gioi_thieu", "s", "Công ty thuộc tập đoàn Cargill", doan)
    assert bia.loi and "Cargill" in bia.loi
    lai = _kiem("gioi_thieu", "s", "Công ty chuyên làm thức ăn chăn nuôi", doan)
    assert lai.loi is None and lai.can_xem
    dung = _kiem("gioi_thieu", "s", "sản xuất thức ăn chăn nuôi", doan)
    assert dung.loi is None and not dung.can_xem


def test_2_ten_o_doan_khac_cung_tep_thi_can_xem():
    doan = {"T01#d1": "Công ty sản xuất thức ăn", "T01#d2": "Phục vụ vùng Tây Nam Bộ",
            "T02#d1": "Cargill"}
    dc = [{"truong": "gioi_thieu", "nguon": "T01#d1", "trich_dan": doan["T01#d1"]}]

    def kiem(gia_tri):
        return dan_chung.kiem_truong("thong_tin_chung", "gioi_thieu", "s", gia_tri, dc, doan)

    ngoai = kiem("Công ty sản xuất thức ăn cho vùng Tây Nam Bộ")
    assert ngoai.loi is None and "Tây Nam Bộ" in ngoai.can_xem
    assert kiem("Công ty thuộc Cargill").loi      # tên chỉ có ở tệp khác


def test_2_ten_tom_tat_co_hang_bia_thi_lay_trich_dan(tmp_path):
    dong = "Đã lắp biến tần cho quạt hút"
    folder = du_an_ai(tmp_path / "p", [dong])
    nguon.quet(folder)
    goi = next(g for g in viec.goi_viec(folder, "trich") if g.nhom == "danh-gia")
    viec.ap_dung(folder, goi, {"muc": [muc_trich(
        "giai_phap_da_lam", {"ten": "Lắp biến tần Danfoss"}, "T01#d1", dong)]})
    assert ho_so.doc(folder)["giai_phap_da_lam"][0]["ten"] == dong


# 3: tên riêng trong bài viết

@pytest.mark.parametrize("chu,ten", [
    ("Hitachi cung cấp máy.", "Hitachi"),
    ("Danfoss là hãng biến tần.", "Danfoss"),
    ("Atlas Copco cung cấp máy nén.", "Atlas"),
    ("Máy nén của hãng Siemens.", "Siemens"),
    ("Thiết bị GE đang dùng.", "GE"),
    ("Đèn LG được lắp.", "LG"),
])
def test_3_ten_la_bi_bat(chu, ten):
    assert ten in dan_chung.ten_la(chu, "máy nén khí biến tần đèn")


def test_3_viet_tat_nghe_va_tu_thuong_khong_bao_nham():
    chu = ("Theo số liệu, TOE, KTNL, TKNL, MBA, LED, VSD, THD, TDD, COP, EER, PID, ISO, DO, FO, "
           "LPG, CNG, IGBT ở chế độ Unload và Load. Trong năm, Công ty nên theo dõi. Khi cần, "
           "Nhà máy đo thêm. Sau đó, Chiller được xem xét. Hai máy ở khu II.")
    assert dan_chung.ten_la(chu, "công ty nhà máy") == []


# 4: ngày

@pytest.mark.parametrize("ngay,quote,dat", [
    ("2026-11-05", "ngày 05/11/2026", True),
    ("2026-05-11", "ngày 05/11/2026", False),
    ("2026-11-11", "tháng 11/2026", False),
    ("2026-11-05", "Ngày 5 tháng 11 năm 2026", True),
    ("2026-11-05", "2026-11-05", True),
    ("2020-12-31", "từ 01/01/2020-31/12/2020", True),
])
def test_4_ngay_dung_vi_tri(ngay, quote, dat):
    assert (_kiem("ngay_bao_cao", "date", ngay, quote).loi is None) is dat


# 5: KEW

def _kew(h, ten, p, dot=None):
    result = viec.ApDung()
    trich_xuat._ghi_kew(h, {"name": ten, "excel_params": {"p": p}}, result, dot)
    return result


@pytest.mark.parametrize("doi", ["xoa", "doi_ten"])
def test_5_hang_kew_da_xoa_hay_doi_ten_khong_quay_lai(doi):
    h = ho_so.rong()
    _kew(h, "Bơm A", 10)
    if doi == "xoa":
        h["thiet_bi"] = []
    else:
        h["thiet_bi"][0]["ten"] = "Bơm cấp nước"
    viec.cap_nhat_vet(h)
    result = _kew(h, "Bơm A", 10)
    assert len(h["thiet_bi"]) == (0 if doi == "xoa" else 1)
    assert not result.ghi and result.can_xem


def test_5_o_kew_nguoi_xoa_trong_khong_dien_lai():
    h = ho_so.rong()
    _kew(h, "Bơm A", 10)
    h["thiet_bi"][0].update(p_do_kw=None, so_luong=None)
    viec.cap_nhat_vet(h)
    _kew(h, "Bơm A", 10)
    assert h["thiet_bi"][0].get("p_do_kw") is None
    assert h["thiet_bi"][0].get("so_luong") is None


def _du_an_trich(tmp_path, dong):
    folder = du_an_ai(tmp_path / "p", dong)
    nguon.quet(folder)
    return folder


def _ap_tb(folder, *muc):
    goi = next(g for g in viec.goi_viec(folder, "trich", tat_ca=True) if g.nhom == "thiet-bi")
    return viec.ap_dung(folder, goi, {"muc": list(muc)})


def _bom(dong, ma="T01#d1", ten="Máy bơm A", p=15):
    return muc_trich("thiet_bi", {"ten": ten, "p_dinh_muc_kw": p}, ma, dong)


def test_5_hang_ai_da_xoa_khong_quay_lai_o_xoa_khong_dien_lai(tmp_path):
    dong = ["Máy bơm A công suất 15 kW", "Máy bơm B công suất 22 kW"]
    folder = _du_an_trich(tmp_path, dong)
    muc = [_bom(dong[0]), _bom(dong[1], "T01#d2", "Máy bơm B", 22)]
    _ap_tb(folder, *muc)
    h = ho_so.doc(folder)
    del h["thiet_bi"][0]
    h["thiet_bi"][0]["p_dinh_muc_kw"] = None
    ho_so.ghi(folder, h)
    _ap_tb(folder, *muc)
    assert ho_so.doc(folder)["thiet_bi"] == [{"ten": "Máy bơm B", "p_dinh_muc_kw": None}]


# 6: nguồn đổi

def _doi_nguon(folder, dong):
    Path(folder, "nguon", "tai-lieu.txt").write_text("\n".join(dong), encoding="utf-8")
    nguon.quet(folder)
    return trich_xuat.don_nguon(folder)


def test_6_dong_doi_cho_thi_cap_nhat_nguon(tmp_path):
    dong = ["Máy bơm A công suất 15 kW"]
    folder = _du_an_trich(tmp_path, dong)
    _ap_tb(folder, _bom(dong[0]))
    assert _doi_nguon(folder, ["Dòng mới", *dong]) == []
    h = ho_so.doc(folder)
    assert h["thiet_bi"] == [{"ten": "Máy bơm A", "p_dinh_muc_kw": 15}]
    assert h["vet"]["thiet_bi[0].ten"]["nguon"] == "T01#d2"
    _ap_tb(folder, _bom(dong[0], "T01#d2"))
    assert len(ho_so.doc(folder)["thiet_bi"]) == 1


def test_6_mat_ten_thi_xoa_ca_hang_va_trich_lai_duoc(tmp_path):
    dong = ["Máy bơm A", "công suất 15 kW"]
    folder = _du_an_trich(tmp_path, dong)
    muc = muc_trich("thiet_bi", {"ten": "Máy bơm A"}, "T01#d1", dong[0])
    muc["gia_tri"]["p_dinh_muc_kw"] = 15
    muc["dan_chung"].append({"truong": "p_dinh_muc_kw", "nguon": "T01#d2", "trich_dan": dong[1]})
    _ap_tb(folder, muc)
    assert _doi_nguon(folder, ["khác", dong[1]])
    assert ho_so.doc(folder)["thiet_bi"] == []
    _doi_nguon(folder, dong)
    _ap_tb(folder, muc)
    assert ho_so.doc(folder)["thiet_bi"] == [{"ten": "Máy bơm A", "p_dinh_muc_kw": 15}]


# 7: định danh hàng trong vết

def test_7_chen_hang_thi_gia_tri_nguoi_khong_thanh_cua_may():
    h = ho_so.rong()
    _kew(h, "Bơm A", 10)
    h["thiet_bi"].insert(0, {"ten": "Bơm người nhập", "p_do_kw": 10, "so_luong": 1})
    assert not viec.la_may(h, "thiet_bi[0].p_do_kw")
    viec.cap_nhat_vet(h)
    assert "thiet_bi[0].p_do_kw" not in h["vet"]


def test_7_vet_cu_khong_co_dinh_danh_van_doc_duoc():
    h = ho_so.rong()
    _kew(h, "Bơm A", 10)
    for entry in h["vet"].values():
        entry.pop("hang")
    assert viec.la_may(h, "thiet_bi[0].p_do_kw")


# 8, 9: khoá, ghi file

def test_8_khong_xoa_khoa_nguoi_khac_va_lam_moi_mtime(tmp_path, monkeypatch):
    path = tmp_path / "viec" / ".khoa"
    monkeypatch.setattr(viec, "KHOA_CU", 0.4)
    with viec.khoa_ghi(str(tmp_path)):
        os.utime(path, (1, 1))
        time.sleep(0.35)
        assert os.path.getmtime(path) > 1
    with viec.khoa_ghi(str(tmp_path)):
        path.write_text("cua-nguoi-khac")
    assert path.read_text() == "cua-nguoi-khac"


def test_8_nha_khoa_khi_unlink_bi_tu_choi_vai_lan(tmp_path, monkeypatch):
    path = tmp_path / "viec" / ".khoa"
    that, lan = os.unlink, []

    def unlink(p, *args, **kwargs):
        if str(p) == str(path) and len(lan) < 8:
            lan.append(p)
            raise PermissionError("đang được mở")
        return that(p, *args, **kwargs)

    with viec.khoa_ghi(str(tmp_path)):
        monkeypatch.setattr(viec.os, "unlink", unlink)
    assert len(lan) == 8 and not path.exists()


def test_8_nguoi_cho_khong_mo_khoa_con_moi(tmp_path, monkeypatch):
    path = tmp_path / "viec" / ".khoa"
    path.parent.mkdir()
    path.write_text("cua-nguoi-khac")
    mo = []
    monkeypatch.setattr(viec, "_ma_khoa", mo.append)
    monkeypatch.setattr(viec, "CHO_KHOA", 0.2)
    with pytest.raises(ho_so.HoSoError), viec.khoa_ghi(str(tmp_path)):
        pass
    assert mo == [] and path.exists()


def test_8_giai_ma_anh_ngoai_khoa(tmp_path, monkeypatch):
    folder = du_an_ai(tmp_path / "p", so_anh=1)
    nguon.quet(folder)
    goc = anh._ung_vien
    co_khoa = []

    def ung_vien(*args):
        co_khoa.append(Path(folder, "viec", ".khoa").exists())
        return goc(*args)

    monkeypatch.setattr(anh, "_ung_vien", ung_vien)
    anh.xep_theo_ten(folder)
    assert co_khoa == [False]


def test_9_replace_bi_tu_choi_thi_thu_lai(tmp_path, monkeypatch):
    that, lan = os.replace, []
    lock = threading.Lock()

    def replace(a, b):
        with lock:
            lan.append(1)
        if len(lan) < 3:
            raise PermissionError("đang đọc")
        that(a, b)

    monkeypatch.setattr(os, "replace", replace)
    ho_so.ghi_json(str(tmp_path / "a.json"), {"x": 1})
    assert len(lan) == 3 and json.loads((tmp_path / "a.json").read_text()) == {"x": 1}


# 10: tách tệp lỗi

def test_10_tep_loi_duoc_tach_lai_va_khong_go_gia_tri(tmp_path, monkeypatch):
    dong = ["Máy bơm A công suất 15 kW"]
    folder = _du_an_trich(tmp_path, dong)
    _ap_tb(folder, _bom(dong[0]))
    that = nguon._doan_text

    def hong(*args):
        raise OSError("tạm khoá")

    monkeypatch.setattr(nguon, "_doan_text", hong)
    Path(folder, "nguon", "tai-lieu.txt").write_text(dong[0] + "\nthêm", encoding="utf-8")
    for _ in range(2):
        kq = nguon.quet(folder)
        assert any("Không đọc được" in c for c in kq.canh_bao)
        assert kq.tep[0]["loi_doc"]
        assert trich_xuat.don_nguon(folder) == []
    assert ho_so.doc(folder)["thiet_bi"][0]["p_dinh_muc_kw"] == 15
    monkeypatch.setattr(nguon, "_doan_text", that)
    kq = nguon.quet(folder)
    assert "loi_doc" not in kq.tep[0] and kq.tep[0]["so_doan"] == 2


# 11, 12: KEW

def test_11_hai_excel_cung_ten_khong_ghi_de_qua_lai():
    h = ho_so.rong()
    for _lan in range(2):
        dot: dict = {}
        _kew(h, "Bơm A", 10, dot)
        result = _kew(h, "Bơm A", 12, dot)
        assert h["thiet_bi"][0]["p_do_kw"] == 10 and not result.ghi and result.can_xem


@pytest.mark.parametrize("ten,tong", [
    ("Tủ điện xưởng 1", True), ("Tủ tổng", True), ("Tủ phân phối 2", True),
    ("Trạm biến áp 1", True), ("Tổng cấp", True), ("Tủ lạnh", False), ("Tủ sấy", False),
    ("Trạm bơm", False),
])
def test_12_chi_nguon_cap_khong_tinh_can_bang(ten, tong):
    h = ho_so.rong()
    _kew(h, ten, 10)
    assert (h["thiet_bi"][0].get("tinh_can_bang") is False) is tong


# 13: cắt giới hạn phải cảnh báo

def test_13_cat_gioi_han_co_canh_bao(tmp_path, monkeypatch):
    monkeypatch.setattr(nguon, "MAX_CHU", 20)
    monkeypatch.setattr(nguon, "MAX_DONG_SHEET", 3)
    monkeypatch.setattr(nguon, "MAX_TRANG_PDF", 1)
    folder = du_an_ai(tmp_path / "p", ["a" * 50])
    wb = openpyxl.Workbook()
    for i in range(6):
        wb.active.append([f"dòng {i}"])
    wb.save(Path(folder, "nguon", "bang.xlsx"))
    import pypdfium2

    pdf = pypdfium2.PdfDocument.new()
    for _ in range(2):
        pdf.new_page(200, 200)
    pdf.save(str(Path(folder, "nguon", "hai-trang.pdf")))
    pdf.close()
    for _lan in range(2):       # lần sau dùng lại kết quả tách vẫn cảnh báo
        text = " ".join(nguon.quet(folder).canh_bao)
        assert "byte đầu" in text and "quá giới hạn" in text and "trang đầu" in text


def test_13_dong_trong_cuoi_sheet_khong_bao_nham(tmp_path, monkeypatch):
    monkeypatch.setattr(nguon, "MAX_DONG_TRONG", 3)
    folder = du_an_ai(tmp_path / "p")
    wb = openpyxl.Workbook()
    wb.active["A1"] = "x"
    wb.active["A20"].number_format = "0.00"
    wb.save(Path(folder, "nguon", "bang.xlsx"))
    assert nguon.quet(folder).canh_bao == []


# 14: liên kết trỏ ra ngoài (junction Windows không bị islink nhận ra)

def test_14_bo_tep_ngoai_thu_muc_du_an(tmp_path, monkeypatch):
    ngoai = tmp_path / "ngoai"
    ngoai.mkdir()
    (ngoai / "mat.txt").write_text("bí mật", encoding="utf-8")
    folder = du_an_ai(tmp_path / "p")
    try:
        os.symlink(ngoai, Path(folder, "nguon", "nối"), target_is_directory=True)
        os.symlink(ngoai / "mat.txt", Path(folder, "nguon", "tep.txt"))
    except (OSError, NotImplementedError):
        pytest.skip("không tạo được liên kết")
    monkeypatch.setattr(os.path, "islink", lambda p: False)
    kq = nguon.quet(folder)
    assert [t["duong_dan"] for t in kq.tep] == ["nguon/tai-lieu.txt"]
    assert sum("ra ngoài" in b["ly_do"] for b in kq.bo_qua) == 2


# 15: đơn vị trong bài viết

def _chu(them, facts):
    goi = SimpleNamespace(rieng={"toi_thieu": 1, "toi_da": 500, "facts": facts, "chu": ""})
    return viet.kiem_chu(goi, them, "nha_may", datetime.date(2026, 1, 1))


FACTS = ["Số đo: Bơm; P 15 kW; TDD 4,1%", "tong_toe = 4.634,2", "đầu tư 955,6 triệu đồng",
         "rọi 200 - 300 lux", "gio_ngay; giờ/ngày 8", "hoàn vốn 30,1 tháng"]


@pytest.mark.parametrize("chu", [
    "Bơm có công suất 15 MW.", "Tổng 4.634,2 kWh.", "Đầu tư 955,6 tỷ đồng.",
    "Hoàn vốn 30,1 năm.", "TDD 15%.",
])
def test_15_sai_don_vi_bi_loai(chu):
    assert any("đơn vị" in e for e in _chu(chu, FACTS))


@pytest.mark.parametrize("chu", [
    "Bơm có công suất 15 kW, TDD 4,1%.", "Tổng 4.634,2 TOE.", "Đầu tư 955,6 triệu đồng.",
    "Rọi từ 200 đến 300 lux.", "Chạy 8 giờ mỗi ngày.", "Hoàn vốn 30,1 tháng.",
])
def test_15_dung_don_vi(chu):
    assert _chu(chu, FACTS) == []


# 16: tên lấy từ trích dẫn

def test_16_ten_thay_bang_trich_dan_cat_80_ky_tu():
    dai = "Công ty đã lắp đặt thêm nhiều bộ biến tần " * 4
    ten = trich_xuat._cat_ten(dai.strip())
    assert len(ten) <= 80 and dai.startswith(ten + " ")
