"""Vòng sửa ảnh ngược CT trong process_field_zip_bytes (chế độ thường)."""
from __future__ import annotations

import io
import os
import zipfile

import pytest

pytest.importorskip("openpyxl")
pytest.importorskip("pandas")

from modules.compress.rust_backend import ImgcoreMissingError, OCR_UNAVAILABLE_MSG
from modules.image import image_api, ocr_kew
from modules.kew import organize_field_zip as ofz
from tests import kew_synth as ks

MSG = ("«Biến tần bơm nước B1»: Đã tự động xóa dấu trừ (-) do đấu ngược CT "
       "trên ảnh PS-SD106.BMP.")


def _field_zip_ct(reversed_codes=frozenset({"S0002"})) -> bytes:
    buf = io.BytesIO()
    png = ks.overview_png_bytes()
    bmps = [p.read_bytes() for p in ks.SD_BMPS]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(ks.EXCEL_NAME, ks.excel_bytes(with_ocr=False, with_current_char=False))
        for d in ks.DEVICES:
            z.writestr(f"{d.s_code}/INPS{d.s_code[1:]}.KEW",
                       ks.inps_kew_bytes(d.channels, ct_reversed=d.s_code in reversed_codes))
            if d.with_png:
                z.writestr(f"{d.s_code}/a.png", png)
        for n in range(100, 118):
            z.writestr(f"PS-SD{n:03d}.BMP", bmps[(n - 100) % 6])
    return buf.getvalue()


@pytest.fixture
def iso(monkeypatch):
    monkeypatch.setattr(ofz, "run_ocr_and_update_excel", lambda **k: [])
    monkeypatch.setattr(ofz, "auto_fill_current_char", lambda **k: [])


def _spy(monkeypatch, ret=True, exc=None):
    calls = []

    def spy(path):
        calls.append(path)
        if exc:
            raise exc
        return ret
    monkeypatch.setattr(image_api, "fix_ct_reversal_in_sd140_image", spy)
    return calls


def _run(tmp_path, data):
    return ofz.process_field_zip_bytes(data, str(tmp_path / "w"))


def test_tc5_dung_nhanh(iso, monkeypatch, tmp_path):
    calls = _spy(monkeypatch, True)
    out, warns, fatal = _run(tmp_path, _field_zip_ct())
    assert fatal == [] and os.path.isfile(out)
    assert len(calls) == 1
    assert os.path.basename(calls[0]) == "PS-SD106.BMP"
    assert os.path.abspath(calls[0]).startswith(str(tmp_path / "w" / "in"))
    assert MSG in warns


def test_tc6_tra_false(iso, monkeypatch, tmp_path):
    calls = _spy(monkeypatch, False)
    _, warns, fatal = _run(tmp_path, _field_zip_ct())
    assert fatal == [] and len(calls) == 1
    assert not any("Đã tự động xóa dấu trừ" in w for w in warns)


def test_tc6_khong_thiet_bi_nguoc(iso, monkeypatch, tmp_path):
    calls = _spy(monkeypatch, True)
    _, warns, fatal = _run(tmp_path, _field_zip_ct(reversed_codes=set()))
    assert fatal == [] and calls == []
    assert not any("Đã tự động xóa dấu trừ" in w for w in warns)


def test_tc7_loi_thuong_bi_nuot(iso, monkeypatch, tmp_path):
    _spy(monkeypatch, exc=RuntimeError("x"))
    out, warns, fatal = _run(tmp_path, _field_zip_ct())
    assert fatal == [] and os.path.isfile(out)
    assert not any("Đã tự động xóa dấu trừ" in w for w in warns)


def test_tc8_imgcore_missing_ném_ra(iso, monkeypatch, tmp_path):
    _spy(monkeypatch, exc=ImgcoreMissingError(OCR_UNAVAILABLE_MSG))
    with pytest.raises(ImgcoreMissingError):
        _run(tmp_path, _field_zip_ct())


@pytest.mark.skipif(not hasattr(ocr_kew._core, "scan_digits"), reason="thiếu lõi Rust")
def test_tc9_chay_that_rust(iso, tmp_path):
    out, warns, fatal = _run(tmp_path, _field_zip_ct())
    assert fatal == []
    orig = ks.SD_BMPS[0].read_bytes()
    with zipfile.ZipFile(out) as z:
        by = {}
        for n in z.namelist():
            by.setdefault(os.path.basename(n), []).append(z.read(n))
    assert by["PS-SD106.BMP"][0] != orig
    for k in ("PS-SD100.BMP", "PS-SD112.BMP"):
        assert by[k][0] == orig
    assert MSG in warns
