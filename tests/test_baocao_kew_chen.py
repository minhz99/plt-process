"""Lấy và chèn kết quả KEW: TC7, TC8."""
from __future__ import annotations

import datetime
import os
from types import SimpleNamespace

import pytest
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn
from docx.shared import RGBColor
from lxml import etree

from modules.baocao_ktnl import ho_so, kew_chen, mau_cau
from modules.baocao_ktnl.dung import BaoCaoBuilder, DuyetChung, NguCanh
from modules.baocao_ktnl.ghep import xuat_bao_cao
from modules.kew import pipeline
from tests import baocao_mau as m
from tests import kew_synth as ks


def _ng(folder, tmp, **tep):
    h = ho_so.rong()
    h["tep"].update(tep)
    return NguCanh(thu_muc=str(folder), ho_so=h, nganh="nha_may",
                   ngay=datetime.date(2026, 12, 1), tmp=str(tmp))


def _builder(tmp_path):
    ng = _ng(tmp_path, tmp_path)
    b = BaoCaoBuilder(ng, DuyetChung({}), mau_cau.LocTu("nha_may", [], []))
    b.chapter = 4
    return b


def test_tc7_style_trung_id_khac_ten(tmp_path):
    b = _builder(tmp_path)
    target = next(s for s in b.doc.styles if s.type == WD_STYLE_TYPE.PARAGRAPH
                  and s.name.lower().startswith("toc") is False and s.name != "Normal")
    sid = target.style_id
    before = etree.tostring(target.element)

    src = Document()
    clash = src.styles.add_style("Kiểu lạ của KEW", WD_STYLE_TYPE.PARAGRAPH)
    clash.element.set(qn("w:styleId"), sid)
    for old in src.styles.element.findall(qn("w:style")):
        if old is not clash.element and old.get(qn("w:styleId")) == sid:
            src.styles.element.remove(old)
    clash.font.color.rgb = RGBColor(0xFF, 0, 0)
    p = src.add_paragraph("Đoạn dùng style trùng id")
    p._p.get_or_add_pPr().get_or_add_pStyle().val = sid
    path = str(tmp_path / "chapter4.docx")
    src.save(path)

    assert kew_chen.chen(b, path, "chapter4", "x")
    after = next(s for s in b.doc.styles.element.findall(qn("w:style"))
                 if s.get(qn("w:styleId")) == sid)
    assert etree.tostring(after) == before
    added = next(p for p in b.doc.paragraphs if p.text == "Đoạn dùng style trùng id")
    assert added.style.style_id != sid


def test_chu_thich_co_so_duoc_danh_lai_giu_tieu_de(tmp_path):
    b = _builder(tmp_path)
    src = Document()
    src.add_paragraph("Bảng 9.9. Thông số hoạt động giả", style="Caption")
    src.add_table(rows=1, cols=2)
    src.add_paragraph("Đoạn chen giữa bảng và nhận xét.")
    src.add_paragraph("Bảng 4.2 cho thấy phụ tải ổn định trong suốt thời gian đo.")
    path = str(tmp_path / "chapter4.docx")
    src.save(path)
    assert kew_chen.chen(b, path, "chapter4", "x")
    texts = [p.text for p in b.doc.paragraphs]
    assert "Bảng 4.1. Thông số hoạt động giả" in texts
    assert "Bảng 4.2 cho thấy phụ tải ổn định trong suốt thời gian đo." in texts


@pytest.mark.parametrize("loai, tieu_de", [
    ("Bảng", "Bảng tổng hợp kết quả đo"),
    ("Hình", "Hình ảnh thiết bị tại hiện trường"),
])
def test_tc6_chu_thich_khong_so_giu_nguyen_tieu_de(tmp_path, loai, tieu_de):
    b = _builder(tmp_path)
    src = Document()
    name = "Caption"
    if loai == "Hình":
        name = "Danh mục hình"
        src.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    src.add_paragraph(tieu_de, style=name)
    src.add_table(rows=1, cols=2)
    path = str(tmp_path / "chapter4.docx")
    src.save(path)
    assert kew_chen.chen(b, path, "chapter4", "x")
    captions = [p.text for p in b.doc.paragraphs if p.text.startswith(f"{loai} 4.1.")]
    assert captions == [f"{loai} 4.1. {tieu_de}"]


def test_file_hong_khong_nem(tmp_path):
    b = _builder(tmp_path)
    (tmp_path / "chapter4.docx").write_bytes(b"hong")
    assert kew_chen.chen(b, str(tmp_path / "chapter4.docx"), "chapter4", "x") is False
    assert b.ng.canh_bao


# ── lấy kết quả ──

def _du_an_kew(tmp_path, **tep):
    folder = tmp_path / "da"
    ho_so.tao(str(folder))
    (folder / "nguon" / "do.zip").write_bytes(b"PK-gia")
    work = tmp_path / "w"
    work.mkdir()
    return folder, _ng(folder, work, **tep)


def test_tc8_pipeline_chay_tren_ban_sao(tmp_path, monkeypatch):
    folder, ng = _du_an_kew(tmp_path, kew="nguon/do.zip")
    seen = []

    def fake(zip_path, work_dir, name, **kw):
        seen.append(os.path.abspath(zip_path))
        os.unlink(zip_path)
        out = os.path.join(work_dir, "chapter4.docx")
        Document().save(out)
        return SimpleNamespace(paths={"chapter4": out}, warnings=["cảnh báo giả"])

    monkeypatch.setattr(pipeline, "run_pipeline", fake)
    out = kew_chen.lay_ket_qua(ng)
    assert seen and seen[0] != os.path.abspath(folder / "nguon" / "do.zip")
    assert (folder / "nguon" / "do.zip").read_bytes() == b"PK-gia"
    assert out["chapter4"] == os.path.realpath(folder / "ra" / "kew" / "chapter4.docx")
    assert os.path.isfile(out["chapter4"])
    assert "KEW: cảnh báo giả" in ng.canh_bao
    assert ng.ho_so["tep"]["kew_ket_qua"] is None


def test_tc8_co_ket_qua_thi_khong_goi_pipeline(tmp_path, monkeypatch):
    folder, ng = _du_an_kew(tmp_path, kew="nguon/do.zip", kew_ket_qua="nguon/kq")
    (folder / "nguon" / "kq").mkdir()
    for name in ("Chương 4 Ví dụ.docx", "Chương 5 Ví dụ.docx", "Bảng 6.3 Ví dụ.docx",
                 "~$Chương 4 Ví dụ.docx"):
        Document().save(str(folder / "nguon" / "kq" / name))
    called = []
    monkeypatch.setattr(pipeline, "run_pipeline", lambda *a, **k: called.append(1))
    out = kew_chen.lay_ket_qua(ng)
    assert not called and set(out) == {"chapter4", "chapter5", "table6"}
    assert not os.path.basename(out["chapter4"]).startswith("~$")
    assert ng.canh_bao == []


def test_tc8_pipeline_loi_van_xuat_duoc(tmp_path, monkeypatch):
    folder = tmp_path / "da"
    h = ho_so.tao(str(folder))
    (folder / "nguon" / "do.zip").write_bytes(b"PK-gia")
    h["tep"]["kew"] = "nguon/do.zip"
    ho_so.ghi(str(folder), h)

    def fail(*a, **k):
        raise pipeline.PipelineError("ZIP sai cấu trúc giả")

    monkeypatch.setattr(pipeline, "run_pipeline", fail)
    kq = xuat_bao_cao(folder, cap_nhat_word=False)
    assert os.path.isfile(kq.path)
    assert any("ZIP sai cấu trúc giả" in w for w in kq.canh_bao)
    assert any(t.khoa == "tep.kew.chapter4" for t in kq.thieu)


def test_tc8_pipeline_that_voi_zip_tong_hop(tmp_path):
    folder = tmp_path / "da"
    h = ho_so.tao(str(folder))
    data = ks.organized_zip_bytes()
    (folder / "nguon" / "do.zip").write_bytes(data)
    h["tep"]["kew"] = "nguon/do.zip"
    h["thong_tin_chung"]["ten"] = m.TEN
    ho_so.ghi(str(folder), h)
    kq = xuat_bao_cao(folder, cap_nhat_word=False)
    assert (folder / "nguon" / "do.zip").read_bytes() == data
    assert not any(t.khoa.startswith("tep.kew") for t in kq.thieu), kq.canh_bao
    assert any((folder / "ra" / "kew").iterdir())
