"""Đợt 5: báo cáo KTNL cho bệnh viện, tòa nhà (dữ liệu tự chế)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest

from modules.baocao_ktnl import (bieu_gia, bieu_mau, chuong, dinh_muc, ghep, ho_so, mau_cau,
                                 muc_su_dung, trich_xuat)
from modules.ktnl import charts, gen_dlnl, word_post, xlsx_template
from modules.ktnl.loader_dlnl import DlnlData, Period, SecBlock, Series
from tests import baocao_mau as m

GOC = Path(__file__).resolve().parents[1]
BIEU_GIA = json.loads((GOC / "static/ktnl-template/evn_tariff.json").read_text(encoding="utf-8"))
NGANH = ("benh_vien", "toa_nha")
CAM = re.compile(r"(?i)sản lượng|sản phẩm|xưởng|dây chuyền|công đoạn|công nhân|sản xuất|"
                 r"nhà máy|doanh nghiệp")
SAN_PHAM = {"benh_vien": ("lượt", "Nội trú", "Ngoại trú"),
            "toa_nha": ("m2 sàn", "Văn phòng", "Thương mại")}
TEN_GP = "Lắp biến tần cho dây chuyền xưởng giặt"
# chữ người dùng nhập, phải xuất hiện nguyên văn
NGUOI_NHAP = {
    "thiet_bi": "Quạt xưởng A",
    "khu_vuc": "Xưởng",
    "cong_doan": "Dây chuyền giặt là",
    "khao_sat": "Đã ghi sản lượng suất ăn tại xưởng giặt",
    "van_ban": "Cần ghi sản lượng theo ca sản xuất.",
}


def _con_cam(text: str, cho_phep=()) -> bool:
    for chu in sorted([*cho_phep, *mau_cau.GIU], key=len, reverse=True):
        text = re.sub(re.escape(chu), " ", text, flags=re.I)
    return bool(CAM.search(text))


def _sua_excel(path, thay: dict[str, str], sheets=None):
    wb = openpyxl.load_workbook(path)
    for ws in wb:
        if sheets and ws.title not in sheets:
            continue
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and not c.value.startswith("="):
                    for cu, moi in thay.items():
                        c.value = c.value.replace(cu, moi)
    wb.save(path)


def _du_an(folder, nganh, *, nho=False, sua=None):
    """Dự án giả; `nho` nhân sản lượng 1000 lần để mức sử dụng TOE rất nhỏ."""
    with pytest.MonkeyPatch.context() as mp:
        if nho:
            goc = xlsx_template._dlnl_numbers
            mp.setattr(xlsx_template, "_dlnl_numbers",
                       lambda: [{**d, "prod": [v and v * 1000 for v in d["prod"]]} for d in goc()])
        info = m.du_an(folder, nganh)
    if nganh in NGANH:
        don_vi, a, b = SAN_PHAM[nganh]
        dlnl = Path(info["folder"]) / "nguon" / "dlnl.xlsx"
        _sua_excel(dlnl, {"Sản phẩm A": a, "Sản phẩm B": b}, {"04-Product"})
        _sua_excel(dlnl, {"Đơn vị: tấn": f"Đơn vị: {don_vi}", "/tấn)": f"/{don_vi})",
                          "(tấn)": f"({don_vi})"},
                   {"04-Product", "09-Consumption rate", "10-Baseline"})
        wb = openpyxl.load_workbook(dlnl)
        for r in (4, 5):
            wb["04-Product"].cell(r, 11).value = don_vi
        wb.save(dlnl)
    if sua:
        h = info["ho_so"]
        sua(info, h)
        ho_so.ghi(info["folder"], h)
    return info


def _them_chu_nguoi_dung(info, h):
    h["thiet_bi"][3]["ten"] = NGUOI_NHAP["thiet_bi"]
    h["thiet_bi"][3]["khu_vuc"] = NGUOI_NHAP["khu_vuc"]
    h["cong_doan"][0]["ten"] = NGUOI_NHAP["cong_doan"]
    h["khao_sat"] = [NGUOI_NHAP["khao_sat"]]
    h["van_ban"] = {"ch4.nhan-xet-chung": NGUOI_NHAP["van_ban"]}
    _sua_excel(Path(info["folder"]) / "nguon" / "gp.xlsx",
               {"Lắp biến tần cho máy nén khí": TEN_GP})


def _xuat(info):
    """Xuất, ghi lại mọi chữ nằm trên hình."""
    hinh: list[str] = []
    goc = charts._save

    def luu(fig, outdir, name):
        import matplotlib.text

        hinh.extend(t.get_text() for t in fig.findobj(matplotlib.text.Text) if t.get_text())
        return goc(fig, outdir, name)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(charts, "_save", luu)
        mp.setattr(word_post, "word_available", lambda: False)
        kq = ghep.xuat_bao_cao(info["folder"], cap_nhat_word=False)
    doc = m.mo(kq.path)
    return SimpleNamespace(kq=kq, doc=doc, hinh=hinh, chu=m.moi_chu(doc), info=info)


@pytest.fixture(scope="module", params=NGANH)
def bao_cao(request, tmp_path_factory):
    folder = tmp_path_factory.mktemp("dot5") / request.param
    info = _du_an(folder, request.param, nho=True, sua=_them_chu_nguoi_dung)
    out = _xuat(info)
    out.nganh = request.param
    return out


def _loc(nganh, rong=True):
    loc = mau_cau.LocTu(nganh, [], [])
    loc.rong = rong
    return loc


# ── TC1: nhà máy, None không đổi ──

@pytest.mark.parametrize("nganh, mong", [
    ("nha_may", "{}"),
    (None, "Sản lượng sản phẩm tại phân xưởng của cơ sở, doanh nghiệp."),
])
def test_tc1_loc_tu_khong_doi_nha_may_va_none(nganh, mong):
    cau = "Sản lượng sản phẩm tại phân xưởng của Công ty, doanh nghiệp."
    mong = mong.format(cau) if nganh == "nha_may" else \
        "Sản lượng sản phẩm tại phân xưởng của Cơ sở, doanh nghiệp."
    assert mau_cau.LocTu(nganh, [], [])(cau) == mong


@pytest.mark.parametrize("nganh", ["nha_may", None])
def test_tc1_khong_doi_nghin_va_bang_gia(nganh):
    data = _dlnl_toe(0.00084)
    assert muc_su_dung.doi_nghin(data, nganh) is data
    ng = SimpleNamespace(ho_so={}, nganh=nganh)
    assert bieu_gia.lap(ng, 2024) is None


def test_tc1_nha_may_sau_benh_vien_giong_nha_may_truoc(tmp_path):
    truoc = _xuat(_du_an(tmp_path / "a" / "da", "nha_may"))
    _xuat(_du_an(tmp_path / "b" / "da", "benh_vien"))
    sau = _xuat(_du_an(tmp_path / "c" / "da", "nha_may"))
    assert sau.chu == truoc.chu
    assert sau.hinh == truoc.hinh
    chu = "\n".join(sau.chu)
    assert "quá trình sản xuất" in chu and "khám chữa bệnh" not in chu
    assert any("Sản lượng" in t or "sản lượng" in t for t in sau.hinh)
    # lần ghép bệnh viện sau đó vẫn lọc đủ
    lai = _xuat(_du_an(tmp_path / "d" / "da", "benh_vien"))
    assert not [t for t in lai.hinh if CAM.search(t)]


# ── TC2: quét cả docx ──

def test_tc2_docx_khong_con_tu_kieu_nha_may(bao_cao):
    cho_phep = [*NGUOI_NHAP.values(), TEN_GP, TEN_GP[:1].lower() + TEN_GP[1:],
                NGUOI_NHAP["cong_doan"].lower()]
    xau = [t for t in dict.fromkeys(bao_cao.chu)
           if m.NHAN_XET_KEW not in t and _con_cam(t, cho_phep)]
    assert not xau, "\n".join(xau)


def test_tc2_chu_tren_hinh(bao_cao):
    assert bao_cao.hinh
    xau = [t for t in bao_cao.hinh if _con_cam(t)]
    assert not xau, xau


@pytest.mark.parametrize("nganh", NGANH)
def test_tc2_khong_co_excel(tmp_path, nganh):
    def bo(_info, h):
        h["tep"].update(dlnl=None, gp=None)
        h["cong_doan"] = []

    out = _xuat(_du_an(tmp_path / "da", nganh, sua=bo))
    xau = [t for t in dict.fromkeys(out.chu) if m.NHAN_XET_KEW not in t and _con_cam(t)]
    assert not xau, "\n".join(xau)


def test_tc2_giu_chu_nguoi_dung_va_ten_giai_phap(bao_cao):
    chu = "\n".join(bao_cao.chu)
    for cau in [*NGUOI_NHAP.values(), TEN_GP]:
        assert cau.lower() in chu.lower(), cau
    o = {" ".join(c.text.split()) for t in bao_cao.doc.tables for r in t.rows for c in r.cells}
    assert {NGUOI_NHAP["thiet_bi"], NGUOI_NHAP["khu_vuc"], TEN_GP} <= o
    # không có bản đã bị dịch của chữ người dùng
    loc = _loc(bao_cao.nganh)
    for cau in [*NGUOI_NHAP.values(), TEN_GP]:
        if cau != NGUOI_NHAP["khu_vuc"]:
            assert loc(cau).lower() not in chu.lower(), loc(cau)


def test_tc2_cot_va_don_vi_theo_nganh(bao_cao):
    chu = "\n".join(bao_cao.chu)
    if bao_cao.nganh == "benh_vien":
        assert "số lượt khám chữa bệnh" in chu
        assert "Lượt khám" in {c.text.split("\n")[0].strip() for t in bao_cao.doc.tables
                               for r in t.rows for c in r.cells}
    else:
        assert "quy mô hoạt động" in chu and "m2 sàn" in chu


# ── TC3, TC4 ──

def _chuoi(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from _chuoi(v)
    elif isinstance(value, list):
        for v in value:
            yield from _chuoi(v)
    elif isinstance(value, str):
        yield value


NOI_VI = list(_chuoi(json.loads(
    (GOC / "static/ktnl-template/gp_noi_vi.json").read_text(encoding="utf-8"))))


@pytest.mark.parametrize("nganh", NGANH)
def test_tc3_noi_vi_sach(nganh):
    loc = _loc(nganh, rong=False)
    xau = [loc(s) for s in NOI_VI if " " in s and _con_cam(loc(s))]
    assert not xau, "\n".join(xau)


@pytest.mark.parametrize("rong", [True, False])
@pytest.mark.parametrize("nganh", NGANH)
def test_tc4_on_dinh_va_khong_lap(nganh, rong):
    loc = _loc(nganh, rong)
    mau = [k for k in mau_cau.TU_KHOA] + NOI_VI + [
        "Sản lượng khám chữa bệnh", "số lượt khám chữa bệnh sản lượng",
        "hoạt động hoạt động sản xuất", "SẢN LƯỢNG SẢN PHẨM"]
    for s in mau:
        for dang in (s, s[:1].upper() + s[1:], s.upper()):
            mot = loc(dang)
            assert loc(mot) == mot, dang
            thap = mot.lower()
            assert "số lượt khám chữa bệnh số lượt" not in thap, dang
            assert "hoạt động hoạt động" not in thap, dang


# ── TC5: phải giữ ──

@pytest.mark.parametrize("cau", [
    "Nước sản xuất", "điện tự sản xuất", "Điện năng sản xuất được",
    "lượng lạnh sản xuất ra", "nhà sản xuất"])
@pytest.mark.parametrize("nganh", NGANH)
def test_tc5_cum_giu(nganh, cau):
    assert _loc(nganh)(cau) == cau


@pytest.mark.parametrize("nganh", NGANH)
def test_tc5_dien_mat_troi_va_o_nguyen(nganh):
    cau = "Sản lượng giảm dần theo tuổi tấm pin"
    assert _loc(nganh, rong=False)(cau) == cau
    loc = mau_cau.LocTu(nganh, [], [], ["Xưởng"])
    assert loc("Xưởng") == "Xưởng"
    assert loc("Vệ sinh xưởng") == "Vệ sinh khu vực"


def test_tc5_loc_hep_tra_lai_co_khi_loi():
    b = SimpleNamespace(loc=_loc("benh_vien"))
    with pytest.raises(RuntimeError):
        with chuong._loc_hep(b):
            assert b.loc.rong is False
            raise RuntimeError
    assert b.loc.rong is True


# ── TC6, TC7 ──

def test_tc6_truc_bieu_do(bao_cao):
    hinh = " | ".join(" ".join(t.split()) for t in bao_cao.hinh).lower()
    mong = "số lượt khám chữa bệnh" if bao_cao.nganh == "benh_vien" else "quy mô hoạt động"
    assert mong in hinh, hinh


def test_tc6_text_filter_chi_trong_khoi():
    thay = []
    ve = charts._drawable(lambda **kw: thay.append(kw["xlabel"]))
    ve(xlabel="Sản lượng")
    with pytest.raises(RuntimeError):
        with charts.text_filter(_loc("benh_vien")):
            ve(xlabel="Sản lượng")
            raise RuntimeError
    ve(xlabel="Sản lượng")
    assert thay == ["Sản lượng", "Số lượt khám chữa bệnh", "Sản lượng"]


@pytest.mark.parametrize("nganh", NGANH)
def test_tc7_ban_nhap_da_loc(tmp_path, nganh):
    info = _du_an(tmp_path / "da", nganh)
    kq = ghep.lap_nhap(info["folder"])
    assert kq.muc
    xau = [f"{s['id']}: {s[k]}" for s in kq.muc for k in ("tieu_de", "nhom", "chu")
           if s[k] and m.NHAN_XET_KEW not in s[k] and _con_cam(s[k], ["Công đoạn 1"])]
    assert not xau, "\n".join(xau)


# ── TC8, TC9: biểu giá ──

_QD = ("648", "1062", "2941", "2699", "1279", "2892")
MOT_GIA = {
    "benh_vien": [(1659, 1771), (1690, 1805), (1766, 1886), (1851, 1977), (1940, 2072),
                  (1901, 2030)],
    "hcsn": [(1827, 1902), (1863, 1940), (1947, 2027), (2040, 2124), (2138, 2226),
             (2095, 2181)],
}
_KD = """2442/1361/4251 2629/1547/4400 2666/1622/4587
2516/1402/4378 2708/1594/4532 2746/1671/4724
2629/1465/4575 2830/1666/4736 2870/1746/4937
2755/1535/4795 2965/1746/4963 3007/1830/5174
2887/1609/5025 3108/1829/5202 3152/1918/5422
2829/1577/4924 3089/1880/5313"""


@pytest.mark.parametrize("nhom", ["benh_vien", "hcsn"])
def test_tc8_so_mot_gia(nhom):
    rows = BIEU_GIA["nhom"][nhom]["rows"]
    assert [(r["decision"], r["gia"]) for r in rows] == [
        (f"QĐ {q}/QĐ-BCT", g) for q, cap in zip(_QD, MOT_GIA[nhom]) for g in cap]
    assert not BIEU_GIA["nhom"][nhom]["khung_gio"]


def test_tc8_so_kinh_doanh_va_ngay():
    g = BIEU_GIA["nhom"]["kinh_doanh"]
    assert g["khung_gio"]
    assert [f"{r['bt']}/{r['td']}/{r['cd']}" for r in g["rows"]] == _KD.split()
    ngay = {r["decision"]: (r["from"], r["year"]) for r in BIEU_GIA["rows"]}
    for nhom in BIEU_GIA["nhom"].values():
        assert all((r["from"], r["year"]) == ngay[r["decision"]] for r in nhom["rows"])


def _ng(nganh, dien_ap=None, **tt):
    mba = [{"dien_ap_vao": dien_ap}] if dien_ap else []
    return SimpleNamespace(nganh=nganh, ho_so={"may_bien_ap": mba, "thong_tin_chung": tt})


def _gia(ng):
    """Các hàng của bảng giá dưới dạng chữ (nhận cả TableSpec)."""
    spec = bieu_gia.lap(ng, 2024)["bang"]
    return [[c.t for c in row] for row in spec.rows]


@pytest.mark.parametrize("nganh, dien_ap, co, khong", [
    ("benh_vien", "22kV", ["1.659", "1.940", "1.901"], ["1.771", "2.030"]),
    ("benh_vien", "6 kV", ["1.659", "1.901"], ["1.771"]),
    ("benh_vien", "5,999 kV", ["1.771", "1.901"], ["1.659"]),
    ("benh_vien", "1 kV", ["1.771", "2.030"], ["1.901"]),
    ("benh_vien", None, ["1.659", "1.771", "1.901", "2.030"], []),
    ("toa_nha", "22/0,4 kV", ["2.442", "2.829"], ["2.629 ", "3.089", "2.666"]),
    ("toa_nha", "21,9 kV", ["2.629", "2.829"], ["2.442"]),
    ("toa_nha", "0,4 kV", ["2.666", "3.089"], ["2.829", "2.442"]),
    ("toa_nha", None, ["2.442", "2.629", "2.666", "2.829", "3.089"], []),
])
def test_tc8_loc_cap_dien_ap(nganh, dien_ap, co, khong):
    o = {c for row in _gia(_ng(nganh, dien_ap)) for c in row}
    assert set(co) <= o, o
    assert not o & set(khong), o


def test_tc8_ghi_de_nhom():
    o = {c for row in _gia(_ng("benh_vien", "22kV", nhom_gia_dien="hcsn")) for c in row}
    assert "1.827" in o and "2.095" in o and "1.659" not in o
    assert bieu_gia.lap(_ng("benh_vien", nhom_gia_dien="san_xuat"), 2024) is None
    assert bieu_gia.lap(_ng("nha_may", nhom_gia_dien="kinh_doanh"), 2024)["khung_gio"]


def test_tc8_ma_la_bi_tu_choi():
    h = ho_so.rong()
    h["thong_tin_chung"]["nhom_gia_dien"] = "khach_san"
    assert any("nhom_gia_dien" in e for e in ho_so.kiem(h, None))


def test_tc8_muc_53_trong_bao_cao(bao_cao):
    chu = "\n".join(bao_cao.chu)
    o = {c.text.strip() for t in bao_cao.doc.tables for r in t.rows for c in r.cells}
    if bao_cao.nganh == "benh_vien":
        assert {"1.659", "1.901"} <= o and "1.771" not in o
        assert "không áp dụng giá theo khung giờ" in chu
        assert "963/QĐ-BCT" not in chu
    else:
        assert {"2.442", "2.829", "Giờ cao điểm"} <= o and "3.089" not in o
        assert "963/QĐ-BCT" in chu


def test_tc9_khoa_cu_bieu_mau_va_khuon_ai():
    assert BIEU_GIA["rows"][0]["bt"] == 1555 and BIEU_GIA["rows"][-1]["cd"] == 3218
    assert len(BIEU_GIA["rows"]) == 7
    assert BIEU_GIA["caption"] == "Biểu giá điện cho các ngành sản xuất công nghiệp"
    phan = bieu_mau._phan("doi_tuong", "thong_tin_chung")
    truong, = [t for t in phan["truong"] if t["ten"] == "nhom_gia_dien"]
    assert truong["kieu"] == "chon"
    assert [c[0] for c in truong["chon"]] == ["san_xuat", "benh_vien", "hcsn", "kinh_doanh"]
    assert "nhom_gia_dien" not in trich_xuat._truong("thong_tin_chung")


# ── TC10: TOE/nghìn đơn vị ──

def _dlnl_toe(rate, unit="TOE/lượt"):
    ky = Period("Năm 2025", 2025)
    keys = [(ky.label, i) for i in ky.months]
    blk = SecBlock(fuel="TOE", energy_unit="TOE", rate_unit=unit,
                   energy={k: rate * 100000 for k in keys}, product={k: 100000 for k in keys},
                   rate={k: rate for k in keys}, avg={ky.label: rate})
    return DlnlData(periods=[ky], sec=[blk], product_unit=unit.partition("/")[2],
                    product_month={k: 100000 for k in keys},
                    toe_month={k: rate * 100000 for k in keys})


def test_tc10_doi_dung_1000_lan():
    data = _dlnl_toe(0.00084)
    out = muc_su_dung.doi_nghin(data, "benh_vien")
    blk, = out.sec
    assert blk.rate_unit == "TOE/nghìn lượt"
    assert blk.avg["Năm 2025"] == pytest.approx(0.84)
    assert set(round(v, 6) for v in blk.rate.values()) == {0.84}
    assert blk.energy == data.sec[0].energy and blk.product == data.sec[0].product
    assert data.sec[0].avg["Năm 2025"] == 0.00084       # không sửa bản gốc
    assert muc_su_dung.doi_nghin(out, "benh_vien").sec[0].avg["Năm 2025"] == pytest.approx(0.84)


@pytest.mark.parametrize("rate, doi", [(0.00999, True), (0.01, False), (0.0101, False)])
def test_tc10_nguong(rate, doi):
    out = muc_su_dung.doi_nghin(_dlnl_toe(rate), "toa_nha")
    assert ("nghìn" in out.sec[0].rate_unit) is doi


def test_tc10_so_dinh_muc_khong_doi():
    data = _dlnl_toe(0.00084, "TOE/tấn")
    data.fuels = [Series(name="Điện", unit="kWh",
                         qty={k: 500000 for k in data.product_month})]
    doi = muc_su_dung.doi_nghin(data, "benh_vien")
    assert doi.sec[0].avg["Năm 2025"] == pytest.approx(0.84)
    ket = []
    for d in (data, doi):
        ket.append(dinh_muc.tinh([{"ma": "nhua"}], 2025, d, d.periods[0]))
    assert ket[0] == ket[1]
    assert ket[0][0].sec == pytest.approx(0.005) and ket[0][0].nguon_sec == "dlnl", ket[0]


def test_tc10_bang_nhan_xet_hinh_khop_nhau(bao_cao):
    chu = "\n".join(bao_cao.chu)
    don_vi = "lượt" if bao_cao.nganh == "benh_vien" else "m2 sàn"
    assert f"TOE/nghìn {don_vi}" in chu
    bang = m.bang_sau(bao_cao.doc, "Mức sử dụng năng lượng trung bình năm")
    hang, = [r for r in bang if r[0] == "TOE"]
    assert hang[1] == f"TOE/nghìn {don_vi}"
    so = [float(x.replace(".", "").replace(",", ".")) for x in hang[2:-1] if x != "-"]
    assert so and all(x >= 0.01 for x in so), hang
    dong, = [t for t in bao_cao.chu if t.lstrip("- ").startswith(f"TOE (TOE/nghìn {don_vi}):")]
    assert all(x in dong for x in hang[2:-1] if x != "-"), (dong, hang)
    assert any(f"nghìn {don_vi}" in t for t in bao_cao.hinh), bao_cao.hinh


# ── TC11: cảnh báo hoàn vốn ──

def _hv(no, a, b):
    return (f"Giải pháp {no}: Thời gian hoàn vốn giản đơn trong Excel là {a:.2f} tháng, "
            f"tính lại được {b:.2f} tháng.")


def _doi_nam(*no):
    return f"Đã đổi thời gian hoàn vốn từ năm sang tháng ở giải pháp {', '.join(map(str, no))}."


@pytest.mark.parametrize("lech, con", [(0.0, False), (0.6, False), (-0.6, False),
                                       (0.7, True), (-0.7, True)])
def test_tc11_nguon_nam(lech, con):
    out = ghep._loc_hoan_von([_doi_nam(1), _hv(1, 24, 24 + lech)])
    assert len(out) == (2 if con else 1), out


def test_tc11_gop_nguon_thang_va_canh_bao_khac():
    out = ghep._loc_hoan_von(["Khác.", _doi_nam(1, 2), _hv(1, 24, 26), _hv(2, 12, 14),
                              _hv(3, 12, 12.3)])
    assert out[:2] == ["Khác.", _doi_nam(1, 2)] and len(out) == 3, out
    assert all(f"giải pháp {i}" in out[2] for i in (1, 2, 3))


# ── TC12, TC13: bảng thiết bị ──

def _bang_tb(items, chieu_sang=False):
    got = []
    b = SimpleNamespace(table=lambda spec, **_kw: got.append(spec))
    chuong._bang_thiet_bi(b, items, "Bảng", chieu_sang)
    head = [c.t for c in got[0].header[0]]
    return [dict(zip(head, [c.t for c in row])) for row in got[0].rows]


@pytest.mark.parametrize("nganh", ["nha_may", "benh_vien"])
def test_tc12_den_theo_w(tmp_path, nganh):
    def den(_info, h):
        h["thiet_bi"][3].update(p_dinh_muc_kw=0.018, so_luong=100)

    out = _xuat(_du_an(tmp_path / "da", nganh, sua=den))
    hang = m.bang_sau(out.doc, "Thiết bị hệ thống chiếu sáng")
    o = dict(zip(hang[0], hang[1]))
    assert o["P định mức (W)"] == "18" and o["Tổng công suất (kW)"] == "1,8", o
    # chỉ công suất đổi sang W; số lượng, giờ, ngày giữ nguyên
    assert (o["SL"], o["Giờ/ ngày"], o["Ngày/ năm"]) == ("100", "16", "300"), o
    bom = m.bang_sau(out.doc, "Thiết bị hệ thống bơm")
    assert "P định mức (kW)" in bom[0] and "Tổng công suất (kW)" not in bom[0]


def test_tc12_bien_tong():
    o, thieu, do = _bang_tb([
        {"ten": "a", "so_luong": 2, "p_dinh_muc_kw": 0.009},
        {"ten": "b", "so_luong": None, "p_dinh_muc_kw": 0.018},
        {"ten": "c", "so_luong": 10, "p_do_kw": 0.02}], True)
    assert o["Tổng công suất (kW)"] == "0,018"
    assert thieu["Tổng công suất (kW)"] == "-"
    assert do["Tổng công suất (kW)"] == "0,2" and do["P đo (W)"] == "20"


@pytest.mark.parametrize("vao, ra", [
    ("9000BTU/h", "9000 BTU/h"), ("7bar", "7 bar"), ("7 bar", "7 bar"), (12, "12"),
    ("2x9000", "2x9000"), ("10 m3/h", "10 m3/h"), ("R410A", "R410A")])
def test_tc13_chen_khoang_trang(vao, ra):
    items = [{"ten": "a", "nang_suat": vao, "ap_suat": vao}]
    goc = [dict(i) for i in items]
    o, = _bang_tb(items)
    assert o["Năng suất"] == ra and o["Áp suất làm việc"] == ra
    assert items == goc


# ── TC14: câu loại nhiều tháng ──

@pytest.mark.parametrize("loai, co", [(0, False), (20, False), (21, True)])
def test_tc14_nguong_20(loai, co):
    cau = []
    chuong._cau_bo_diem(SimpleNamespace(para=cau.append), [
        SimpleNamespace(name="Điện (kWh)", n_all=100, excluded=[0] * loai)])
    assert bool(cau) is co
    if co:
        assert f"điện dùng {100 - loai}/100 tháng" in cau[0]


def test_tc14_nha_may_trong_bao_cao(tmp_path, monkeypatch):
    goc = gen_dlnl._write_sec_sections

    def them(*a, **kw):
        regs = goc(*a, **kw)
        regs[0].n_all, regs[0].excluded = 24, [{"period": "2025", "month": i} for i in range(1, 6)]
        return regs

    info = _du_an(tmp_path / "da", "nha_may")
    monkeypatch.setattr(gen_dlnl, "_write_sec_sections", them)
    kq = ghep.xuat_bao_cao(info["folder"], cap_nhat_word=False)
    assert "dùng 19/24 tháng" in "\n".join(m.moi_chu(m.mo(kq.path)))


def test_tc12_chi_doi_cong_suat():
    o, = _bang_tb([{"ten": "a", "so_luong": 2, "p_dinh_muc_kw": 0.018, "gio_ngay": 16,
                    "ngay_nam": 300}], True)
    assert (o["SL"], o["P định mức (W)"], o["Giờ/ ngày"], o["Ngày/ năm"]) == \
        ("2", "18", "16", "300"), o


# ── Sửa sau thẩm định lần 1 (sua-1) ──

_SAU_SAN_XUAT = ("hơi", "khí nén", "ra", "và truyền tải điện")
_TIEN_TO = sorted(k for k in mau_cau.LUAT_CUM if k.endswith("sản xuất"))


@pytest.mark.parametrize("rong", [True, False])
@pytest.mark.parametrize("nganh", NGANH)
def test_sua1_cum_giu_thang_luat_bat_dau_som_hon(nganh, rong):
    assert {"quá trình sản xuất", "hoạt động sản xuất", "phục vụ sản xuất",
            "điện cho sản xuất"} <= set(_TIEN_TO)
    loc = _loc(nganh, rong)
    xau = []
    for dau in _TIEN_TO:
        for sau in _SAU_SAN_XUAT:
            cum = f"{dau} {sau}"
            for cau in (f"Tổn thất trong {cum}.", cum[:1].upper() + cum[1:], cum.upper()):
                ra = loc(cau)
                if f"sản xuất {sau}" not in ra.lower():
                    xau.append(f"{cau} -> {ra}")
    assert not xau, "\n".join(xau)
    # không theo sau cụm giữ thì luật vẫn thay
    for cau in ("quá trình sản xuất.", "quá trình sản xuất rất ổn định",
                "điện cho sản xuất, chiếu sáng"):
        assert "sản xuất" not in loc(cau), loc(cau)


@pytest.mark.parametrize("nganh, moi", [("benh_vien", "Kế hoạch hoạt động được lập"),
                                       ("toa_nha", "Kế hoạch hoạt động được lập")])
def test_sua1_san_xuat_duoc(nganh, moi):
    loc = _loc(nganh, True)
    assert moi in loc("Kế hoạch sản xuất được lập chủ yếu theo nhu cầu đơn hàng.")
    assert loc("Điện năng sản xuất được trong ngày") == "Điện năng sản xuất được trong ngày"


@pytest.mark.parametrize("nganh", NGANH)
def test_sua1_nang_suat_ap_suat_trong_docx(tmp_path, nganh):
    def sua(_info, h):
        h["thiet_bi"][3].update(nang_suat="500kg sản phẩm/giờ", ap_suat="7bar công đoạn")

    out = _xuat(_du_an(tmp_path / "da", nganh, sua=sua))
    o = {" ".join(c.text.split()) for t in out.doc.tables for r in t.rows for c in r.cells}
    assert {"500 kg sản phẩm/giờ", "7 bar công đoạn"} <= o, sorted(x for x in o if "500" in x)


@pytest.mark.parametrize("text, kv", [
    ("22,000 V", 22), ("22.000 V", 22), ("22000 V", 22), ("22.000/400 V", 22),
    ("22,000/400 V", 22), ("22 kV", 22), ("0,4 kV", 0.4), ("100 V", 0.1), ("500 kV", 500),
    ("99 V", None), ("501 kV", None), ("22.000 kV", None), ("22.000.000 V", None),
    ("400/22.000 V", None)])
def test_sua1_doc_dien_ap(text, kv):
    assert bieu_gia._doc_kv(text) == (None if kv is None else pytest.approx(kv))


@pytest.mark.parametrize("nganh", NGANH)
def test_sua1_bang_gia_theo_dien_ap_viet_bang_v(nganh):
    chuan = _gia(_ng(nganh, "22 kV"))
    assert _gia(_ng(nganh, "22,000 V")) == chuan
    assert _gia(_ng(nganh, "22.000 V")) == chuan
    assert _gia(_ng(nganh, "22.000 kV")) == _gia(_ng(nganh))      # không chắc: in mọi cấp
    assert chuan != _gia(_ng(nganh))


@pytest.mark.parametrize("don_vi, doi", [
    ("TOE/lượt", True), ("toe/lượt", True), ("/lượt", True),
    ("kgOE/lượt", False), ("KGOE/lượt", False), ("kWh/lượt", False)])
def test_sua1_chi_doi_nghin_khi_tu_so_la_toe(don_vi, doi):
    data = _dlnl_toe(0.00084, don_vi)
    out = muc_su_dung.doi_nghin(data, "benh_vien")
    if doi:
        assert out.sec[0].rate_unit == "TOE/nghìn lượt"
        assert out.sec[0].avg["Năm 2025"] == pytest.approx(0.84)
    else:
        assert out is data
        assert (data.sec[0].rate_unit, data.sec[0].avg["Năm 2025"]) == (don_vi, 0.00084)


@pytest.mark.parametrize("nganh", NGANH)
def test_sua1_ten_don_vi_dinh_muc_danh_muc_giu_nguyen(tmp_path, nganh):
    def sua(_info, h):
        h["dinh_muc"] = [{"ma": ma, "sec_thuc_te": 500, "dinh_muc_nhap": 600}
                         for ma in ("nhua", "ts-tom", "mia-duong")]

    out = _xuat(_du_an(tmp_path / "da", nganh, sua=sua))
    bang = m.bang_sau(out.doc, "So sánh mức tiêu hao năng lượng với định mức")
    assert [r[0] for r in bang[1:4]] == ["Sản phẩm nhựa", "Tôm", "Đường mía"], bang
    assert bang[2][1] == "500 kWh/tấn sản phẩm quy đổi"
    assert bang[3][2] == "600 MJ/tấn sản phẩm tương đương"
    chu = "\n".join(out.chu)
    for cau in ("mức tiêu hao năng lượng của Sản phẩm nhựa là",
                "500 kWh/tấn sản phẩm quy đổi, thấp hơn",
                "cho Sản phẩm nhựa là", "600 MJ/tấn sản phẩm tương đương"):
        assert cau in chu, cau
