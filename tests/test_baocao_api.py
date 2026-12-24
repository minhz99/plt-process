"""Test khói API màn hình Báo cáo KTNL: tạo dự án, tải file, sửa theo ô, giải pháp, tải về."""
from __future__ import annotations

import hashlib
import io
import os
import socket
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import unquote

import pytest
from PIL import Image

from app import app
from modules.baocao_ktnl import anh, chay_nen, ghep, ho_so, kho, sua, trich_xuat, viec
from modules.ktnl import loader_dlnl
from tests.baocao_mau import kew_gia

API = "/api/bao-cao-ktnl"


@pytest.fixture()
def client():
    return app.test_client()


@pytest.fixture()
def du_an(client):
    res = client.post(f"{API}/du-an", json={"ten": "Cơ sở mẫu", "nganh": "nha_may"})
    assert res.status_code == 201
    return f"{API}/du-an/{res.get_json()['ma']}"


def _sua(client, du_an, *ops):
    res = client.post(f"{du_an}/ho-so/sua", json={"sua": list(ops)})
    assert res.status_code == 200
    return res.get_json()["ket_qua"]


def test_du_an_va_tu_choi(client, du_an):
    assert client.get(du_an).get_json()["ten"] == "Cơ sở mẫu"
    assert len(client.get(f"{API}/du-an").get_json()["du_an"]) == 1
    assert client.get(f"{API}/du-an/ABCDEF012345").status_code == 404
    assert client.get(f"{API}/du-an/da-xoa").status_code == 404
    assert client.post(f"{du_an}/xoa", data="x").status_code == 415
    assert client.post(f"{du_an}/xoa", json=[1]).status_code == 400
    assert client.post(f"{du_an}/xoa", json={}).status_code == 400
    assert client.post(f"{du_an}/xoa", json={"xac_nhan": True}).status_code == 200
    assert client.get(du_an).status_code == 404


@pytest.mark.parametrize("duong", ["../x.txt", "/etc/x", "C:\\x", "a\\..\\b", "CON.txt", ".env"])
def test_ten_file_bi_tu_choi(client, du_an, duong):
    res = client.put(f"{du_an}/tep", query_string={"duong": duong}, data=b"x",
                     content_type="application/octet-stream")
    assert res.status_code == 400


def test_tai_len_quet_va_tai_goi(client, du_an):
    for expected in ("nguon/ghi chép.txt", "nguon/ghi chép (2).txt"):
        res = client.put(f"{du_an}/tep", query_string={"duong": "ghi chép.txt"}, data=b"abc",
                         content_type="application/octet-stream")
        assert res.status_code == 201 and res.get_json()["duong_dan"] == expected
    data = client.get(f"{du_an}/tep").get_json()
    assert data["can_quet"] and data["tep"][0]["loai"] is None
    res = client.get(f"{du_an}/tai/goi")
    with zipfile.ZipFile(io.BytesIO(res.data)) as z:
        assert "ho-so.json" in z.namelist() and "nguon/ghi chép.txt" in z.namelist()


def test_sua_theo_o(client, du_an):
    ok, sai, gio = _sua(
        client, du_an,
        {"op": "dat", "khoa": "thong_tin_chung.dien_tich_m2", "cu": None, "gia_tri": "1.234,5"},
        {"op": "dat", "khoa": "thong_tin_chung.ty_gia_usd", "cu": None, "gia_tri": "0.125"},
        {"op": "them_hang", "ds": "thiet_bi", "gia_tri": {"ten": "Bơm 1"}})
    assert ok["gia_tri"] == 1234.5 and not sai["ok"]
    hang = gio["hang"]

    def dat(truong, gia_tri, cu=None):
        return _sua(client, du_an, {"op": "dat_hang", "ds": "thiet_bi", "i": 0, "hang": hang,
                                    "o": {truong: {"cu": cu, "gia_tri": gia_tri}}})[0]

    assert dat("so_luong", "2")["o"]["so_luong"]["ok"]
    assert dat("gio_ngay", "8")["o"]["gio_ngay"]["ok"]      # cửa sổ kia sửa ô khác cùng hàng
    lech = dat("so_luong", "3")["o"]["so_luong"]
    assert lech["code"] == "lech" and lech["hien_tai"] == 2
    assert dat("gio_ngay", "25", 8)["o"]["gio_ngay"]["code"] == "khong_hop_le"
    for khoa in ("vet", "tep.dlnl", "__class__", "van_ban.khong-co"):
        assert not _sua(client, du_an, {"op": "dat", "khoa": khoa, "gia_tri": "x"})[0]["ok"]
    row = client.get(f"{du_an}/ho-so").get_json()["ho_so"]["thiet_bi"][0]
    assert row == {"ten": "Bơm 1", "so_luong": 2, "gio_ngay": 8}


def test_noi_vi_luon_co(client, du_an):
    view = client.get(f"{du_an}/giai-phap").get_json()
    assert [c["id"] for c in view["chon"]] == [view["noi_vi"]]
    res = client.post(f"{du_an}/giai-phap/sua", json={"sua": [
        {"op": "chon", "id": view["noi_vi"], "cu": True, "gia_tri": False}]})
    assert not res.get_json()["ket_qua"][0]["ok"]
    res = client.post(f"{du_an}/giai-phap/ghi", json={})
    assert res.status_code == 200 and res.get_json()["dang_dung"]
    from modules.ktnl.loader_gp import load_gp
    from modules.baocao_ktnl import kho

    folder = kho.thu_muc(du_an.rsplit("/", 1)[1])
    assert load_gp(os.path.join(folder, "ra", "giai-phap.xlsx"), strict=True).solutions


def test_danh_muc_du_truong(client):
    from modules.baocao_ktnl import ho_so

    seen = []
    for nhom in client.get(f"{API}/danh-muc").get_json()["nhom"]:
        for phan in nhom["phan"]:
            if phan["loai"] == "dong_chu":
                seen.append(phan["khoa"])
            elif phan["loai"] != "goc":
                for t in phan["truong"]:
                    assert t["nhan"] != t["ten"]
                    seen.append(f"{phan['khoa']}.{t['ten']}")
    want = [f"{k}.{f}" for k, v in {**ho_so._DOI_TUONG, **ho_so._DANH_SACH}.items()
            if k not in ("tep", "anh") for f in v] + list(ho_so._DS_CHU)
    assert sorted(seen) == sorted(want)


# ── đợt 3, vòng sửa 1 ──

def _folder(du_an):
    return kho.thu_muc(du_an.rsplit("/", 1)[1])


def _dlnl(folder, don_vi_do="tấn"):
    """Ghi đè bộ đọc DLNL bằng dữ liệu dựng sẵn; trả đường dẫn tương đối đã gắn."""
    nam = loader_dlnl.Period(label="Năm 2025", year=2025)

    def chuoi(ten, don_vi, luong, tien):
        return loader_dlnl.Series(ten, don_vi, {(nam.label, m): luong for m in range(1, 13)},
                                  {(nam.label, m): tien for m in range(1, 13)})

    data = loader_dlnl.DlnlData(periods=[nam], base_period=nam, fuels=[
        chuoi("Điện", "kWh", 1000.0, 2.0), chuoi("Dầu DO", "lít", 100.0, 2.0),
        chuoi("Dầu FO", don_vi_do, 1.0, 17.0), chuoi("Than cốc", "bao", 5.0, 1.0)])
    open(os.path.join(folder, "nguon", "dl.xlsx"), "wb").close()
    h = ho_so.doc(folder)
    h["tep"]["dlnl"] = "nguon/dl.xlsx"
    h["thong_tin_chung"].update(nam_co_so=2025, ty_gia_usd=26000)
    h["van_hanh"] = [{"khu_vuc": "Văn phòng", "gio_ngay": 8, "ngay_nam": 300},
                     {"khu_vuc": "Sản xuất", "gio_ngay": 12, "ngay_nam": 300}]
    ho_so.ghi(folder, h)
    return data


def test_thong_tin_chung_dien_san(client, du_an, monkeypatch):
    data = _dlnl(_folder(du_an))
    monkeypatch.setattr(loader_dlnl, "load_dlnl", lambda *a, **k: data)
    url = f"{du_an}/giai-phap"
    chung = client.get(url).get_json()["chung"]
    assert chung["nhap"] == {"D28": 12000, "D9": 2000, "D30": 1200, "D11": 20000,
                             "D31": 12000, "D12": 17000, "D6": 26000, "D106": 300, "D107": 12}
    assert chung["nguon"]["D28"] == "từ Excel năng lượng, năm 2025"
    # than cốc có dùng nhưng đơn vị không chắc: để trống, không gộp vào "Nhiên liệu khác"
    assert "D32" not in chung["nhap"] and "D32" not in chung["khac"] and "D29" in chung["khac"]

    def sua(o, cu, gia_tri):
        return client.post(url + "/sua", json={"sua": [
            {"op": "chung", "o": o, "cu": cu, "gia_tri": gia_tri}]}).get_json()["ket_qua"][0]

    assert sua("D28", 12000, "13.000")["ok"]
    assert sua("D9", 2000, "")["ok"]
    chung = client.get(url).get_json()["chung"]
    assert chung["nhap"]["D28"] == 13000 and "D9" not in chung["nhap"]
    assert "D28" not in chung["nguon"] and "D9" not in chung["nguon"]


def test_khong_du_lieu_thi_de_trong(client, du_an):
    chung = client.get(f"{du_an}/giai-phap").get_json()["chung"]
    assert chung["nhap"] == {} and chung["nguon"] == {}


def test_lay_tu_du_an_khac(client, du_an):
    cu = client.post(f"{API}/du-an", json={"ten": "Cũ", "nganh": "nha_may"}).get_json()["ma"]
    h = ho_so.doc(kho.thu_muc(cu))
    h["don_vi_tu_van"].update(ten="Tư vấn A", dia_chi="Địa chỉ A")
    h["kiem_toan_vien"] = [{"ten": "An"}]
    h["thiet_bi_do"] = [{"ten": "Kyoritsu"}]
    ho_so.ghi(kho.thu_muc(cu), h)
    h = ho_so.doc(_folder(du_an))
    h["don_vi_tu_van"]["ten"] = "Đã có"
    h["thiet_bi_do"] = [{"ten": "Lux kế"}]
    ho_so.ghi(_folder(du_an), h)
    url = f"{du_an}/lay-tu"
    assert client.post(url, json={"tu": du_an.rsplit("/", 1)[1]}).status_code == 400
    out = client.post(url, json={"tu": cu}).get_json()
    assert out["da_lay"] == {"don_vi_tu_van": 1, "kiem_toan_vien": 1, "thiet_bi_do": 0}
    h = ho_so.doc(_folder(du_an))
    assert h["don_vi_tu_van"]["ten"] == "Đã có" and h["don_vi_tu_van"]["dia_chi"] == "Địa chỉ A"
    assert [r["ten"] for r in h["thiet_bi_do"]] == ["Lux kế"]
    assert [r["ten"] for r in h["kiem_toan_vien"]] == ["An"]


@pytest.mark.parametrize("duong, ra", [("nguon/a/b.txt", "nguon/a/b.txt"),
                                       ("anh/x.jpg", "nguon/x.jpg")])
def test_bo_cap_thu_muc_nguon_anh(client, du_an, duong, ra):
    res = client.put(f"{du_an}/tep?duong={duong}&thu_muc=1", data=b"1",
                     content_type="application/octet-stream")
    assert res.get_json()["duong_dan"] == ra


@pytest.mark.parametrize("kind", [None, "device", "pump", "compressor", "fan"])
def test_bom_dich_he_lanh_thang_loai_excel(kind):
    entry = {"kind": kind, "name": "Bơm dịch IQF số 1 - Hệ -45°C - NM2"}
    assert trich_xuat._he_thong(entry) == "lanh"
    assert trich_xuat._he_thong({**entry, "name": "Bơm dịch hệ lạnh"}) == "lanh"


# ══════════════════════ nghiệm thu đợt 3, phần A ══════════════════════

@pytest.fixture(autouse=True)
def _khong_mang(monkeypatch):
    """Không test nào được nối ra ngoài máy."""
    that = socket.socket.connect

    def noi(sock, address):
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"gọi mạng thật: {address[0]}")
        return that(sock, address)

    monkeypatch.setattr(socket.socket, "connect", noi)


def _ma(du_an):
    return du_an.rsplit("/", 1)[1]


def _put(client, du_an, duong, data=b"x", thu_muc=0):
    return client.put(f"{du_an}/tep", query_string={"duong": duong, "thu_muc": thu_muc},
                      data=data, content_type="application/octet-stream")


def _doc_hs(client, du_an):
    return client.get(f"{du_an}/ho-so").get_json()["ho_so"]


def _bam_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _cay(goc):
    return {os.path.relpath(os.path.join(d, f), goc) for d, _s, fs in os.walk(goc) for f in fs}


def _anh_bytes(dinh_dang="JPEG", co=(400, 200), mau=(200, 0, 0)):
    buf = io.BytesIO()
    Image.new("RGB", co, mau).save(buf, dinh_dang)
    return buf.getvalue()


def _cho_viec(client, du_an):
    for _ in range(1200):
        cv = client.get(f"{du_an}/viec").get_json()["viec"]
        if cv["trang_thai"] != "dang_chay":
            return cv
        time.sleep(0.05)
    raise AssertionError("việc không kết thúc")


def _viec(client, du_an, loai, **them):
    res = client.post(f"{du_an}/viec", json={"loai": loai, **them})
    assert res.status_code == 202, res.get_json()
    cv = _cho_viec(client, du_an)
    assert cv["trang_thai"] == "xong", cv
    return cv


def test_tca02_goc_doc_lai_moi_lan(client, monkeypatch, tmp_path):
    for ten in ("goc-1", "goc-2"):
        monkeypatch.setenv("PLT_BAOCAO_KTNL_DIR", str(tmp_path / ten))
        assert kho.goc() == str(tmp_path / ten)
        assert client.get(f"{API}/du-an").get_json()["du_an"] == []
        client.post(f"{API}/du-an", json={"ten": ten, "nganh": "nha_may"})
        assert [d["ten"] for d in client.get(f"{API}/du-an").get_json()["du_an"]] == [ten]


@pytest.mark.parametrize("body", [{"ten": "", "nganh": "nha_may"}, {"ten": "   ", "nganh": "nha_may"},
                                  {"ten": "a" * 201, "nganh": "nha_may"}, {"ten": 5, "nganh": "nha_may"},
                                  {"ten": "a", "nganh": "la"}, {"ten": "a"}])
def test_tca04_tao_bi_tu_choi(client, body):
    res = client.post(f"{API}/du-an", json=body)
    assert res.status_code == 400 and res.get_json()["code"] == "khong_hop_le"
    assert client.get(f"{API}/du-an").get_json()["du_an"] == []


def test_tca04_ten_dung_nguong_va_doi_ten(client, du_an):
    res = client.post(f"{du_an}/ten", json={"ten": "đ" * 200})
    assert res.status_code == 200
    assert client.get(du_an).get_json()["ten"] == "đ" * 200
    assert client.post(f"{du_an}/ten", json={"ten": ""}).status_code == 400
    assert client.get(du_an).headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("ma", ["..", "AAAAAAAAAAAA", "0" * 13, "0" * 11, "da-xoa", "0" * 12, ".tam-000000"])
def test_tca05_ma_la_404(client, du_an, ma):
    for duoi in ("", "/tep", "/ho-so", "/viec", "/giai-phap", "/tai/goi"):
        assert client.get(f"{API}/du-an/{ma}{duoi}").status_code == 404


def test_tca05_lien_ket_tuong_trung_404(client, du_an):
    lien = os.path.join(kho.goc(), "abcdefabcdef")
    try:
        os.symlink(_folder(du_an), lien, target_is_directory=True)
    except OSError:
        pytest.skip("máy không tạo được liên kết tượng trưng")
    assert client.get(f"{API}/du-an/abcdefabcdef").status_code == 404
    assert [d["ma"] for d in client.get(f"{API}/du-an").get_json()["du_an"]] == [_ma(du_an)]


def test_tca06_cho_dat_file_va_trung_ten(client, du_an):
    def duong(*a, **k):
        res = _put(client, du_an, *a, **k)
        assert res.status_code == 201, res.get_json()
        return res.get_json()["duong_dan"], res.get_json()["trung"]

    assert duong("Ảnh trạm.jpg", b"1")[0] == "anh/Ảnh trạm.jpg"
    assert duong("Ảnh trạm.jpg", b"2")[0] == "anh/Ảnh trạm (2).jpg"
    assert duong("Ảnh trạm.jpg", b"3")[0] == "anh/Ảnh trạm (3).jpg"
    assert duong("sơ đồ.bmp", b"1")[0] == "nguon/sơ đồ.bmp"
    assert duong("Khảo sát/Tầng 1/a.jpg", b"1", thu_muc=1) == ("nguon/Khảo sát/Tầng 1/a.jpg", False)
    assert duong("Khảo sát/Tầng 1/a.jpg", b"1", thu_muc=1) == ("nguon/Khảo sát/Tầng 1/a.jpg", True)
    assert duong("Khảo sát/Tầng 1/a.jpg", b"22", thu_muc=1) == ("nguon/Khảo sát/Tầng 1/a (2).jpg", False)
    assert duong("a<b>c|d?.txt")[0] == "nguon/a_b_c_d_.txt"
    assert os.listdir(os.path.join(_folder(du_an), "viec", "tam")) == []


def test_tca06_file_trung_ten_thu_muc_bi_tu_choi(client, du_an):
    assert _put(client, du_an, "a", thu_muc=1).status_code == 201
    res = _put(client, du_an, "a/b.txt", thu_muc=1)
    assert res.status_code == 400 and res.get_json()["code"] == "khong_hop_le"


@pytest.mark.parametrize("duong", [
    "", ".", "..", "...", "a//b.txt", "a/", "x/../../y.txt", "//may/chia/x", "\\\\may\\x", "d:x.txt",
    "NUL", "com1.xlsx", "a/LPT9.txt/b", "aux .txt", "a/.git/config", "/".join("abcdefghi"),
])
def test_tca07_duong_nguy_hiem_khong_tao_file(client, du_an, tmp_path, duong):
    truoc = _cay(tmp_path)
    res = _put(client, du_an, duong, thu_muc=1)
    assert res.status_code == 400 and res.get_json()["code"] == "khong_hop_le", duong
    assert _cay(tmp_path) == truoc


def test_tca07_gioi_han_do_dai_va_so_cap():
    assert kho.ten_an_toan("/".join("abcdefgh")) == "/".join("abcdefgh")
    ten = kho.ten_an_toan("a" * 150 + ".xlsx")
    assert len(ten) == 100 and ten.endswith(".xlsx")
    assert len(kho.ten_an_toan("a" * 100 + "/" + "b" * 79)) == 180
    with pytest.raises(kho.LoiApi):
        kho.ten_an_toan("a" * 100 + "/" + "b" * 80)


def test_tca08_than_thieu_byte_thieu_do_dai_va_qua_lon(client, du_an, monkeypatch):
    url = f"{du_an}/tep?duong=a.txt"
    res = client.put(url, input_stream=io.BytesIO(b"abc"), content_type="application/octet-stream",
                     environ_overrides={"CONTENT_LENGTH": "10"})
    assert res.status_code == 400
    res = client.put(url, input_stream=io.BytesIO(b"abc"), content_type="application/octet-stream",
                     environ_overrides={"HTTP_TRANSFER_ENCODING": "chunked", "wsgi.input_terminated": True})
    assert res.status_code == 411
    monkeypatch.setitem(app.config, "MAX_CONTENT_LENGTH", 5)
    assert client.put(url, data=b"123456", content_type="application/octet-stream").status_code == 413
    assert client.put(url, data=b"12345", content_type="application/octet-stream").status_code == 201
    folder = _folder(du_an)
    assert os.listdir(os.path.join(folder, "nguon")) == ["a.txt"]
    assert os.listdir(os.path.join(folder, "viec", "tam")) == []


def test_tca08_khong_phai_nhi_phan_415(client, du_an):
    res = client.put(f"{du_an}/tep?duong=a.txt", data={"f": (io.BytesIO(b"1"), "a.txt")})
    assert res.status_code == 415


def test_tca09_doc_theo_khoi(du_an):
    class Dem(io.BytesIO):
        co = []

        def read(self, n=-1):
            self.co.append(n)
            return super().read(n)

    data = b"x" * (3 * kho.KHOI + 7)
    out = kho.tai_len(_folder(du_an), "to.bin", Dem(data), len(data), False)
    assert out["co"] == len(data)
    assert Dem.co and all(0 < n <= 1 << 20 for n in Dem.co)


def test_tca10_tca11_danh_sach_va_doi_vai_tro(client, du_an):
    from openpyxl import Workbook

    buf = io.BytesIO()
    Workbook().save(buf)
    _put(client, du_an, "a.xlsx", buf.getvalue())
    _put(client, du_an, "ghi.txt", b"abc")
    d = client.get(f"{du_an}/tep").get_json()
    assert d["can_quet"] and set(d["vai_tro"]) == {"dlnl", "gp", "kew", "kew_ket_qua"}
    assert [t["da_quet"] for t in d["tep"]] == [False, False]
    _viec(client, du_an, "quet")
    d = client.get(f"{du_an}/tep").get_json()
    assert not d["can_quet"] and all(t["da_quet"] for t in d["tep"])
    theo = {t["duong_dan"]: t for t in d["tep"]}
    assert theo["nguon/ghi.txt"]["loai"] == "txt" and theo["nguon/ghi.txt"]["vai_tro_duoc"] == []
    assert theo["nguon/a.xlsx"]["vai_tro_duoc"] == ["dlnl", "gp"]

    url = f"{du_an}/tep/vai-tro"
    assert client.post(url, json={"khoa": "gp", "duong_dan": "nguon/a.xlsx", "cu": None}).status_code == 200
    res = client.post(url, json={"khoa": "gp", "duong_dan": None, "cu": "nguon/khac.xlsx"})
    assert res.status_code == 409 and res.get_json()["code"] == "lech"
    for body in ({"khoa": "gp", "duong_dan": "nguon/khong-co.xlsx", "cu": "nguon/a.xlsx"},
                 {"khoa": "dlnl", "duong_dan": "nguon/ghi.txt", "cu": None},
                 {"khoa": "dlnl", "duong_dan": "ho-so.json", "cu": None},
                 {"khoa": "dlnl", "duong_dan": "nguon/../../x.xlsx", "cu": None},
                 {"khoa": "kew", "duong_dan": "nguon/ghi.txt", "cu": None},
                 {"khoa": "la", "duong_dan": "nguon/a.xlsx", "cu": None}):
        assert client.post(url, json=body).status_code == 400, body
    h = ho_so.doc(_folder(du_an))
    assert h["tep"]["gp"] == "nguon/a.xlsx" and not h["tep"]["dlnl"] and "tep.gp" not in h["vet"]


def test_tca11_moi_ung_vien_deu_chon_duoc(client, du_an, tmp_path):
    """Kết quả KEW đặt thẳng trong nguon/: ứng viên trang đưa ra phải chọn được."""
    kew_gia(tmp_path / "kew")
    for ten in ("chapter4.docx", "chapter5.docx", "table6.docx"):
        _put(client, du_an, ten, (tmp_path / "kew" / ten).read_bytes())
    _viec(client, du_an, "quet")
    v = client.get(f"{du_an}/tep").get_json()["vai_tro"]["kew_ket_qua"]
    assert v["ung_vien"], v
    for ung_vien in v["ung_vien"]:
        hien = client.get(f"{du_an}/tep").get_json()["vai_tro"]["kew_ket_qua"]["dang_dung"]
        res = client.post(f"{du_an}/tep/vai-tro",
                          json={"khoa": "kew_ket_qua", "duong_dan": ung_vien, "cu": hien})
        assert res.status_code == 200, (ung_vien, res.get_json())


def test_tca12_xoa_file(client, du_an):
    _put(client, du_an, "a.jpg", _anh_bytes())
    _put(client, du_an, "a.xlsx", b"1")
    folder = _folder(du_an)
    h = ho_so.doc(folder)
    h["anh"] = [{"file": "anh/a.jpg", "muc": "bia", "chu_thich": None, "thu_tu": None}]
    h["tep"]["dlnl"] = "nguon/a.xlsx"
    ho_so.ghi(folder, h)
    url = f"{du_an}/tep/xoa"
    for duong in ("ho-so.json", "du-an.json", "ra/x.docx", "viec/.khoa", "nguon/../ho-so.json",
                  "../x", "/etc/passwd", "nguon", None):
        assert client.post(url, json={"duong_dan": duong}).status_code == 400, duong
    assert client.post(url, json={"duong_dan": "nguon/khong.txt"}).status_code == 404
    assert os.path.isfile(os.path.join(folder, "ho-so.json"))
    for duong in ("anh/a.jpg", "nguon/a.xlsx"):
        assert client.post(url, json={"duong_dan": duong}).status_code == 200
    h = ho_so.doc(folder)
    assert h["anh"] == [] and h["tep"]["dlnl"] is None


def test_tca13_anh(client, du_an):
    _put(client, du_an, "a.png", _anh_bytes("PNG", (2000, 1000)))
    _put(client, du_an, "ghi.txt", b"abc")
    _viec(client, du_an, "quet")

    def lay(file, **q):
        return client.get(f"{du_an}/anh", query_string={"file": file, **q})

    res = lay("anh/a.png")
    assert res.mimetype == "image/jpeg" and res.headers["X-Content-Type-Options"] == "nosniff"
    assert Image.open(io.BytesIO(res.data)).size == (320, 160)
    assert Image.open(io.BytesIO(lay("anh/a.png", xoay=90).data)).size == (160, 320)
    assert max(Image.open(io.BytesIO(lay("anh/a.png", co=1).data)).size) == 64
    assert max(Image.open(io.BytesIO(lay("anh/a.png", co=99999).data)).size) == 1600
    for file in ("nguon/ghi.txt", "ho-so.json", "../a.png", "anh/khong.png", ""):
        assert lay(file).status_code == 404, file


def test_tca14_moi_post_chi_nhan_json(client, du_an):
    duong = [r.rule for r in app.url_map.iter_rules()
             if r.rule.startswith(API) and "POST" in r.methods]
    assert len(duong) >= 12
    for rule in duong:
        url = rule.replace("<ma>", _ma(du_an))
        res = client.post(url, data="ten=a", content_type="application/x-www-form-urlencoded")
        assert res.status_code == 415 and res.get_json()["code"] == "sai_kieu_noi_dung", url
        assert client.post(url, data="{}", content_type="text/plain").status_code == 415, url
        for than in ("[1]", "{", '{"a": NaN}', "\"x\""):
            res = client.post(url, data=than, content_type="application/json")
            assert res.status_code == 400, (url, than)
        to = b'{"a":"' + b"x" * (8 * 1024 * 1024) + b'"}'
        res = client.post(url, data=to, content_type="application/json")
        assert res.status_code == 413, url
    assert client.get(du_an).status_code == 200
    assert "Access-Control-Allow-Origin" not in client.get(du_an).headers


def _dat(khoa, gia_tri, cu=None):
    return {"op": "dat", "khoa": khoa, "cu": cu, "gia_tri": gia_tri}


def test_tca15_cac_kieu_o(client, du_an):
    kq = _sua(client, du_an,
              _dat("thong_tin_chung.dia_chi", "Số 1"), _dat("thong_tin_chung.ngay_khao_sat_tu", "2026-01-02"),
              _dat("nganh", "benh_vien", "nha_may"), _dat("pham_vi", "điện\n\n nhiệt \n"),
              _dat("thong_tin_chung.ty_gia_usd", "0.125"), _dat("nganh", "la", "nha_may"),
              _dat("thong_tin_chung.ngay_khao_sat_den", "2025-01-01"),
              {"op": "them_hang", "ds": "van_hanh", "gia_tri": {"gio_ngay": 25}},
              {"op": "them_hang", "ds": "van_hanh", "gia_tri": {"gio_ngay": "24"}})
    assert [k["ok"] for k in kq] == [True, True, True, True, False, False, False, False, True]
    assert "phẩy" in kq[4]["error"]
    hs = _doc_hs(client, du_an)
    assert hs["nganh"] == "benh_vien" and hs["pham_vi"] == ["điện", "nhiệt"]
    assert hs["thong_tin_chung"]["ngay_khao_sat_tu"] == "2026-01-02"
    assert not hs["thong_tin_chung"].get("ngay_khao_sat_den")
    assert hs["van_hanh"] == [{"gio_ngay": 24}]
    assert sua.doc_so("1.234,5") == 1234.5 and sua.doc_so("0,85") == 0.85 and sua.doc_so("1234") == 1234


def _them(client, du_an, *ten):
    return [k["hang"] for k in _sua(client, du_an, *[
        {"op": "them_hang", "ds": "thiet_bi", "gia_tri": {"ten": t} if t else {}} for t in ten])]


def _o(client, du_an, i, hang, **o):
    return _sua(client, du_an, {"op": "dat_hang", "ds": "thiet_bi", "i": i, "hang": hang,
                                "o": {k: {"cu": v[0], "gia_tri": v[1]} for k, v in o.items()}})[0]


def test_tca16_hai_cua_so(client, du_an):
    hang = _them(client, du_an, "Bơm 1")[0]
    assert _o(client, du_an, 0, hang, so_luong=(None, 2))["ok"]
    assert _o(client, du_an, 0, hang, gio_ngay=(None, 8))["o"]["gio_ngay"]["ok"]
    lech = _o(client, du_an, 0, hang, so_luong=(None, 5))["o"]["so_luong"]
    assert lech["code"] == "lech" and lech["hien_tai"] == 2
    assert _o(client, du_an, 0, hang, so_luong=(None, 2))["o"]["so_luong"]["ok"]   # đã bằng giá trị mới
    assert _doc_hs(client, du_an)["thiet_bi"] == [{"ten": "Bơm 1", "so_luong": 2, "gio_ngay": 8}]
    kq = _sua(client, du_an, _dat("thong_tin_chung.dia_chi", "A"))
    kq = _sua(client, du_an, _dat("thong_tin_chung.dia_chi", "B"))[0]
    assert kq["code"] == "lech" and kq["hien_tai"] == "A"


def test_tca17_xoa_hang_phia_tren_va_hang_trung(client, du_an):
    a, b = _them(client, du_an, "Bơm A", "Bơm B")
    assert _sua(client, du_an, {"op": "xoa_hang", "ds": "thiet_bi", "i": 0, "hang": a})[0]["ok"]
    kq = _o(client, du_an, 1, b, so_luong=(None, 3))
    assert kq["ok"] and kq["i"] == 0
    # xoá bằng dấu cũ thì không được xoá nhầm
    assert _sua(client, du_an, {"op": "xoa_hang", "ds": "thiet_bi", "i": 0, "hang": b})[0]["code"] == "lech"
    x, y = _them(client, du_an, "Quạt", "Quạt")
    assert _o(client, du_an, 1, x, so_luong=(None, 4))["ok"]
    cu = dict(y)                                            # cả hai hàng Quạt đã đổi nội dung
    assert _o(client, du_an, 2, y, gio_ngay=(None, 1))["ok"]
    truoc = _doc_hs(client, du_an)["thiet_bi"]
    kq = _o(client, du_an, 9, cu, so_luong=(None, 7))
    assert kq["code"] == "lech"
    assert _doc_hs(client, du_an)["thiet_bi"] == truoc


def test_tca18_50_luong(du_an):
    folder = _folder(du_an)
    sua.sua_ho_so(folder, [{"op": "them_hang", "ds": "thiet_bi", "gia_tri": {"ten": f"TB {i}"}}
                           for i in range(50)])
    hang = sua.xem_ho_so(folder)["hang"]["thiet_bi"]
    loi = []

    def mot(i):
        kq = sua.sua_ho_so(folder, [{"op": "dat_hang", "ds": "thiet_bi", "i": i, "hang": hang[i],
                                     "o": {"so_luong": {"cu": None, "gia_tri": i + 1}}}])["ket_qua"][0]
        if not (kq["ok"] and kq["o"]["so_luong"]["ok"]):
            loi.append(kq)

    threads = [threading.Thread(target=mot, args=(i,)) for i in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not loi
    assert [r["so_luong"] for r in ho_so.doc(folder)["thiet_bi"]] == list(range(1, 51))


def test_tca19_vet(client, du_an):
    folder = _folder(du_an)
    h = ho_so.doc(folder)
    h["thiet_bi"] = [{"ten": "Bơm 1", "so_luong": 2}, {"ten": "Bơm 2", "so_luong": 3}]
    for khoa in ("thiet_bi[0].so_luong", "thiet_bi[1].so_luong"):
        viec.ghi_vet(h, khoa, "ai", "T01", "trích")
    ho_so.ghi(folder, h)
    view = client.get(f"{du_an}/ho-so").get_json()
    assert set(view["vet"]) == {"thiet_bi[0].so_luong", "thiet_bi[1].so_luong"}
    hang = view["hang"]["thiet_bi"]
    assert _o(client, du_an, 0, hang[0], ten=("Bơm 1", "Bơm cấp"))["ok"]
    view = client.get(f"{du_an}/ho-so").get_json()
    assert "thiet_bi[0].so_luong" in view["vet"]
    assert _o(client, du_an, 0, view["hang"]["thiet_bi"][0], so_luong=(2, 9))["ok"]
    view = client.get(f"{du_an}/ho-so").get_json()
    assert set(view["vet"]) == {"thiet_bi[1].so_luong"}
    _sua(client, du_an, {"op": "xoa_hang", "ds": "thiet_bi", "i": 0, "hang": view["hang"]["thiet_bi"][0]})
    assert set(client.get(f"{du_an}/ho-so").get_json()["vet"]) == {"thiet_bi[0].so_luong"}


def test_tca20_khoa_cam(client, du_an):
    truoc = _bam_file(os.path.join(_folder(du_an), "ho-so.json"))
    ops = [_dat(k, "x") for k in ("vet", "da_nap", "phien_ban", "tep.dlnl", "tep", "anh",
                                   "van_ban.id-la", "__class__", "thong_tin_chung.__class__",
                                   "thong_tin_chung", "thiet_bi")]
    ops += [_dat("thong_tin_chung.dia_chi", "a\x00b"), _dat("thong_tin_chung.dia_chi", "a" * 20001),
            {"op": "dat_hang", "ds": "anh", "i": 0, "hang": {}, "o": {"file": {}}},
            {"op": "them_hang", "ds": "vet", "gia_tri": {}},
            {"op": "them_hang", "ds": "thiet_bi", "gia_tri": {"__class__": 1}},
            {"op": ["x"]}, None, "dat"]
    kq = _sua(client, du_an, *ops)
    assert [k["ok"] for k in kq] == [False] * len(ops)
    assert _bam_file(os.path.join(_folder(du_an), "ho-so.json")) == truoc
    assert client.post(f"{du_an}/ho-so/sua", json={"sua": [{}] * 201}).status_code == 400
    assert len(_sua(client, du_an, *[{}] * 200)) == 200


def test_tca21_can_xem(client, du_an):
    folder = _folder(du_an)
    h = ho_so.doc(folder)
    h["thiet_bi"] = [{"ten": "Bơm 1", "so_luong": 2}]
    ho_so.ghi(folder, h)
    muc = [{"khoa": "thiet_bi[0].so_luong", "loai": "xung_dot", "gia_tri": 4, "cu": 2,
            "nguon": "T01", "trich_dan": "bốn bơm"},
           {"khoa": "thong_tin_chung.dia_chi", "loai": "can_xem", "gia_tri": "Số 9", "cu": None},
           {"khoa": "thiet_bi.p_dinh_muc_kw", "loai": "bi_loai", "gia_tri": 15, "cu": None}]
    viec.ghi_file(viec.duong(folder, "trich", "can-xem.json"), {"go-cu": muc})
    url = f"{du_an}/can-xem"

    def xem():
        return {m["khoa"]: m for m in client.get(url).get_json()["muc"]}

    ds = xem()
    assert ds["thiet_bi[0].so_luong"]["nhan_duoc"] and not ds["thiet_bi.p_dinh_muc_kw"]["nhan_duoc"]
    res = client.post(url, json={"id": ds["thiet_bi.p_dinh_muc_kw"]["id"], "nhan": True})
    assert res.status_code == 409 and res.get_json()["code"] == "lech"
    assert client.post(url, json={"id": ds["thiet_bi[0].so_luong"]["id"], "nhan": True}).status_code == 200
    assert client.post(url, json={"id": ds["thong_tin_chung.dia_chi"]["id"], "nhan": False}).status_code == 200
    h = ho_so.doc(folder)
    assert h["thiet_bi"][0]["so_luong"] == 4 and h["vet"]["thiet_bi[0].so_luong"]["cach"] == "nguoi"
    assert not h["thong_tin_chung"].get("dia_chi")
    viec.ghi_file(viec.duong(folder, "trich", "can-xem.json"), {"go-cu": muc})    # áp lại cùng gói
    assert set(xem()) == {"thiet_bi.p_dinh_muc_kw"}
    assert client.post(url, json={"id": "khong-co", "nhan": True}).status_code == 404
    assert client.post(url, json={"id": 1, "nhan": "co"}).status_code == 400


def test_tca28_noi_dung_khong_dung_nhap(client, du_an, monkeypatch):
    def cam(*a, **k):
        raise AssertionError("không được dựng nháp trong yêu cầu")

    that_xuat, that_kew = ghep._xuat, trich_xuat.lay_kew
    monkeypatch.setattr(ghep, "_xuat", cam)
    monkeypatch.setattr(trich_xuat, "lay_kew", cam)
    d = client.get(f"{du_an}/noi-dung").get_json()
    assert d["co"] is False and d["muc"] == [] and d["thieu"] == []
    monkeypatch.setattr(ghep, "_xuat", that_xuat)
    monkeypatch.setattr(trich_xuat, "lay_kew", that_kew)
    _viec(client, du_an, "nhap")
    monkeypatch.setattr(ghep, "_xuat", cam)
    monkeypatch.setattr(trich_xuat, "lay_kew", cam)
    d = client.get(f"{du_an}/noi-dung").get_json()
    assert d["co"] is True and d["cu"] is False and d["muc"] and d["thieu"]
    _sua(client, du_an, _dat("thong_tin_chung.dia_chi", "mới"))
    d = client.get(f"{du_an}/noi-dung").get_json()
    assert d["co"] is True and d["cu"] is True


def test_tca29_sua_noi_dung(client, du_an):
    _viec(client, du_an, "nhap")
    muc = next(m for m in client.get(f"{du_an}/noi-dung").get_json()["muc"] if m["chu"] is None)
    khoa = f"van_ban.{muc['id']}"
    assert _sua(client, du_an, _dat(khoa, "Chữ của tôi"))[0]["ok"]

    def lay():
        return next(m for m in client.get(f"{du_an}/noi-dung").get_json()["muc"] if m["id"] == muc["id"])

    assert lay()["chu"] == "Chữ của tôi" and lay()["cach"] == "nguoi" and not lay()["ai_duoc"]
    assert _sua(client, du_an, _dat(khoa, "đè", None))[0]["code"] == "lech"
    assert _sua(client, du_an, _dat(khoa, "", "Chữ của tôi"))[0]["ok"]
    assert lay()["chu"] is None and lay()["cach"] is None
    assert muc["id"] not in ho_so.doc(_folder(du_an))["van_ban"]


def test_tca30_anh(client, du_an):
    _put(client, du_an, "a.webp", _anh_bytes("WEBP"))
    _viec(client, du_an, "quet")
    chua = client.get(f"{du_an}/noi-dung").get_json()["anh_chua_dat"]
    assert [a["ten"] for a in chua] == ["a.webp"]
    assert not _sua(client, du_an, {"op": "them_anh", "ma": chua[0]["ma"], "muc": "la"})[0]["ok"]
    assert not _sua(client, du_an, {"op": "them_anh", "ma": "T99", "muc": "bom"})[0]["ok"]
    hang = _sua(client, du_an, {"op": "them_anh", "ma": chua[0]["ma"], "muc": "bom"})[0]["gia_tri"]
    assert hang["file"].endswith(".jpg") and os.path.isfile(os.path.join(_folder(du_an), hang["file"]))
    assert client.get(f"{du_an}/noi-dung").get_json()["anh_chua_dat"] == []
    kq = _sua(client, du_an, {"op": "dat_anh", "file": hang["file"], "o": {
        "muc": {"cu": "bom", "gia_tri": "bia"}, "chu_thich": {"cu": None, "gia_tri": "Trạm bơm"},
        "xoay": {"cu": 0, "gia_tri": 90}, "thu_tu": {"cu": None, "gia_tri": "x"}}})[0]["o"]
    assert [kq[k]["ok"] for k in ("muc", "chu_thich", "xoay", "thu_tu")] == [True, True, True, False]
    assert not _sua(client, du_an, {"op": "dat_anh", "file": hang["file"], "o": {
        "xoay": {"cu": 90, "gia_tri": 45}}})[0]["o"]["xoay"]["ok"]
    assert _sua(client, du_an, {"op": "bo_anh", "file": hang["file"], "cu": "bom"})[0]["code"] == "lech"
    assert _sua(client, du_an, {"op": "bo_anh", "file": hang["file"], "cu": "bia"})[0]["ok"]
    folder = _folder(du_an)
    assert anh.xep(ho_so.doc(folder), folder)["anh"] == []
    anh.xep_theo_ten(folder)
    assert ho_so.doc(folder)["anh"] == []


def _chon(client, du_an, sid, gia_tri=True):
    return client.post(f"{du_an}/giai-phap/sua", json={"sua": [
        {"op": "chon", "id": sid, "cu": not gia_tri, "gia_tri": gia_tri}]}).get_json()["ket_qua"][0]


def _mot_giai_phap(client, du_an):
    ds = client.get(f"{du_an}/giai-phap/thu-vien", query_string={"q": "biến tần"}).get_json()["giai_phap"]
    assert 0 < len(ds) <= 50
    return ds[0]["id"]


def test_tca31_goi_y_khong_tu_chon_va_bien_tan(client, du_an, monkeypatch):
    from modules.ktnl import gp_suggest

    folder = _folder(du_an)
    h = ho_so.doc(folder)
    h["thiet_bi"] = [{"ten": f"Bơm {i}", "bien_tan": v} for i, v in
                     enumerate(["có", "Đã lắp", 1, "x", "không", "chưa", 0, "", None, "abc"])]
    ho_so.ghi(folder, h)
    truoc = _bam_file(os.path.join(folder, "ho-so.json"))
    thay = []
    that = gp_suggest.suggest

    def nghe(ban, **k):
        thay.append([r["bien_tan"] for r in ban["thiet_bi"]])
        return that(ban, **k)

    monkeypatch.setattr(gp_suggest, "suggest", nghe)
    view = client.get(f"{du_an}/giai-phap").get_json()
    assert thay[0] == [True, True, True, True, False, False, False, None, None, None]
    assert [c["id"] for c in view["chon"]] == [view["noi_vi"]]
    assert _bam_file(os.path.join(folder, "ho-so.json")) == truoc
    assert not os.path.exists(os.path.join(folder, "viec", "giai-phap.json"))


def test_tca32_thieu_so_hoac_so_vi_du_thi_khong_ghi(client, du_an):
    sid = _mot_giai_phap(client, du_an)
    chon = _chon(client, du_an, sid)["chon"]
    assert chon["nhap"] == {}, "số ví dụ không được tự thành số thật"
    res = client.post(f"{du_an}/giai-phap/ghi", json={})
    d = res.get_json()
    assert res.status_code == 422 and d["code"] == "chua_du"
    assert next(g for g in d["giai_phap"] if g["id"] == sid)["du"] is False
    folder = _folder(du_an)
    assert not os.path.exists(os.path.join(folder, "ra", "giai-phap.xlsx"))
    assert os.listdir(os.path.join(folder, "viec", "tam")) == []
    assert not ho_so.doc(folder)["tep"]["gp"]
    kq = client.post(f"{du_an}/giai-phap/sua", json={"sua": [
        {"op": "o", "id": sid, "o": "Z99", "cu": None, "gia_tri": 1},
        {"op": "o", "id": sid, "o": "D7", "cu": None, "gia_tri": "0.5"},
        {"op": "o", "id": sid, "o": "D7", "cu": None, "gia_tri": True},
        {"op": "chung", "o": "D7", "cu": None, "gia_tri": 1},
        {"op": "chon", "id": "khong-co", "cu": False, "gia_tri": True},
        {"op": "nhom", "id": sid, "cu": 2, "gia_tri": 4}]}).get_json()["ket_qua"]
    assert [k["ok"] for k in kq] == [False] * 6


def _nhap_du(client, du_an, sid):
    """Số tổng hợp cho mọi ô còn thiếu, đến khi giải pháp đủ."""
    for _ in range(3):
        kq = client.post(f"{du_an}/giai-phap/tinh", json={}).get_json()
        g = next(x for x in kq["giai_phap"] if x["id"] == sid)
        if g["du"] and not kq["chung"]["loi"]:
            return kq
        view = client.get(f"{du_an}/giai-phap").get_json()
        mau = {(c["id"], o["o"]): o.get("vi_du") for c in view["chon"] for o in c["o"]}
        mau_chung = {o["o"]: o.get("vi_du") for o in view["chung"]["o"]}
        ops = [{"op": "o", "id": sid, "o": t["o"], "cu": None, "gia_tri": mau.get((sid, t["o"])) or 10}
               for t in g["thieu"] + g["con_vi_du"]]
        ops += [{"op": "chung", "o": t["o"], "cu": None, "gia_tri": mau_chung.get(t["o"]) or 1000}
                for t in kq["chung"]["thieu"]]
        client.post(f"{du_an}/giai-phap/sua", json={"sua": ops})
    raise AssertionError(kq)


def test_tca33_ghi_du_so_chi_chua_giai_phap_da_chon(client, du_an):
    from modules.ktnl.loader_gp import load_gp

    sid = _mot_giai_phap(client, du_an)
    _chon(client, du_an, sid)
    _nhap_du(client, du_an, sid)
    res = client.post(f"{du_an}/giai-phap/ghi", json={})
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["dang_dung"]
    folder = _folder(du_an)
    data = load_gp(os.path.join(folder, "ra", "giai-phap.xlsx"), strict=True)
    assert len(data.solutions) == 2
    assert ho_so.doc(folder)["tep"]["gp"] == "ra/giai-phap.xlsx"
    assert os.listdir(os.path.join(folder, "viec", "tam")) == []


def test_tca34_khong_de_excel_gp_cua_nguoi_dung(client, du_an):
    _put(client, du_an, "gp cua toi.xlsx", b"file cua nguoi dung")
    folder = _folder(du_an)
    file = os.path.join(folder, "nguon", "gp cua toi.xlsx")
    bam = _bam_file(file)
    client.post(f"{du_an}/tep/vai-tro",
                json={"khoa": "gp", "duong_dan": "nguon/gp cua toi.xlsx", "cu": None})
    for than in ({"dung": False}, {}, {"dung": "true"}):
        res = client.post(f"{du_an}/giai-phap/ghi", json=than)
        assert res.status_code == 200 and res.get_json()["dang_dung"] is False, than
        assert ho_so.doc(folder)["tep"]["gp"] == "nguon/gp cua toi.xlsx"
        assert _bam_file(file) == bam
    res = client.post(f"{du_an}/giai-phap/ghi", json={"dung": True})
    assert res.get_json()["dang_dung"] is True
    assert ho_so.doc(folder)["tep"]["gp"] == "ra/giai-phap.xlsx" and _bam_file(file) == bam
    _viec(client, du_an, "quet")
    assert ho_so.doc(folder)["tep"]["gp"] == "ra/giai-phap.xlsx" and _bam_file(file) == bam


def test_tca35_xuat_tai_word(client, du_an):
    client.post(f"{du_an}/ten", json={"ten": "Nhà máy: Đông/Tây?"})
    assert client.get(f"{du_an}/tai/word").status_code == 404
    assert client.get(f"{du_an}/ket-qua").get_json() == {"ket_qua": None}
    _viec(client, du_an, "xuat")
    kq = client.get(f"{du_an}/ket-qua").get_json()["ket_qua"]
    assert kq["cu"] is False and kq["doi_chieu"] and kq["thieu"] and isinstance(kq["canh_bao"], list)
    res = client.get(f"{du_an}/tai/word")
    assert res.status_code == 200 and res.data.startswith(b"PK")
    ten = unquote(res.headers["Content-Disposition"].split("filename*=UTF-8''")[1])
    assert ten == "Báo cáo KTNL - Nhà máy ĐôngTây.docx"
    assert len(kho.ten_tai_ve("a" * 200, ".docx")) == len("Báo cáo KTNL - .docx") + 120
    _sua(client, du_an, _dat("thong_tin_chung.dia_chi", "mới"))
    assert client.get(f"{du_an}/ket-qua").get_json()["ket_qua"]["cu"] is True


def test_tca36_tai_goi(client, du_an, monkeypatch, tmp_path):
    _put(client, du_an, "ảnh.jpg", _anh_bytes())
    folder = _folder(du_an)
    viec.ghi_file(viec.duong(folder, "viec", "tam", "rac.json"), {})
    open(viec.duong(folder, "viec", ".khoa"), "w").close()
    ngoai = tmp_path / "bi-mat.txt"
    ngoai.write_text("không được đóng gói", encoding="utf-8")
    try:
        os.symlink(ngoai, os.path.join(folder, "nguon", "lien.txt"))
    except OSError:
        pass
    tam = tmp_path / "tam-he-thong"
    tam.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tam))
    for headers in ({}, {"X-PLT-Archive": "rar"}):
        res = client.get(f"{du_an}/tai/goi", headers=headers)
        assert res.status_code == 200
        data, ten = res.data, unquote(res.headers["Content-Disposition"])
        fallback = res.headers.get("X-PLT-Archive-Fallback")
        res.close()
        if headers and not data.startswith(b"Rar!"):
            assert fallback, "yêu cầu RAR phải đi qua rar_response"
        if data.startswith(b"PK"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                assert z.testzip() is None
            assert "ho-so.json" in names and "anh/ảnh.jpg" in names
            assert not [n for n in names if n.startswith("viec/tam") or n.endswith((".khoa", "lien.txt"))]
        assert "Cơ sở mẫu" in ten
        assert os.listdir(tam) == []


def test_tca36_tca37_dang_chay_thi_409_va_xoa(client, du_an, monkeypatch):
    mo = threading.Event()
    monkeypatch.setitem(chay_nen._BUOC, "nhap", lambda cx, opt: mo.wait(60))
    _put(client, du_an, "a.txt", b"abc")
    folder = _folder(du_an)
    assert client.post(f"{du_an}/viec", json={"loai": "nhap"}).status_code == 202
    try:
        for res in (client.get(f"{du_an}/tai/goi"),
                    client.post(f"{du_an}/xoa", json={"xac_nhan": True}),
                    client.post(f"{du_an}/tep/xoa", json={"duong_dan": "nguon/a.txt"}),
                    client.post(f"{du_an}/viec", json={"loai": "xuat"})):
            assert res.status_code == 409 and res.get_json()["code"] == "dang_chay"
        assert _put(client, du_an, "b.txt").status_code == 201
    finally:
        mo.set()
        _cho_viec(client, du_an)
    for than in ({}, {"xac_nhan": "true"}, {"xac_nhan": 1}):
        assert client.post(f"{du_an}/xoa", json=than).status_code == 400
    truoc = _cay(folder)
    assert client.post(f"{du_an}/xoa", json={"xac_nhan": True}).status_code == 200
    (moved,) = os.listdir(os.path.join(kho.goc(), "da-xoa"))
    assert moved.startswith(_ma(du_an)) and _cay(os.path.join(kho.goc(), "da-xoa", moved)) == truoc


def test_tca37_bi_giu_thoang_qua_thi_thu_lai(client, du_an, monkeypatch):
    that, lan = os.rename, []

    def khoa_hai_lan(*a):
        lan.append(a)
        if len(lan) <= 2:
            raise PermissionError("đang mở")
        that(*a)

    monkeypatch.setattr(os, "rename", khoa_hai_lan)
    assert client.post(f"{du_an}/xoa", json={"xac_nhan": True}).status_code == 200
    assert len(lan) == 3 and client.get(du_an).status_code == 404


def test_tca37_bi_khoa_thi_du_an_con_nguyen(client, du_an, monkeypatch):
    def khoa(*a):
        raise PermissionError("đang mở")

    monkeypatch.setattr(os, "rename", khoa)
    res = client.post(f"{du_an}/xoa", json={"xac_nhan": True})
    assert res.status_code == 409 and res.get_json()["code"] == "ban"
    assert client.get(du_an).status_code == 200


def test_tca25_loi_khong_luong_truoc_khong_lo_gi(client, du_an, monkeypatch):
    folder = _folder(du_an)

    def no(*a):
        raise RuntimeError(f"{folder} khoa-bi-mat-123")

    monkeypatch.setattr(sua, "xem_ho_so", no)
    res = client.get(f"{du_an}/ho-so")
    assert res.status_code == 500 and res.get_json()["code"] == "loi"
    body = res.get_data(as_text=True)
    assert "khoa-bi-mat" not in body and kho.goc() not in body and _ma(du_an) not in body


def test_tca26_api_ai_khong_lo_khoa(client, monkeypatch):
    monkeypatch.setenv("PLT_KTNL_AI_URL", "https://may.invalid/v1")
    monkeypatch.setenv("PLT_KTNL_AI_KEY", "khoa-bi-mat-123")
    monkeypatch.setenv("PLT_KTNL_AI_MODEL", "m")
    res = client.get(f"{API}/ai")
    assert res.get_json() == {"co_khoa": True, "may_chu": "may.invalid"}
    assert client.post(f"{API}/ai", json={"key": "x"}).status_code == 405


def test_tca38_tinh():
    goc = Path(__file__).resolve().parents[1] / "modules" / "baocao_ktnl"
    assert (goc / "trich_xuat.py").read_text(encoding="utf-8").count("def _thu_tu(") == 1
    for ten in ("api", "kho", "chay_nen", "sua", "bieu_mau"):
        assert "from __future__ import annotations" in (goc / f"{ten}.py").read_text(encoding="utf-8")


# ── đợt 3, vòng sửa 2 ──

def _tai(client, du_an, duong, data):
    res = client.put(f"{du_an}/tep", query_string={"duong": duong, "thu_muc": 1}, data=data,
                     content_type="application/octet-stream")
    assert res.status_code == 201


def _ke_hoach() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    wb.active.append(["stt", "name", "file", "img", "imgend", "p", "cos_phi"])
    wb.active.append([1, "Bơm 1", "S0001", 1, 2, None, None])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _excel_khac() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    wb.active.append(["Danh mục", "Số lượng"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_goi_kew_chi_gom_file_do(client, du_an):
    from modules.baocao_ktnl import nguon

    folder = _folder(du_an)
    khac = {"ghi.txt": b"a", "bang.csv": b"a,b", "doc.md": b"x", "kem.zip": b"PK",
            "kem.rar": b"Rar!", "khac.xlsx": _excel_khac()}
    for ten, data in {**khac, "S0001/INPS0001.KEW": b"k", "PS-SD001.BMP": b"b",
                      "ke-hoach.xlsx": _ke_hoach()}.items():
        _tai(client, du_an, f"do/{ten}", data)
    assert nguon.nen_thu_muc_kew(folder) == ["nguon/do.zip"]
    with zipfile.ZipFile(os.path.join(folder, "nguon", "do.zip")) as z:
        assert sorted(z.namelist()) == ["PS-SD001.BMP", "S0001/INPS0001.KEW", "ke-hoach.xlsx"]
    assert sorted(os.listdir(os.path.join(folder, "nguon", "do"))) == sorted(khac)


def test_tai_hai_lan_gop_vao_mot_goi(client, du_an):
    from modules.baocao_ktnl import nguon

    folder = _folder(du_an)
    _tai(client, du_an, "do/S0001/INPS0001.KEW", b"mot")
    assert nguon.nen_thu_muc_kew(folder) == ["nguon/do.zip"]
    _tai(client, du_an, "do/S0001/PS-SD002.BMP", b"hai")        # tải bù, không có file INPS
    assert nguon.nen_thu_muc_kew(folder) == ["nguon/do.zip"]
    _tai(client, du_an, "do/S0001/INPS0001.KEW", b"mot")        # tải lại y hệt: bỏ bản rời
    assert nguon.nen_thu_muc_kew(folder) == []
    with zipfile.ZipFile(os.path.join(folder, "nguon", "do.zip")) as z:
        assert sorted(z.namelist()) == ["S0001/INPS0001.KEW", "S0001/PS-SD002.BMP"]
        assert z.read("S0001/INPS0001.KEW") == b"mot"
    assert sorted(os.listdir(os.path.join(folder, "nguon"))) == ["do.zip"]


def test_hai_dot_do_trung_ten_thanh_hai_goi(client, du_an):
    from modules.baocao_ktnl import nguon

    folder = _folder(du_an)

    def trong(ten):
        with zipfile.ZipFile(os.path.join(folder, "nguon", ten)) as z:
            return {n: z.read(n) for n in z.namelist()}

    dot_1 = {"S0001/INPS0001.KEW": b"mot", "S0001/PS-SD001.BMP": b"anh"}
    for ten, data in dot_1.items():
        _tai(client, du_an, f"do/{ten}", data)
    assert nguon.nen_thu_muc_kew(folder) == ["nguon/do.zip"]
    dot_2 = {"S0001/INPS0001.KEW": b"hai", "S0001/PS-SD001.BMP": b"anh"}
    for ten, data in dot_2.items():
        _tai(client, du_an, f"do/{ten}", data)
    assert nguon.nen_thu_muc_kew(folder) == ["nguon/do (2).zip"]
    assert trong("do.zip") == dot_1 and trong("do (2).zip") == dot_2
    kq = nguon.quet(folder)
    assert any("Có hai đợt đo trùng tên file, hãy chọn gói đo dùng cho báo cáo" in c
               for c in kq.canh_bao)
    assert sorted(kq.ung_vien["kew"]) == ["nguon/do (2).zip", "nguon/do.zip"]
    for ten, data in dot_1.items():                             # tải lại đợt 1: không thêm gói
        _tai(client, du_an, f"do/{ten}", data)
    assert nguon.nen_thu_muc_kew(folder) == []
    _tai(client, du_an, "do/S0001/PS-SD002.BMP", b"bu")         # tải bù vào gói mới nhất
    assert nguon.nen_thu_muc_kew(folder) == ["nguon/do (2).zip"]
    assert trong("do.zip") == dot_1 and len(trong("do (2).zip")) == 3


def test_goi_kew_khong_gom_nx_mba_va_excel_ket_qua(client, du_an):
    from modules.baocao_ktnl import nguon

    folder = _folder(du_an)
    for ten, data in {"S0001/INPS0001.KEW": b"k", "NX MBA 1.xlsx": _ke_hoach(),
                      "kq/bang.xlsx": _ke_hoach(),
                      "ke-hoach.xlsx": _ke_hoach()}.items():
        _tai(client, du_an, f"do/{ten}", data)
    ten_kq = next(k for k in nguon.kew_chen._TIEN_TO) + ".docx"
    _tai(client, du_an, f"do/kq/{ten_kq}", b"d")
    assert nguon.nen_thu_muc_kew(folder) == ["nguon/do.zip"]
    with zipfile.ZipFile(os.path.join(folder, "nguon", "do.zip")) as z:
        assert sorted(z.namelist()) == ["S0001/INPS0001.KEW", "ke-hoach.xlsx"]
    assert os.path.isfile(os.path.join(folder, "nguon", "do", "NX MBA 1.xlsx"))
    assert os.path.isfile(os.path.join(folder, "nguon", "do", "kq", "bang.xlsx"))


def test_them_dong_gui_lai_chi_mot_dong(client, du_an):
    op = {"op": "them_hang", "ds": "thiet_bi", "gia_tri": {}, "yc": "abc"}
    assert _sua(client, du_an, op)[0]["i"] == 0
    assert _sua(client, du_an, op)[0]["i"] == 0
    assert len(ho_so.doc(_folder(du_an))["thiet_bi"]) == 1


def test_413_tra_json(client, du_an, monkeypatch):
    monkeypatch.setitem(app.config, "MAX_CONTENT_LENGTH", 1024 * 1024)
    res = client.put(f"{du_an}/tep", query_string={"duong": "a.txt"}, data=b"x" * (1 << 21),
                     content_type="application/octet-stream")
    assert res.status_code == 413 and res.get_json()["code"] == "qua_lon"


# ── đợt 3, vòng sửa 2 ──

def test_v2_them_hang_gui_lai_khong_tao_hai_dong(client, du_an):
    op = {"op": "them_hang", "ds": "thiet_bi", "gia_tri": {}, "yc": "abc"}
    a = _sua(client, du_an, op)
    b = _sua(client, du_an, op)
    assert a == b and len(_doc_hs(client, du_an)["thiet_bi"]) == 1
    _sua(client, du_an, {**op, "yc": "def"})
    assert len(_doc_hs(client, du_an)["thiet_bi"]) == 2


def test_v2_413_la_json(client, du_an, monkeypatch):
    monkeypatch.setitem(app.config, "MAX_CONTENT_LENGTH", 5)
    res = _put(client, du_an, "a.txt", b"123456")
    assert res.status_code == 413 and res.get_json()["code"] == "qua_lon"


def test_v2_tai_len_thu_lai_khi_dich_dang_bi_doc(client, du_an, monkeypatch):
    that, dem = os.replace, []

    def ban_mot_lan(src, dst):
        if str(dst).endswith("a.txt") and not dem:
            dem.append(1)
            raise PermissionError("đang bị quét")
        return that(src, dst)

    monkeypatch.setattr(os, "replace", ban_mot_lan)
    assert _put(client, du_an, "a.txt").status_code == 201
    assert dem and os.path.isfile(os.path.join(_folder(du_an), "nguon", "a.txt"))


def test_v2_thieu_thang_ghi_vao_nguon(client, du_an, monkeypatch):
    data = _dlnl(_folder(du_an))
    for series in data.fuels[:2]:
        del series.qty[("Năm 2025", 3)]
    monkeypatch.setattr(loader_dlnl, "load_dlnl", lambda *a, **k: data)
    chung = client.get(f"{du_an}/giai-phap").get_json()["chung"]
    assert "D28" not in chung["nhap"] and "thiếu tháng 3" in chung["nguon"]["D28"]
    assert chung["nhap"]["D30"] == 1100 and "thiếu tháng 3" in chung["nguon"]["D30"]
