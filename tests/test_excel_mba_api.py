"""Endpoint generate-excel-mba: 400 khi không có MBA / sai đuôi (TC6-TC9, TC11)."""
from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")

from flask import Flask

from modules.kew.kew_api import kew_bp

MSG = ("Không có thiết bị MBA nào trong file ZIP (cần ít nhất một thiết bị có cột "
       "type = MBA trong file Excel hiện trường).")
HDR = ["stt", "name", "file", "img", "imgend", "type", "pdm"]


def _zip(rows=None, folders=(), hdr=HDR, extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        if rows is not None:
            xb = io.BytesIO()
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.append(hdr)
            for r in rows:
                ws.append(r)
            wb.save(xb)
            z.writestr("hien_truong.xlsx", xb.getvalue())
        for f in folders:
            z.writestr(f"{f}/a.png", b"\x89PNG\r\n\x1a\n")
        for n in extra or []:
            z.writestr(n, "x")
    return buf.getvalue()


@pytest.fixture()
def client():
    app = Flask(__name__)
    app.register_blueprint(kew_bp, url_prefix="/api/kew")
    return app.test_client()


@pytest.fixture()
def gen_calls(monkeypatch):
    import modules.report.gen_excel_mba as gm
    calls = []

    def fake(devices, out_path, template_path):
        calls.append(devices)
        Path(out_path).write_bytes(b"PK-fake")
    monkeypatch.setattr(gm, "generate_mba_excel_from_devices", fake)
    return calls


@pytest.fixture()
def made_dirs(monkeypatch):
    import modules.kew.kew_api as ka
    real = ka.tempfile.mkdtemp
    made = []

    def wrap(*a, **k):
        d = real(*a, **k)
        made.append(d)
        return d
    monkeypatch.setattr(ka.tempfile, "mkdtemp", wrap)
    return made


def _post(client, data, name="in.zip"):
    return client.post("/api/kew/generate-excel-mba",
                       data={"zip": (io.BytesIO(data), name)},
                       content_type="multipart/form-data")


def test_tc6_tc8_no_mba_rejected_and_tmp_cleaned(client, gen_calls, made_dirs):
    z = _zip([[1, "Máy nén", "S0001", 1, 5, "device", None]], ["Máy nén"])
    r = _post(client, z)
    assert r.status_code == 400
    assert r.get_json()["error"] == MSG
    assert gen_calls == []
    assert made_dirs and all("kew_excel_mba_" in d for d in made_dirs)
    assert not any(os.path.exists(d) for d in made_dirs)


def test_tc7_only_excel_no_device_dirs(client, gen_calls):
    r = _post(client, _zip([[1, "MBA T1", "S0001", 1, 5, "MBA", 1600]]))
    assert r.status_code == 400
    assert r.get_json()["error"] == MSG
    assert gen_calls == []


def test_tc7_only_loose_file(client, gen_calls):
    r = _post(client, _zip(extra=["loose.txt"]))
    assert r.status_code == 400
    assert r.get_json()["error"] == MSG
    assert gen_calls == []


def test_tc9_non_zip_name_rejected(client, gen_calls):
    r = _post(client, b"whatever", name="x.txt")
    assert r.status_code == 400
    assert r.get_json()["error"] == "Chỉ chấp nhận file .zip hoặc .rar."


def test_tc9_uppercase_zip_accepted(client, gen_calls):
    z = _zip([[1, "MBA T1", "S0001", 1, 5, "MBA", 1600]], ["MBA T1"])
    r = _post(client, z, name="x.ZIP")
    assert r.status_code == 200
    assert len(gen_calls) == 1


def test_mba_present_passes_all_devices(client, gen_calls):
    z = _zip([[1, "MBA T1", "S0001", 1, 5, "MBA", 1600],
              [2, "Bơm", "S0002", 6, 9, "device", None]], ["MBA T1", "Bơm"])
    r = _post(client, z)
    assert r.status_code == 200
    assert len(gen_calls[0]) == 2


def test_tc11_missing_type_column_400(client, gen_calls):
    hdr = ["stt", "name", "file", "img", "imgend", "pdm"]
    z = _zip([[1, "MBA T1", "S0001", 1, 5, 1600]], ["MBA T1"], hdr=hdr)
    r = _post(client, z)
    assert r.status_code == 400
    assert r.get_json()["error"] != MSG
    assert gen_calls == []
