"""Đợt 4, phần định mức tiêu hao năng lượng: TC1-TC5, TC7-TC10 (số liệu tự bịa)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app import app
from modules.baocao_ktnl import dinh_muc, ho_so, kho, nguon, viec
from modules.baocao_ktnl.ghep import xuat_bao_cao
from modules.ktnl.loader_dlnl import DlnlData, Period, Series
from tests import baocao_mau as m

API = "/api/bao-cao-ktnl"
CAU_CHUA_CO = "chưa có định mức tiêu hao năng lượng do Bộ Công Thương ban hành"


def _json():
    return json.loads(Path(dinh_muc._PATH).read_text(encoding="utf-8"))


# ── TC1: số liệu chép từ yêu cầu ──

# id: (mã thông tư, [(từ, đến, [giá trị theo giai đoạn])])
SO_LIEU = {
    "bia": ("28/2024", [(200, None, [822]), (100, 200, [1299]), (50, 100, [1486]),
                        (25, 50, [1711]), (5, 25, [2543])]),
    "do-uong-co-ga": ("28/2024", [(20, None, [550])]),
    "do-uong-khong-ga": ("28/2024", [(10, None, [1068])]),
    "nhua": ("29/2024", [(3, None, [None])]),
    "giay-bao-bi": ("24/2017", [(50000, None, [6713]), (10000, 50000, [6744]),
                                (None, 10000, [5482])]),
    "giay-tissue": ("24/2017", [(10000, 50000, [14572]), (None, 10000, [13169])]),
    "giay-in-viet": ("24/2017", [(50000, None, [13639]), (10000, 50000, [9455])]),
    "thep-thieu-ket": ("20/2016", [(None, None, [1960])]),
    "thep-lo-cao": ("20/2016", [(None, None, [12400])]),
    "thep-lo-chuyen": ("20/2016", [(None, None, [100])]),
    "thep-ho-quang": ("20/2016", [(None, None, [2500])]),
    "thep-cam-ung": ("20/2016", [(None, None, [2500])]),
    "thep-can-nong": ("20/2016", [(None, None, [1600])]),
    "thep-can-nguoi": ("20/2016", [(None, None, [1500])]),
    "ts-ca-da-tron": ("52/2018", [(None, None, [1050, 900])]),
    "ts-tom": ("52/2018", [(None, None, [2050, 1625])]),
    "mia-duong": ("39/2019", [(1000, 3000, [30000, 25000]), (3000, 6000, [23000, 18000]),
                              (6000, None, [19000, 17000])]),
    "cao-su": ("02/2014", [(None, 5000, [44]), (5000, 10000, [36]), (10000, None, [28])]),
    "npk": ("02/2014", [(None, 4000, [14.8]), (4000, 9000, [16.8]), (9000, None, [19.7])]),
    "son-nuoc": ("02/2014", [(None, None, [12.1])]),
    "son-dung-moi": ("02/2014", [(None, None, [17.7])]),
}


def test_tc1_so_khop_yeu_cau():
    data = _json()
    ids = [x["id"] for x in data["muc"]] + [x["id"] for x in data["nganh_chua_co"]]
    assert len(ids) == len(set(ids))
    assert {x["id"] for x in data["muc"]} == set(SO_LIEU)
    for muc in data["muc"]:
        so_hieu, khoang = SO_LIEU[muc["id"]]
        assert data["thong_tu"][muc["thong_tu"]]["so_hieu"].startswith(so_hieu), muc["id"]
        got = [(k["tu"], k["den"], [g["gia_tri"] for g in k["giai_doan"]]) for k in muc["khoang"]]
        assert got == khoang, muc["id"]
    assert "25/2019" not in Path(dinh_muc._PATH).read_text(encoding="utf-8")


def test_tc1_he_so_theo_tung_thong_tu():
    data = _json()["thong_tu"]
    chung = {("Điện", "kWh", 3.6), ("Than cám loại 1, 2", "tấn", 29309),
             ("Than cám loại 3, 4", "tấn", 25122), ("Than cám loại 5, 6", "tấn", 20935),
             ("Dầu DO", "tấn", 42707.4), ("Dầu DO", "1000 lít", 36845.6),
             ("Dầu FO", "tấn", 41451.3), ("Dầu FO", "1000 lít", 39357.8),
             ("LPG", "tấn", 45638.3)}
    rieng = {"tt-39-2019": {("Bã mía", "tấn", 7464), ("Mùn cưa", "tấn", 15223),
                            ("Trấu", "tấn", 15906.8)},
             "tt-20-2016": {("Than cốc", "kg", 31.402), ("Khí tự nhiên", "Nm3", 37.683)}}
    for ma, tt in data.items():
        got = {(h["nhien_lieu"], h["don_vi"], h["mj"]) for h in tt["he_so"]}
        assert got == (chung | rieng[ma] if ma in rieng else set()), ma


# ── TC2, TC3: khoảng quy mô và giai đoạn ──

@pytest.mark.parametrize("ma,quy_mo,gia_tri", [
    ("bia", 200, 1299), ("bia", 200.1, 822), ("bia", 100, 1486), ("bia", 5.1, 2543),
    ("bia", 5_000_000, 822),
    ("giay-bao-bi", 10000, 6744), ("giay-bao-bi", 50000, 6744), ("giay-bao-bi", 9999, 5482),
    ("giay-bao-bi", 50001, 6713),
    ("mia-duong", 1000, 30000), ("mia-duong", 3000, 30000), ("mia-duong", 3001, 23000),
    ("mia-duong", 6000, 23000), ("mia-duong", 6001, 19000),
    ("cao-su", 4999, 44), ("cao-su", 5000, 36), ("cao-su", 9999, 36), ("cao-su", 10000, 28),
    ("npk", 4000, 16.8), ("npk", 9000, 19.7),
])
def test_tc2_bien_khoang(ma, quy_mo, gia_tri):
    out = dinh_muc.tra(ma, quy_mo, 2025)
    assert (out["tinh_trang"], out["gia_tri"]) == ("co", gia_tri)


@pytest.mark.parametrize("ma,quy_mo", [
    ("bia", 5), ("do-uong-co-ga", 20), ("do-uong-khong-ga", 10), ("giay-tissue", 50001),
    ("giay-in-viet", 9999), ("mia-duong", 999), ("nhua", 2.9)])
def test_tc2_ngoai_khoang_khong_ap_dung(ma, quy_mo):
    assert dinh_muc.tra(ma, quy_mo, 2025)["tinh_trang"] == "khong_ap_dung"
    d, = dinh_muc.tinh([{"ma": ma, "quy_mo": quy_mo, "sec_thuc_te": 1}], 2025)
    assert (d.danh_gia, d.dinh_muc) == ("Không áp dụng", None)
    assert dinh_muc.van_ban_dang_dung([d]) == []


def test_tc3_giai_doan():
    assert dinh_muc.tra("ts-tom", None, 2025)["gia_tri"] == 2050
    assert dinh_muc.tra("ts-tom", None, 2026)["gia_tri"] == 1625
    sau = dinh_muc.tra("ts-tom", None, 2031)
    assert (sau["gia_tri"], sau["tham_khao"]) == (1625, True)
    row = {"ma": "giay-bao-bi", "quy_mo": 20000, "sec_thuc_te": 6000}
    assert dinh_muc.tinh([row], 2025)[0].danh_gia == "Đạt"
    assert dinh_muc.tinh([{**row, "sec_thuc_te": 7000}], 2025)[0].danh_gia == "Chưa đạt"
    assert dinh_muc.tinh([row], 2026)[0].danh_gia == "Tham khảo"
    for nam in (2024, 2025, 2030):
        assert dinh_muc.tinh([{"ma": "son-nuoc", "sec_thuc_te": 1}], nam)[0].danh_gia == "Tham khảo"


def test_tc3_khong_co_nam_thi_khong_dung_ngay_hien_tai():
    d, = dinh_muc.tinh([{"ma": "ts-tom", "sec_thuc_te": 1}], None)
    assert d.dinh_muc is None and d.danh_gia == "Chưa đánh giá"
    assert [k for k, _n in d.thieu] == ["thong_tin_chung.nam_co_so"]


def test_nhua_bat_buoc_nhap_tay():
    d, = dinh_muc.tinh([{"ma": "nhua", "quy_mo": 5, "sec_thuc_te": 0.5}], 2025)
    assert d.dinh_muc is None and d.danh_gia == "Chưa đánh giá"
    assert any("dinh_muc_nhap" in k for k, _n in d.thieu)
    d, = dinh_muc.tinh([{"ma": "nhua", "sec_thuc_te": 0.5, "dinh_muc_nhap": 0.6}], 2025)
    assert (d.dinh_muc, d.danh_gia, d.ghi_chu) == (0.6, "Đạt", "người dùng nhập")


# ── TC4: thứ tự lấy SEC ──

def test_tc4_sec_nhap_thang_va_o_trong_la_thieu():
    row = {"ma": "giay-bao-bi", "quy_mo": 20000, "san_luong_qd": 100, "dien_kwh": 1000,
           "nhiet_mj": 500}
    d, = dinh_muc.tinh([row], 2025)
    assert (d.nguon_sec, d.sec) == ("tinh", pytest.approx((1000 * 3.6 + 500) / 100))
    d, = dinh_muc.tinh([{**row, "sec_thuc_te": 7}], 2025)
    assert (d.nguon_sec, d.sec) == ("nhap", 7)
    d, = dinh_muc.tinh([{**row, "nhiet_mj": None}], 2025)
    assert d.sec is None and [k for k, _n in d.thieu] == ["dinh_muc[0].nhiet_mj"]
    d, = dinh_muc.tinh([{**row, "nhiet_mj": 0}], 2025)
    assert d.sec == pytest.approx(36)
    d, = dinh_muc.tinh([{**row, "san_luong_qd": 0}], 2025)
    assert d.sec is None and d.thieu


def test_tc4_don_vi_kwh_va_bang_dinh_muc():
    d, = dinh_muc.tinh([{"ma": "ts-tom", "san_luong_qd": 10, "dien_kwh": 16000,
                         "nhiet_mj": 900}], 2026)
    assert d.sec == pytest.approx((16000 + 900 / 3.6) / 10)
    d, = dinh_muc.tinh([{"ma": "ts-tom", "sec_thuc_te": 1625}], 2026)
    assert (d.danh_gia, d.chenh_pct) == ("Đạt", 0)
    d, = dinh_muc.tinh([{"ma": "ts-tom", "sec_thuc_te": 1626}], 2026)
    assert d.danh_gia == "Chưa đạt"


# ── TC5: khi nào được tự lấy từ DLNL (danh mục giả) ──

KY = Period("Năm 2025", 2025)


def _dlnl(*them, don_vi="tấn", thang=12):
    keys = [(KY.label, i) for i in range(1, thang + 1)]
    fuels = [Series(name="Điện", unit="kWh", qty={k: 1000 for k in keys})]
    fuels += [Series(name=n, unit=u, qty={k: q for k in keys}) for n, u, q in them]
    ky = Period(KY.label, 2025, n_months=thang, partial=thang < 12)
    return DlnlData(periods=[ky], base_period=ky, fuels=fuels, product_unit=don_vi,
                    product_month={k: 50 for k in keys}), ky


@pytest.fixture
def danh_muc_gia(tmp_path, monkeypatch):
    base = {"thong_tu": "tt", "don_vi": "MJ/tấn", "pham_vi": "toan_co_so", "can_quy_doi": False,
            "quy_mo": None, "trang_thai": "con_han", "ghi_chu": "", "nganh": "Giả",
            "khoang": [{"tu": None, "den": None, "giai_doan": [
                {"tu_nam": None, "den_nam": None, "gia_tri": 100}]}]}
    muc = [{**base, "id": i, "san_pham": i, **kw} for i, kw in (
        ("du", {}), ("cong-doan", {"pham_vi": "cong_doan"}), ("quy-doi", {"can_quy_doi": True}),
        ("kwh", {"don_vi": "kWh/tấn"}))]
    he_so = [{"nhien_lieu": "Điện", "ten_khop": ["điện"], "don_vi": "kWh", "mj": 3.6},
             {"nhien_lieu": "DO", "ten_khop": ["dầu do"], "don_vi": "1000 lít", "mj": 36845.6}]
    path = tmp_path / "gia.json"
    path.write_text(json.dumps({"thong_tu": {"tt": {"so_hieu": "00/0000", "ten": "giả",
                                                    "he_so": he_so}},
                                "muc": muc, "nganh_chua_co": []}), encoding="utf-8")
    monkeypatch.setattr(dinh_muc, "_PATH", str(path))


def test_tc5_du_dieu_kien_ra_dung_so_tinh_tay(danh_muc_gia):
    data, ky = _dlnl(("Dầu DO", "lít", 200), ("Nước", "m3", 9))
    d, = dinh_muc.tinh([{"ma": "du"}], 2025, data, ky)
    assert d.nguon_sec == "dlnl", d.thieu
    assert d.sec == pytest.approx((12000 * 3.6 + 2400 / 1000 * 36845.6) / 600)
    data, ky = _dlnl()
    d, = dinh_muc.tinh([{"ma": "kwh"}], 2025, data, ky)
    assert d.sec == pytest.approx(12000 / 600)


@pytest.mark.parametrize("rows,them,kw", [
    ([{"ma": "du"}, {"ma": "du", "ten": "hai"}], (), {}),
    ([{"ma": "cong-doan"}], (), {}),
    ([{"ma": "quy-doi"}], (), {}),
    ([{"ma": "du"}], (), {"don_vi": "sản phẩm"}),
    ([{"ma": "du"}], (), {"thang": 8}),
    ([{"ma": "du"}], (("Than củi", "tấn", 3),), {}),
    ([{"ma": "du"}], (("Dầu DO", "kg", 3),), {}),       # đúng tên, sai đơn vị
])
def test_tc5_tu_choi_va_co_muc_thieu(danh_muc_gia, rows, them, kw):
    data, ky = _dlnl(*them, **kw)
    for d in dinh_muc.tinh(rows, 2025, data, ky):
        assert d.sec is None and d.nguon_sec is None and d.danh_gia == "Chưa đánh giá"
        assert any("không tự lấy từ Excel DLNL" in n for _k, n in d.thieu)


def test_tc5_da_nhap_mot_phan_thi_khong_lay_dlnl(danh_muc_gia):
    data, ky = _dlnl()
    d, = dinh_muc.tinh([{"ma": "du", "dien_kwh": 5}], 2025, data, ky)
    assert d.sec is None and d.thieu


# ── TC7: câu chưa có định mức ──

def _xuat(folder):
    kq = xuat_bao_cao(folder, cap_nhat_word=False)
    return kq, "\n".join(m.moi_chu(m.mo(kq.path)))


@pytest.mark.parametrize("nganh,co_cau", [("benh_vien", True), ("toa_nha", True),
                                          ("nha_may", False), (None, False)])
def test_tc7_cau_chua_co_dinh_muc(tmp_path, nganh, co_cau):
    info = m.du_an(tmp_path / "da", nganh or "nha_may", co_kew=False)
    if nganh is None:
        info["ho_so"]["nganh"] = None
        ho_so.ghi(info["folder"], info["ho_so"])
    kq, chu = _xuat(info["folder"])
    assert (CAU_CHUA_CO in chu) is co_cau
    assert ("dinh_muc" in {t.khoa for t in kq.thieu}) is not co_cau
    assert "So sánh với định mức tiêu hao năng lượng" in chu


def test_tc7_chon_nganh_chua_co(tmp_path):
    info = m.du_an(tmp_path / "da", co_kew=False)
    info["ho_so"]["dinh_muc"] = [{"ma": "chua-det-may"}]
    ho_so.ghi(info["folder"], info["ho_so"])
    kq, chu = _xuat(info["folder"])
    assert CAU_CHUA_CO in chu
    assert not any(t.khoa.startswith("dinh_muc") for t in kq.thieu)


# ── TC8: hồ sơ cũ, mã lạ ──

def test_tc8_ho_so_cu_mo_luu_xuat(tmp_path):
    info = m.du_an(tmp_path / "da", co_kew=False)
    path = Path(info["folder"], "ho-so.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw.pop("dinh_muc", None)
    assert not any({"ap_suat", "nang_suat", "tinh_trang"} & set(t) for t in raw["thiet_bi"])
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    h = ho_so.doc(info["folder"])
    assert h["dinh_muc"] == []
    ho_so.ghi(info["folder"], h)
    kq, _chu = _xuat(info["folder"])
    assert os.path.isfile(kq.path)


def test_tc8_ma_la_khong_chan(tmp_path):
    info = m.du_an(tmp_path / "da", co_kew=False)
    info["ho_so"]["dinh_muc"] = [{"ma": "ma-khong-co", "sec_thuc_te": 5}]
    ho_so.ghi(info["folder"], info["ho_so"])
    assert ho_so.doc(info["folder"])["dinh_muc"][0]["ma"] == "ma-khong-co"
    kq, _chu = _xuat(info["folder"])
    assert any("ma-khong-co" in w and "không có trong danh mục" in w for w in kq.canh_bao)
    assert "dinh_muc[0].ma" in {t.khoa for t in kq.thieu}


@pytest.mark.parametrize("field,value", [("quy_mo", "nhiều"), ("sec_thuc_te", True),
                                         ("ma", 5)])
def test_tc8_sai_kieu_bi_tu_choi(field, value):
    h = ho_so.rong()
    h["dinh_muc"] = [{field: value}]
    assert any(field in e for e in ho_so.kiem(h, None))


# ── TC9: AI không được điền định mức ──

def test_tc9_ai_chi_goi_y_ten(tmp_path):
    dong = ["Nhà máy sản xuất giấy bao bì, mã giay-bao-bi, định mức 6744, suất tiêu hao 7000"]
    folder = m.du_an_ai(tmp_path / "da", dong)
    nguon.quet(folder)
    goi = [g for g in viec.goi_viec(folder, "trich", tat_ca=True) if g.nhom == "van-hanh"][0]
    muc = m.muc_trich("dinh_muc", {"ten": "giấy bao bì", "ma": "giay-bao-bi",
                                   "dinh_muc_nhap": 6744, "sec_thuc_te": 7000},
                      "T01#d1", dong[0])
    viec.ap_dung(folder, goi, {"muc": [muc]})
    assert ho_so.doc(folder)["dinh_muc"] == []
    items = [x for v in viec.can_xem(folder).values() for x in v]
    assert [x["khoa"] for x in items if x["loai"] == "can_xem"] == ["dinh_muc.ten"]
    assert {x["khoa"] for x in items if x["loai"] == "bi_loai"} == {
        "dinh_muc.ma", "dinh_muc.dinh_muc_nhap", "dinh_muc.sec_thuc_te"}


# ── TC10: API ──

def _anh_chup(folder):
    return {str(p.relative_to(folder)): (p.stat().st_mtime_ns, p.stat().st_size)
            for p in Path(folder).rglob("*") if p.is_file()}


def test_tc10_api_tra_dong_khong_ghi_file():
    client = app.test_client()
    ma = client.post(f"{API}/du-an", json={"ten": "Cơ sở mẫu", "nganh": "nha_may"}).get_json()["ma"]
    folder = kho.thu_muc(ma)
    h = ho_so.doc(folder)
    h["thong_tin_chung"]["nam_co_so"] = 2025
    h["dinh_muc"] = [{"ma": "giay-bao-bi", "quy_mo": 20000, "sec_thuc_te": 7000},
                     {"ma": "nhua"}]
    ho_so.ghi(folder, h)
    truoc = _anh_chup(folder)
    res = client.get(f"{API}/du-an/{ma}/dinh-muc")
    assert res.status_code == 200 and _anh_chup(folder) == truoc
    out = res.get_json()
    a, b = out["dong"]
    assert (out["nam"], a["i"], a["dinh_muc"], a["danh_gia"], a["nguon_sec"]) == (
        2025, 0, 6744, "Chưa đạt", "nhap")
    assert a["chenh_pct"] == pytest.approx((7000 - 6744) / 6744 * 100)
    assert b["dinh_muc"] is None and "Còn thiếu" in b["thong_bao"]
    assert client.get(f"{API}/du-an/khong-co-du-an/dinh-muc").status_code >= 400
    chon = client.get(f"{API}/danh-muc").get_json()["dinh_muc"]
    assert {"giay-bao-bi", "chua-khac"} <= {c[0] for c in chon}


# ── Thẩm định: định mức tham khảo, phạm vi quy mô ──

def _cau_75(dong):
    cau: list = []
    b = type("B", (), {"para": staticmethod(cau.append)})
    dinh_muc.cau_sau_giai_phap(b, type("Ng", (), {"dinh_muc": dong}))
    return cau


@pytest.mark.parametrize("sec", [6000, None])
@pytest.mark.parametrize("ma,nam,giai_doan", [("giay-bao-bi", 2026, "2021-2025"),
                                              ("son-nuoc", 2025, "")])
def test_dinh_muc_tham_khao_khong_noi_ap_dung(sec, ma, nam, giai_doan):
    cau, = _cau_75(dinh_muc.tinh([{"ma": ma, "quy_mo": 20000, "sec_thuc_te": sec}], nam))
    assert "Định mức tham khảo" in cau and "áp dụng" not in cau
    assert giai_doan in cau


@pytest.mark.parametrize("quy_mo,co", [(None, False), (2, False), (100, True)])
def test_thong_tu_chi_dan_khi_quy_mo_trong_pham_vi(quy_mo, co):
    d = dinh_muc.tinh([{"ma": "bia", "quy_mo": quy_mo, "sec_thuc_te": 1}], 2025)
    assert bool(dinh_muc.van_ban_dang_dung(d)) is co


def test_dinh_muc_nhap_ngoai_pham_vi():
    d, = dinh_muc.tinh([{"ma": "bia", "quy_mo": 2, "sec_thuc_te": 1, "dinh_muc_nhap": 2}], 2025)
    assert (d.danh_gia, d.so_hieu) == ("Đạt", "")
    assert "ngoài phạm vi" in d.ghi_chu
    assert dinh_muc.van_ban_dang_dung([d]) == []
    cau, = _cau_75([d])
    assert "ngoài phạm vi" in cau and "28/2024" not in cau and "áp dụng" not in cau
