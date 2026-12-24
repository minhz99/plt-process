"""Nghiệm thu vòng 2: 15 điểm của đánh giá lần 1 (Đ1-Đ15)."""
from __future__ import annotations

import dataclasses
import datetime as dt
import re
from types import SimpleNamespace

import openpyxl
import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches

from modules.baocao_ktnl import (bang3, can_bang, chuong, doi_chieu, ghep, ho_so, kew_chen,
                                 mau_cau, phap_ly)
from modules.baocao_ktnl.dung import BaoCaoBuilder, DuyetChung, NguCanh
from modules.baocao_ktnl.ghep import xuat_bao_cao
from modules.ktnl import gp_workbook, xlsx_template
from modules.ktnl.loader_dlnl import load_dlnl
from tests import baocao_mau as m


def _xuat(info):
    ho_so.ghi(info["folder"], info["ho_so"])
    kq = xuat_bao_cao(info["folder"], cap_nhat_word=False)
    doc = m.mo(kq.path)
    return SimpleNamespace(kq=kq, doc=doc, text="\n".join(m.moi_chu(doc)), info=info)


def _sua(info, ten_file, fn):
    path = f"{info['folder']}/nguon/{ten_file}"
    wb = openpyxl.load_workbook(path)
    fn(wb)
    wb.save(path)


def _ng(tmp_path, **kw):
    base = dict(thu_muc=str(tmp_path), ho_so=ho_so.rong(), nganh="nha_may",
                ngay=dt.date(2026, 12, 20), tmp=str(tmp_path))
    base.update(kw)
    return NguCanh(**base)


def _builder(ng, chapter=4):
    b = BaoCaoBuilder(ng, DuyetChung({}), mau_cau.LocTu("nha_may", [], []))
    b.chapter = chapter
    return b


@pytest.fixture(scope="module")
def dlnl_mau(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("dlnl") / "a.xlsx")
    xlsx_template.write_dlnl_template(path)
    return load_dlnl(path, strict=True)


@pytest.fixture(scope="module")
def day_du(tmp_path_factory):
    info = m.du_an(tmp_path_factory.mktemp("v2") / "da", co_kew=False)
    return _xuat(info)


# ── Đ1: nhãn năm đi cùng kỳ của số liệu ──

@pytest.mark.parametrize("nam, nhan, ky", [
    (2025, "năm 2025", "Năm 2025"),
    (2024, "năm 2024", "Năm 2024"),
    (2023, "năm 2025", "Năm 2025"),
    (2026, "năm 2025", "Năm 2025"),   # 2026 chỉ có kỳ dở dang
    (None, "năm 2025", "Năm 2025"),
])
def test_d1_nhan_nam_theo_ky(tmp_path, dlnl_mau, nam, nhan, ky):
    ng = _ng(tmp_path)
    ng.ho_so["thong_tin_chung"]["nam_co_so"] = nam
    ng.dlnl = dataclasses.replace(dlnl_mau)
    ghep._ten_va_nam(ng)
    assert ng.so_lieu["ky"].label == ky
    assert ng.so_lieu["nam_co_so"] == nhan


def test_d1_ky_do_dang_va_khong_co_dlnl(tmp_path, dlnl_mau):
    part = next(p for p in dlnl_mau.periods if p.partial)
    ng = _ng(tmp_path)
    ng.dlnl = dataclasses.replace(dlnl_mau, periods=[part], base_period=part)
    ng.ho_so["thong_tin_chung"]["nam_co_so"] = 2023
    ghep._ten_va_nam(ng)
    assert ng.so_lieu["nam_co_so"] == f"kỳ {part.label}"

    ng = _ng(tmp_path)
    ng.dlnl = dataclasses.replace(dlnl_mau, periods=[], base_period=None)
    ng.ho_so["thong_tin_chung"]["nam_co_so"] = 2023
    ghep._ten_va_nam(ng)
    assert ng.so_lieu["nam_co_so"] is None

    ng = _ng(tmp_path)
    ng.ho_so["thong_tin_chung"]["nam_co_so"] = 2023
    ghep._ten_va_nam(ng)
    assert ng.so_lieu["nam_co_so"] == "năm 2023"


def test_d1_bao_cao_khong_gan_so_cua_nam_khac(tmp_path):
    info = m.du_an(tmp_path / "da", co_kew=False)
    info["ho_so"]["thong_tin_chung"]["nam_co_so"] = 2023
    out = _xuat(info)
    assert "năm 2023" not in out.text.lower()
    assert "Tiêu thụ năng lượng kỳ cơ sở (năm 2025)" in out.text
    assert "lấy năm 2025 làm kỳ cơ sở" in out.text
    assert not re.search(r"năm năm|năm kỳ", out.text, re.I)
    assert any("2023" in w and "2025" in w for w in out.kq.canh_bao)


# ── Đ2: đơn vị nhiên liệu theo dòng ──

def _tong_hop_co_nhien_lieu(wb, dong):
    """Sheet tổng hợp đúng khuôn của gp_workbook (có cột "Đơn vị nhiên liệu"), ghi số sẵn."""
    pos = wb.sheetnames.index("Tong hop") if "Tong hop" in wb.sheetnames else 0
    if "Tong hop" in wb.sheetnames:
        del wb["Tong hop"]
    ws = wb.create_sheet("Tong hop", pos)
    gp_workbook._summary_sheet(ws, [{"group": g, "name": n, "keys": {}, "sheet": ""}
                                    for g, n in ((3, "Lắp biến tần cho máy nén khí"),
                                                 (1, "Tắt thiết bị khi không sử dụng"))])
    for r, (dien, luong, don_vi) in enumerate(dong, 5):
        ws.cell(r, 4, dien)
        ws.cell(r, 5, luong)
        ws.cell(r, 6, don_vi)
        ws.cell(r, 9, 100)
        ws.cell(r, 10, 50)


def test_d2_don_vi_theo_dong(tmp_path):
    path = str(tmp_path / "gp.xlsx")
    for don_vi, mong in (("lít", "lít"), ("Tấn/năm", "tấn"), (None, "không rõ đơn vị")):
        wb = openpyxl.Workbook()
        _tong_hop_co_nhien_lieu(wb, [(1, 12, don_vi), (1, 3, "kg")])
        wb.save(path)
        assert bang3.nhien_lieu_gp(path) == {"1": [(12.0, mong)], "2": [(3.0, "kg")]}


def test_d2_d11_bang_15_trong_bao_cao(tmp_path):
    info = m.du_an(tmp_path / "da", co_kew=False)
    _sua(info, "gp.xlsx",
         lambda wb: _tong_hop_co_nhien_lieu(wb, [(20, 12, None), (40, 500, "kg")]))
    out = _xuat(info)
    rows = m.bang_sau(out.doc, "Tổng hợp các giải pháp tiết kiệm năng lượng")
    body = {r[2]: r[3] for r in rows[1:-1]}
    # Đ11: 20 kWh = 0,02 MWh không được in thành 0,0
    assert body.get("0,02") == "12,0 không rõ đơn vị" and body.get("0,04") == "0,5", rows
    assert rows[-1][-4] == "0,5", rows          # "không rõ đơn vị" không cộng vào tổng
    assert any("không rõ đơn vị" in w for w in out.kq.canh_bao)


# ── Đ3: đơn vị hệ số bảng 6.x ──

def test_d3_don_vi_lay_tu_excel_va_khong_lam_tron_mat_so(tmp_path):
    info = m.du_an(tmp_path / "da", co_kew=False)

    def fn(wb):
        wb["01-Information"]["D8"] = 0.00316

    _sua(info, "dlnl.xlsx", fn)
    out = _xuat(info)
    nt = m.bang_sau(out.doc, "Nhiệt trị và hệ số phát thải")
    do = next(r for r in nt if r[0].lower() == "dầu do")
    assert do[1] == "10.200 kcal/kg" and do[2] == "0,00316 tCO2/tấn", nt


def test_d3_thieu_don_vi_thi_giu_cho(tmp_path):
    info = m.du_an(tmp_path / "da", co_kew=False)

    def fn(wb):
        ws = wb["01-Information"]
        ws["C5"] = ws["C8"] = None

    _sua(info, "dlnl.xlsx", fn)
    out = _xuat(info)
    do = next(r for r in m.bang_sau(out.doc, "Nhiệt trị và hệ số phát thải")
              if r[0].lower() == "dầu do")
    assert "Cần bổ sung" in do[1] and "Cần bổ sung" in do[2], do
    assert {"tep.dlnl.don_vi.nhiet_tri.dầu do", "tep.dlnl.don_vi.co2.dầu do"} <= {
        t.khoa for t in out.kq.thieu}


# ── Đ4: hoàn vốn tổng ──

def _sol(i, **kw):
    return SimpleNamespace(**{"index": i, "key": str(i), "name": f"g{i}", "save_elec_kwh": None,
                              "invest": None, "save_cost": None, "payback_months": None, **kw})


def test_d4_hoan_von_tong_bang_tong_dau_tu_chia_tong_tiet_kiem():
    gp = SimpleNamespace(solutions=[_sol(1, invest=100, save_cost=10),
                                    _sol(2, invest=300, save_cost=90)])
    _rows, total, notes = bang3.dong_bang3(gp, {})
    assert total["hoan_von"] == pytest.approx(400 / 100) and notes == []
    gp.solutions.append(_sol(3, invest=200))
    _rows, total, notes = bang3.dong_bang3(gp, {})
    assert total["hoan_von"] == pytest.approx(600 / 100)
    assert any("thiếu chi phí đầu tư hoặc tiết kiệm" in n for n in notes)


@pytest.mark.parametrize("sols", [[_sol(1, invest=100)], [_sol(1, save_cost=10)],
                                  [_sol(1, invest=100, save_cost=0)], []])
def test_d4_khong_du_so_thi_khong_tinh(sols):
    assert bang3.dong_bang3(SimpleNamespace(solutions=sols), {})[1]["hoan_von"] is None


# ── Đ5: nguồn phát ──

def _tb(**kw):
    return {"ten": "Pin mặt trời", "he_thong": "nang_luong_tai_tao", "so_luong": 1, "p_do_kw": 1.0,
            "gio_ngay": 10, "ngay_nam": 100, **kw}


@pytest.mark.parametrize("co", [{}, {"tinh_can_bang": None}, {"tinh_can_bang": False}])
def test_d5_nguon_phat_khong_cong(co):
    kq = can_bang.tinh([_tb(**co), _tb(ten="Bơm", he_thong="bom")], 1000.0)
    assert kq.tong_uoc_tinh == 1000 and "nang_luong_tai_tao" not in kq.theo_he_thong
    if co.get("tinh_can_bang") is not False:
        assert kq.nguon_phat == ["Pin mặt trời"]
        assert any("Pin mặt trời" in w and "tinh_can_bang" in w for w in kq.canh_bao)


def test_d5_bat_co_thi_cong():
    kq = can_bang.tinh([_tb(tinh_can_bang=True)], 1000.0)
    assert kq.theo_he_thong == {"nang_luong_tai_tao": 1000.0} and kq.nguon_phat == []


def test_d5_bao_cao_noi_ro(tmp_path):
    info = m.du_an(tmp_path / "da", co_kew=False)
    info["ho_so"]["thiet_bi"].append(_tb(p_do_kw=500))
    out = _xuat(info)
    assert "Nguồn phát điện không tính vào điện tiêu thụ trong cân bằng: Pin mặt trời." in out.text
    assert any("Nguồn phát" in w for w in out.kq.canh_bao)


# ── Đ6: đối chiếu theo số liệu thật ──

@pytest.mark.parametrize("muc", ["ch3.nguyen-lieu", "ch5.dien", "ch5.nhien-lieu", "ch5.nuoc"])
def test_d6_du_so_lieu_thi_du(day_du, muc):
    assert {i["id"]: i["trang_thai"] for i in day_du.kq.doi_chieu}[muc] == "đủ"


def test_d6_thieu_so_lieu_khong_bao_du(tmp_path, dlnl_mau):
    only_elec = dataclasses.replace(
        dlnl_mau, fuels=[f for f in dlnl_mau.fuels if f.name == "Điện"], materials=[],
        elec_tiers={})
    ng = _ng(tmp_path, dlnl=only_elec)
    assert doi_chieu._theo_du_lieu(ng, "ch3.nguyen-lieu")[0] == "một phần"
    assert doi_chieu._theo_du_lieu(ng, "ch5.dien")[0] == "một phần"
    assert doi_chieu._theo_du_lieu(ng, "ch5.nhien-lieu")[0] == "thiếu"
    assert doi_chieu._theo_du_lieu(ng, "ch5.nuoc")[0] == "thiếu"
    ng.dlnl = None
    for muc in ("ch3.nguyen-lieu", "ch5.dien", "ch5.nhien-lieu", "ch5.nuoc"):
        assert doi_chieu._theo_du_lieu(ng, muc)[0] == "thiếu", muc


def test_d6_bao_cao_thieu_nguyen_lieu(tmp_path):
    info = m.du_an(tmp_path / "da", co_kew=False)

    def fn(wb):
        ws = wb["02-Materials"]
        for row in ws.iter_rows(min_row=4, max_row=6, min_col=11, max_col=13):
            for c in row:
                c.value = None

    _sua(info, "dlnl.xlsx", fn)
    status = {i["id"]: i["trang_thai"] for i in _xuat(info).kq.doi_chieu}
    assert status["ch3.nguyen-lieu"] == "một phần"


# ── Đ7: ke_hoach theo orig_index ──

def _ke_hoach(tmp_path, values):
    ng = _ng(tmp_path)
    ng.gp = SimpleNamespace(solutions=[
        SimpleNamespace(index=1, orig_index=2, name="Đèn", library_only=False),
        SimpleNamespace(index=2, orig_index=1, name="Biến tần", library_only=False),
        SimpleNamespace(index=3, orig_index=None, name="Thư viện", library_only=True)])
    ng.ho_so["ke_hoach"] = [{"giai_phap": v, "bat_dau": "a", "ket_thuc": "b", "phu_trach": "c"}
                            for v in values]
    b = _builder(ng, 7)
    chuong._chuong_trinh(b, ng)
    return [r.cells[0].text for r in b.doc.tables[-1].rows][1:], ng


def test_d7_tra_theo_so_excel_va_canh_bao(tmp_path):
    names, ng = _ke_hoach(tmp_path, [1, "2", 1.0, "Việc tự ghi"])
    assert names == ["Biến tần", "Đèn", "Biến tần", "Việc tự ghi"]
    assert any("số 1" in w and "Giải pháp 2" in w for w in ng.canh_bao)
    assert any("số 2" in w and "Giải pháp 1" in w for w in ng.canh_bao)


@pytest.mark.parametrize("so", [3, 9, 0])
def test_d7_so_khong_co_trong_excel_thi_giu_cho(tmp_path, so):
    names, ng = _ke_hoach(tmp_path, [so])
    assert "Cần bổ sung" in names[0]
    assert any(f"không có giải pháp số {so}" in w for w in ng.canh_bao)


def test_d7_ghi_trong_docs():
    with open("docs/huong-dan-bao-cao-ktnl.md", encoding="utf-8") as f:
        text = f.read()
    assert "ke_hoach" in text and "Excel" in text


# ── Đ8: nganh null ──

def test_d8_khong_lap_chu_hoat_dong():
    for key in mau_cau.MUC:
        assert "hoạt động hoạt động" not in mau_cau.dien(key, None, {})[0], key


def test_d8_bao_cao_rong(tmp_path):
    folder = tmp_path / "da"
    info = {"folder": str(folder), "ho_so": ho_so.tao(str(folder))}
    assert "hoạt động hoạt động" not in _xuat(info).text.lower()


# ── Đ9, Đ15: ngày hiệu lực ──

@pytest.mark.parametrize("ngay, co", [("2025-08-06", False), ("2025-09-21", False),
                                      ("2025-09-22", True), ("2025-09-23", True)])
def test_d9_tt_46_hieu_luc(ngay, co):
    ids = {v["id"]: v for v in phap_ly.chon(dt.date.fromisoformat(ngay))}
    assert ("tt-46-2025" in ids) is co
    if co:
        assert "06/8/2025" in ids["tt-46-2025"]["ghi_chu"]


def test_d15_canh_bao_chua_doi_chieu_khong_in_vao_word(day_du):
    chua = [v["so_hieu"] for v in phap_ly.chon(dt.date(2026, 12, 20))
            if "chưa đối chiếu ngày hiệu lực" in v.get("ghi_chu", "")]
    assert chua
    warn = [w for w in day_du.kq.canh_bao if w.startswith("Chưa đối chiếu ngày hiệu lực")]
    assert len(warn) == 1 and all(s in warn[0] for s in chua)
    assert "chưa đối chiếu" not in day_du.text.lower()


# ── Đ10: tổn thất MBA ──

def test_d10_ton_that_ghi_moi_may(tmp_path):
    ng = _ng(tmp_path)
    ng.ho_so["may_bien_ap"] = [{"ten": "MBA", "so_luong": 3, "p0_kw": 1.5, "pk_kw": 10,
                                "tai_pct": 60}]
    b = _builder(ng, 5)
    chuong._muc_dien(b, ng, [])
    table = next(t for t in b.doc.tables if "không tải" in t.rows[0].cells[1].text)
    assert all("mỗi máy" in c.text and "(kW/máy)" in c.text for c in table.rows[0].cells[1:])
    assert [c.text for c in table.rows[1].cells[1:]] == ["1,50", "3,60", "5,10"]


# ── Đ11: số nhỏ ──

@pytest.mark.parametrize("v, d, ra", [
    (0.02, 1, "0,02"), (0.0004, 1, "0,0004"), (0.05, 1, "0,1"), (-0.02, 1, "-0,02"),
    (0.3, 0, "0,3"), (0, 1, "0,0"), (None, 1, "-"), (12.34, 1, "12,3"),
])
def test_d11_luong_nho_khong_thanh_khong(v, d, ra):
    assert bang3._n(v, d) == ra


# ── Đ12: tên dòng điện ──

@pytest.mark.parametrize("ten", ["Điện", "Điện năng", "Điện lưới", "ĐIỆN NĂNG"])
def test_d12_nhan_ten_dong_dien(tmp_path, dlnl_mau, ten):
    fuels = [dataclasses.replace(f, name=ten) if f.name == "Điện" else f for f in dlnl_mau.fuels]
    ng = _ng(tmp_path, dlnl=dataclasses.replace(dlnl_mau, fuels=fuels))
    ghep._ten_va_nam(ng)
    base = next(f for f in dlnl_mau.fuels if f.name == "Điện").year_sum(dlnl_mau.base_period)
    assert ng.so_lieu["dien_kwh"] == pytest.approx(base)
    assert not any("Không tìm thấy dòng điện" in w for w in ng.canh_bao)


def test_d12_khong_thay_thi_canh_bao(tmp_path, dlnl_mau):
    ng = _ng(tmp_path, dlnl=dataclasses.replace(
        dlnl_mau, fuels=[f for f in dlnl_mau.fuels if f.name != "Điện"]))
    ghep._ten_va_nam(ng)
    assert "dien_kwh" not in ng.so_lieu
    assert any("Không tìm thấy dòng điện" in w for w in ng.canh_bao)


@pytest.mark.parametrize("ten", ["Điện năng", "Điện lưới"])
def test_d12_bao_cao_tu_excel_co_muc_do_khop(tmp_path, ten):
    info = m.du_an(tmp_path / "da", co_kew=False)

    def fn(wb):
        for ws in wb.worksheets[1:]:
            for row in ws.iter_rows():
                for c in row:
                    if c.value == "Điện" and ws.title != "01-Information":
                        c.value = ten

    _sua(info, "dlnl.xlsx", fn)
    out = _xuat(info)
    rows = m.bang_sau(out.doc, "Cân bằng điện năng")
    assert any(r[0].startswith("Tổng điện năng kỳ cơ sở") for r in rows), (rows, out.kq.canh_bao)


# ── Đ13: gộp không nhập hai dòng làm một ──

def _tbi(p, **kw):
    return {"ten": "Bơm", "khu_vuc": "A", "p_dinh_muc_kw": p, **kw}


def test_d13_hai_dong_trung_ten_trong_du_lieu_moi():
    moi = {"thiet_bi": [_tbi(10), _tbi(20)]}
    goc = ho_so.rong()
    out, xung_dot = ho_so.gop(goc, moi, "f")
    assert [t["p_dinh_muc_kw"] for t in out["thiet_bi"]] == [10, 20] and xung_dot == []
    assert goc["thiet_bi"] == []
    out2, xung_dot = ho_so.gop(out, moi, "f")
    assert out2["thiet_bi"] == out["thiet_bi"] and xung_dot == []


def test_d13_muc_cu_khop_toi_da_mot_lan():
    goc = ho_so.rong()
    goc["thiet_bi"] = [_tbi(None)]
    out, xung_dot = ho_so.gop(goc, {"thiet_bi": [_tbi(10), _tbi(20)]}, "f")
    assert [t["p_dinh_muc_kw"] for t in out["thiet_bi"]] == [10, 20] and xung_dot == []
    assert goc["thiet_bi"] == [_tbi(None)]


# ── Đ14: chú thích cùng đoạn với hình ──

@pytest.mark.parametrize("the", ["drawing", "pict"])
def test_d14_khong_viet_lai_doan_co_hinh(tmp_path, the):
    m.png(tmp_path / "a.png", (1, 2, 3))
    src = Document()
    p = src.add_paragraph("Hình 9.9. Sơ đồ giả", style="Caption")
    if the == "drawing":
        p.add_run().add_picture(str(tmp_path / "a.png"), width=Inches(1))
    else:
        p.add_run()._r.append(OxmlElement("w:pict"))
    src.add_table(rows=1, cols=2)
    path = str(tmp_path / "chapter4.docx")
    src.save(path)
    ng = _ng(tmp_path)
    b = _builder(ng)
    assert kew_chen.chen(b, path, "chapter4", "x")
    kept = [q for q in b.doc.paragraphs if q.text == "Hình 9.9. Sơ đồ giả"]
    assert len(kept) == 1 and list(kept[0]._p.iter(qn(f"w:{the}")))
    assert any("chú thích nằm cùng đoạn với hình" in w for w in ng.canh_bao)
