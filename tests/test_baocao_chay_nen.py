"""Test khói việc nền của màn hình Báo cáo KTNL."""
from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import pytest
import requests

from app import app
from modules.baocao_ktnl import chay_nen, ghep, ho_so, kho, nguon, viec
from modules.baocao_ktnl.__main__ import main
from modules.ktnl import ai_assist
from tests.baocao_mau import du_an_ai, may_chu_gia, phan, tra_loi_mau


def _cho(folder: str) -> dict:
    for _ in range(1200):
        cv = chay_nen.lay(folder)
        if cv["trang_thai"] != "dang_chay":
            return cv
        time.sleep(0.1)
    raise AssertionError("việc không kết thúc")


def test_xuat_va_gian_doan():
    folder = kho.thu_muc(kho.tao_du_an("Cơ sở mẫu", "nha_may")["ma"])
    chay_nen.bat_dau(folder, "xuat")
    cv = _cho(folder)
    assert cv["trang_thai"] == "xong", cv
    assert cv["phan_tram"] == 100
    chay_nen.quen(folder)
    viec.ghi_file(viec.duong(folder, "viec", "cong-viec.json"), {**cv, "trang_thai": "dang_chay"})
    assert chay_nen.lay(folder)["trang_thai"] == "gian_doan"
    assert ho_so.doc(folder)["nganh"] == "nha_may"


@pytest.mark.parametrize("ghi_loi", [False, True])
def test_ghi_dia_xong_moi_cong_bo_trang_thai_cuoi(monkeypatch, ghi_loi):
    folder = kho.thu_muc(kho.tao_du_an("Cơ sở mẫu", "nha_may")["ma"])
    monkeypatch.setitem(chay_nen._BUOC, "nhap", lambda cx, opt: None)
    dang_ghi, cho_ghi = threading.Event(), threading.Event()
    that = viec.ghi_file

    def ghi(path, data):
        if path.endswith("cong-viec.json") and data["trang_thai"] != "dang_chay":
            dang_ghi.set()
            cho_ghi.wait(30)
            if ghi_loi:
                raise PermissionError("đang mở")
        that(path, data)

    monkeypatch.setattr(viec, "ghi_file", ghi)
    chay_nen.bat_dau(folder, "nhap")
    try:
        assert dang_ghi.wait(30)
        assert chay_nen.lay(folder)["trang_thai"] == "dang_chay"
        assert chay_nen.dang_chay(folder)
    finally:
        cho_ghi.set()
    cv = _cho(folder)
    assert cv["trang_thai"] == "xong" and cv["phan_tram"] == 100 and cv["ket_thuc"]
    if not ghi_loi:
        assert viec.doc_file(viec.duong(folder, "viec", "cong-viec.json"), {}) == cv


def test_dung(monkeypatch):
    folder = kho.thu_muc(kho.tao_du_an("Cơ sở mẫu", "nha_may")["ma"])

    def cham(cx, _opt):
        while True:
            cx.kiem_dung()
            time.sleep(0.02)

    monkeypatch.setitem(chay_nen._BUOC, "nhap", cham)
    chay_nen.bat_dau(folder, "nhap")
    try:
        chay_nen.bat_dau(folder, "quet")
    except kho.LoiApi as exc:
        assert exc.ma_loi == "dang_chay"
    else:
        raise AssertionError("phải từ chối việc thứ hai")
    chay_nen.dung(folder)
    assert _cho(folder)["trang_thai"] == "da_dung"


# ══════════════════════ nghiệm thu đợt 3: việc nền ══════════════════════

def _moi(ten="Cơ sở mẫu"):
    return kho.thu_muc(kho.tao_du_an(ten, "nha_may")["ma"])


def _url(folder):
    return f"/api/bao-cao-ktnl/du-an/{os.path.basename(folder)}"


def _ghi(folder, rel, data=b"x"):
    path = Path(folder, *rel.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _quet(folder):
    chay_nen.bat_dau(folder, "quet")
    cv = _cho(folder)
    assert cv["trang_thai"] == "xong", cv
    return cv


def test_tca22_202_tien_do_va_hai_du_an_noi_tiep(monkeypatch):
    a, b = _moi("A"), _moi("B")
    dang, lon_nhat, mau = [], [], {a: [], b: []}

    def nhap(folder, tien_trinh=None):
        dang.append(folder)
        lon_nhat.append(len(dang))
        for pct in (10, 60, 30, 90):
            tien_trinh(pct, "bước")
            mau[folder].append(chay_nen.lay(folder)["phan_tram"])
            time.sleep(0.2)
        dang.remove(folder)
        return ghep.KetQua("", [], [], [], [])

    monkeypatch.setattr(ghep, "lap_nhap", nhap)
    client = app.test_client()
    for folder in (a, b):
        res = client.post(f"{_url(folder)}/viec", json={"loai": "nhap"})
        assert res.status_code == 202 and res.get_json()["trang_thai"] == "dang_chay"
    res = client.post(f"{_url(a)}/viec", json={"loai": "quet"})
    assert res.status_code == 409 and res.get_json()["viec"]["loai"] == "nhap"
    for folder in (a, b):
        cv = _cho(folder)
        assert cv["trang_thai"] == "xong" and cv["phan_tram"] == 100
        assert mau[folder] == sorted(mau[folder])
    assert max(lon_nhat) == 1
    assert client.post(f"{_url(a)}/viec/dung", json={}).status_code == 409
    for than in ({"loai": "la"}, {}, {"loai": "viet", "muc": "x"}):
        assert client.post(f"{_url(a)}/viec", json=than).status_code == 400, than


def test_tca23_dung_giua_cac_goi_ai_giu_goi_da_xong(monkeypatch, tmp_path):
    folder = _moi()
    du_an_ai(tmp_path / "mau", so_anh=2)
    for ten in ("nguon/tai-lieu.txt", "anh/anh0.png", "anh/anh1.png"):
        _ghi(folder, ten, (tmp_path / "mau" / ten).read_bytes())
    with may_chu_gia(monkeypatch, tmp_path) as may:
        luc_dung = []

        def tra_loi(payload):
            if "Mỗi dòng của bảng thiết bị" in phan(payload)[0] and not luc_dung:
                luc_dung.append(len(may.yeu_cau))
                chay_nen.dung(folder)
            return tra_loi_mau(payload)

        may.tra_loi = tra_loi
        chay_nen.bat_dau(folder, "doc", ai=True, may_chu=ai_assist.host())
        cv = _cho(folder)
        assert cv["trang_thai"] == "da_dung", cv
        assert luc_dung == [len(may.yeu_cau)], "gói sau không được gửi khi đã bấm dừng"
    assert [r["ten"] for r in ho_so.doc(folder)["thiet_bi"]] == ["Máy bơm A", "Máy bơm B"]
    assert "khoa-gia" not in json.dumps(cv, ensure_ascii=False)


def test_tca23_dung_khi_xuat_giu_word_cu(monkeypatch):
    folder = _moi()
    chay_nen.bat_dau(folder, "xuat")
    assert _cho(folder)["trang_thai"] == "xong"
    ra = Path(folder, "ra")
    cu = (ra / "bao-cao-ktnl.docx").read_bytes()
    truoc = sorted(p.name for p in ra.iterdir())
    that = ghep.xuat_bao_cao

    def dung_roi_xuat(f, *a, **k):
        chay_nen.dung(f)
        return that(f, *a, **k)

    monkeypatch.setattr(ghep, "xuat_bao_cao", dung_roi_xuat)
    chay_nen.bat_dau(folder, "xuat")
    assert _cho(folder)["trang_thai"] == "da_dung"
    assert (ra / "bao-cao-ktnl.docx").read_bytes() == cu
    assert sorted(p.name for p in ra.iterdir()) == truoc


def test_tca24_gian_doan_chay_viec_moi_duoc():
    folder = _moi()
    viec.ghi_file(viec.duong(folder, "viec", "cong-viec.json"),
                  {"id": "x", "loai": "doc", "trang_thai": "dang_chay", "dang_dung": True})
    client = app.test_client()
    cv = client.get(f"{_url(folder)}/viec").get_json()["viec"]
    assert cv["trang_thai"] == "gian_doan" and not cv["dang_dung"]
    _quet(folder)


@pytest.mark.parametrize("loi", ["la", "ho_so"])
def test_tca25_viec_loi_khong_lo_duong_dan(monkeypatch, loi):
    folder = _moi()
    tam = os.path.join(tempfile.gettempdir(), "baocao_x", "a.docx")

    def no(f, tien_trinh=None):
        if loi == "la":
            raise RuntimeError(f"{f} khoa-bi-mat")
        raise ho_so.HoSoError(f"Không đọc được {os.path.join(f, 'nguon', 'a.docx')} và {tam}")

    monkeypatch.setattr(ghep, "lap_nhap", no)
    chay_nen.bat_dau(folder, "nhap")
    cv = _cho(folder)
    text = json.dumps(cv, ensure_ascii=False)
    assert cv["trang_thai"] == "loi" and cv["loi"]
    assert "khoa-bi-mat" not in text and kho.goc() not in cv["loi"]
    assert tempfile.gettempdir() not in cv["loi"], cv["loi"]


def test_tca26_khong_khoa_va_may_chu_doi(monkeypatch, tmp_path):
    folder = _moi()
    client = app.test_client()
    for name in ("PLT_KTNL_AI_URL", "PLT_KTNL_AI_KEY", "PLT_KTNL_AI_MODEL"):
        monkeypatch.delenv(name, raising=False)

    def cam(*a, **k):
        raise AssertionError("không được gửi request")

    monkeypatch.setattr(requests, "post", cam)
    monkeypatch.setattr(requests, "get", cam)
    for than in ({"loai": "doc", "ai": True, "may_chu": ""}, {"loai": "viet", "may_chu": "x"}):
        res = client.post(f"{_url(folder)}/viec", json=than)
        assert res.status_code == 503 and res.get_json()["code"] == "chua_co_khoa"
    chay_nen.bat_dau(folder, "doc", ai=False)
    assert _cho(folder)["trang_thai"] == "xong"
    with may_chu_gia(monkeypatch, tmp_path) as may:
        for than in ({"loai": "doc", "ai": True, "may_chu": "may.khac"}, {"loai": "viet"}):
            res = client.post(f"{_url(folder)}/viec", json=than)
            assert res.status_code == 409 and res.get_json()["code"] == "may_chu_doi"
        assert may.yeu_cau == []


def _du_lieu_do(folder, goc="nguon/Site"):
    _ghi(folder, f"{goc}/S0001/INPS0001.KEW", b"do 1")
    _ghi(folder, f"{goc}/S0001/PS-SD001.BMP", b"BM1")


def _trong_zip(path):
    with zipfile.ZipFile(path) as z:
        return sorted(z.namelist())


def test_tca27_thu_muc_hon_hop_chi_gom_file_do():
    folder = _moi()
    _du_lieu_do(folder)
    khac = ["ghi-chu.txt", "bang.csv", "mo-ta.md", "bien-ban.docx", "so-do.pdf", "anh.jpg"]
    for ten in khac:
        _ghi(folder, f"nguon/Site/{ten}", ten.encode())
    goi = io.BytesIO()
    with zipfile.ZipFile(goi, "w") as z:
        z.writestr("tai-lieu.txt", "Địa chỉ: Số 1")
    _ghi(folder, "nguon/Site/ho-so-cu.zip", goi.getvalue())
    _quet(folder)
    trong = _trong_zip(Path(folder, "nguon", "Site.zip"))
    assert trong == ["S0001/INPS0001.KEW", "S0001/PS-SD001.BMP"]
    for ten in khac + ["ho-so-cu.zip"]:
        assert Path(folder, "nguon", "Site", ten).is_file(), ten
    assert ho_so.doc(folder)["tep"]["kew"] == "nguon/Site.zip"


def test_tca27_file_do_nam_thang_khong_dong_toi_tai_lieu():
    folder = _moi()
    _ghi(folder, "nguon/INPS0001.KEW")
    _ghi(folder, "nguon/ghi.txt")
    assert nguon.nen_thu_muc_kew(folder) == ["nguon/du-lieu-do-kew.zip"]
    assert Path(folder, "nguon", "ghi.txt").is_file()
    assert not Path(folder, "nguon", "INPS0001.KEW").exists()


def test_tca27_loi_nen_giu_nguyen_thu_muc():
    folder = _moi()
    _du_lieu_do(folder)

    def hong(*a):
        raise OSError("hết chỗ")

    assert nguon.nen_thu_muc_kew(folder, hong) == []
    assert Path(folder, "nguon", "Site", "S0001", "INPS0001.KEW").read_bytes() == b"do 1"
    assert not list(Path(folder, "nguon").glob("*.zip"))
    assert not list(Path(folder, "viec", "tam").iterdir())


def test_tca27_dong_lenh_quet_khong_nen():
    folder = _moi()
    _du_lieu_do(folder)
    main(["quet", folder])
    assert Path(folder, "nguon", "Site", "S0001", "INPS0001.KEW").is_file()
    assert not list(Path(folder, "nguon").glob("*.zip"))


def test_tai_bu_file_kew_khong_tach_thanh_goi_le():
    """Lần tải đầu thiếu một file; tải bù rồi quét lại thì gói đang dùng phải đủ."""
    folder = _moi()
    _du_lieu_do(folder)
    _quet(folder)
    client = app.test_client()
    res = client.put(f"{_url(folder)}/tep?duong=Site/S0002/INPS0002.KEW&thu_muc=1", data=b"do 2",
                     content_type="application/octet-stream")
    assert res.status_code == 201
    _quet(folder)
    dang_dung = ho_so.doc(folder)["tep"]["kew"]
    trong = _trong_zip(Path(folder, *dang_dung.split("/")))
    assert "S0001/INPS0001.KEW" in trong and "S0002/INPS0002.KEW" in trong, (
        dang_dung, trong, sorted(p.name for p in Path(folder, "nguon").iterdir()))


def test_tai_hai_lan_cung_goi_kew_khong_nhan_doi():
    """Kéo lại đúng thư mục đã tải (đã được nén): không sinh gói thứ hai."""
    folder = _moi()
    for _ in range(2):
        _du_lieu_do(folder)
        _quet(folder)
    assert [p.name for p in Path(folder, "nguon").glob("*.zip")] == ["Site.zip"]
