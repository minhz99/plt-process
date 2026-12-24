"""Đợt 2: xếp ảnh (TC13)."""
from __future__ import annotations

import base64
import io
from pathlib import Path

import pytest
from PIL import Image

from modules.baocao_ktnl import anh, ho_so, nguon, viec
from modules.baocao_ktnl.ghep import xuat_bao_cao
from tests.baocao_mau import (anh_van, du_an_ai, may_chu_gia, mo, phan, sha_media,
                              tra_loi_mau)


@pytest.fixture
def may(monkeypatch, tmp_path):
    with may_chu_gia(monkeypatch, tmp_path) as m:
        yield m


def _tra(folder, goi, **doi):
    rows = []
    for a in goi.anh:
        row = {"ma": a["ma"], "muc": "bom", "chu_thich": "Cụm bơm", "chu_trong_anh": [],
               "tin_cay": 0.9, "dung": True, "ly_do": "x"}
        row.update(doi)
        rows.append(row)
    return {"anh": rows}


def _xep(folder, **doi):
    for g in viec.goi_viec(folder, "anh", tat_ca=True):
        viec.ap_dung(folder, g, _tra(folder, g, **doi))
    return ho_so.doc(folder)["anh"]


def test_tc13_anh_gui_jpeg_thu_nho_khong_exif_gps(may, tmp_path):
    folder = du_an_ai(tmp_path / "p")
    exif = Image.Exif()
    exif[0x010F] = "May anh vi du"
    exif[0x8825] = {1: "N", 2: (10.0, 20.0, 30.0)}
    anh_van(Path(folder, "anh", "lon.jpg"), 7, size=(2000, 1000), exif=exif)
    assert Image.open(Path(folder, "anh", "lon.jpg")).getexif().get(0x010F)
    Image.new("RGB", (32, 24), "blue").save(Path(folder, "anh", "PS-SD001.BMP"))
    nguon.quet(folder)
    viec.chay_api(folder, viec.goi_viec(folder, "anh"))
    parts = phan(may.yeu_cau[0])[2]
    assert len(parts) == 1
    url = parts[0]["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,")
    raw = base64.b64decode(url.split(",", 1)[1])
    im = Image.open(io.BytesIO(raw))
    assert im.format == "JPEG" and im.size == (1024, 512)
    assert not dict(im.getexif()) and b"Exif" not in raw and b"May anh" not in raw
    assert "PS-SD" not in str(may.yeu_cau[0])


def test_tc13_gan_trung_va_toi_da_4(tmp_path):
    folder = du_an_ai(tmp_path / "p", so_anh=6)
    anh_van(Path(folder, "anh", "ban-nho.png"), 1, size=(160, 120))     # trùng anh0
    nguon.quet(folder)
    ma_gui = [a["ma"] for g in viec.goi_viec(folder, "anh") for a in g.anh]
    assert len(ma_gui) == 6
    rows = _xep(folder)
    assert len(rows) == 4 and "anh/ban-nho.png" not in [r["file"] for r in rows]


def test_tc13_nguong_tin_cay_va_dung(tmp_path):
    folder = du_an_ai(tmp_path / "p", so_anh=2)
    nguon.quet(folder)
    assert _xep(folder, tin_cay=0.49) == []
    assert _xep(folder, dung=False) == []
    assert _xep(folder, muc=None) == []
    assert len(_xep(folder, tin_cay=0.5)) == 2


@pytest.mark.parametrize("doi", [{"muc": "cho_la"}, {"tin_cay": 1.1}, {"tin_cay": -0.1},
                                 {"ma": "T99"}, {"dung": "có"}])
def test_tc13_ket_qua_sai_bi_tu_choi(tmp_path, doi):
    folder = du_an_ai(tmp_path / "p", so_anh=2)
    nguon.quet(folder)
    g = viec.goi_viec(folder, "anh")[0]
    with pytest.raises(viec.KetQuaSai):
        viec.ap_dung(folder, g, _tra(folder, g, **doi))
    with pytest.raises(viec.KetQuaSai):
        viec.ap_dung(folder, g, {"anh": _tra(folder, g)["anh"][:1]})      # thiếu mã
    assert ho_so.doc(folder)["anh"] == []


@pytest.mark.parametrize("chu", ["Máy bơm 75 kW", "Biến tần model XZ900"])
def test_tc13_chu_thich_co_so_hoac_ma_la_bi_bo(tmp_path, chu):
    folder = du_an_ai(tmp_path / "p", so_anh=1)
    nguon.quet(folder)
    rows = _xep(folder, chu_thich=chu)
    assert rows[0]["chu_thich"] is None
    assert any(m["gia_tri"] == chu for v in viec.can_xem(folder).values() for m in v)
    assert _xep(folder, chu_thich=chu, chu_trong_anh=[chu])[0]["chu_thich"] == chu


def test_tc13_anh_ktv_xoa_hoac_sua_khong_bi_dung_toi(tmp_path):
    folder = du_an_ai(tmp_path / "p", so_anh=3)
    nguon.quet(folder)
    _xep(folder)
    h = ho_so.doc(folder)
    bo = h["anh"].pop(0)["file"]
    h["anh"][0]["chu_thich"] = "Chú thích của KTV"
    giu = h["anh"][0]["file"]
    ho_so.ghi(folder, h)
    rows = {r["file"]: r for r in _xep(folder, chu_thich="Chữ khác")}
    assert bo not in rows and rows[giu]["chu_thich"] == "Chú thích của KTV"
    anh.xep_theo_ten(folder)
    assert bo not in [r["file"] for r in ho_so.doc(folder)["anh"]]


def test_tc13_heic_webp_bmp_in_duoc_vao_word(tmp_path):
    import pillow_heif

    pillow_heif.register_heif_opener()
    folder = du_an_ai(tmp_path / "p")
    anh_van(Path(folder, "anh", "a.webp"), 3)
    anh_van(Path(folder, "anh", "b.heic"), 4)
    anh_van(Path(folder, "anh", "c.bmp"), 5)
    nguon.quet(folder)
    rows = _xep(folder)
    assert len(rows) == 3 and all(r["file"].startswith("anh/chuyen/") for r in rows)
    out = xuat_bao_cao(folder, cap_nhat_word=False)
    assert not [c for c in out.canh_bao if "Bỏ qua ảnh" in c]
    assert len(sha_media(out.path)) == 3                # cả ba ảnh nằm trong Word
    nguon.quet(folder)
    assert not any("chuyen" in t["duong_dan"] for t in nguon.chi_muc(folder)["tep"])
