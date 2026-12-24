"""Nghiệm thu vòng 3: điểm A-I của đánh giá lần 2."""
from __future__ import annotations

from types import SimpleNamespace

import openpyxl
import pytest

from modules.baocao_ktnl import bang3, chuong, doi_chieu, ghep, ho_so, mau_cau
from modules.ktnl import xlsx_template
from modules.ktnl.loader_dlnl import load_dlnl
from modules.ktnl.vnnum import is_num
from tests import baocao_mau as m
from tests.test_baocao_vong2 import _builder, _ng, _sua, _xuat

# ── A: điện ghi "Điện năng", "Điện lưới" ──


def _doi_ten(wb, ten, sheets=None):
    for ws in wb.worksheets:
        if ws.title == "Hướng dẫn" or (sheets and ws.title not in sheets):
            continue
        for row in ws.iter_rows():
            for c in row:
                if c.value == "Điện":
                    c.value = ten


def _bo_toe_thang(wb):
    ws = wb["07-Energy"]
    assert ws["B58"].value == "TOE"
    ws["A58"] = ws["B58"] = None


def _nap(tmp_path, *sua, name="a.xlsx"):
    path = str(tmp_path / name)
    xlsx_template.write_dlnl_template(path)
    wb = openpyxl.load_workbook(path)
    for fn in sua:
        fn(wb)
    wb.save(path)
    data = load_dlnl(path, strict=True)
    ghep._chuan_dien(data)
    return data


def _tom_tat(d):
    """Mọi chỗ có tên dạng năng lượng, cùng số liệu."""
    nhom = {k: sorted((s.name, sorted((str(a), b) for a, b in s.qty.items() if is_num(b)))
                      for s in getattr(d, k))
            for k in ("fuels", "costs", "prices", "totals", "toe_split")}
    return {**nhom, "sec": [b.fuel for b in d.sec], "factors": d.factors,
            "toe_month": {k: round(v, 6) for k, v in d.toe_month.items() if is_num(v)}}


@pytest.mark.parametrize("thieu_toe", [False, True], ids=["co_toe", "thieu_toe"])
@pytest.mark.parametrize("ten", ["Điện năng", "Điện lưới"])
def test_a_doi_ten_cho_ra_du_lieu_nhu_ghi_dien(tmp_path, ten, thieu_toe):
    them = [_bo_toe_thang] if thieu_toe else []
    goc = _nap(tmp_path, *them, name="goc.xlsx")
    moi = _nap(tmp_path, lambda wb: _doi_ten(wb, ten), *them, name="moi.xlsx")
    assert [f.name for f in moi.fuels].count("Điện") == 1
    assert ten not in {f.name for f in moi.fuels}
    assert _tom_tat(moi) == _tom_tat(goc)
    assert moi.warnings == goc.warnings
    if thieu_toe:       # loader tính TOE: không được gấp đôi phần điện
        base = moi.base_period
        tong = sum(moi.toe_month[(base.label, i)] for i in base.months)
        assert tong == pytest.approx(329.7, abs=1)


def test_a_khong_co_sheet_ba_gia(tmp_path):
    data = _nap(tmp_path, lambda wb: _doi_ten(wb, "Điện lưới"),
                lambda wb: wb.remove(wb["06-3 Prices"]))
    assert [f.name for f in data.fuels].count("Điện") == 1
    assert data.fuel("Điện").year_sum(data.base_period) == 1851390


def test_a_dong_cua_file_de_trong_thi_giu_so_ba_gia(tmp_path):
    def trong(wb):
        ws = wb["07-Energy"]
        for row in ws.iter_rows(min_row=5, max_row=17, min_col=2, max_col=7):
            for c in row:
                c.value = None

    data = _nap(tmp_path, lambda wb: _doi_ten(wb, "Điện năng", {"07-Energy"}), trong)
    assert [f.name for f in data.fuels if f.name.startswith("Điện")] == ["Điện"]
    assert data.fuel("Điện").year_sum(data.base_period) == pytest.approx(1851390, rel=0.005)


def test_a_van_so_dien_ba_gia_sau_khi_doi_ten(tmp_path):
    def lech(wb):
        wb["07-Energy"]["D5"] = 500000

    data = _nap(tmp_path, lambda wb: _doi_ten(wb, "Điện năng"), lech)
    assert data.fuel("Điện").qty[(data.base_period.label, 1)] == 500000
    warn = [w for w in data.warnings if "lệch quá 0,5%" in w]
    assert len(warn) == 1 and "Năm 2025" in warn[0], data.warnings


@pytest.mark.parametrize("thieu_toe", [False, True], ids=["co_toe", "thieu_toe"])
def test_a_hai_chuoi_nguoi_dung_nhap_thi_khong_gop(tmp_path, thieu_toe):
    def hai(wb):
        wb["07-Energy"]["B20"] = "Điện năng"      # khối Dầu DO thành dòng điện thứ hai

    them = [_bo_toe_thang] if thieu_toe else []
    data = _nap(tmp_path, hai, *them)
    names = [f.name for f in data.fuels]
    assert "Điện" in names and "Điện năng" in names
    assert data.fuel("Điện").year_sum(data.base_period) == 1851390
    assert data.fuel("Điện năng").year_sum(data.base_period) == 51129
    assert any("không được gộp" in w and "Điện năng" in w for w in data.warnings)


def test_a_nhieu_dong_dien_khong_co_dien(tmp_path):
    def hai(wb):
        _doi_ten(wb, "Điện năng", {"07-Energy"})
        wb["07-Energy"]["B20"] = "Điện lưới"

    data = _nap(tmp_path, hai)
    names = [f.name for f in data.fuels]
    assert names.count("Điện") == 1 and "Điện lưới" in names and "Điện năng" not in names
    assert data.fuel("Điện").year_sum(data.base_period) == 1851390
    assert any("nhiều dòng điện" in w for w in data.warnings)


@pytest.mark.parametrize("thieu_toe", [False, True], ids=["co_toe", "thieu_toe"])
def test_a_bao_cao_giong_ban_ghi_dien(tmp_path, thieu_toe):
    def xuat(thu_muc, ten):
        info = m.du_an(tmp_path / thu_muc, co_kew=False)

        def fn(wb):
            _doi_ten(wb, ten)
            if thieu_toe:
                _bo_toe_thang(wb)

        _sua(info, "dlnl.xlsx", fn)
        return _xuat(info)

    goc, moi = xuat("goc", "Điện"), xuat("moi", "Điện năng")
    assert moi.text == goc.text
    assert not any("không được gộp" in w for w in moi.kq.canh_bao)


# ── B, C: ke_hoach ──

def _sol(index, orig):
    return SimpleNamespace(index=index, orig_index=orig, name=f"gp{index}", library_only=False)


def _ke_hoach(tmp_path, values, sols):
    ng = _ng(tmp_path)
    ng.gp = None if sols is None else SimpleNamespace(solutions=sols)
    ng.ho_so["ke_hoach"] = [{"giai_phap": v, "bat_dau": "a", "ket_thuc": "b", "phu_trach": "c"}
                            for v in values]
    b = _builder(ng, 7)
    chuong._chuong_trinh(b, ng)
    return [r.cells[0].text for r in b.doc.tables[-1].rows][1:], ng


def test_b_so_trung_thi_canh_bao(tmp_path):
    names, ng = _ke_hoach(tmp_path, [1], [_sol(1, 1), _sol(2, 1)])
    assert names == ["gp1"] and any("số 1 bị trùng" in w for w in ng.canh_bao)
    _names, ng = _ke_hoach(tmp_path, [1, 2], [_sol(1, 1), _sol(2, 2)])
    assert not any("trùng" in w for w in ng.canh_bao)


@pytest.mark.parametrize("so", [1, "2", 3.0])
def test_c_khong_co_excel_gp_ma_ghi_so(tmp_path, so):
    names, ng = _ke_hoach(tmp_path, [so, "Việc tự ghi"], None)
    assert "Cần bổ sung" in names[0] and names[1] == "Việc tự ghi"
    assert sum("chưa có Excel GP" in w for w in ng.canh_bao) == 1


# ── D: gộp ──

def test_d_muc_giong_het_duoc_khop_truoc():
    goc = ho_so.rong()
    cu = {"ten": "Bơm", "khu_vuc": "A", "p_dinh_muc_kw": 10}
    goc["thiet_bi"] = [cu]
    khac = {**cu, "p_dinh_muc_kw": 20}
    out, xung_dot = ho_so.gop(goc, {"thiet_bi": [khac, dict(cu)]}, "f")
    assert out["thiet_bi"] == [cu, khac] and xung_dot == []


# ── E: cột đơn vị ──

@pytest.mark.parametrize("hang1, hang2, la", [
    ("Đơn vị nhiên liệu", None, True), (None, "Đơn vị", True),
    ("Nhiên liệu tiết kiệm", "Đơn vị: lít", False), ("Nhiên liệu tiết kiệm", None, False),
])
def test_e_hang_tieu_de_dau_quyet_dinh(hang1, hang2, la):
    ws = openpyxl.Workbook().active
    ws["A1"], ws["A2"] = hang1, hang2
    assert bang3._la_cot_don_vi(ws, 1, 1) is la


# ── F: điện mặt trời không phải nhiên liệu ──

@pytest.mark.parametrize("ten, mong", [("Điện mặt trời", "thiếu"), ("Điện năng", "thiếu"),
                                       ("Dầu DO", "đủ")])
def test_f_nhien_lieu(tmp_path, ten, mong):
    data = _nap(tmp_path)
    mau = data.fuel("Dầu DO")
    data.fuels = [data.fuel("Điện"), mau]
    mau.name = ten
    ng = _ng(tmp_path, dlnl=data)
    assert doi_chieu._theo_du_lieu(ng, "ch5.nhien-lieu")[0] == mong


# ── G: không lặp "kỳ cơ sở kỳ" ──

@pytest.mark.parametrize("nhan", ["năm 2025", "kỳ 01 - 08/2026"])
def test_g_khong_lap_chu_ky(nhan):
    text, thieu = mau_cau.dien("ch6.tai-chinh", "nha_may",
                               {"nam_co_so": nhan, "ty_gia_usd": "25.000"})
    assert f"kỳ cơ sở ({nhan})" in text and "kỳ cơ sở kỳ" not in text and thieu == []


# ── I: hệ số lớn ──

@pytest.mark.parametrize("v, ra", [(10200, "10.200"), (900, "900"), (1234567.5, "1.234.567,5"),
                                   (0.0001543, "0,0001543"), (None, "-")])
def test_i_dau_cham_nghin(v, ra):
    assert chuong._heso(v) == ra
