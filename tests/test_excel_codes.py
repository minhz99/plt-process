"""Hồi quy: mã/STT/chỉ số ảnh đọc từ Excel dạng ``447.0`` (pandas/Excel ép float)."""
from __future__ import annotations

import pytest

from modules.kew import organize_field_zip as ofz
from modules.report import gen_word as gw


@pytest.mark.parametrize(
    "raw, expected",
    [
        (447, "S0447"),
        (447.0, "S0447"),
        ("447", "S0447"),
        ("447.0", "S0447"),
        ("447.00", "S0447"),
        ("S0447", "S0447"),
        ("S1519.0", "S1519"),
        ("s 12", "S0012"),
        (1519.0, "S1519"),
        (447.5, None),          # số lẻ không phải mã
        (None, None),
        ("", None),
        (float("nan"), None),
    ],
)
def test_file_code_to_s_name(raw, expected):
    assert ofz.file_code_to_s_name(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [(12, 12), (12.0, 12), ("12.0", 12), ("012", 12), (12.5, None), ("", None), (None, None)],
)
def test_to_int_img(raw, expected):
    assert ofz._to_int_img(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        (3, 3),
        (3.0, 3),
        ("3", 3),
        ("3.0", 3),     # trước đây trả 30
        ("12.00", 12),
        ("STT 3", 3),
        ("", None),
        (None, None),
        (float("nan"), None),
    ],
)
def test_excel_stt(raw, expected):
    assert gw._excel_stt(raw) == expected


def _write_xlsx(path, header, rows):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    wb.save(path)


HEADER = ["stt", "name", "file", "img", "imgend", "type", "pdm"]


def test_read_plans_accepts_dot_zero_codes_and_skips_blank_rows(tmp_path):
    path = tmp_path / "plan.xlsx"
    _write_xlsx(path, HEADER, [
        [1.0, "Máy nén khí 1", 447.0, 12.0, 20.0, "device", 37],
        [2, "MBA T1", "S1519.0", "21.0", "30", "MBA", 1600],
        [None, None, None, None, None, None, None],   # dòng trống: bỏ qua, không cảnh báo
    ])
    plans, warnings = ofz.read_plans_from_excel(str(path))
    assert warnings == []
    assert [(p.s_key, p.img_start, p.img_end) for p in plans] == [
        ("S0447", 12, 20),
        ("S1519", 21, 30),
    ]


def test_read_device_metadata_stt_with_dot_zero(tmp_path):
    path = tmp_path / "meta.xlsx"
    _write_xlsx(path, HEADER + ["cos_phi"], [
        ["1.0", "S0447 - Máy nén khí 1", 447.0, 12, 20, "device", 37, 0.85],
        [2.0, "MBA T1", "S1519.0", 21, 30, "MBA", 1600, 960],
        ["3.0", "Bơm nước", 3, 31, 40, "4", 15, None],
    ])
    meta = gw.read_device_metadata_from_excel(path)
    by_name = {v["name"]: v for v in meta.values()}
    assert set(by_name) == {"Máy nén khí 1", "MBA T1", "Bơm nước"}  # bỏ tiền tố Sxxxx
    assert by_name["Máy nén khí 1"]["stt"] == 1
    assert by_name["MBA T1"]["stt"] == 2
    assert by_name["Bơm nước"]["stt"] == 3
    assert by_name["MBA T1"]["kind"] == "mba"
    assert by_name["Bơm nước"]["kind"] == "device4"
    assert gw._parse_pf_field(by_name["MBA T1"]["excel_params"]["cos_phi"]) == pytest.approx(0.96)
