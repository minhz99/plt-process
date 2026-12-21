"""/api/pdf/split: nhánh 503 khi lõi Rust báo thiếu (giữa chừng và kiểm trước)."""
from __future__ import annotations

import io
import os
from pathlib import Path

import pytest

from modules.compress.rust_backend import ImgcoreMissingError, PDF_COLOR_UNAVAILABLE_MSG
from modules.pdf import pdf_api

ROOT = Path(__file__).resolve().parent.parent
PDF = ROOT / "docs" / "huong-dan-danh-gia-chat-luong-dien.pdf"


@pytest.fixture(scope="module")
def client():
    from app import app
    app.config["TESTING"] = True
    return app.test_client()


def _dirs():
    tmp = ROOT / "temp"
    return {d for d in (os.listdir(tmp) if tmp.is_dir() else []) if d.startswith("pdf_split_")}


def _post(client):
    return client.post("/api/pdf/split",
                       data={"file": (io.BytesIO(PDF.read_bytes()), "a.pdf")},
                       content_type="multipart/form-data")


class _Fake:
    @staticmethod
    def page_has_color(*a, **k):
        return False


class _Raising:
    @staticmethod
    def page_has_color(*a, **k):
        raise ImgcoreMissingError(PDF_COLOR_UNAVAILABLE_MSG)


def test_tc10_503_giua_chung(client, monkeypatch):
    monkeypatch.setattr(pdf_api, "_core", _Fake())

    def boom(p):
        raise ImgcoreMissingError(PDF_COLOR_UNAVAILABLE_MSG)
    monkeypatch.setattr(pdf_api, "detect_pdf_page_colors", boom)
    before = _dirs()
    r = _post(client)
    assert r.status_code == 503
    assert r.get_json() == {"error": PDF_COLOR_UNAVAILABLE_MSG}
    assert _dirs() - before == set()


def test_tc11_duong_that_toi_loi(client, monkeypatch):
    monkeypatch.setattr(pdf_api, "_core", _Raising())
    gs = []
    monkeypatch.setattr(pdf_api, "check_pdf_pages_color_gs", lambda p: gs.append(p) or {})
    before = _dirs()
    r = _post(client)
    assert r.status_code == 503
    assert r.get_json() == {"error": PDF_COLOR_UNAVAILABLE_MSG}
    assert gs == []
    assert _dirs() - before == set()


def test_tc12_loi_thuong_la_500(client, monkeypatch):
    monkeypatch.setattr(pdf_api, "_core", _Fake())

    def boom(p):
        raise RuntimeError("boom")
    monkeypatch.setattr(pdf_api, "detect_pdf_page_colors", boom)
    r = _post(client)
    assert r.status_code == 500
    assert "boom" in r.get_json()["error"]


def test_tc13_kiem_truoc(client, monkeypatch):
    monkeypatch.setattr(pdf_api, "_core", None)
    calls = []
    monkeypatch.setattr(pdf_api, "detect_pdf_page_colors", lambda p: calls.append(p) or {})
    r = _post(client)
    assert r.status_code == 503
    assert r.get_json() == {"error": PDF_COLOR_UNAVAILABLE_MSG}
    assert calls == []
