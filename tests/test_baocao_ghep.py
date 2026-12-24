"""Xuất Word đầu cuối: TC1-TC6, TC10, TC16-TC21, TC23, TC25."""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
from docx.oxml.ns import qn
from lxml import etree

from modules.baocao_ktnl import bang3, doi_chieu, ho_so, mau_cau, phap_ly
from modules.baocao_ktnl.ghep import xuat_bao_cao
from modules.ktnl import gen_gp
from tests import baocao_mau as m

CHUONG = ["TÓM TẮT", "GIỚI THIỆU CHUNG", "HOẠT ĐỘNG CỦA", "MÔ TẢ", "NHU CẦU", "RÀNG BUỘC",
          "CÁC GIẢI PHÁP TIẾT KIỆM NĂNG LƯỢNG"]
SO_MUC = [f"{c}.{i}" for c, n in ((1, 5), (2, 4), (3, 4), (4, 5), (5, 5), (6, 4), (7, 6))
          for i in range(1, n + 1)]


def _xuat(folder):
    kq = xuat_bao_cao(folder, cap_nhat_word=False)
    return SimpleNamespace(kq=kq, doc=m.mo(kq.path), path=kq.path, folder=str(folder))


@pytest.fixture(scope="module")
def rong(tmp_path_factory):
    folder = tmp_path_factory.mktemp("rong") / "da"
    ho_so.tao(str(folder))
    return _xuat(folder)


@pytest.fixture(scope="module")
def day_du(tmp_path_factory):
    info = m.du_an(tmp_path_factory.mktemp("du") / "da")
    out = _xuat(info["folder"])
    out.info = info
    return out


@pytest.fixture(scope="module")
def benh_vien(tmp_path_factory):
    info = m.du_an(tmp_path_factory.mktemp("bv") / "da", "benh_vien")
    h = info["ho_so"]
    h["van_ban"] = {"ch6.han-che": "Chữ riêng của kiểm toán viên về Công ty và nhà máy.",
                    "khong.co": "x"}
    ho_so.ghi(info["folder"], h)
    out = _xuat(info["folder"])
    out.info = info
    return out


# ── hồ sơ rỗng ──

@pytest.mark.parametrize("fixture", ["rong", "day_du", "benh_vien"])
def test_tc1_du_7_chuong_va_phu_luc(request, fixture):
    doc = request.getfixturevalue(fixture).doc
    h1 = [t for level, t in m.de_muc(doc) if level == 1]
    assert len(h1) == 8 and h1[-1] == "PHỤ LỤC"
    for n, (title, ten) in enumerate(zip(h1, CHUONG), 1):
        assert title.startswith(f"CHƯƠNG {n} ") and ten in title


def test_tc1_rong_co_danh_sach_thieu(rong):
    keys = {t.khoa for t in rong.kq.thieu}
    assert {"nganh", "tep.dlnl", "tep.gp", "tep.kew.chapter4", "thong_tin_chung.ten",
            "anh.so_do_dien", "may_bien_ap"} <= keys


def test_tc2_rong_khong_bia_so(rong):
    body = list(rong.doc.element.body.iterchildren())
    out, bo_qua = [], False
    for el in body:
        text = m.chu(el)
        if el.tag == qn("w:p") and text.startswith("6.1. "):
            bo_qua = True
        elif text.startswith("6.3. "):
            bo_qua = False
        if not bo_qua:
            out.append(text)
    text = "\n".join(out)
    assert not re.search(r"\d[\d.,]*\s*(kWh|MWh|TOE\b|triệu|đồng|VNĐ/|kW\b|%)", text)
    assert "Giải pháp 1" not in text
    docs = phap_ly.chon(phap_ly.ngay_ap_dung(ho_so.rong()), "can_cu")
    for part in [v["ten"] for v in docs] + [v["so_hieu"] for v in docs]:
        text = text.replace(part, "")
    text = re.sub(r"(Bảng|Hình|Chương|CHƯƠNG|Phụ lục)\s*[\d.]+|\b\d(\.\d)+\.|CO2|10³|m²", "", text)
    assert re.findall(r"\d{2,}", text) == []


# ── cấu trúc ──

def test_tc3_du_so_muc_dung_mot_lan(day_du):
    found = [mm.group(1) for level, t in m.de_muc(day_du.doc) if level == 2
             and (mm := re.match(r"^(\d\.\d)\. ", t))]
    assert found == SO_MUC


def test_tc3_noi_dung_tu_ho_so(day_du):
    text = "\n".join(m.moi_chu(day_du.doc))
    for part in (m.TEN, "VD-001", "Ghi nhận ví dụ khi khảo sát", "Công đoạn 1", "MBA 1",
                 "Máy đo ví dụ", "Thay đèn", "Q1/2027", "Cần lập ban quản lý năng lượng."):
        assert part in text, part
    assert "CÔNG TY TNHH ABC" not in text
    assert any("Excel GP" in w and "khác hồ sơ" in w for w in day_du.kq.canh_bao)


@pytest.mark.parametrize("fixture", ["rong", "day_du", "benh_vien"])
def test_tc4_seq_lien_tuc_va_dung_chuong(request, fixture):
    doc = request.getfixturevalue(fixture).doc
    seen = {}
    chapter = None
    levels = {doc.styles["heading 1"].style_id}
    for p in doc.element.body.iter(qn("w:p")):
        st = p.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
        if st is not None and st.get(qn("w:val")) in levels:
            mm = re.match(r"CHƯƠNG (\d)", m.chu(p))
            chapter = mm.group(1) if mm else "PL"
        for instr, value in m.truong(p):
            mm = re.match(r"SEQ\s+(Bảng|Hình)_(\w+)\.", instr)
            if mm:
                kind, ch = mm.groups()
                assert ch == chapter, m.chu(p)
                seen[(kind, ch)] = seen.get((kind, ch), 0) + 1
                assert value == str(seen[(kind, ch)]), m.chu(p)
                assert m.chu(p).startswith(f"{kind} {ch}.{value}."), m.chu(p)
    assert seen


def test_tc4_table6_la_bang_6_3_va_chu_thich_kew(day_du):
    texts = [t for _n, _v, t in m.chu_thich(day_du.doc)]
    assert "Bảng 6.3. Tổng hợp kết quả đo kiểm giả" in texts
    for part in ("Kết quả đo thiết bị giả 4", "Thông số hoạt động giả 4",
                 "Kết quả đo thiết bị giả 5", "Thông số hoạt động giả 5"):
        assert sum(t.endswith(part) for t in texts) == 1, part


@pytest.mark.parametrize("fixture", ["rong", "day_du"])
def test_tc5_muc_luc_va_danh_muc(request, fixture):
    doc = request.getfixturevalue(fixture).doc
    body = doc.element.body
    depth, instr, blocks = 0, [], []
    current = None
    for el in body.iter(qn("w:fldChar"), qn("w:instrText"), qn("w:hyperlink")):
        if el.tag == qn("w:fldChar"):
            kind = el.get(qn("w:fldCharType"))
            if kind == "begin":
                depth += 1
                instr.append("")
            elif kind == "end":
                if instr.pop().strip().startswith("TOC"):
                    current = None
                depth -= 1
                assert depth >= 0
            elif instr[-1].strip().startswith("TOC"):
                current = (instr[-1].strip(), [])
                blocks.append(current)
        elif el.tag == qn("w:instrText"):
            instr[-1] += el.text or ""
        else:
            assert current is not None
            current[1].append((el.get(qn("w:anchor")), " ".join(m.chu(el).split())))
    assert depth == 0
    names = {b.get(qn("w:name")) for b in body.iter(qn("w:bookmarkStart"))}
    assert all(a in names for _i, entries in blocks for a, _t in entries)
    toc = [t for i, entries in blocks if '\\o "1-3"' in i for _a, t in entries]
    assert toc == [t for _l, t in m.de_muc(doc)]
    captions = m.chu_thich(doc)
    for kind in ("Bảng", "Hình"):
        listed = [t for i, entries in blocks if f'\\c "{kind}_' in i for _a, t in entries]
        assert listed == [t for n, _v, t in captions if n.startswith(kind)]


@pytest.mark.parametrize("fixture", ["rong", "day_du"])
def test_tc6_id_khong_trung_va_quan_he_du(request, fixture):
    path = request.getfixturevalue(fixture).path
    docpr, marks, names = [], [], []
    with zipfile.ZipFile(path) as z:
        parts = [n for n in z.namelist()
                 if re.match(r"word/(document|header\d*|footer\d*)\.xml$", n)]
        for part in parts:
            root = etree.fromstring(z.read(part))
            docpr += [e.get("id") for e in root.iter(qn("wp:docPr"))]
            marks += [e.get(qn("w:id")) for e in root.iter(qn("w:bookmarkStart"))]
            names += [e.get(qn("w:name")) for e in root.iter(qn("w:bookmarkStart"))]
            rel = part.replace("word/", "word/_rels/") + ".rels"
            ids = ({r.get("Id") for r in etree.fromstring(z.read(rel))}
                   if rel in z.namelist() else set())
            used = {v for e in root.iter() for k, v in e.attrib.items()
                    if k in (qn("r:id"), qn("r:embed"), qn("r:link"))}
            assert used <= ids, (part, used - ids)
        for n in z.namelist():
            if n.endswith((".xml", ".rels")):
                etree.fromstring(z.read(n))
    for values in (docpr, marks, names):
        assert len(values) == len(set(values))


def test_tc6_anh_kew_va_nhan_xet_con_nguyen(day_du):
    media = m.sha_media(day_du.path)
    for data in day_du.info["anh"]:
        assert hashlib.sha256(data).hexdigest() in media
    texts = [p.text for p in day_du.doc.paragraphs]
    for text in day_du.info["nhan_xet"]:
        assert texts.count(text) == 1
    used = {e.get(qn("r:embed")) for e in day_du.doc.element.body.iter(qn("a:blip"))}
    hashes = {hashlib.sha256(day_du.doc.part.related_parts[r].blob).hexdigest() for r in used}
    for data in day_du.info["anh"]:
        assert hashlib.sha256(data).hexdigest() in hashes


def test_tc20_so_trang(day_du):
    sects = list(day_du.doc.element.body.iter(qn("w:sectPr")))
    assert not sects[0].findall(qn("w:headerReference"))
    assert not sects[0].findall(qn("w:footerReference"))
    nums = [s.find(qn("w:pgNumType")) for s in sects]
    assert nums[0] is None and all(n is None for n in nums[3:])
    assert nums[1].get(qn("w:fmt")) == "lowerRoman" and nums[2].get(qn("w:fmt")) == "decimal"
    assert nums[2].get(qn("w:start")) == "1"
    assert m.TEN in day_du.doc.sections[1].header.paragraphs[0].text


# ── ngành và văn bản thay thế ──

def test_tc16_benh_vien_khong_co_cong_ty(benh_vien):
    allowed = [m.TEN_TU_VAN, *benh_vien.info["nhan_xet"],
               benh_vien.info["ho_so"]["van_ban"]["ch6.han-che"]]
    bad = []
    for text in m.moi_chu(benh_vien.doc):
        rest = text
        for a in allowed:
            rest = rest.replace(a, "")
        if re.search("công ty", rest, re.I):
            bad.append(text)
    assert bad == []
    all_text = "\n".join(m.moi_chu(benh_vien.doc))
    assert m.TEN_TU_VAN in all_text and "BỆNH VIỆN" in all_text


def test_tc17_van_ban_thay_dung_doan(benh_vien):
    text = benh_vien.info["ho_so"]["van_ban"]["ch6.han-che"]
    texts = [p.text for p in benh_vien.doc.paragraphs]
    i = texts.index(text)
    assert texts[i - 1] == "6.4.1. Hạn chế" and texts[i + 1].startswith("6.4.2.")
    assert not any("Kết quả tính toán dựa trên số liệu do" in t for t in texts)
    assert any("khong.co" in w for w in benh_vien.kq.canh_bao)


def test_tc17_doan_bi_thay_khong_con_muc_thieu(tmp_path, rong):
    assert any(t.khoa == "ch6.hien-hanh" for t in rong.kq.thieu)
    folder = tmp_path / "da"
    h = ho_so.tao(str(folder))
    h["van_ban"] = {"ch6.hien-hanh": "Đang dùng điện lưới.", "ch2.co-so": "Cơ sở đã được mô tả."}
    ho_so.ghi(str(folder), h)
    kq = _xuat(folder)
    assert not any(t.khoa == "ch6.hien-hanh" for t in kq.kq.thieu)
    assert not any(t.vi_tri == "2.1.1" for t in kq.kq.thieu)
    assert "Đang dùng điện lưới." in [p.text for p in kq.doc.paragraphs]


@pytest.mark.parametrize("gia_tri", [
    "- Xưởng một gồm hai dây\nXưởng hai gồm ba dây",
    "- Xưởng một gồm hai dây\n  Xưởng hai gồm ba dây",
])
def test_chu_ho_so_gach_dau_dong_khong_mat_chu(tmp_path, gia_tri):
    folder = tmp_path / "da"
    h = ho_so.tao(str(folder))
    h["thong_tin_chung"]["gioi_thieu"] = gia_tri
    ho_so.ghi(str(folder), h)
    text = "\n".join(m.moi_chu(_xuat(folder).doc))
    assert "Xưởng hai gồm ba dây" in text


def test_chu_ho_so_co_ky_tu_dieu_khien_khong_lam_dung_xuat(tmp_path):
    """Dán từ Word hay có ngắt dòng mềm U+000B: phải xuất được hoặc bị `kiem` báo."""
    folder = tmp_path / "da"
    h = ho_so.tao(str(folder))
    h["thong_tin_chung"]["gioi_thieu"] = "Dòng một\u000bDòng hai"
    ho_so.ghi(str(folder), h)
    try:
        kq = _xuat(folder)
    except ho_so.HoSoError as exc:
        assert "gioi_thieu" in str(exc)
    else:
        assert "Dòng hai" in "\n".join(m.moi_chu(kq.doc))


# ── bảng 1.5 ──

def _so(text):
    return float(text.replace(".", "").replace(",", "."))


def test_tc18_bang_15(day_du):
    rows = m.bang_sau(day_du.doc, "Tổng hợp các giải pháp tiết kiệm năng lượng")
    assert len(rows[0]) == 7
    gp = gen_gp._prepare_gp(str(Path(day_du.folder) / "nguon" / "gp.xlsx"), None,
                            str(Path(gen_gp.catalog.CATALOG_PATH).resolve()), True)[0]
    body, total = rows[1:-1], rows[-1]
    assert len(body) == len(gp.solutions) and total[0] == "Tổng"
    for s, row in zip(gp.solutions, body):
        if s.save_elec_kwh is not None:
            assert _so(row[2]) == pytest.approx(s.save_elec_kwh / 1000, abs=0.05)
        if s.invest is not None:
            assert _so(row[4]) == pytest.approx(s.invest * 1000, abs=1)
        if s.invest is not None and s.save_cost:
            assert _so(row[5]) == pytest.approx(s.save_cost * 1000, abs=1)
            assert _so(row[6]) == pytest.approx(s.invest / s.save_cost, abs=0.05)
    t = gp.totals()
    assert _so(total[-3]) == pytest.approx(t["invest"] * 1000, abs=1)
    assert _so(total[-2]) == pytest.approx(t["save_cost"] * 1000, abs=1)
    assert _so(total[-1]) == pytest.approx(t["invest"] / t["save_cost"], abs=0.05)


def test_tc18_hoan_von_va_don_vi_nhien_lieu():
    sol = lambda i, **kw: SimpleNamespace(**{"index": i, "key": str(i), "name": f"g{i}",
                                             "save_elec_kwh": None, "invest": None,
                                             "save_cost": None, "payback_months": None, **kw})
    gp = SimpleNamespace(solutions=[sol(1, invest=100, save_cost=10, save_elec_kwh=5000),
                                    sol(2, invest=100, save_cost=90),
                                    sol(3, payback_months=18)])
    rows, total, notes = bang3.dong_bang3(gp, {"1": [(2, "tấn")], "2": [(500, "kg")],
                                               "3": [(7, "lít")]})
    assert [r["nhien_lieu"] for r in rows] == [2, 0.5, None]
    assert rows[0]["dien"] == 5 and rows[0]["hoan_von"] == 10 and rows[2]["hoan_von"] == 1.5
    assert total["nhien_lieu"] == 2.5 and total["hoan_von"] == 2.0 and len(notes) == 1


def test_tc18_doc_cot_nhien_lieu_tu_excel(tmp_path):
    from modules.ktnl import xlsx_template

    path = str(tmp_path / "gp.xlsx")
    xlsx_template.write_gp_template(path)
    wb = openpyxl.load_workbook(path)
    ws = wb["Tong hop"]
    ws.cell(3, 10, "Than tiết kiệm")
    ws.cell(4, 10, "tấn/năm")
    ws.cell(5, 10, 12.5)
    wb.save(path)
    assert bang3.nhien_lieu_gp(path) == {"1": [(12.5, "tấn")]}


# ── hệ thống 5.1 ──

def test_tc19_he_thong_danh_so_lien_tuc(tmp_path):
    folder = tmp_path / "da"
    h = ho_so.tao(str(folder))
    h["thiet_bi"] = [{"ten": "B", "he_thong": "bom"}, {"ten": "D", "he_thong": "dieu_hoa"},
                     {"ten": "Q", "he_thong": "quan_ly"}]
    ho_so.ghi(str(folder), h)
    heads = [t for level, t in m.de_muc(_xuat(folder).doc) if level == 3 and t.startswith("5.1.")]
    assert heads == ["5.1.1. Hệ thống điện", "5.1.2. Hệ thống điều hòa không khí",
                     "5.1.3. Hệ thống bơm"]


# ── hệ số phát thải ──

def test_tc10_excel_he_so_cu_canh_bao_va_giu_so(tmp_path):
    info = m.du_an(tmp_path / "da", co_kew=False)
    path = Path(info["folder"]) / "nguon" / "gp.xlsx"
    wb = openpyxl.load_workbook(path)
    info_ws = wb["Thong tin chung"]
    for row in info_ws.iter_rows():
        for c in row:
            if c.value == 0.6187:
                c.value = 0.6592
    ws = wb["Tong hop"]
    ws["F5"], ws["F6"], ws["F7"] = 79.104, 13.184, 92.288
    wb.save(path)
    out = _xuat(info["folder"])
    assert any("GP" in w and "0,6592" in w and "giữ nguyên" in w for w in out.kq.canh_bao)
    rows = m.bang_sau(out.doc, "Tiềm năng tiết kiệm năng lượng và ước tính")
    assert any("79,1" in c for row in rows for c in row), rows


# ── đối chiếu ──

def test_tc21_doi_chieu_rong(rong):
    md = (Path(rong.folder) / "ra" / "doi-chieu.md").read_text(encoding="utf-8")
    status = {i["id"]: i["trang_thai"] for i in rong.kq.doi_chieu}
    assert "thiếu" in md and status["ch1.giai-phap"] == "thiếu"
    assert status["ch5.khi-nen"] == "thiếu" and status["ch2.phuong-phap"] == "đủ"


def test_tc21_doi_chieu_day_du(day_du):
    status = {i["id"]: i["trang_thai"] for i in day_du.kq.doi_chieu}
    for key in ("ch1.giai-phap", "ch4.can-bang", "ch5.khi-nen", "ch5.so-do", "ch6.phan-nhom"):
        assert status[key] == "đủ", key


def test_tc21_kiem_so_bao_lech_tong_dien(day_du):
    gp = gen_gp._prepare_gp(str(Path(day_du.folder) / "nguon" / "gp.xlsx"), None,
                            str(Path(gen_gp.catalog.CATALOG_PATH).resolve()), True)[0]
    rows = m.bang_sau(day_du.doc, "Cân bằng điện năng")
    base = _so(next(r for r in rows if r[0].startswith("Tổng điện năng"))[1])
    ng = SimpleNamespace(so_lieu={"dien_kwh": base}, gp=gp)
    gp.elec_year_kwh = base
    assert not any("kỳ cơ sở lệch" in w for w in doi_chieu.kiem_so(ng, day_du.path))
    gp.elec_year_kwh = base * 1.02
    assert any("Excel GP" in w and "lệch" in w for w in doi_chieu.kiem_so(ng, day_du.path))


def test_tc21_kiem_so_doc_tu_docx(day_du):
    gp = gen_gp._prepare_gp(str(Path(day_du.folder) / "nguon" / "gp.xlsx"), None,
                            str(Path(gen_gp.catalog.CATALOG_PATH).resolve()), True)[0]
    gp.solutions = gp.solutions[:-1]
    ng = SimpleNamespace(so_lieu={"dien_kwh": 1.0}, gp=gp)
    out = doi_chieu.kiem_so(ng, day_du.path)
    assert any("Số giải pháp lệch" in w for w in out)
    assert any("bảng cân bằng mục 4.4" in w for w in out)


# ── file hỏng, ảnh hỏng ──

def test_tc23_excel_va_anh_hong_khong_dung_xuat(tmp_path):
    folder = tmp_path / "da"
    h = ho_so.tao(str(folder))
    (folder / "nguon" / "dlnl.xlsx").write_bytes(b"khong phai excel")
    (folder / "anh" / "hong.png").write_bytes(b"hong")
    h["tep"].update(dlnl="nguon/dlnl.xlsx", gp="nguon/khong-co.xlsx", kew_ket_qua="nguon/khong-co")
    h["anh"] = [{"file": "anh/hong.png", "muc": "mat_bang"},
                {"file": "anh/thieu.png", "muc": "so_do_to_chuc"}]
    ho_so.ghi(str(folder), h)
    kq = xuat_bao_cao(folder, cap_nhat_word=False).canh_bao
    text = "\n".join(kq)
    for part in ("DLNL", "khong-co.xlsx", "khong-co'", "hong.png", "thieu.png"):
        assert part in text, part


def test_ho_so_loi_thi_khong_ra_file(tmp_path):
    folder = tmp_path / "da"
    h = ho_so.tao(str(folder))
    h["qlnl"]["dau_tu"] = 5
    h["nganh"] = "la"
    ho_so.ghi(str(folder), h)
    with pytest.raises(ho_so.HoSoError) as exc:
        xuat_bao_cao(folder, cap_nhat_word=False)
    assert "nganh" in str(exc.value) and "qlnl.dau_tu" in str(exc.value)
    assert list((folder / "ra").iterdir()) == []


def test_cho_hinh_va_muc_co_id_on_dinh():
    for key in ("bia", "mat_bang", "so_do_to_chuc", "so_do_dien", "chung_chi_ktv", "phu_luc"):
        assert key in mau_cau.CHO_HINH
    assert {k for k, c in mau_cau.CHO_HINH.items() if c.bat_buoc} == {
        "mat_bang", "so_do_to_chuc", "so_do_dien", "chung_chi_ktv"}


@pytest.mark.skipif(shutil.which("soffice") is None, reason="không có LibreOffice")
def test_tc25_libreoffice_mo_duoc(day_du, tmp_path):
    subprocess.run(["soffice", f"-env:UserInstallation={(tmp_path / 'lo').as_uri()}", "--headless",
                    "--convert-to", "pdf", "--outdir", str(tmp_path), day_du.path],
                   check=True, capture_output=True, timeout=240)
    pdf = tmp_path / (Path(day_du.path).stem + ".pdf")
    assert pdf.stat().st_size > 10_000
