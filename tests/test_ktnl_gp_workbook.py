# -*- coding: utf-8 -*-
"""File Excel nhập số liệu giải pháp: dựng file, API, vòng tính bằng LibreOffice."""
from __future__ import annotations

import io
import json
import shutil
import subprocess

import openpyxl
import pytest

from modules.ktnl import catalog, gp_workbook
from modules.ktnl.loader_gp import ERR_NOT_COMPUTED, load_gp
from tests.test_ktnl_gp_layouts import make_client

IDS = ["khi-nen-01---khac-phuc-ro-ri-khi-nen", "md-09---thay-gia-nhiet-dien-tro---dien-tu",
       "khi-nen-06---phan-chia-ap-suat-mnk"]
SOFFICE = shutil.which("soffice") or shutil.which("libreoffice")


def fill(path, out):
    """Điền số ví dụ (ghi trong _PLT) vào mọi ô vàng bắt buộc."""
    wb = openpyxl.load_workbook(path)
    plt = wb["_PLT"]
    for r in range(3, plt.max_row + 1):
        kind, static, example = (plt.cell(r, c).value for c in (1, 4, 6))
        if kind in ("nhap", "info"):
            sheet, coord = static.rsplit("!", 1)
            wb[sheet][coord] = example
    wb.save(out)


def recalc(path, outdir):
    subprocess.run([SOFFICE, "--headless", "--convert-to", "xlsx", "--outdir", str(outdir),
                    str(path)], check=True, capture_output=True, timeout=180)
    return str(outdir / path.name)


def test_sheet_order_and_hidden_plt(tmp_path):
    p = gp_workbook.build_workbook(IDS, str(tmp_path / "a.xlsx"), company="=1+1 Giả")
    wb = openpyxl.load_workbook(p)
    names = wb.sheetnames
    assert names[:4] == ["Hướng dẫn", "Thong tin chung", "Tong hop", "1 - GP noi vi"]
    assert [n.split(" - ")[0] for n in names[4:-1]] == ["2", "3", "4"]
    assert names[-1] == "_PLT" and wb["_PLT"].sheet_state == "hidden"
    assert wb.active.title == "Thong tin chung"
    assert [ws.title for ws in wb if ws.sheet_view.tabSelected] == ["Thong tin chung"]
    a1 = wb["Thong tin chung"]["A1"]
    assert a1.data_type == "s" and a1.value == "1+1 Giả"


def test_every_library_entry(tmp_path):
    ids = [e["id"] for e in catalog.load_catalog()["solutions"]]
    p = gp_workbook.build_workbook(ids, str(tmp_path / "all.xlsx"))
    names = openpyxl.load_workbook(p, read_only=True).sheetnames
    assert len(names) == len(ids) + 5
    assert all(len(n) <= 31 for n in names)
    assert len({n.lower() for n in names}) == len(names)


def test_unsaved_file_warns_per_solution(tmp_path):
    p = gp_workbook.build_workbook(IDS, str(tmp_path / "a.xlsx"))
    data = load_gp(p)
    assert data.plt and data.warnings[0] == ERR_NOT_COMPUTED
    for no in range(1, 5):
        assert len([w for w in data.warnings if w.startswith(f"Giải pháp {no} ")]) == 1
    assert not any("cột nhiên liệu" in w for w in data.warnings)


def test_api(tmp_path):
    client = make_client()
    res = client.post("/api/ktnl/gp-workbook", json={"ids": IDS[:1], "company": "Giả"})
    assert res.status_code == 200
    assert "_PLT" in openpyxl.load_workbook(io.BytesIO(res.data), read_only=True).sheetnames
    for bad in (["x"], {"ids": "x"}, {"ids": [1]}, {"ids": ["la"]}, {"ids": IDS * 41},
                {"ids": [], "company": 5}):
        res = client.post("/api/ktnl/gp-workbook", data=json.dumps(bad),
                          content_type="application/json")
        assert res.status_code == 400 and res.get_json()["error"], bad


@pytest.mark.skipif(SOFFICE is None, reason="không có LibreOffice")
def test_round_trip(tmp_path):
    p = gp_workbook.build_workbook(IDS, str(tmp_path / "a.xlsx"))
    fill(p, tmp_path / "filled.xlsx")
    out = tmp_path / "out"
    out.mkdir()
    path = recalc(tmp_path / "filled.xlsx", out)
    data = load_gp(path, strict=True)
    assert data.warnings == []
    assert [s.entry_id for s in data.solutions] == [None, *IDS]
    values = openpyxl.load_workbook(path, data_only=True)
    ws = values["Tong hop"]
    for i, s in enumerate(data.solutions):
        assert s.sheet and s.blocks
        assert s.invest == pytest.approx(ws.cell(5 + i, 9).value)
        assert s.save_cost == pytest.approx(ws.cell(5 + i, 10).value)
    assert not [c.value for w in values for r in w.iter_rows() for c in r
                if c.value in ("#REF!", "#NAME?")]


@pytest.mark.skipif(SOFFICE is None, reason="không có LibreOffice")
def test_blank_input_is_not_zero(tmp_path):
    p = gp_workbook.build_workbook(IDS[1:2], str(tmp_path / "a.xlsx"))
    fill(p, tmp_path / "filled.xlsx")
    wb = openpyxl.load_workbook(tmp_path / "filled.xlsx")
    sheet = next(n for n in wb.sheetnames if n.startswith("2 - "))
    wb[sheet]["E19"] = None                       # đơn giá thiết bị còn trống
    wb.save(tmp_path / "blank.xlsx")
    out = tmp_path / "out"
    out.mkdir()
    s = load_gp(recalc(tmp_path / "blank.xlsx", out)).solutions[1]
    assert s.invest is None and s.payback_months is None
    assert s.save_cost is not None
