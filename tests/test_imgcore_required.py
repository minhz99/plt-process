"""Thiếu lõi plt_imgcore (hoặc lõi < 0.3.0) thì OCR KEW / màu PDF phải báo lỗi rõ, không chạy thay."""
from __future__ import annotations

import io
import os
import shutil
from pathlib import Path

import pandas as pd
import pytest
from PIL import Image

from modules.compress.rust_backend import (
    ImgcoreMissingError, OCR_UNAVAILABLE_MSG, PDF_COLOR_UNAVAILABLE_MSG, require)
from modules.image import docx_kew_fix, image_api, ocr_kew
from modules.image.docx_kew_fix import fix_docx_kew_images
from modules.kew import organize_field_zip as ofz
from modules.pdf import pdf_api

from tests.test_docx_kew_fix import _make_docx, _png, _sd140_neg, _sd141_neg

ROOT = Path(__file__).resolve().parent.parent
KEW = ROOT / "tests" / "data" / "kew"
PDF = ROOT / "docs" / "huong-dan-danh-gia-chat-luong-dien.pdf"

FAKES = [None, object()]
FAKE_IDS = ["none", "loi_cu"]


@pytest.fixture(params=FAKES, ids=FAKE_IDS)
def no_ocr_core(request, monkeypatch):
    monkeypatch.setattr(ocr_kew, "_core", request.param)
    return request.param


@pytest.fixture(params=FAKES, ids=FAKE_IDS)
def no_pdf_core(request, monkeypatch):
    monkeypatch.setattr(pdf_api, "_core", request.param)
    return request.param


@pytest.fixture(scope="module")
def client():
    from app import app
    app.config["TESTING"] = True
    return app.test_client()


def _sd140_path(tmp_path):
    p = tmp_path / "PS-SD140.BMP"
    shutil.copy(KEW / "SD140.bmp", p)
    return str(p)


# ---------- require ----------
def test_require_ok_va_thieu():
    class C:
        f = staticmethod(lambda: 1)
    assert require(C, "f", "x")() == 1
    with pytest.raises(ImgcoreMissingError, match="thieu-ham"):
        require(C, "g", "thieu-ham")
    with pytest.raises(ImgcoreMissingError):
        require(None, "f", "m")
    assert issubclass(ImgcoreMissingError, RuntimeError)
    for m in (OCR_UNAVAILABLE_MSG, PDF_COLOR_UNAVAILABLE_MSG):
        assert "plt-imgcore" in m and "0.3.0" in m and "START.cmd" in m


# ---------- OCR lan ra ----------
def test_read_device_ocr_nem_loi(no_ocr_core, tmp_path):
    bmp_map = {140 + i: str(tmp_path / f"PS-SD{140 + i}.BMP") for i in range(6)}
    for i in range(6):
        shutil.copy(KEW / f"SD{140 + i}.bmp", bmp_map[140 + i])
    with pytest.raises(ImgcoreMissingError):
        ocr_kew.read_device_ocr(list(range(140, 146)), bmp_map)


def test_fix_ct_image_nem_loi(no_ocr_core, tmp_path):
    p = tmp_path / "a.bmp"
    _sd140_neg().save(p, format="BMP")
    with pytest.raises(ImgcoreMissingError):
        image_api.fix_ct_reversal_in_sd140_image(str(p))


def test_fix_docx_nem_loi_va_khong_dem_loi_anh(no_ocr_core):
    data = _make_docx([("a", _png(_sd140_neg())), ("b", _png(_sd141_neg()))])
    with pytest.raises(ImgcoreMissingError):
        fix_docx_kew_images(data, fix_ct=True)


def test_fix_docx_khong_sua_ct_khong_can_loi(no_ocr_core):
    data = _make_docx([("a", _png(_sd140_neg()))])
    _, st = fix_docx_kew_images(data, fix_ct=False)
    assert st.ct_fixed == 0 and st.images_error == 0


def test_route_fix_docx_503(client, no_ocr_core):
    data = _make_docx([("a", _png(_sd140_neg()))])
    r = client.post("/api/image/fix-docx",
                    data={"file": (io.BytesIO(data), "rep.docx")},
                    content_type="multipart/form-data")
    assert r.status_code == 503
    assert r.get_json() == {"error": OCR_UNAVAILABLE_MSG}


def test_route_fix_ct_reversal_503(client, no_ocr_core, tmp_path):
    p = tmp_path / "a.bmp"
    _sd140_neg().save(p, format="BMP")
    r = client.post("/api/image/fix-ct-reversal",
                    data={"file": (io.BytesIO(p.read_bytes()), "a.bmp")},
                    content_type="multipart/form-data")
    assert r.status_code == 503
    assert r.get_json() == {"error": OCR_UNAVAILABLE_MSG}


def test_route_fix_ct_reversal_thieu_file_van_400(client, no_ocr_core):
    assert client.post("/api/image/fix-ct-reversal", data={}).status_code == 400


def test_cli_docx_tra_1(no_ocr_core, tmp_path, capsys):
    src = tmp_path / "in.docx"
    src.write_bytes(_make_docx([("a", _png(_sd140_neg()))]))
    assert docx_kew_fix.main([str(src)]) == 1
    assert "START.cmd" in capsys.readouterr().err
    assert not (tmp_path / "in - da sua.docx").exists()


# ---------- organize ----------
def _prearranged(tmp_path):
    dev = tmp_path / "Tu A"
    dev.mkdir(parents=True)
    for i in range(140, 146):
        shutil.copy(KEW / f"SD{i}.bmp", dev / f"PS-SD{i}.BMP")
    return tmp_path


def test_prearranged_nem_loi_o_ocr(no_ocr_core, tmp_path):
    root = _prearranged(tmp_path / "in")
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(ImgcoreMissingError):
        ofz.process_prearranged_zip_bytes(str(root), str(work), "T")


def test_prearranged_vong_ngc_ct_khong_nuot_loi(no_ocr_core, tmp_path, monkeypatch):
    from modules.kew import analyse_kew
    root = _prearranged(tmp_path / "in")
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(ofz, "run_ocr_on_prearranged", lambda **k: [])
    monkeypatch.setattr(ofz, "auto_fill_current_char_prearranged", lambda **k: [])
    df = pd.DataFrame({"a": [1]})
    df.attrs["ct_reversed"] = True
    monkeypatch.setattr(analyse_kew, "find_file", lambda folder, key: __file__)
    monkeypatch.setattr(analyse_kew, "parse_inps", lambda path: (None, df))
    with pytest.raises(ImgcoreMissingError):
        ofz.process_prearranged_zip_bytes(str(root), str(work), "T")


# ---------- PDF ----------
def test_analyze_image_color_nem_loi(no_pdf_core):
    with pytest.raises(ImgcoreMissingError) as ei:
        pdf_api.analyze_image_color(Image.new("RGB", (10, 10), (255, 0, 0)))
    assert str(ei.value) == PDF_COLOR_UNAVAILABLE_MSG


def test_detect_pdf_page_colors_khong_roi_xuong_gs(no_pdf_core, monkeypatch):
    calls = []
    monkeypatch.setattr(pdf_api, "check_pdf_pages_color_gs",
                        lambda fp: calls.append(fp) or {1: False})
    with pytest.raises(ImgcoreMissingError):
        pdf_api.detect_pdf_page_colors(str(PDF))
    assert calls == []


def test_detect_pdf_page_colors_pdfplumber_khong_roi_xuong_gs(no_pdf_core, monkeypatch):
    calls = []

    def boom(fp):
        raise ImgcoreMissingError(PDF_COLOR_UNAVAILABLE_MSG)

    monkeypatch.setattr(pdf_api, "detect_pdf_page_colors_pdfium", boom)
    monkeypatch.setattr(pdf_api, "check_pdf_pages_color_gs",
                        lambda fp: calls.append(fp) or {1: False})
    with pytest.raises(ImgcoreMissingError):
        pdf_api.detect_pdf_page_colors(str(PDF))
    assert calls == []


def _temp_split_dirs():
    tmp = ROOT / "temp"
    return set(os.listdir(tmp)) if tmp.is_dir() else set()


def test_route_split_503_khong_de_lai_thu_muc(client, no_pdf_core):
    before = _temp_split_dirs()
    r = client.post("/api/pdf/split",
                    data={"file": (io.BytesIO(PDF.read_bytes()), "a.pdf")},
                    content_type="multipart/form-data")
    assert r.status_code == 503
    assert r.get_json() == {"error": PDF_COLOR_UNAVAILABLE_MSG}
    assert {d for d in _temp_split_dirs() - before if d.startswith("pdf_split_")} == set()


def test_route_split_file_khong_phai_pdf_van_400(client, no_pdf_core):
    r = client.post("/api/pdf/split",
                    data={"file": (io.BytesIO(b"x"), "a.txt")},
                    content_type="multipart/form-data")
    assert r.status_code == 400


def test_route_split_khong_co_file_van_400(client, no_pdf_core):
    assert client.post("/api/pdf/split", data={}).status_code == 400
