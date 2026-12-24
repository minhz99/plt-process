"""Đợt 2, vòng sửa 1 (mục 6-8) và vòng sửa 2 (13 mục)."""
from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
from docx import Document
from PIL import Image

from modules.baocao_ktnl import (anh, dan_chung, du_kien, ho_so, kew_chen, mau_cau, nguon,
                                 trich_xuat, viec, viet)
from modules.baocao_ktnl.__main__ import main
from modules.baocao_ktnl.ghep import xuat_bao_cao
from tests.baocao_mau import CAU_AN_TOAN, anh_van, du_an_ai, mo, moi_chu, muc_trich


@pytest.fixture(autouse=True)
def _khong_word(monkeypatch):
    from modules.ktnl import word_post

    monkeypatch.setattr(word_post, "word_available", lambda: False)


def _du_an(tmp_path, dong, **kw):
    folder = du_an_ai(tmp_path / "p", dong, **kw)
    nguon.quet(folder)
    return folder


def _goi(folder, nhom, loai="trich"):
    goi = [g for g in viec.goi_viec(folder, loai, tat_ca=True) if g.nhom == nhom]
    assert goi, f"không có gói {nhom}"
    return goi[0]


def _ap(folder, nhom, *muc):
    return viec.ap_dung(folder, _goi(folder, nhom), {"muc": list(muc)})


def _ma(folder, ten_tep: str) -> str:
    return next(t["ma"] for t in nguon.chi_muc(folder)["tep"]
                if t["duong_dan"].endswith(ten_tep))


def _kiem(ds, truong, kieu, gia_tri, dong, **dv):
    return dan_chung.kiem_truong(ds, truong, kieu, gia_tri, [
        {"truong": truong, "nguon": "a", "trich_dan": dong, **dv}], {"a": dong})


# ══ vòng 1, mục 6: file của công cụ KEW ══

def _xlsx(path, sheets=("Sheet",), rows=(("cột", "giá trị"), ("x", 1))):
    wb = openpyxl.Workbook()
    wb.active.title = sheets[0]
    for name in sheets[1:]:
        wb.create_sheet(name)
    for row in rows:
        wb.active.append(list(row))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def _docx(path, text):
    d = Document()
    d.add_paragraph(text)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    d.save(path)


def _ten_kq() -> str:
    return next(iter(kew_chen._TIEN_TO.values())) + " vi du.docx"


def test_v1_6_thu_muc_ket_qua_kew_khong_gui_ai_va_khong_xep_anh(tmp_path):
    folder = du_an_ai(tmp_path / "p", ["Máy bơm công suất 15 kW"])
    kq = Path(folder, "nguon", "ket-qua")
    _docx(kq / _ten_kq(), "BIMAT docx")
    _xlsx(kq / "so-lieu.xlsx", rows=(("BIMAT", "xlsx"), ("a", 1)))
    (kq / "ghi-chu.txt").write_text("BIMAT txt", encoding="utf-8")
    anh_van(kq / "do-thi.png", 11)
    anh_van(Path(folder, "anh", "that.png"), 12)
    nguon.quet(folder)
    goi = viec.goi_viec(folder, "trich")
    assert goi and not any("BIMAT" in g.du_lieu for g in goi)
    gui = [a for g in viec.goi_viec(folder, "anh") for a in g.anh]
    assert [a["ma"] for a in gui] == [_ma(folder, "anh/that.png")]


@pytest.mark.parametrize("ten,sheets,loai", [
    ("NX MBA mau.xlsx", ("Sheet",), "kew_excel"),
    ("NX MBA mau.xlsm", ("Sheet",), "kew_excel"),
    ("so-do.xlsx", ("Tổn thất MBA", "TT MBA khô"), "kew_excel"),
    ("so-do.xlsx", ("Tổn thất MBA", "Khác"), "xlsx"),           # một sheet thì chưa đủ
    ("bang NX MBA.xlsx", ("Sheet",), "xlsx"),                   # không bắt đầu bằng NX MBA
])
def test_v1_6_nhan_workbook_mba(tmp_path, ten, sheets, loai):
    folder = du_an_ai(tmp_path / "p", ["x"])
    _xlsx(Path(folder, "nguon", ten), sheets, rows=(("BIMAT", "y"), ("a", 1)))
    nguon.quet(folder)
    assert next(t["loai"] for t in nguon.chi_muc(folder)["tep"]
                if t["duong_dan"].endswith(ten)) == loai
    gui = any("BIMAT" in g.du_lieu for g in viec.goi_viec(folder, "trich"))
    assert gui is (loai == "xlsx")


# ══ vòng 1, mục 7: đơn vị lạ ══

DV_LA = ["kWh", "BTU/h", "V", "A", "VA", "kvar", "m3/h", "%", "kWh/năm", "kcal", "RT"]


@pytest.mark.parametrize("dv", DV_LA)
@pytest.mark.parametrize("mau", ["Máy mẫu 50 {}", "Tên: Máy mẫu | Thông số ({}): 50"])
def test_v1_7_don_vi_khac_bi_loai(dv, mau):
    assert _kiem("thiet_bi", "p_dinh_muc_kw", "n", 50, mau.format(dv)).loi


def test_v1_7_khong_don_vi_bi_loai_con_truong_khong_can_thi_nhan():
    assert _kiem("thiet_bi", "p_dinh_muc_kw", "n", 50, "Máy mẫu 50").loi
    assert _kiem("thiet_bi", "so_luong", "n", 50, "Máy mẫu 50").loi is None
    assert _kiem("thiet_bi", "p_dinh_muc_kw", "n", 50, "Máy mẫu 50 kW").loi is None
    assert _kiem("thiet_bi", "tai_pct", "n", 50, "Mức tải 50 %").loi is None


# ══ vòng 1, mục 8: ưu tiên ảnh trong anh/ ══

def _tra(goi, tin=None, **doi):
    return {"anh": [{"ma": a["ma"], "muc": "bom", "chu_thich": "Cụm bơm", "chu_trong_anh": [],
                     "tin_cay": (tin or {}).get(a["ma"], 0.9), "dung": True, "ly_do": "x", **doi}
                    for a in goi.anh]}


def _xep(folder, tin=None, **doi):
    for g in viec.goi_viec(folder, "anh", tat_ca=True):
        viec.ap_dung(folder, g, _tra(g, tin, **doi))
    return ho_so.doc(folder)["anh"]


def test_v1_8_gan_trung_lay_ban_trong_anh(tmp_path):
    folder = du_an_ai(tmp_path / "p")
    anh_van(Path(folder, "nguon", "hinh", "to.png"), 5, size=(640, 480))
    anh_van(Path(folder, "anh", "nho.png"), 5, size=(160, 120))
    nguon.quet(folder)
    assert [r["file"] for r in _xep(folder)] == ["anh/nho.png"]


def test_v1_8_het_cho_uu_tien_anh_va_nguon_van_xep_duoc(tmp_path):
    folder = du_an_ai(tmp_path / "p")
    anh_van(Path(folder, "nguon", "hinh", "a.png"), 5)
    nguon.quet(folder)
    assert [r["file"] for r in _xep(folder)] == ["nguon/hinh/a.png"]
    anh_van(Path(folder, "anh", "b.png"), 9)
    nguon.quet(folder)
    viec.cau_hinh(folder, anh_moi_cho=1)
    tin = {_ma(folder, "a.png"): 0.99, _ma(folder, "b.png"): 0.6}
    assert [r["file"] for r in _xep(folder, tin)] == ["anh/b.png"]


# ══ vòng 2, mục 1: tên ghép khu_vuc ══

DONG_ROI = "Khu vực: Xưởng A | Vị trí: Bàn kiểm tra | Đo: 250 lux"


@pytest.mark.parametrize("ten", ["Xưởng A - Bàn kiểm tra", "Xưởng A, Bàn kiểm tra",
                                 "Xưởng A (Bàn kiểm tra)", "Xưởng A; Bàn kiểm tra"])
def test_v2_1_khu_vuc_ghep_nhan(tmp_path, ten):
    folder = _du_an(tmp_path, [DONG_ROI])
    _ap(folder, "chieu-sang", muc_trich("chieu_sang_do", {"khu_vuc": ten, "lux_do": 250},
                                        "T01#d1", DONG_ROI))
    assert ho_so.doc(folder)["chieu_sang_do"] == [{"khu_vuc": ten, "lux_do": 250}]


@pytest.mark.parametrize("ten", [
    "Xưởng A - Kho thành phẩm",          # mảnh sau bịa
    "Xưởng B - Bàn kiểm tra",            # mảnh đầu bịa
    "Xưởng A - Bàn kiểm tra - Tầng 2",   # một mảnh bịa có số
    "Xưởng A - Bàn kiể",                 # cắt giữa từ
    "Xưởng A Bàn kiểm tra",              # ghép không dấu phân cách
])
def test_v2_1_manh_bia_bi_loai(tmp_path, ten):
    folder = _du_an(tmp_path, [DONG_ROI])
    kq = _ap(folder, "chieu-sang", muc_trich("chieu_sang_do", {"khu_vuc": ten, "lux_do": 250},
                                             "T01#d1", DONG_ROI))
    assert ho_so.doc(folder)["chieu_sang_do"] == []
    assert any(m["loai"] == "bi_loai" for m in kq.can_xem)


def test_v2_1_truong_khac_khong_duoc_ghep():
    assert _kiem("thiet_bi", "ten", "s", "Xưởng A - Bàn kiểm tra", DONG_ROI).loi
    assert _kiem("chieu_sang_do", "lux_do", "n", 260, DONG_ROI).loi     # số bịa


# ══ vòng 2, mục 2: tên diễn đạt lại ══

VIEC = "Đã thực hiện: thay toàn bộ bóng huỳnh quang bằng đèn LED"


def _gp(ten, mo_ta=VIEC, dong=VIEC):
    gia_tri = {"ten": ten} if mo_ta is None else {"ten": ten, "mo_ta": mo_ta}
    return muc_trich("giai_phap_da_lam", gia_tri, "T01#d1", dong)


@pytest.mark.parametrize("ten", ["Cải tạo hệ thống chiếu sáng",
                                 "một hai ba bốn năm sáu bảy tám chín mười mươi mốt"])
def test_v2_2_ten_dien_dat_lai_nhan_va_ghi_can_xem(tmp_path, ten):
    assert len(ten.split()) <= 12
    folder = _du_an(tmp_path, [VIEC])
    kq = _ap(folder, "danh-gia", _gp(ten))
    assert ho_so.doc(folder)["giai_phap_da_lam"] == [{"ten": ten, "mo_ta": VIEC}]
    assert [(m["loai"], m["khoa"]) for m in kq.can_xem] == [("can_xem", "giai_phap_da_lam.ten")]


@pytest.mark.parametrize("ten", ["Thay 200 bóng đèn", "Cải tạo đèn LED T8",
                                 "a b c d e f g h i j k l m"])     # 13 từ
def test_v2_2_ten_co_so_hoac_qua_dai_thay_bang_trich_dan(tmp_path, ten):
    folder = _du_an(tmp_path, [VIEC])
    _ap(folder, "danh-gia", _gp(ten))
    assert ho_so.doc(folder)["giai_phap_da_lam"] == [{"ten": VIEC, "mo_ta": VIEC}]


def test_v2_2_cong_doan_cung_duoc(tmp_path):
    dong = "Quy trình: nguyên liệu được đưa vào máy trộn"
    folder = _du_an(tmp_path, [dong])
    _ap(folder, "van-hanh", muc_trich("cong_doan", {"ten": "Phối trộn", "mo_ta": dong},
                                      "T01#d1", dong))
    assert ho_so.doc(folder)["cong_doan"][0]["ten"] == "Phối trộn"


def test_v2_2_khong_co_trich_dan_that_thi_bo_va_khong_ap_cho_khoa_khac(tmp_path):
    folder = _du_an(tmp_path, [VIEC])
    bia = _gp("Cải tạo chiếu sáng", mo_ta=None, dong="Câu không có trong tài liệu")
    _ap(folder, "danh-gia", bia)
    _ap(folder, "thiet-bi", muc_trich("thiet_bi", {"ten": "Cụm đèn mới"}, "T01#d1", VIEC))
    h = ho_so.doc(folder)
    assert h["giai_phap_da_lam"] == [] and h["thiet_bi"] == []


def test_v2_2_mo_ta_co_so_bia_van_bi_loai(tmp_path):
    folder = _du_an(tmp_path, [VIEC])
    _ap(folder, "danh-gia", _gp("Cải tạo chiếu sáng", mo_ta="Đã thay 500 bóng"))
    assert ho_so.doc(folder)["giai_phap_da_lam"] == [{"ten": "Cải tạo chiếu sáng"}]


# ══ vòng 2, mục 3: cặp điện áp ══

@pytest.mark.parametrize("cap", ["22/0,4 kV", "22 / 0.4kV"])
@pytest.mark.parametrize("truong,gia_tri", [("dien_ap_vao", "22 kV"), ("dien_ap_ra", "0,4 kV"),
                                            ("dien_ap_ra", "0.4kV")])
def test_v2_3_cap_dien_ap_nhan(cap, truong, gia_tri):
    assert _kiem("may_bien_ap", truong, "x", gia_tri, f"MBA T1 điện áp {cap}").loi is None


@pytest.mark.parametrize("truong,gia_tri", [
    ("dien_ap_ra", "22 kV"), ("dien_ap_vao", "35 kV"), ("dien_ap_ra", "0,6 kV"),
    ("dien_ap_vao", "22 V"),
])
def test_v2_3_cap_dien_ap_sai_bi_loai(truong, gia_tri):
    assert _kiem("may_bien_ap", truong, "x", gia_tri, "MBA T1 điện áp 22/0,4 kV").loi


@pytest.mark.parametrize("gia_tri", ["0,4 kV", "0,4kV"])
def test_v2_3_cap_dien_ap_dao_nguoc_bi_loai(gia_tri):
    """"Vào là số đầu": số sau của cặp không được thành điện áp vào."""
    assert _kiem("may_bien_ap", "dien_ap_vao", "x", gia_tri, "MBA T1 điện áp 22/0,4 kV").loi


# ══ vòng 2, mục 4: số kiểu Việt ══

@pytest.mark.parametrize("dong,mong", [
    (["hệ số 12,5"], True), (["sản lượng 1.234.567"], True),
    (["công suất 1.600 kVA"], False),                          # không có dấu hiệu
    (["hệ số 12,5", "doanh thu 1,234.5"], False),              # lẫn kiểu Anh
])
def test_v2_4_dau_hieu_kieu_viet(dong, mong):
    assert dan_chung.kieu_viet(dong) is mong


@pytest.mark.parametrize("them,canh_bao", [
    (["Hệ số 12,5"], False), ([], True), (["Hệ số 12,5", "Tổng 1,234.5"], True)])
def test_v2_4_canh_bao_mo_ho_theo_ca_tep(tmp_path, them, canh_bao):
    dong = "Máy biến áp T1 công suất 1.600 kVA"
    folder = _du_an(tmp_path, [dong, *them])
    kq = _ap(folder, "dien", muc_trich("may_bien_ap", {"ten": "T1", "s_kva": 1600}, "T01#d1",
                                       dong))
    assert ho_so.doc(folder)["may_bien_ap"][0]["s_kva"] == 1600
    assert bool(kq.can_xem) is canh_bao


def test_v2_4_dau_hieu_o_tep_khac_khong_lan_sang(tmp_path):
    dong = "Máy biến áp T1 công suất 1.600 kVA"
    folder = du_an_ai(tmp_path / "p", [dong])
    Path(folder, "nguon", "z.txt").write_text("Máy biến áp phụ hệ số 12,5", encoding="utf-8")
    nguon.quet(folder)
    kq = _ap(folder, "dien", muc_trich("may_bien_ap", {"ten": "T1", "s_kva": 1600}, "T01#d1",
                                       dong))
    assert kq.can_xem


def test_v2_4_so_bia_van_bi_loai():
    dong = "Công suất 1.600 kVA"
    viet_ = frozenset({"a"})
    for so, loi in ((1600, False), (1.6, True), (16000, True)):
        kq = dan_chung.kiem_truong("may_bien_ap", "s_kva", "n", so, [
            {"truong": "s_kva", "nguon": "a", "trich_dan": dong}], {"a": dong}, viet=viet_)
        assert bool(kq.loi) is loi, so


# ══ vòng 2, mục 5: rọi dạng khoảng ══

@pytest.mark.parametrize("khoang", ["200 - 300 lux", "200-300 lux", "200 ÷ 300 lux",
                                    "200 ~ 300 lux", "200 đến 300 lux"])
def test_v2_5_can_duoi_duoc_nhan(khoang):
    assert _kiem("chieu_sang_do", "lux_yeu_cau", "n", 200, f"Yêu cầu {khoang}").loi is None


def test_v2_5_so_ngoai_khoang_don_vi_la_va_truong_khac_bi_loai():
    assert _kiem("chieu_sang_do", "lux_yeu_cau", "n", 250, "Yêu cầu 200 - 300 lux").loi
    assert _kiem("chieu_sang_do", "lux_yeu_cau", "n", 200, "Yêu cầu 200 - 300 lm").loi
    assert _kiem("chieu_sang_do", "lux_do", "n", 200, "Đo 200 - 300 lux").loi
    assert "cận dưới" in trich_xuat._chi_dan("chieu-sang")


def test_v2_5_can_tren_khong_thanh_yeu_cau():
    assert _kiem("chieu_sang_do", "lux_yeu_cau", "n", 300, "Yêu cầu 200 - 300 lux").loi


# ══ vòng 2, mục 6: xoay ảnh ══

def _anh_hai_mau(path, exif=None):
    im = Image.new("RGB", (200, 100), (255, 0, 0))
    im.paste((0, 0, 255), (100, 0, 200, 100))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, "JPEG", quality=95, **({"exif": exif} if exif else {}))


def _anh_trong_word(path):
    with zipfile.ZipFile(path) as z:
        ims = [Image.open(io.BytesIO(z.read(n))).convert("RGB") for n in z.namelist()
               if n.startswith("word/media/") and n.lower().endswith((".jpg", ".jpeg"))]
    assert len(ims) == 1
    return ims[0]


def _mau(im, x, y):
    r, _g, b = im.getpixel((int(im.width * x), int(im.height * y)))
    return "do" if r > 150 and b < 100 else "xanh"


@pytest.mark.parametrize("xoay,size,diem", [
    (None, (200, 100), ((.25, .5), (.75, .5))),
    (0, (200, 100), ((.25, .5), (.75, .5))),
    (90, (100, 200), ((.5, .25), (.5, .75))),       # đỏ lên trên
    (180, (200, 100), ((.75, .5), (.25, .5))),
    (270, (100, 200), ((.5, .75), (.5, .25))),      # đỏ xuống dưới
])
def test_v2_6_xoay_khi_chen_word_khong_sua_goc(tmp_path, xoay, size, diem):
    folder = du_an_ai(tmp_path / "p")
    goc = Path(folder, "anh", "a.jpg")
    _anh_hai_mau(goc)
    truoc = goc.read_bytes()
    nguon.quet(folder)
    rows = _xep(folder, **({} if xoay is None else {"xoay": xoay}))
    assert rows[0].get("xoay", 0) == (xoay or 0)
    assert not any("xoay" in e for e in ho_so.kiem(ho_so.doc(folder)))
    im = _anh_trong_word(xuat_bao_cao(folder, cap_nhat_word=False).path)
    assert im.size == size
    assert (_mau(im, *diem[0]), _mau(im, *diem[1])) == ("do", "xanh")
    assert goc.read_bytes() == truoc


def test_v2_6_exif_ap_truoc_xoay(tmp_path):
    folder = du_an_ai(tmp_path / "p")
    exif = Image.Exif()
    exif[0x0112] = 6                                    # quay 90 theo chiều kim đồng hồ
    _anh_hai_mau(Path(folder, "anh", "a.jpg"), exif)
    nguon.quet(folder)
    _xep(folder, xoay=90)
    im = _anh_trong_word(xuat_bao_cao(folder, cap_nhat_word=False).path)
    assert im.size == (200, 100) and (_mau(im, .25, .5), _mau(im, .75, .5)) == ("xanh", "do")


@pytest.mark.parametrize("xoay", [45, 360, -90, "90", True, 1.5])
def test_v2_6_xoay_sai_bi_tu_choi(tmp_path, xoay):
    folder = _du_an(tmp_path, ["x"], so_anh=1)
    g = viec.goi_viec(folder, "anh")[0]
    with pytest.raises(viec.KetQuaSai, match="xoay"):
        viec.ap_dung(folder, g, _tra(g, xoay=xoay))
    assert ho_so.doc(folder)["anh"] == []
    h = ho_so.doc(folder)
    h["anh"] = [{"file": "anh/anh0.png", "muc": "bom", "xoay": xoay}]
    assert any("xoay" in e for e in ho_so.kiem(h))


# ══ vòng 2, mục 7: trùng với thư mục KEW ══

def test_v2_7_ban_ngoai_thu_muc_kew_van_duoc_gui(tmp_path):
    folder = du_an_ai(tmp_path / "p", ["x"])
    kq = Path(folder, "nguon", "a-ket-qua")
    _docx(kq / _ten_kq(), "bảng")
    for path in (kq / "mo-ta.txt", Path(folder, "nguon", "z-tai-lieu", "mo-ta.txt"),
                 Path(folder, "nguon", "z-tai-lieu", "mo-ta-2.txt")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("Máy bơm DUYNHAT công suất 15 kW", encoding="utf-8")
    nguon.quet(folder)
    gui = "\n".join(g.du_lieu for g in viec.goi_viec(folder, "trich") if g.nhom == "thiet-bi")
    assert gui.count("DUYNHAT") == 1                # có gửi, và hai bản ngoài chỉ gửi một
    trung = [t["duong_dan"] for t in nguon.chi_muc(folder)["tep"]
             if t["duong_dan"].startswith("nguon/z-tai-lieu") and t["trung_voi"]]
    assert len(trung) == 1


# ══ vòng 2, mục 8: nop ══

DONG_NOP = ["Máy bơm A công suất 15 kW", "Máy bơm B công suất 1.234 kW"]


def _tb(i, ten, p):
    return muc_trich("thiet_bi", {"ten": ten, "p_dinh_muc_kw": p}, f"T01#d{i}", DONG_NOP[i - 1])


def _nop(folder, tmp_path, capsys, noi_dung, *them):
    path = tmp_path / "kq.json"
    path.write_text(noi_dung if isinstance(noi_dung, str)
                    else json.dumps(noi_dung, ensure_ascii=False), encoding="utf-8")
    capsys.readouterr()
    code = main(["nop", folder, _goi(folder, "thiet-bi").ma, str(path), *them])
    return code, capsys.readouterr().out


def test_v2_8_nhan_du_ma_0_va_dong_tong(tmp_path, capsys):
    folder = _du_an(tmp_path, DONG_NOP)
    code, out = _nop(folder, tmp_path, capsys, {"muc": [_tb(1, "Máy bơm A", 15)]})
    assert code == 0
    assert out.strip().splitlines()[-1] == "Nhận 1 mục, bỏ 0 mục, 0 trường"


def test_v2_8_bo_muc_ma_3_gop_thong_bao(tmp_path, capsys):
    folder = _du_an(tmp_path, DONG_NOP)
    xau = {"khoa": "khoa_la", "gia_tri": {"a": 1}, "dan_chung": []}
    code, out = _nop(folder, tmp_path, capsys,
                     {"muc": [_tb(1, "Máy bơm A", 99), xau, xau, xau]})
    assert code == 3
    assert out.strip().splitlines()[-1] == "Nhận 1 mục, bỏ 3 mục, 1 trường"
    assert "(x3)" in out and out.count("khoa_la") == 1
    assert "nộp lại" in out and "chỉ gửi các mục bị bỏ" in out


@pytest.mark.parametrize("noi_dung", ["không phải json", '{"muc": "x"}', "[]"])
def test_v2_8_tu_choi_toan_bo_ma_1(tmp_path, capsys, noi_dung):
    folder = _du_an(tmp_path, DONG_NOP)
    code, _out = _nop(folder, tmp_path, capsys, noi_dung)
    assert code == 1 and ho_so.doc(folder)["thiet_bi"] == []


def test_v2_8_nop_lai_mot_phan_khong_mat_khong_nhan_doi(tmp_path, capsys):
    folder = _du_an(tmp_path, DONG_NOP)
    code, _ = _nop(folder, tmp_path, capsys,
                   {"muc": [_tb(2, "Máy bơm B", 1234), _tb(1, "Máy bơm bịa", 15)]})
    assert code == 3
    mo_ho = [m for m in viec.can_xem(folder)[_goi(folder, "thiet-bi").ma]
             if m["loai"] == "can_xem"]
    assert len(mo_ho) == 1
    for _lan in range(2):
        code, _ = _nop(folder, tmp_path, capsys, {"muc": [_tb(1, "Máy bơm A", 15)]})
        assert code == 0
        rows = ho_so.doc(folder)["thiet_bi"]
        assert sorted((r["ten"], r["p_dinh_muc_kw"]) for r in rows) == [
            ("Máy bơm A", 15), ("Máy bơm B", 1234)]
        assert viec.can_xem(folder)[_goi(folder, "thiet-bi").ma] == mo_ho   # còn, không nhân đôi


def test_v2_8_ghi_vao_tai_lieu():
    text = (Path(__file__).parents[1] / "docs" / "huong-dan-bao-cao-ktnl.md").read_text("utf-8")
    assert re.search(r"[Mm]ã thoát[^\n]*(\n[^\n]*)?\b3\b", text)


# ══ vòng 2, mục 9: độ dài tối thiểu ══

def test_v2_9_toi_thieu_60_va_giu_toi_da(tmp_path):
    goi = viec.tao_goi("viet", "ch5.ht.bom", "c", "d", {}, rieng={
        "facts": [], "chu": "", "toi_thieu": viet.TOI_THIEU, "toi_da": 100})
    assert viet.TOI_THIEU == 60
    chu = CAU_AN_TOAN * 3
    ngay = __import__("datetime").date(2026, 12, 1)
    for n, loi in ((59, True), (60, False), (100, False), (101, True)):
        errs = viet.kiem_chu(goi, chu[:n - 1] + ".", "nha_may", ngay)
        assert any("độ dài" in e for e in errs) is loi, (n, errs)


def test_v2_9_chi_dan_goi_viet(tmp_path):
    folder = du_an_ai(tmp_path / "p", ["x"])
    h = ho_so.doc(folder)
    h["thiet_bi"] = [{"ten": "Bơm mẫu", "he_thong": "bom"}]
    ho_so.ghi(folder, h)
    goi = viec.goi_viec(folder, "viet")
    assert goi
    for g in goi:
        assert "ít dữ liệu thì viết ngắn" in g.chi_dan and g.rieng["toi_thieu"] == 60


# ══ vòng 2, mục 10: hệ lạnh ══

LANH = ["Máy nén Hệ -45°C", "Máy nén Hệ 2℃", "Máy nén lạnh", "Máy nén trục vít lạnh",
        "Máy nén NH3", "Máy nén amoniac", "Máy nén kho lạnh", "Máy nén glycol",
        "Bơm dịch Hệ -45°C", "Bơm dịch hệ lạnh"]
KHONG_LANH = ["Máy lạnh", "Máy lạnh trung tâm", "Máy nén khí", "Máy nén khí trục vít",
              "Máy sấy lạnh của máy nén khí", "Máy nén", "Bơm nước lạnh", "Quạt Hệ -45°C",
              "Bơm dịch"]


@pytest.mark.parametrize("ten", LANH)
def test_v2_10_la_he_lanh(ten):
    assert du_kien.la_he_lanh(ten)


@pytest.mark.parametrize("ten", KHONG_LANH)
def test_v2_10_khong_phai_he_lanh(ten):
    assert not du_kien.la_he_lanh(ten)
    assert anh._muc_theo_ten(f"anh/{ten}.jpg") != "lanh"


def test_v2_10_ma_va_cho_dat():
    assert ho_so.HE_THONG["lanh"] == "lạnh công nghiệp"
    assert "lanh" in mau_cau.CHO_HINH and "ch5.ht.lanh" in mau_cau.MUC
    assert "ch5.ht.lanh.nhan-xet" in mau_cau.MUC
    assert anh._muc_theo_ten("anh/may-nen-lanh.jpg") == "lanh"
    assert anh._muc_theo_ten("anh/may-lanh.jpg") == "dieu_hoa"


def test_v2_10_kew_ten_thang_type_compressor(tmp_path):
    folder = du_an_ai(tmp_path / "p", ["x"])
    ten = ["Máy nén Hệ -45°C", "Máy nén khí số 1", "Máy lạnh phòng họp"]
    _xlsx(Path(folder, "nguon", "do.xlsx"), rows=(
        ("stt", "name", "type", "p", "cos_phi", "thd", "tdd"),
        (1, ten[0], "compressor", 10, 0.9, 2, 5), (2, ten[1], "compressor", 11, 0.9, 2, 5),
        (3, ten[2], "device", 3, 0.9, 2, 5)))
    nguon.quet(folder)
    trich_xuat.lay_kew(folder)
    he = {r["ten"]: r.get("he_thong") for r in ho_so.doc(folder)["thiet_bi"]}
    assert (he[ten[0]], he[ten[1]]) == ("lanh", "khi_nen") and he[ten[2]] != "lanh"


@pytest.mark.parametrize("ten,khai,mong", [
    ("Máy nén kho lạnh", "khi_nen", "lanh"), ("Máy nén khí", "khi_nen", "khi_nen"),
    ("Máy lạnh", "dieu_hoa", "dieu_hoa"), ("Máy lạnh", "khac", "khac"),
])
def test_v2_10_trich_xep_he(tmp_path, ten, khai, mong):
    dong = f"Thiết bị: {ten}"
    folder = _du_an(tmp_path, [dong])
    _ap(folder, "thiet-bi", muc_trich("thiet_bi", {"ten": ten, "he_thong": khai}, "T01#d1", dong))
    assert ho_so.doc(folder)["thiet_bi"][0]["he_thong"] == mong


def test_v2_10_thu_tu_trong_word(tmp_path):
    folder = du_an_ai(tmp_path / "p", ["x"])
    h = ho_so.doc(folder)
    h["thiet_bi"] = [{"ten": f"TB {c}", "he_thong": c} for c in ("bom", "lanh", "chiller")]
    ho_so.ghi(folder, h)
    chu = moi_chu(mo(xuat_bao_cao(folder, cap_nhat_word=False).path))
    vi_tri = [next(i for i, t in enumerate(chu) if f"Hệ thống {ho_so.HE_THONG[c]}" in t)
              for c in ("chiller", "lanh", "bom")]
    assert vi_tri == sorted(vi_tri)


# ══ vòng 2, mục 11: thiếu dữ liệu cân bằng ══

def test_v2_11_mot_o_vang_mot_dong_cli_chi_tiet_day_du(tmp_path, capsys):
    folder = du_an_ai(tmp_path / "p", ["x"])
    h = ho_so.doc(folder)
    h["thiet_bi"] = [{"ten": f"Thiết bị mẫu {i}", "p_dinh_muc_kw": 5, "he_so_su_dung": 0.7}
                     for i in range(1, 6)]
    ho_so.ghi(folder, h)
    capsys.readouterr()
    assert main(["xuat", folder, "--khong-word"]) == 0
    out = capsys.readouterr().out
    cau = "Cần bổ sung số lượng, giờ/ngày, ngày/năm cho 5 thiết bị"
    dong = [x for x in out.splitlines() if "cho 5 thiết bị" in x]
    assert len(dong) == 1 and cau in dong[0]
    assert "Thiết bị mẫu 3" in dong[0] and "Thiết bị mẫu 4" not in out
    md = Path(folder, "ra", "doi-chieu.md").read_text("utf-8")
    for i in range(5):
        assert f"thiet_bi[{i}]." in md
    path = next(Path(folder, "ra").glob("*.docx"))
    doc = mo(path)
    vang = [p for p in doc.element.body.iter() if p.tag.endswith("}p")
            and "cho 5 thiết bị" in "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t"))]
    assert len(vang) == 1 and any(e.tag.endswith("}highlight") for e in vang[0].iter())
    assert not any("Thiết bị mẫu 1: thiếu" in t for t in moi_chu(doc))
    capsys.readouterr()
    main(["xuat", folder, "--khong-word", "--json"])
    khoa = {t["khoa"] for t in json.loads(capsys.readouterr().out)["thieu"]}
    assert {f"thiet_bi[{i}].so_luong" for i in range(5)} <= khoa


# ══ vòng 2, mục 12: so_luong từ KEW ══

KEW_ROWS = (("stt", "name", "type", "p", "cos_phi", "thd", "tdd"),
            (1, "Bơm đo mẫu", "pump", 12.5, 0.9, 2.1, 8))


def _du_an_kew(tmp_path, thiet_bi=None, dong=("x",)):
    folder = du_an_ai(tmp_path / "p", list(dong))
    _xlsx(Path(folder, "nguon", "z-do.xlsx"), rows=KEW_ROWS)
    nguon.quet(folder)
    if thiet_bi:
        h = ho_so.doc(folder)
        h["thiet_bi"] = thiet_bi
        ho_so.ghi(folder, h)
    trich_xuat.lay_kew(folder)
    return folder


def test_v2_12_mac_dinh_1_co_ghi_nguon(tmp_path):
    folder = _du_an_kew(tmp_path)
    h = ho_so.doc(folder)
    assert h["thiet_bi"][0]["so_luong"] == 1
    assert h["vet"]["thiet_bi[0].so_luong"]["nguon"] == "suy ra: mỗi phép đo một thiết bị"
    assert trich_xuat.lay_kew(folder).ghi == [] and len(ho_so.doc(folder)["thiet_bi"]) == 1


def test_v2_12_khong_ghi_de_gia_tri_nguoi(tmp_path):
    folder = _du_an_kew(tmp_path, [{"ten": "Bơm đo mẫu", "so_luong": 3}])
    assert ho_so.doc(folder)["thiet_bi"][0]["so_luong"] == 3


def test_v2_12_nguoi_sua_sau_khi_nap_khong_bi_ve_1(tmp_path):
    folder = _du_an_kew(tmp_path)
    h = ho_so.doc(folder)
    h["thiet_bi"][0]["so_luong"] = 4
    ho_so.ghi(folder, h)
    trich_xuat.lay_kew(folder)
    assert ho_so.doc(folder)["thiet_bi"][0]["so_luong"] == 4


def test_v2_12_tai_lieu_thay_gia_tri_suy_ra_va_kew_khong_de_lai(tmp_path):
    dong = "Bơm đo mẫu số lượng 3"
    folder = _du_an_kew(tmp_path, dong=[dong])
    kq = _ap(folder, "thiet-bi", muc_trich("thiet_bi", {"ten": "Bơm đo mẫu", "so_luong": 3},
                                           "T01#d1", dong))
    assert not [m for m in kq.can_xem if m["loai"] == "xung_dot"]
    trich_xuat.lay_kew(folder)
    rows = ho_so.doc(folder)["thiet_bi"]
    assert len(rows) == 1 and rows[0]["so_luong"] == 3


# ══ vòng 2, mục 13: gói viết ══

def _ng(**h):
    return SimpleNamespace(ho_so=h, can_bang=None, gp=None)


def test_v2_13_dung_cu_khong_lap_he_thong():
    out = du_kien.dung_cu(_ng(dung_cu_do=[{"he_thong": "dien", "mo_ta": "Công tơ"}]))
    assert len(out) == 1 and out[0].casefold().count("hệ thống") == 1


def test_v2_13_giai_phap_chung_khong_vao_he_nao():
    ng = _ng(giai_phap_da_lam=[{"ten": "Nội quy tiết kiệm điện"},
                               {"ten": "Lắp biến tần cho bơm"}])
    assert not any("Nội quy" in x for ma in ho_so.HE_THONG for x in du_kien.he_thong(ng, ma))
    assert any("biến tần" in x for x in du_kien.he_thong(ng, "bom"))
    assert not any("biến tần" in x for x in du_kien.he_thong(ng, "dien"))


@pytest.mark.parametrize("ten,nhom,ma,mong", [
    ("Thay đèn LED", None, "chieu_sang", True), ("Thay đèn LED", None, "dien", False),
    ("Giảm điện năng tiêu thụ", None, "dien", False), ("Nội vi", "", "dien", False),
    ("Nội vi", "Hệ thống điện", "dien", True),
])
def test_v2_13_khop_nhom_hoac_ten(ten, nhom, ma, mong):
    assert du_kien._he_giai_phap(ten, nhom, ma) is mong
