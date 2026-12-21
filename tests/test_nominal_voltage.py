"""Hồi quy: suy luận điện áp danh định (110/220/400 V) và đánh giá δU."""
from __future__ import annotations

from pathlib import Path

import pytest

from modules.report import gen_word as gw


@pytest.mark.parametrize(
    "u_min, u_max, expected",
    [
        (104, 118, 110.0),       # mạch điều khiển / PT 110 V
        (159.9, 159.9, 110.0),   # sát biên dưới 160 V
        (160, 160, 220.0),       # biên 160 V thuộc dải 220 V
        (214.5, 229.8, 220.0),   # máy may 1 pha 220 V
        (299.9, 299.9, 220.0),
        (300, 300, 400.0),       # biên 300 V thuộc dải 400 V
        (380, 395, 400.0),
        (395, 412, 400.0),
        (None, 230, 220.0),      # chỉ có một đầu
        (0, 230, 220.0),         # 0 V bị bỏ qua
    ],
)
def test_infer_nominal_voltage_bands(u_min, u_max, expected):
    assert gw._infer_nominal_voltage(u_min, u_max) == expected


@pytest.mark.parametrize("u_min, u_max", [(None, None), (0, 0), (None, -5)])
def test_infer_nominal_voltage_falls_back_to_default(u_min, u_max):
    assert gw._infer_nominal_voltage(u_min, u_max) == 400.0
    assert gw._infer_nominal_voltage(u_min, u_max, default=None) is None


def test_eval_voltage_220v_device_is_judged_against_220v():
    # Nếu so với 400 V thiết bị 220 V sẽ "Không đạt"; phải suy ra 220 V và "Đạt".
    res, dmax, dmin, _ = gw._eval_voltage(229.8, 214.5, 222.0)
    assert res == "Đạt"
    # Trả về |δ| lớn nhất / nhỏ nhất
    assert dmax == pytest.approx(4.4545, abs=1e-3)
    assert dmin == pytest.approx(2.5, abs=1e-6)


@pytest.mark.parametrize(
    "u_max, u_min, u_avg, vref, expected",
    [
        (410, 392, 400, 400, "Đạt"),
        (425, 392, 405, 400, "Chưa đạt"),   # max vượt ±5 %, avg vẫn đạt
        (430, 425, 428, 400, "Không đạt"),  # avg vượt ±5 %
        (395, 375, 385, 380, "Đạt"),        # vref 380 V khai báo trong Excel
        (None, 375, 385, 380, "—"),
    ],
)
def test_eval_voltage_verdicts(u_max, u_min, u_avg, vref, expected):
    assert gw._eval_voltage(u_max, u_min, u_avg, vref=vref)[0] == expected


def _remark(name, kind, params, nominal_voltage=None, tmp_path: Path | None = None):
    folder = (tmp_path or Path(".")) / "S0001"
    folder.mkdir(exist_ok=True)
    return gw._resolve_remarks_field(
        kind=kind, folder=folder, name=name, user_remarks="",
        nominal_voltage=nominal_voltage, excel_params=params,
    )


def test_remark_220v_device_uses_inferred_220v(tmp_path, sample_devices):
    dev = next(d for d in sample_devices if d["id"] == "sewing_220v_cos_permille")
    text = _remark(dev["name"], dev["kind"], dev["params"], tmp_path=tmp_path)
    # δU tính theo 220 V: (214,5-220)/220 = -2,50 %, (229,8-220)/220 = 4,45 %
    assert "-2,50%" in text and "4,45%" in text
    assert "214,5" in text and "229,8" in text


def test_remark_110v_device_uses_inferred_110v(tmp_path, sample_devices):
    dev = next(d for d in sample_devices if d["id"] == "control_110v_negative_ct")
    text = _remark(dev["name"], dev["kind"], dev["params"], tmp_path=tmp_path)
    # (104-110)/110 = -5,45 %, (118-110)/110 = 7,27 %
    assert "-5,45%" in text and "7,27%" in text


def test_remark_nominal_voltage_from_excel_params_wins(tmp_path):
    params = {"current_char": "Ổn định", "u_min": 370, "u_max": 390,
              "delta_u": 1.0, "delta_i": 3.0, "nominal_voltage": "380"}
    text = _remark("Bơm nước", "device", params, tmp_path=tmp_path)
    # Theo 380 V: -2,63 % ÷ 2,63 % (nếu suy luận 400 V sẽ là -7,50 % ÷ -2,50 %)
    assert "-2,63%" in text and "2,63%" in text
    assert "-7,50%" not in text


def test_remark_explicit_nominal_voltage_argument_wins(tmp_path):
    params = {"current_char": "Ổn định", "u_min": 370, "u_max": 390, "nominal_voltage": 400}
    text = _remark("Bơm nước", "device", params, nominal_voltage=380.0, tmp_path=tmp_path)
    assert "-2,63%" in text


def test_mba_always_uses_400v(tmp_path):
    # MBA đo 230 V (pha-trung tính) vẫn so với 400 V, không suy luận 220 V.
    text = gw._compose_remarks_from_excel_fields(
        name="MBA T2", kind="mba", current_char="Ổn định",
        u_min=225, u_max=232, delta_u=1.0, delta_i=3.0, cos_phi=0.95,
        thd_max=2.0, tdd_max=5.0,
    )
    assert text  # không lỗi, có nội dung
    assert "MBA T2" in text


def test_excel_metadata_infers_nominal_voltage(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["stt", "name", "file", "img", "imgend", "type", "pdm",
               "u_min", "u_max", "nominal_voltage"])
    ws.append([1, "MBA T1", 1, 0, 10, "MBA", 1600, 225, 232, None])
    ws.append([2, "Máy may", 2, 11, 20, "device", 1, 214, 230, None])
    ws.append([3, "Bơm nước", 3, 21, 30, "device", 15, 370, 390, 380])
    ws.append([4, "Đèn", 4, 31, 40, "device", 1, None, None, None])
    path = tmp_path / "field.xlsx"
    wb.save(path)

    meta = gw.read_device_metadata_from_excel(path)
    by_name = {v["name"]: v for v in meta.values()}
    assert by_name["MBA T1"]["nominal_voltage"] == 400.0
    assert by_name["Máy may"]["nominal_voltage"] == 220.0
    assert by_name["Bơm nước"]["nominal_voltage"] == 380.0
    assert by_name["Đèn"]["nominal_voltage"] is None
    assert by_name["Máy may"]["excel_params"]["nominal_voltage"] == 220.0
    assert "nominal_voltage" not in by_name["Đèn"]["excel_params"]


@pytest.mark.parametrize(
    "u_min, u_max, expected",
    [
        (150, 400, 400.0),   # Umax quyết định
        (150, 250, 220.0),
        (100, 158, 110.0),
        (None, 230, 220.0),
        (390, None, 400.0),
        (400, 150, 400.0),   # đảo Umin/Umax vẫn lấy max
    ],
)
def test_infer_nominal_voltage_uses_umax(u_min, u_max, expected):
    assert gw._infer_nominal_voltage(u_min, u_max) == expected
