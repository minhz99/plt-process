"""Đợt 4, phần lấp chỗ thiếu: TC6, TC11-TC17 (số liệu tự bịa)."""
from __future__ import annotations

import datetime
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from docx import Document
from docx.oxml.ns import qn

from modules.baocao_ktnl import chat_luong, chuong, ghep, ho_so, kew_chen, mau_cau, muc_su_dung
from modules.baocao_ktnl import phap_ly, trich_xuat, viec
from modules.baocao_ktnl.dung import BaoCaoBuilder, DuyetChung, NguCanh
from modules.baocao_ktnl.ghep import xuat_bao_cao
from modules.ktnl.docx_kit import C, TableSpec
from modules.ktnl.loader_dlnl import DlnlData, Period, SecBlock, Series
from tests import baocao_mau as m
from tests import kew_synth as ks

QCVN = "QCVN 26:2025/BCT"


def _xuat(folder):
    kq = xuat_bao_cao(folder, cap_nhat_word=False)
    return kq, m.mo(kq.path)


def _du_an(tmp_path, co_kew=False, **doi):
    info = m.du_an(tmp_path / "da", co_kew=co_kew)
    h = info["ho_so"]
    h.update(doi)
    ho_so.ghi(info["folder"], h)
    return info["folder"], h


def _chu(doc):
    return "\n".join(m.moi_chu(doc))


# ── TC6 ──

def test_tc6_bang_van_ban_cau_nhac_va_doi_chieu(tmp_path):
    folder, _h = _du_an(tmp_path, dinh_muc=[
        {"ma": "giay-bao-bi", "quy_mo": 20000, "sec_thuc_te": 7000}])
    kq, doc = _xuat(folder)
    bang = m.bang_sau(doc, "So sánh mức tiêu hao năng lượng với định mức")
    assert bang[1][0] == "Giấy bao bì" and bang[1][-1] == "Chưa đạt"
    assert bang[1][1].startswith("7.000") and bang[1][2].startswith("6.744")
    chu = _chu(doc)
    assert "24/2017/TT-BCT: Thông tư định mức" in chu
    assert "Định mức tiêu hao năng lượng áp dụng cho Giấy bao bì là 6.744" in chu
    muc, = [x for x in kq.doi_chieu if x["id"] == "ch5.dinh-muc"]
    assert muc["trang_thai"] == "đủ", muc


@pytest.mark.parametrize("co_sec", [True, False])
@pytest.mark.parametrize("co_co_so", [True, False])
def test_tc6_so_muc_55_khong_trung(tmp_path, monkeypatch, co_sec, co_co_so):
    goc = muc_su_dung.bo_sung

    def cat(data):
        out, warns = goc(data)
        if not co_sec:
            out.sec = []
        if not co_co_so:
            out.baseline_rows, out.baseline_cols = [], {}
        return out, warns

    monkeypatch.setattr(muc_su_dung, "bo_sung", cat)
    folder, _h = _du_an(tmp_path, dinh_muc=[{"ma": "son-nuoc", "sec_thuc_te": 10}])
    _kq, doc = _xuat(folder)
    so = [t.split()[0] for level, t in m.de_muc(doc) if level == 3 and t.startswith("5.5.")]
    assert so and len(so) == len(set(so)), so
    ten = [t for _l, t in m.de_muc(doc)]
    assert any("So sánh với định mức" in t for t in ten)
    assert any("Tổng hợp mức sử dụng" in t for t in ten) is co_sec


# ── TC11 ──

def _dlnl(them=(), sec=()):
    ky = [Period("Năm 2024", 2024), Period("Năm 2025", 2025)]
    keys = [(p.label, i) for p in ky for i in p.months]
    fuels = [Series(name="Điện", unit="kWh", qty={k: 100000 for k in keys})]
    fuels += [Series(name=n, unit=u, qty={k: q for k in keys}) for n, u, q in them]
    toe = {"điện": 0.0001, "hơi": 0.06, "dầu do": 1.0, "nước": 1.0}
    he = {f.name.lower(): toe.get(f.name.lower(), 1.0) for f in fuels}
    month = {k: sum(f.qty[k] * he[f.name.lower()] for f in fuels if f.name != "Nước")
             for k in keys}
    return DlnlData(periods=ky, base_period=ky[1], fuels=fuels, toe_month=month,
                    product_month={k: 50 for k in keys}, product_unit="tấn",
                    factors={"toe": he}, sec=list(sec))


def test_tc11_dung_sec_va_duong_co_so_cho_hoi():
    san = SecBlock(fuel="Điện", energy_unit="kWh", rate_unit="kWh/tấn",
                   avg={"Năm 2024": 1234.0, "Năm 2025": 1111.0})
    # hơi 30 TOE/tháng, điện 10, dầu DO 0,1 (dưới 5%)
    data = _dlnl([("Hơi", "tấn", 500), ("Dầu DO", "tấn", 0.1), ("Nước", "m3", 9000)], [san])
    out, warns = muc_su_dung.bo_sung(data)
    khoi = {b.fuel: b for b in out.sec}
    assert set(khoi) == {"Điện", "Hơi", "TOE"} and warns == []
    assert khoi["Điện"].avg == san.avg
    assert khoi["Hơi"].avg["Năm 2025"] == pytest.approx(500 / 50)
    cot = list(out.baseline_cols.values())
    assert cot[0].startswith("Sản lượng") and any(c.startswith("Hơi") for c in cot)
    assert not any(c.startswith(("Nước", "Dầu")) for c in cot)
    hoi = next(c for c in cot if c.startswith("Hơi"))
    assert len(out.baseline_rows) == 24 and {r[hoi] for r in out.baseline_rows} == {500}
    assert data.sec == [san] and data.baseline_rows == []          # không sửa bản gốc


@pytest.mark.parametrize("qty,co", [(8.8, True), (8.7, False)])
def test_tc11_nguong_5_phan_tram(qty, co):
    # điện 10 TOE/tháng; hơi cần >= 10/19 TOE (~8,78 tấn) để đạt 5%
    out, _w = muc_su_dung.bo_sung(_dlnl([("Hơi", "tấn", qty)]))
    assert ("Hơi" in {b.fuel for b in out.sec}) is co


def test_tc11_hoi_khong_he_so_lay_phan_con_lai_cua_tong_toe():
    data = _dlnl([("Hơi", "tấn", 500)])
    del data.factors["toe"]["hơi"]
    out, warns = muc_su_dung.bo_sung(data)
    assert "Hơi" in {b.fuel for b in out.sec} and warns == []
    assert any(c.startswith("Hơi") for c in out.baseline_cols.values())


@pytest.mark.parametrize("hong", ["thieu_tong", "am", "hai_dang"])
def test_tc11_khong_suy_duoc_ty_trong_thi_canh_bao(hong):
    them = [("Hơi", "tấn", 500)] + ([("Dầu DO", "tấn", 1)] if hong == "hai_dang" else [])
    data = _dlnl(them)
    del data.factors["toe"]["hơi"]
    if hong == "thieu_tong":
        data.toe_month = {}
    elif hong == "am":
        data.toe_month = {k: 1.0 for k in data.toe_month}
    else:
        del data.factors["toe"]["dầu do"]
    out, warns = muc_su_dung.bo_sung(data)
    assert "Hơi" not in {b.fuel for b in out.sec} and any("Hơi" in w for w in warns)


def _khoi_excel(ten="Điện", he_so=1.0, avg=999.0):
    """Khối đọc từ Excel: dòng trung bình không phải tổng năng lượng / tổng sản lượng."""
    keys = [("Năm 2025", 1), ("Năm 2025", 2)]
    energy, product = dict(zip(keys, (100.0, 900.0))), dict(zip(keys, (1.0, 3.0)))
    return SecBlock(fuel=ten, energy_unit="kWh", rate_unit="kWh/tấn", energy=energy,
                    product=product, rate={k: energy[k] / product[k] * he_so for k in keys},
                    avg={"Năm 2025": avg * he_so, "Năm 2024": 7.0})


@pytest.mark.parametrize("he_so", [1.0, 1000.0])
def test_trung_binh_nam_la_tong_chia_tong(he_so):
    san = _khoi_excel(he_so=he_so, avg=200.0)
    data = _dlnl(sec=[san])
    out, warns = muc_su_dung.bo_sung(data)
    # (100 + 900) / (1 + 3), không phải trung bình cộng 200; năm thiếu số giữ của Excel
    dien = next(b for b in out.sec if b.fuel == "Điện")
    assert dien.avg == {"Năm 2025": pytest.approx(250 * he_so), "Năm 2024": 7.0}
    assert len(warns) == 1 and "Điện" in warns[0]
    assert san.avg["Năm 2025"] == 200.0 * he_so                     # không sửa bản gốc


def test_trung_binh_lech_duoi_1_phan_tram_khong_canh_bao():
    out, warns = muc_su_dung.bo_sung(_dlnl(sec=[_khoi_excel(avg=251.0)]))
    assert warns == [] and out.sec[0].avg["Năm 2025"] == pytest.approx(250)


def test_cot_thay_doi_neu_hai_nam_va_khong_lap_bang(tmp_path):
    folder, _h = _du_an(tmp_path)
    kq, doc = _xuat(folder)
    bang = [t for t in doc.tables if t.rows[0].cells[-1].text.startswith("Thay đổi")
            and t.rows[0].cells[0].text == "Dạng năng lượng"]
    assert len(bang) == 1
    assert re.fullmatch(r"Thay đổi (\d{4}/\d{4} )?\(%\)", bang[0].rows[0].cells[-1].text)
    assert "theo bảng tại mục 5.5." in _chu(doc)


# ── TC12 ──

@pytest.mark.parametrize("ngay,moi", [("2026-05-31", False), ("2026-06-01", True)])
def test_tc12_ngay_hieu_luc_qcvn(tmp_path, ngay, moi):
    docs = [v["so_hieu"] for v in chat_luong.van_ban(datetime.date.fromisoformat(ngay))]
    assert (docs == [QCVN]) if moi else (docs and QCVN not in docs)
    folder, h = _du_an(tmp_path, co_kew=True)
    h["thong_tin_chung"]["ngay_bao_cao"] = ngay
    ho_so.ghi(folder, h)
    _kq, doc = _xuat(folder)
    chu = _chu(doc)
    assert f"Thông tư số {QCVN}" not in chu
    tieu_de = "Giới hạn chất lượng điện theo QCVN"
    assert (tieu_de in chu) is moi and (QCVN in chu) is moi
    assert "ΔP = P0 + Pk × β²" in chu
    if moi:
        bang = m.bang_sau(doc, tieu_de)
        assert [r[-1] for r in bang[1:]] == [
            "±5%", "≥ 0,9", "3,0% / 1,5%", "5,0% / 3,0%", "8,0% / 5,0%", "4,0% / 3,5%",
            "8,0% / 7,0%", "12% / 10%", "20% / 15%"]


# ── TC13 ──

def _du_an_inps(tmp_path, p_anh):
    """Gói đã xử lý (INPS máy nén 38 kW) kèm Excel nguồn ghi P = p_anh."""
    folder = tmp_path / "da"
    h = ho_so.tao(str(folder))
    kq = folder / "nguon" / "kq"
    kq.mkdir()
    (kq / "mau_processed.zip").write_bytes(ks.organized_zip_bytes())
    import openpyxl

    wb = openpyxl.load_workbook(__import__("io").BytesIO(ks.excel_bytes()))
    ws = wb.active
    head = [c.value for c in ws[1]]
    for row in ws.iter_rows(min_row=2):
        if row[head.index("name")].value == "Máy nén khí K2":
            row[head.index("p")].value = p_anh
    wb.save(str(kq / "hien_truong.xlsx"))
    h["tep"]["kew_ket_qua"] = "nguon/kq"
    ho_so.ghi(str(folder), h)
    return str(folder)


def _may(folder):
    h = ho_so.doc(folder)
    i, row = next((i, r) for i, r in enumerate(h["thiet_bi"]) if r["ten"] == "Máy nén khí K2")
    return row, h["vet"][f"thiet_bi[{i}].p_do_kw"]["nguon"]


@pytest.mark.parametrize("anh,lay_inps", [(30.4, False), (45.6, False), (30.3, True),
                                          (45.7, True), (3.8, True)])
def test_tc13_nguong_20_phan_tram(tmp_path, anh, lay_inps):
    folder = _du_an_inps(tmp_path, anh)
    trich_xuat.lay_kew(folder)
    row, vet = _may(folder)
    assert (row["p_do_kw"], vet) == ((38.0, "KEW INPS") if lay_inps else (anh, "KEW"))


def test_tc13_chay_lai_khong_doi_va_canh_bao_moi_lan_xuat(tmp_path):
    folder = _du_an_inps(tmp_path, 3.8)
    trich_xuat.lay_kew(folder)
    truoc = Path(folder, "ho-so.json").read_bytes()
    assert trich_xuat.lay_kew(folder).ghi == []
    assert Path(folder, "ho-so.json").read_bytes() == truoc
    for _ in range(2):
        kq, _doc = _xuat(folder)
        canh, = [w for w in kq.canh_bao if "INPS" in w and "Máy nén khí K2" in w]
        assert "3,8 kW" in canh and "38,0 kW" in canh


def test_tc13_so_nguoi_nhap_khong_bi_de(tmp_path):
    folder = _du_an_inps(tmp_path, 3.8)
    h = ho_so.doc(folder)
    h["thiet_bi"] = [{"ten": "Máy nén khí K2", "p_do_kw": 21}]
    ho_so.ghi(folder, h)
    result = trich_xuat.lay_kew(folder)
    assert ho_so.doc(folder)["thiet_bi"][0]["p_do_kw"] == 21
    assert any(x["khoa"] == "thiet_bi[0].p_do_kw" and x["gia_tri"] == 38.0 for x in result.can_xem)
    assert not any("INPS" in w for w in _xuat(folder)[0].canh_bao)


def test_tc13_inps_hong_hoac_trung_ten_thi_bo_qua(tmp_path):
    bad = tmp_path / "a_processed.zip"
    bad.write_bytes(ks.organized_zip_bytes(corrupt_kew="Máy nén khí K2"))
    out, trung = {}, set()
    trich_xuat._inps_trong_zip(str(bad), str(tmp_path / "x"), out, trung)
    assert "máy nén khí k2" not in out and out["mba t1"] == 450.0
    (tmp_path / "b_processed.zip").write_bytes(b"hong")
    trich_xuat._inps_trong_zip(str(tmp_path / "b_processed.zip"), str(tmp_path / "y"), out, trung)


# ── TC14 ──

def _bang_kew(tmp_path, ten_hang, don_vi="kW"):
    src = Document()
    head = ["TT", "MBA", "Cosφ", f"TTKT ({don_vi})", f"TTCT ({don_vi})", "∑TT (kW)", "P (kW)"]
    t = src.add_table(rows=1 + len(ten_hang), cols=len(head))
    for c, x in enumerate(head):
        t.cell(0, c).text = x
    for r, ten in enumerate(ten_hang, 1):
        for c, x in enumerate((str(r), ten, "0,9", "", "-", "", "123")):
            t.cell(r, c).text = x
    path = str(tmp_path / "chapter5.docx")
    src.save(path)
    return path


def _chen(tmp_path, ten_hang, may, thiet_bi=(), **kw):
    h = ho_so.rong()
    h["may_bien_ap"], h["thiet_bi"] = may, list(thiet_bi)
    ng = NguCanh(thu_muc=str(tmp_path), ho_so=h, nganh="nha_may",
                 ngay=datetime.date(2026, 12, 1), tmp=str(tmp_path))
    b = BaoCaoBuilder(ng, DuyetChung({}), mau_cau.LocTu("nha_may", [], []))
    b.chapter = 5
    assert kew_chen.chen(b, _bang_kew(tmp_path, ten_hang, **kw), "chapter5", "x")
    rows = [[c.text for c in r.cells] for r in b.doc.tables[-1].rows][1:]
    return rows, ng


MBA = {"ten": "MBA 1", "p0_kw": 1.5, "pk_kw": 10, "tai_pct": 60, "s_kva": 1000}


def test_tc14_dien_dung_khi_khop_ten(tmp_path):
    rows, ng = _chen(tmp_path, ["  mba   1 "], [MBA])
    assert rows[0][3:] == ["1,50", "3,60", "5,10", "123"]
    assert ng.thieu == []


def test_tc14_he_so_tai_suy_tu_so_do(tmp_path):
    may = {**MBA, "tai_pct": None}
    rows, _ng = _chen(tmp_path, ["MBA 1"], [may],
                      [{"ten": "MBA 1", "p_do_kw": 450, "cosphi": 0.9}])
    assert rows[0][4] == "2,50"                       # 10 * (450 / 900)^2


@pytest.mark.parametrize("ten_hang,may", [
    (["MBA 2"], [MBA]),                               # không khớp
    (["MBA"], [MBA]),                                 # không khớp gần đúng
    (["MBA 1", "MBA 1"], [MBA]),                      # trùng hàng bảng
    (["MBA 1"], [MBA, {**MBA, "p0_kw": 9}]),          # trùng hồ sơ
])
def test_tc14_khong_khop_thi_de_nguyen(tmp_path, ten_hang, may):
    rows, ng = _chen(tmp_path, ten_hang, may)
    assert all(r[3:] == ["", "-", "", "123"] for r in rows)
    assert {t.khoa for t in ng.thieu} == {"may_bien_ap"}
    assert ten_hang[0] in ng.thieu[0].nhan


def test_tc14_thieu_so_va_don_vi_khac(tmp_path):
    rows, ng = _chen(tmp_path, ["MBA 1"], [{**MBA, "pk_kw": None}])
    assert rows[0][3:6] == ["1,50", "-", ""] and ng.thieu
    rows, _ng = _chen(tmp_path, ["MBA 1"], [MBA], don_vi="W")
    assert rows[0][3:5] == ["", "-"]


# ── TC15 ──

def _builder(tmp_path):
    ng = NguCanh(thu_muc=str(tmp_path), ho_so=ho_so.rong(), nganh="nha_may",
                 ngay=datetime.date(2026, 12, 1), tmp=str(tmp_path))
    b = BaoCaoBuilder(ng, DuyetChung({}), mau_cau.LocTu("nha_may", [], []))
    b.chapter = 4
    return b


def _spec(n_hang, ten="Bảng thử"):
    return TableSpec(caption=ten, header=[[C("Cột A"), C("Cột B")]],
                     rows=[[C(f"hang{i:02d}"), C(str(i))] for i in range(1, n_hang)],
                     widths=[5, 5])


@pytest.mark.parametrize("n_hang,giu", [(3, True), (12, True), (13, False)])
def test_tc15_giu_bang_ngan(tmp_path, n_hang, giu):
    b = _builder(tmp_path)
    t = b.table(_spec(n_hang))
    trs = t._tbl.findall(qn("w:tr"))
    assert len(trs) == n_hang
    keep = [all(p.find(f"{qn('w:pPr')}/{qn('w:keepNext')}") is not None
                for p in tr.iter(qn("w:p"))) for tr in trs]
    head = bool(list(t._tbl.iter(qn("w:tblHeader"))))
    if giu:
        assert all(keep[:-1]) and not keep[-1] and not head
    else:
        assert head and not all(keep[:-1])


def _sat_nhau(doc):
    tags = [el.tag for el in doc.element.body.iterchildren()]
    return [i for i in range(1, len(tags)) if tags[i] == tags[i - 1] == qn("w:tbl")]


def test_tc15_khong_co_hai_bang_lien_nhau(tmp_path):
    folder, _h = _du_an(tmp_path, dinh_muc=[{"ma": "son-nuoc", "sec_thuc_te": 10}])
    assert _sat_nhau(_xuat(folder)[1]) == []
    b = _builder(tmp_path)
    b.table(_spec(3))
    m.png(tmp_path / "h.png", (1, 2, 3))
    b.figure([str(tmp_path / "h.png")], "Hình thử")
    b.table(_spec(3))
    assert _sat_nhau(b.doc) == []


SOFFICE = shutil.which("soffice") or shutil.which("libreoffice")
PDFTOTEXT = shutil.which("pdftotext")


@pytest.mark.skipif(not (SOFFICE and PDFTOTEXT), reason="không có LibreOffice hoặc pdftotext")
def test_tc15_pdf_bang_du_hang_va_khong_bi_chia_trang(tmp_path):
    b = _builder(tmp_path)
    vi_tri = range(30, 48, 2)
    for k, dong in enumerate(vi_tri):
        if k:
            b.doc.add_page_break()
        for _ in range(dong):
            b.doc.add_paragraph("chen")
        spec = _spec(7, f"Bảng cân bằng {k}")
        spec.rows = [[C(f"o{k}h{i}x"), C(str(i))] for i in range(1, 7)]
        b.table(spec)
        m.png(tmp_path / "h.png", (9, 9, 9), (600, 400))
        b.figure([str(tmp_path / "h.png")], "Hình thử")
    docx = tmp_path / "t.docx"
    b.doc.save(str(docx))
    subprocess.run([SOFFICE, f"-env:UserInstallation={(tmp_path / 'lo').as_uri()}", "--headless",
                    "--convert-to", "pdf", "--outdir", str(tmp_path), str(docx)],
                   check=True, capture_output=True, timeout=180)
    out = subprocess.run([PDFTOTEXT, "-layout", "-enc", "UTF-8", str(tmp_path / "t.pdf"), "-"],
                         check=True, capture_output=True, timeout=60).stdout.decode("utf-8")
    trang = out.split("\f")
    for k in range(len(vi_tri)):
        o = [[n for n, t in enumerate(trang) if f"o{k}h{i}x" in t] for i in range(1, 7)]
        assert all(o) and len({n for x in o for n in x}) == 1, (k, o)


# ── TC16 ──

@pytest.mark.parametrize("vao,ra", [
    ("dầu do", "Dầu DO"), ("DẦU Do", "DẦU DO"), ("dầu fo", "Dầu FO"), ("lpg", "LPG"),
    ("khí cng", "Khí CNG"), ("diesel do", "Diesel DO"), ("toe", "TOE"),
    ("nhiên liệu do cơ sở mua", "Nhiên liệu do cơ sở mua"), ("than đá", "Than đá"),
    ("foam", "Foam"),
])
def test_tc16_ten_nhien_lieu(vao, ra):
    assert chuong._ten_nhien_lieu(vao) == ra


def test_tc16_dung_o_hai_bang_bao_cao(tmp_path):
    folder, _h = _du_an(tmp_path)
    _kq, doc = _xuat(folder)
    for tieu_de in ("Nhiệt trị và hệ số phát thải", "Hệ số quy đổi TOE"):
        ten = [r[0] for r in m.bang_sau(doc, tieu_de)[1:]]
        assert "Dầu DO" in ten and "Dầu do" not in ten, (tieu_de, ten)


# ── TC17 ──

def test_tc17_ba_cot_thiet_bi(tmp_path):
    folder, h = _du_an(tmp_path)
    dau = ("Áp suất làm việc", "Năng suất", "Tình trạng")
    _kq, doc = _xuat(folder)
    assert not any(x in _chu(doc) for x in dau)
    h["thiet_bi"][2].update(ap_suat="7 bar", nang_suat=12, tinh_trang="đang chạy")
    ho_so.ghi(folder, h)
    _kq, doc = _xuat(folder)
    bang = [[[" ".join(c.text.split()) for c in r.cells] for r in t.rows] for t in doc.tables]
    co = [t for t in bang if all(x in t[0] for x in dau)]
    assert co
    hang = next(r for r in co[0][1:] if r[1] == "Máy nén mẫu")
    assert [hang[co[0][0].index(x)] for x in dau] == ["7 bar", "12", "đang chạy"]


# ── TC18 ──

def test_tc18_file_moi_khong_co_ten_don_vi():
    goc = Path(__file__).resolve().parent.parent
    for rel in ("static/ktnl-template/dinh_muc_sec.json", "modules/baocao_ktnl/dinh_muc.py",
                "modules/baocao_ktnl/muc_su_dung.py", "modules/baocao_ktnl/chat_luong.py",
                "static/js/baocao_ktnl_dinh_muc.js"):
        text = (goc / rel).read_text(encoding="utf-8")
        assert not any(x in text for x in ("Công ty TNHH", "Công ty Cổ phần", "Công ty CP")), rel


# ── Thẩm định: INPS chỉ từ lần chạy hiện tại, đơn vị mức sử dụng, nước ──

def _pipeline_gia(monkeypatch):
    """File đo chứa "loi" thì xử lý lỗi; còn lại sinh gói đặt theo nội dung file."""
    from modules.kew import pipeline

    def chay(clone, run_dir, name):
        ten = Path(clone).read_text(encoding="utf-8")
        if ten == "loi":
            raise RuntimeError("hỏng")
        goi = Path(run_dir, f"{ten}_processed.zip")
        if ten == "moi":                                    # gói mới không có INPS
            with zipfile.ZipFile(goi, "w") as z:
                z.writestr("rong.txt", "x")
        else:
            goi.write_bytes(ks.organized_zip_bytes())
        chuong5 = Path(run_dir, "chapter5.docx")
        Document().save(str(chuong5))
        return type("KQ", (), {"warnings": [],
                               "paths": {"zip": str(goi), "chapter5": str(chuong5)}})()

    monkeypatch.setattr(pipeline, "run_pipeline", chay)


@pytest.mark.parametrize("noi_dung", ["moi", "loi"])
def test_inps_khong_doc_goi_cua_file_do_cu(tmp_path, monkeypatch, noi_dung):
    _pipeline_gia(monkeypatch)
    folder = tmp_path / "da"
    h = ho_so.tao(str(folder))
    do = folder / "nguon" / "do.zip"
    h["tep"]["kew"] = "nguon/do.zip"

    def inps(noi):
        do.write_text(noi, encoding="utf-8")
        tmp = tmp_path / f"tmp-{noi}"
        tmp.mkdir()
        return trich_xuat._inps_kw(str(folder), h, str(tmp), [])

    assert inps("cu")["máy nén khí k2"] == 38.0
    assert inps(noi_dung) == {}
    assert (folder / "ra" / "kew" / "cu_processed.zip").is_file()


@pytest.mark.parametrize("trung", [True, False])
def test_inps_trung_ten_giua_hai_goi(tmp_path, trung):
    kq = tmp_path / "nguon" / "kq"
    kq.mkdir(parents=True)
    (kq / "a_processed.zip").write_bytes(ks.organized_zip_bytes())
    with zipfile.ZipFile(kq / "a_processed.zip") as z, \
            zipfile.ZipFile(kq / "b_processed.zip", "w") as out:
        if trung:
            for info in z.infolist():
                out.writestr(info, z.read(info))
        else:
            out.writestr("rong.txt", "x")
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    so = trich_xuat._inps_kw(str(tmp_path), {"tep": {"kew_ket_qua": "nguon/kq"}}, str(tmp), [])
    assert so == {} if trung else so["máy nén khí k2"] == 38.0


def test_canh_bao_inps_het_khi_bang_kew_da_sua(tmp_path):
    folder = _du_an_inps(tmp_path, 3.8)
    trich_xuat.lay_kew(folder)
    assert ho_so.doc(folder)["da_nap"]["kew_inps"]
    import openpyxl

    path = Path(folder, "nguon", "kq", "hien_truong.xlsx")
    wb = openpyxl.load_workbook(path)
    head = [c.value for c in wb.active[1]]
    for row in wb.active.iter_rows(min_row=2):
        if row[head.index("name")].value == "Máy nén khí K2":
            row[head.index("p")].value = 38
    wb.save(path)
    trich_xuat.lay_kew(folder)
    assert not ho_so.doc(folder)["da_nap"].get("kew_inps")
    assert not any("INPS" in w for w in _xuat(folder)[0].canh_bao)


def test_ty_le_don_vi_la_thi_giu_trung_binh_excel():
    out, warns = muc_su_dung.bo_sung(_dlnl(sec=[_khoi_excel(he_so=3.6, avg=200.0)]))
    assert out.sec[0].avg["Năm 2025"] == pytest.approx(720)
    assert len(warns) == 1 and "Không đối chiếu được đơn vị" in warns[0]


@pytest.mark.parametrize("ten,la_nuoc", [("Nước sạch", True), ("Nước cấp", True),
                                         ("Hơi nước", False)])
def test_nuoc_khong_dung_muc_su_dung(ten, la_nuoc):
    data = _dlnl(them=[(ten, "tấn", 1000)])
    out, warns = muc_su_dung.bo_sung(data)
    co = any(b.fuel == ten for b in out.sec) or any(ten in w for w in warns)
    assert co is not la_nuoc


@pytest.mark.parametrize("noi_dung", ["moi", "loi"])
def test_kew_entries_khong_doc_goi_cua_file_do_cu(tmp_path, monkeypatch, noi_dung):
    from modules.kew import pipeline

    def chay(clone, run_dir, name):
        ten = Path(clone).read_text(encoding="utf-8")
        if ten == "loi":
            raise RuntimeError("hỏng")
        goi = Path(run_dir, f"{ten}_processed.zip")
        with zipfile.ZipFile(goi, "w") as z:
            z.writestr(f"{ten}.xlsx", ten)
        chuong5 = Path(run_dir, "chapter5.docx")
        Document().save(str(chuong5))
        return type("KQ", (), {"warnings": [],
                               "paths": {"zip": str(goi), "chapter5": str(chuong5)}})()

    monkeypatch.setattr(pipeline, "run_pipeline", chay)
    monkeypatch.setattr(trich_xuat, "_muc_excel",
                        lambda paths, canh_bao: [Path(p).read_text(encoding="utf-8")
                                                 for p in paths])
    folder = tmp_path / "da"
    h = ho_so.tao(str(folder))
    do = folder / "nguon" / "do.zip"
    h["tep"]["kew"] = "nguon/do.zip"

    def doc(noi):
        do.write_text(noi, encoding="utf-8")
        tmp = tmp_path / f"tmp-{noi}"
        tmp.mkdir()
        return trich_xuat._kew_entries(str(folder), h, str(tmp), [])

    assert doc("cu") == ["cu"]
    assert doc(noi_dung) == (["moi"] if noi_dung == "moi" else [])
    assert (folder / "ra" / "kew" / "cu_processed.zip").is_file()
