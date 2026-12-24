"""Đợt 2: viết nội dung, không đè chữ KTV, mục mới, KetQua đợt 1 (TC16-TC18, TC22)."""
from __future__ import annotations

import dataclasses
import shutil
from types import SimpleNamespace

import pytest

from modules.baocao_ktnl import ghep, ho_so, viec
from tests.baocao_mau import (CAU_AN_TOAN, de_muc, du_an, may_chu_gia, mo, moi_chu)

DUNG = (CAU_AN_TOAN * 8).strip()
SID = "ch5.ht.bom"
MOI = ("ch4.mo-ta-quy-trinh", "ch4.nhan-xet-chung", "ch4.can-bang.nhan-xet", "ch5.ht.bom.nhan-xet")


@pytest.fixture(scope="module")
def goc(tmp_path_factory):
    """Dự án đầy đủ dựng một lần, kèm bản xuất và gói viết gốc."""
    from modules.ktnl import word_post

    folder = str(tmp_path_factory.mktemp("viet") / "p")
    du_an(folder)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(word_post, "word_available", lambda: False)
        nhap = ghep.lap_nhap(folder)
        kq = ghep.xuat_bao_cao(folder, cap_nhat_word=False)
    return SimpleNamespace(folder=folder, nhap=nhap, kq=kq, doc=mo(kq.path))


@pytest.fixture
def du(goc, tmp_path):
    folder = str(tmp_path / "p")
    shutil.copytree(goc.folder, folder)
    return folder


def _goi(folder, sid=SID):
    return next(g for g in viec.goi_viec(folder, "viet", tat_ca=True) if g.nhom == sid)


def _nop(folder, chu, sid=SID):
    return viec.ap_dung(folder, _goi(folder, sid), {"van_ban": chu})


@pytest.mark.parametrize("them", [
    "Công suất đạt 987 kW.", "Thiết bị do Công ty Siemens Energy cung cấp.", "**Đậm**.",
    "Xem [1].", "Theo Nghị định 999/2030/NĐ-CP.", "Thiết bị đạt TCVN 12345.",
    "Cần theo dõi ở bệnh viện.", "Động cơ ABCX đang dùng.", "<script>x</script>", "# Tiêu đề",
])
def test_tc16_chu_sai_bi_tu_choi(du, them):
    g = _goi(du)
    with pytest.raises(viec.KetQuaSai) as exc:
        viec.ap_dung(du, g, {"van_ban": f"{DUNG}\n\n{them}"})
    assert exc.value.loi
    assert SID not in ho_so.doc(du)["van_ban"]


def test_tc16_do_dai_dung_nguong(du):
    g = _goi(du)
    thap, cao = g.rieng["toi_thieu"], g.rieng["toi_da"]
    nen = (CAU_AN_TOAN * 60)
    for n in (thap - 1, cao + 1):
        with pytest.raises(viec.KetQuaSai):
            viec.ap_dung(du, g, {"van_ban": nen[:n - 1] + "."})
    viec.ap_dung(du, g, {"van_ban": nen[:thap - 1] + "."})
    assert len(ho_so.doc(du)["van_ban"][SID]) == thap


def test_tc16_sua_dung_mot_lan_roi_giu_mac_dinh(du, goc, monkeypatch, tmp_path):
    with may_chu_gia(monkeypatch, tmp_path) as may:
        may.tra_loi = lambda p: {"van_ban": DUNG + " Đạt 987 kW."}
        kq = viec.chay_api(du, [_goi(du)])
        assert len(may.yeu_cau) == 2 and "987" in may.yeu_cau[1]["messages"][-1]["content"]
    assert not kq["xong"] and "987" in "".join(kq["loi"][0]["loi"])
    assert SID not in ho_so.doc(du)["van_ban"]
    assert any(g.nhom == SID for g in viec.goi_viec(du, "viet"))     # lần sau làm lại
    out = ghep.xuat_bao_cao(du, cap_nhat_word=False)
    assert not any("987 kW" in t for t in moi_chu(mo(out.path)))


def test_tc17_chu_ktv_khong_bi_ghi_de(du):
    g = _goi(du)
    h = ho_so.doc(du)
    h["van_ban"][SID] = "Chữ KTV viết tay."
    ho_so.ghi(du, h)
    assert not any(x.nhom == SID for x in viec.goi_viec(du, "viet"))
    assert not any(x.nhom == SID for x in viec.goi_viec(du, "viet", tat_ca=True))
    r = viec.ap_dung(du, g, {"van_ban": DUNG})              # KTV viết sau khi gói đã xuất
    assert ho_so.doc(du)["van_ban"][SID] == "Chữ KTV viết tay."
    assert [m["loai"] for m in r.can_xem] == ["xung_dot"] and not r.ghi


def test_tc17_ai_viet_roi_ktv_sua_thi_la_cua_ktv(du):
    _nop(du, DUNG)
    h = ho_so.doc(du)
    h["van_ban"][SID] += " KTV bổ sung."
    ho_so.ghi(du, h)
    assert not any(x.nhom == SID for x in viec.goi_viec(du, "viet", tat_ca=True))


def test_tc17_facts_doi_thi_viet_lai_va_xuat_dung_mac_dinh(du):
    _nop(du, DUNG)
    assert not any(x.nhom == SID for x in viec.goi_viec(du, "viet"))
    h = ho_so.doc(du)
    next(t for t in h["thiet_bi"] if t["he_thong"] == "bom")["p_dinh_muc_kw"] = 55
    ho_so.ghi(du, h)
    assert any(x.nhom == SID for x in viec.goi_viec(du, "viet"))
    out = ghep.xuat_bao_cao(du, cap_nhat_word=False)
    assert any("số liệu đã đổi sau khi AI viết" in c for c in out.canh_bao)
    assert not any(CAU_AN_TOAN.strip() in t for t in moi_chu(mo(out.path)))


def test_tc18_muc_moi_khong_chu_thi_khong_in_va_ketqua_dot1(goc):
    muc = {m["id"]: m for m in goc.nhap.muc}
    for sid in MOI:
        assert muc[sid]["chu"] == "", sid
    assert {f.name for f in dataclasses.fields(ghep.KetQua)} == {
        "path", "canh_bao", "thieu", "doi_chieu", "muc"}
    assert not [t for t in goc.kq.thieu if t.khoa.startswith(MOI)]
    assert goc.kq.path and goc.kq.doi_chieu
    assert not any(CAU_AN_TOAN.strip() in t for t in moi_chu(goc.doc))


def test_tc18_muc_moi_in_dung_vi_tri_de_muc_khong_doi(goc, du):
    h = ho_so.doc(du)
    for i, sid in enumerate(MOI):
        h["van_ban"][sid] = f"Đoạn đánh dấu {chr(65 + i)} của mục mới."
    ho_so.ghi(du, h)
    out = ghep.xuat_bao_cao(du, cap_nhat_word=False)
    doc = mo(out.path)
    assert de_muc(doc) == de_muc(goc.doc)
    chu = [" ".join(t.split()) for t in moi_chu(doc)]

    def o(text):
        return next(i for i, t in enumerate(chu) if text in t)

    vi_tri = [o(f"Đoạn đánh dấu {c}") for c in "ABCD"]
    assert vi_tri == sorted(vi_tri)
    heads = [t for n, t in de_muc(doc) if "bơm" in t.lower()]
    assert heads, "không thấy đề mục hệ thống bơm"
    dau = max(i for i, t in enumerate(chu) if t == heads[0])
    assert dau < o("Đoạn đánh dấu D")


def test_tc22_chu_trong_vet_khong_anh_huong_loc_tu():
    ng = SimpleNamespace(ho_so={"vet": {"thiet_bi[0].ten": {
        "trich_dan": "Công ty có hoạt động sản xuất tại nhà máy ví dụ"}}, "van_ban": {}})
    assert ghep._chu_giu(ng) == []
    ng.ho_so["khao_sat"] = ["Nhà máy ví dụ chạy ba ca"]
    assert ghep._chu_giu(ng)
