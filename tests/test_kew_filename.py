"""Nghiệm thu chống path traversal tham số `filename` của 5 endpoint KEW (TC1.x)."""
from __future__ import annotations

import io
import os
import re
import urllib.parse
import zipfile
from pathlib import Path

import pytest
from flask import Flask

from modules.kew.kew_api import _safe_out_name, kew_bp
from modules.kew.organize_field_zip import _WIN_RESERVED

D = "D.docx"
DOCX = (".docx",)
MBA = (".xlsm", ".xlsx")


# ---------------- TC1.1 ----------------
@pytest.mark.parametrize("raw, expected", [
    (None, "D.docx"),
    ("", "D.docx"),
    ("   ", "D.docx"),
    ("../../evil", "evil.docx"),
    ("..\\..\\Windows\\evil.docx", "evil.docx"),
    ("C:\\x\\y.docx", "y.docx"),
    ("/etc/passwd", "passwd.docx"),
    ("..", "D.docx"),
    (".", "D.docx"),
    ("...", "D.docx"),
    ("../", "D.docx"),
    ("a/..", "D.docx"),
    ('Báo cáo <1>?:*|".docx', "Báo cáo 1.docx"),
    ("a\x00b\x1fc\x7f", "abc.docx"),
    ("CON", "_CON.docx"),
    ("con.docx", "_con.docx"),
    ("NUL.txt", "_NUL.txt.docx"),
    ("com1", "_com1.docx"),
    ("Chương 4.DOCX", "Chương 4.docx"),
    ("ten. . ", "ten.docx"),
    ("  .docx", "D.docx"),
])
def test_tc1_1_table(raw, expected):
    assert _safe_out_name(raw, D, DOCX) == expected


def test_tc1_1_nfc_and_length():
    import unicodedata
    nfd = unicodedata.normalize("NFD", "Tiếng Việt có dấu")
    assert nfd != unicodedata.normalize("NFC", nfd)
    out = _safe_out_name(nfd, D, DOCX)
    assert out == unicodedata.normalize("NFC", "Tiếng Việt có dấu") + ".docx"
    out = _safe_out_name("a" * 300, D, DOCX)
    assert out == "a" * 180 + ".docx"


@pytest.mark.parametrize("raw, expected", [
    ("x", "x.xlsm"),
    ("x.xlsx", "x.xlsx"),
    ("x.XLSM", "x.xlsm"),
    ("x.docx", "x.docx.xlsm"),
])
def test_tc1_1_mba(raw, expected):
    assert _safe_out_name(raw, "BaoCao_MBA.xlsm", MBA) == expected


# ---------------- TC1.2 ----------------
BAD_INPUTS = [
    "../" * 50, "..\\" * 50, "\\\\server\\share\\x", "a\x00/../b", "COM9.tar.gz",
    "LPT1 ", "AUX", "prn.docx", "nul", "C:/Windows/System32/cmd.exe",
    "/abs/path/file", "..//..//x", "x/../../y", "a:b", "a|b", "a?b*c", 'q"q',
    "<script>", "\x01\x02\x03", "   ...   ", "name . ", "tên/có\\dấu", ". .", "con.", "com5.x.y",
    "a" * 500, "\u202eexe.docx",
]


@pytest.mark.parametrize("exts", [DOCX, MBA])
@pytest.mark.parametrize("raw", BAD_INPUTS)
def test_tc1_2_never_unsafe(raw, exts):
    assert len(BAD_INPUTS) >= 20
    out = _safe_out_name(raw, "Mac_dinh" + exts[0], exts)
    assert out.endswith(exts)
    ext = next(e for e in exts if out.endswith(e))
    stem = out[:-len(ext)]
    assert not (set(out) & set('/\\<>:"|?*'))
    assert all(ord(c) >= 32 and ord(c) != 127 for c in out)
    assert not stem.endswith((" ", "."))
    assert stem.split(".")[0].strip().upper() not in _WIN_RESERVED
    assert out not in (".", "..")


# ---------------- TC1.3 .. TC1.5 (API) ----------------
@pytest.fixture()
def client():
    app = Flask(__name__)
    app.register_blueprint(kew_bp, url_prefix="/api/kew")
    return app.test_client()


def _zip_bytes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("dev1/a.txt", "x")
    return buf.getvalue()


def _mba_zip_bytes():
    openpyxl = pytest.importorskip("openpyxl")
    xb = io.BytesIO()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["stt", "name", "file", "img", "imgend", "type", "pdm"])
    ws.append([1, "MBA T1", "S0001", 1, 5, "MBA", 1600])
    wb.save(xb)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hien_truong.xlsx", xb.getvalue())
        z.writestr("MBA T1/a.png", b"\x89PNG\r\n\x1a\n")
    return buf.getvalue()


WORD_EPS = [
    ("generate-word-report", "build_word_report_from_zip", "kew_word_", "BaoCao_KEW.docx"),
    ("generate-chapter4", "build_chapter4_from_zip", "kew_chap4_", "Chương 4.docx"),
    ("generate-chapter5", "build_chapter5_from_zip", "kew_chap5_", "Chương 5.docx"),
    ("generate-table6", "generate_table6_from_zip", "kew_table6_", "Bang_TongHop_Table6.docx"),
]


def _install_word_fake(monkeypatch, fn_name, rec):
    import modules.report.gen_word as gw

    def fake(zip_bytes, out_path, *a, **k):
        rec.append(out_path)
        Path(out_path).write_bytes(b"PK-fake")
        return None, []
    monkeypatch.setattr(gw, fn_name, fake)


def _install_mba_fake(monkeypatch, rec):
    import modules.report.gen_excel_mba as gm

    def fake(devices, out_path, template_path):
        rec.append(out_path)
        Path(out_path).write_bytes(b"PK-fake")
    monkeypatch.setattr(gm, "generate_mba_excel_from_devices", fake)


def _filename_from(resp):
    cd = resp.headers["Content-Disposition"]
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd)
    if m:
        return urllib.parse.unquote(m.group(1))
    return re.search(r'filename="?([^";]+)"?', cd).group(1)


def _post(client, ep, filename):
    zb = _mba_zip_bytes() if ep == "generate-excel-mba" else _zip_bytes()
    data = {"zip": (io.BytesIO(zb), "in.zip")}
    if filename is not None:
        data["filename"] = filename
    return client.post(f"/api/kew/{ep}", data=data, content_type="multipart/form-data")


@pytest.mark.parametrize("evil", ["../../evil", "..\\..\\evil"])
@pytest.mark.parametrize("ep, fn, prefix, default", WORD_EPS)
def test_tc1_3_word_endpoints_confined(client, monkeypatch, ep, fn, prefix, default, evil):
    rec = []
    _install_word_fake(monkeypatch, fn, rec)
    resp = _post(client, ep, evil)
    assert resp.status_code == 200, resp.data
    assert len(rec) == 1
    p = Path(rec[0])
    assert p.parent.name.startswith(prefix)
    assert p.name == "evil.docx"
    import tempfile
    assert p.parent.parent.resolve() == Path(tempfile.gettempdir()).resolve()
    assert _filename_from(resp) == "evil.docx"


@pytest.mark.parametrize("evil", ["../../evil", "..\\..\\evil"])
def test_tc1_3_mba_confined(client, monkeypatch, evil):
    rec = []
    _install_mba_fake(monkeypatch, rec)
    resp = _post(client, "generate-excel-mba", evil)
    assert resp.status_code == 200, resp.data
    assert len(rec) == 1
    p = Path(rec[0])
    assert p.parent.name.startswith("kew_excel_mba_")
    assert p.name == "evil.xlsm"
    assert _filename_from(resp) == "evil.xlsm"


def test_tc1_3_no_file_escapes(client, monkeypatch, tmp_path):
    """Không file nào xuất hiện ở thư mục cha của thư mục tạm."""
    import tempfile
    rec = []
    _install_word_fake(monkeypatch, "build_word_report_from_zip", rec)
    tmp = Path(tempfile.gettempdir())
    before = {p.name for p in tmp.glob("evil*")}
    resp = _post(client, "generate-word-report", "../../../../evil")
    assert resp.status_code == 200
    assert {p.name for p in tmp.glob("evil*")} == before
    assert not Path(rec[0]).exists()  # thư mục tạm đã được dọn


@pytest.mark.parametrize("ep, fn, prefix, default", WORD_EPS)
def test_tc1_4_vietnamese_and_default(client, monkeypatch, ep, fn, prefix, default):
    rec = []
    _install_word_fake(monkeypatch, fn, rec)
    resp = _post(client, ep, "Chương 4 – Nhà máy")
    assert resp.status_code == 200
    assert _filename_from(resp) == "Chương 4 – Nhà máy.docx"
    assert Path(rec[-1]).name == "Chương 4 – Nhà máy.docx"
    for fname in (None, "", "   "):
        resp = _post(client, ep, fname)
        assert resp.status_code == 200
        assert _filename_from(resp) == default
        assert Path(rec[-1]).name == default


def test_tc1_4_mba_default(client, monkeypatch):
    rec = []
    _install_mba_fake(monkeypatch, rec)
    for fname in (None, ""):
        resp = _post(client, "generate-excel-mba", fname)
        assert resp.status_code == 200
        assert _filename_from(resp) == "BaoCao_MBA.xlsm"


# ---------------- TC1.5 ----------------
@pytest.mark.parametrize("fname, mime, name", [
    ("x.XLSM", "application/vnd.ms-excel.sheet.macroEnabled.12", "x.xlsm"),
    ("x.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "x.xlsx"),
    ("x", "application/vnd.ms-excel.sheet.macroEnabled.12", "x.xlsm"),
])
def test_tc1_5_mba_mimetype(client, monkeypatch, fname, mime, name):
    rec = []
    _install_mba_fake(monkeypatch, rec)
    resp = _post(client, "generate-excel-mba", fname)
    assert resp.status_code == 200
    assert resp.mimetype == mime
    assert _filename_from(resp) == name
