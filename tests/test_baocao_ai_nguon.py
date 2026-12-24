"""Đợt 2: quét nguồn (TC2, TC3, TC4)."""
from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

import openpyxl
import pytest
from docx import Document
from PIL import Image

from modules.baocao_ktnl import ho_so, nguon
from modules.ktnl import xlsx_template


@pytest.fixture
def du_an(tmp_path):
    folder = tmp_path / "du an"
    ho_so.tao(str(folder))
    return folder


def _xlsx(path, rows):
    wb = openpyxl.Workbook()
    for row in rows:
        wb.active.append(row)
    wb.save(path)


def _zip(path, items: dict):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in items.items():
            z.writestr(name, data)


def _theo_ten(kq):
    return {t["duong_dan"]: t for t in kq.tep}


def _loai_pdf() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (200, 300), "white").save(buf, "PDF")
    return buf.getvalue()


def test_tc2_phan_loai_theo_noi_dung_va_tu_dien(du_an):
    src = du_an / "nguon"
    d = Document()
    d.add_paragraph("Đoạn ví dụ")
    d.save(src / "a.bin")                                   # docx đổi tên
    _xlsx(src / "b.dat", [["cột", "giá trị"], ["x", 1]])
    xlsx_template.write_dlnl_template(str(src / "c.zip"))   # DLNL đổi tên
    xlsx_template.write_gp_template(str(src / "d.xlsx"))
    _zip(src / "e.data", {"S0001/INPS0001.KEW": b"x"})      # ZIP đo KEW
    (src / "f.pdfx").write_bytes(_loai_pdf())
    Image.new("RGB", (20, 20), "red").save(src / "g.tai", "JPEG")
    (src / "h.txt").write_text("chữ", encoding="utf-8")
    (src / "i.csv").write_text("a;b\n1;2\n", encoding="utf-8")
    kq = nguon.quet(du_an)
    loai = {k.split("/")[-1]: v["loai"] for k, v in _theo_ten(kq).items()}
    assert loai == {"a.bin": "docx", "b.dat": "xlsx", "c.zip": "dlnl", "d.xlsx": "gp",
                    "e.data": "kew", "f.pdfx": "pdf", "g.tai": "anh", "h.txt": "txt",
                    "i.csv": "csv"}
    tep = ho_so.doc(str(du_an))["tep"]
    assert (tep["dlnl"], tep["gp"], tep["kew"]) == ("nguon/c.zip", "nguon/d.xlsx", "nguon/e.data")
    assert ho_so.doc(str(du_an))["vet"]["tep.dlnl"]["cach"] == "cong_cu"


def test_tc2_hai_dlnl_khac_nhau_khong_tu_chon(du_an):
    a, b = du_an / "nguon" / "a.xlsx", du_an / "nguon" / "b.xlsx"
    xlsx_template.write_dlnl_template(str(a))
    wb = openpyxl.load_workbook(a)
    wb.create_sheet("Ghi chu")["A1"] = "khác"
    wb.save(b)
    kq = nguon.quet(du_an)
    assert sorted(kq.ung_vien["dlnl"]) == ["nguon/a.xlsx", "nguon/b.xlsx"]
    assert not ho_so.doc(str(du_an))["tep"]["dlnl"]
    assert any("tep.dlnl" in c for c in kq.canh_bao)


@pytest.mark.parametrize("ten_xau", ["../x.txt", "a/../../x.txt", "..\\x.txt", "/tmp/x_tuyet_doi.txt",
                                     "C:/x.txt"])
def test_tc3_zip_slip_va_tuyet_doi_bi_bo(du_an, ten_xau):
    _zip(du_an / "nguon" / "xau.zip", {"tot.txt": "a", ten_xau: "b"})
    truoc = set(du_an.parent.rglob("*"))
    kq = nguon.quet(du_an)
    assert any(b["duong_dan"] == "nguon/xau.zip" and b["ly_do"] for b in kq.bo_qua)
    assert [t["duong_dan"] for t in kq.tep] == ["nguon/xau.zip"]
    moi = set(du_an.parent.rglob("*")) - truoc
    assert all(du_an / "trich" in p.parents or p == du_an / "trich" or du_an / "viec" in p.parents
               or p == du_an / "viec" for p in moi), moi


@pytest.mark.parametrize("ten,gia_tri", [("MAX_MUC", 2), ("MAX_GIAI_NEN", 10)])
def test_tc3_zip_qua_gioi_han_va_dung_nguong(du_an, monkeypatch, ten, gia_tri):
    monkeypatch.setattr(nguon, ten, gia_tri)
    if ten == "MAX_MUC":
        _zip(du_an / "nguon" / "du.zip", {"1.txt": "a", "2.txt": "b"})
        _zip(du_an / "nguon" / "thua.zip", {"1.txt": "c", "2.txt": "d", "3.txt": "e"})
    else:
        _zip(du_an / "nguon" / "du.zip", {"1.txt": "a" * 10})
        _zip(du_an / "nguon" / "thua.zip", {"1.txt": "a" * 11})
    kq = nguon.quet(du_an)
    assert [b["duong_dan"] for b in kq.bo_qua] == ["nguon/thua.zip"]
    assert any(t["duong_dan"].startswith("trich/giai-nen/") for t in kq.tep)


def test_tc3_zip_co_mat_khau_bi_bo(du_an):
    path = du_an / "nguon" / "khoa.zip"
    _zip(path, {"1.txt": "a"})
    raw = bytearray(path.read_bytes())
    raw[raw.find(b"PK\x03\x04") + 6] |= 1
    raw[raw.find(b"PK\x01\x02") + 8] |= 1
    path.write_bytes(raw)
    kq = nguon.quet(du_an)
    assert any("mật khẩu" in b["ly_do"] for b in kq.bo_qua)
    assert not list((du_an / "trich" / "giai-nen").glob("T*"))


def test_tc3_tep_cam_bi_bo_kem_ly_do(du_an, tmp_path):
    src = du_an / "nguon"
    for name in (".env", "~$a.docx", "may.key", "id_rsa", "x.tmp"):
        (src / name).write_text("bí mật", encoding="utf-8")
    (src / "cu.xls").write_bytes(b"\xd0\xcf\x11\xe0" + b"0" * 100)
    ngoai = tmp_path / "ngoai.txt"
    ngoai.write_text("ngoài dự án", encoding="utf-8")
    os.symlink(ngoai, src / "lien.txt")
    os.symlink(tmp_path, src / "thu-muc-lien")
    kq = nguon.quet(du_an)
    assert kq.tep == []
    ly = {b["duong_dan"].split("/")[-1]: b["ly_do"] for b in kq.bo_qua}
    assert set(ly) == {".env", "~$a.docx", "may.key", "id_rsa", "x.tmp", "cu.xls", "lien.txt",
                       "thu-muc-lien"}
    assert all(ly.values()) and ".xlsx" in ly["cu.xls"]


def test_tc3_anh_man_hinh_kew_khong_vao(du_an):
    Image.new("RGB", (32, 24), "blue").save(du_an / "anh" / "PS-SD001.BMP")
    kq = nguon.quet(du_an)
    assert kq.tep == [] and "KEW" in kq.bo_qua[0]["ly_do"]


def test_tc4_ma_on_dinh_va_bang_cot_gia_tri(du_an):
    src = du_an / "nguon"
    _xlsx(src / "m.xlsx", [["Tên", "Công suất (kW)", "Ghi chú"], ["Bơm mẫu", 1.234, None],
                           ["Quạt mẫu", 15.0, "tốt"]])
    d = Document()
    d.add_paragraph("Mở đầu")
    t = d.add_table(rows=2, cols=3)
    for r, row in enumerate((["Tên", "Số lượng", "Khu"], ["Đèn", "4", "A"])):
        for c, v in enumerate(row):
            t.cell(r, c).text = v
    d.save(src / "n.docx")
    first = {k: v["ma"] for k, v in _theo_ten(nguon.quet(du_an)).items()}
    x = nguon.doc_doan(str(du_an), first["nguon/m.xlsx"])
    assert x[f"{first['nguon/m.xlsx']}#s1-2"] == "Tên: Bơm mẫu | Công suất (kW): 1,2340"
    assert x[f"{first['nguon/m.xlsx']}#s1-3"] == "Tên: Quạt mẫu | Công suất (kW): 15 | Ghi chú: tốt"
    w = nguon.doc_doan(str(du_an), first["nguon/n.docx"])
    assert w[f"{first['nguon/n.docx']}#b1-2"] == "Tên: Đèn | Số lượng: 4 | Khu: A"
    (src / "a-moi.txt").write_text("tệp mới xếp trước", encoding="utf-8")
    second = {k: v["ma"] for k, v in _theo_ten(nguon.quet(du_an)).items()}
    assert {k: second[k] for k in first} == first and second["nguon/a-moi.txt"] not in first.values()
    assert nguon.doc_doan(str(du_an), first["nguon/m.xlsx"]) == x
    (src / "a-moi.txt").unlink()
    (src / "b-moi.txt").write_text("tệp khác", encoding="utf-8")
    third = _theo_ten(nguon.quet(du_an))
    assert third["nguon/b-moi.txt"]["ma"] not in second.values()      # mã cũ không dùng lại


def test_tc4_trung_noi_dung_va_doan_dai(du_an):
    (du_an / "nguon" / "a.txt").write_text("x" * 3001, encoding="utf-8")
    (du_an / "nguon" / "b.txt").write_text("x" * 3001, encoding="utf-8")
    kq = _theo_ten(nguon.quet(du_an))
    assert kq["nguon/b.txt"]["trung_voi"] == kq["nguon/a.txt"]["ma"]
    doan = nguon.doc_doan(str(du_an), kq["nguon/a.txt"]["ma"])
    assert [len(v) for v in doan.values()] == [3000, 1] and list(doan)[1].endswith("d1.2")
