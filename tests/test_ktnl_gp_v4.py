# -*- coding: utf-8 -*-
"""Nghiệm thu vòng 4: đơn vị nhiên liệu, bảng đầu tư GP34, chi phí O&M trong lời văn Word."""
from __future__ import annotations

import subprocess

import openpyxl
import pytest

from modules.ktnl import gp_workbook, loader_gp
from tests.test_ktnl_gp_calc import INFO, SOFFICE, TPL, _json, _key

TT = "'Thong tin chung'!"


@pytest.fixture(scope="module")
def calc():
    return _json("gp_calc.json")


@pytest.fixture(scope="module")
def specs(calc):
    return {c["sheet"]: c for c in calc["solutions"].values()}


@pytest.fixture(scope="module")
def entries(calc):
    by_id = {e["id"]: e for e in _json("gp_catalog.json")["solutions"]}
    return {c["sheet"]: by_id[sid] for sid, c in calc["solutions"].items()}


@pytest.fixture(scope="module")
def book():
    return openpyxl.load_workbook(TPL / "gp_calc.xlsx")


@pytest.mark.parametrize("sheet, coord, formula", [
    ("GP31", "D11", f"={TT}D35/1000"), ("GP32", "D11", f"={TT}D35/1000"),
    ("GP33", "D7", f"={TT}D34/1000"), ("GP33", "D9", f"={TT}D15"),
    ("GP33", "D13", f"=D12*{TT}D91"), ("GP33", "D14", f"=D12*{TT}D72"),
    ("GP34", "D16", "=F35"),
])
def test_v1_v3_formulas(book, sheet, coord, formula):
    assert book[sheet][coord].value == formula


def test_v2_price_row_is_the_coal_grade(book):
    assert book[INFO]["B15"].value == book[INFO]["B34"].value == "Than cám loại 3, 4"
    assert "than" in book["GP33"]["B7"].value and "cốc" not in book["GP33"]["B7"].value


def test_v3_invest_is_not_an_input(specs, entries):
    assert "D16" not in specs["GP34"]["inputs"]
    params = [p for g in entries["GP34"]["groups"] for p in g["params"]]
    invest = [p for p in params if p["label"] == "Tổng đầu tư"]
    assert [(p["input"], p["default"]) for p in invest] == [(False, None)]
    assert entries["GP34"]["n_inputs"] == sum(1 for p in params if p["input"])


def test_v4_salvage_row(book):
    assert book["GP59"]["B31"].value == "Giá trị thu hồi khi kết thúc dự án"
    assert book["GP59"]["C31"].value == "triệu VNĐ"
    assert book["GP59"]["D31"].value == 0


def _eco_solution(label, value=7.0, kind="eco"):
    row = loader_gp.Row(cells=[loader_gp.Cellv(1), loader_gp.Cellv(label),
                               loader_gp.Cellv("triệu VNĐ/năm"), loader_gp.Cellv(value)])
    return loader_gp.Solution(index=1, blocks=[loader_gp.Block(kind=kind, rows=[row])])


@pytest.mark.parametrize("label", [
    "Chi phí sửa chữa, bảo dưỡng mỗi năm", "Chi phí thay thế, bảo dưỡng hàng năm",
    "Chi phí thay thế mỗi năm", "Chi phí nâng cấp, sửa đổi, bổ sung mô hình tính",
])
def test_v5_om_labels(label):
    assert loader_gp._eco_params(_eco_solution(label)) == {"om": 7.0}


@pytest.mark.parametrize("label", ["Chi phí thay thế thiết bị", "Chi phí nâng cấp hệ thống"])
def test_v5_capex_table_is_not_read(label):
    assert loader_gp._eco_params(_eco_solution(label, kind="capex")) == {}


def test_v6_plant_scale_examples(calc):
    got = {c: calc["info"][c][1] for c in ("D30", "D34", "D35", "D36")}
    assert got == {"D30": 500_000, "D34": 10_000_000, "D35": 10_000_000, "D36": 2_000_000}
    assert calc["solutions"]["nhiet-02---xplate---than---xi-mang"]["inputs"]["D11"][2] == 0.5


def test_v7_gp78_reference_losses_in_solution_group(book, specs, entries):
    sol = loader_gp.Solution(index=1)
    loader_gp._read_solution_sheet(book, None, "GP78", sol)
    group, where = None, {}
    for row in sol.block("tech").rows:
        if row.is_group:
            group = row.text(1)
        else:
            where[row.text(1)] = group
    ref = [k for k in where if "phương án so sánh" in k]
    assert len(ref) == 2 and {where[k] for k in ref} == {"Thông tin giải pháp"}
    assert where["Số máy biến áp được thay"] == "Thông tin hiện trạng"
    groups = {p["label"]: g["label"] for g in entries["GP78"]["groups"] for p in g["params"]}
    assert {groups[k] for k in ref} == {"Thông tin giải pháp"}
    ws, inputs = book["GP78"], specs["GP78"]["inputs"]
    for coord, (label, _kind, _example) in inputs.items():
        if coord in ("D10", "D12", "D13"):
            assert ws["B" + coord[1:]].value == label
    assert [inputs[c][2] for c in ("D10", "D12", "D13")] == [60, 980, 10500]


# ═════════════ Tính bằng LibreOffice trên file người dùng tải về ═════════════

@pytest.fixture(scope="module")
def built(tmp_path_factory, calc):
    """File 96 giải pháp đã điền ví dụ và tính lại: (đường dẫn, workbook chỉ có giá trị)."""
    if SOFFICE is None:
        pytest.skip("không có LibreOffice")
    tmp = tmp_path_factory.mktemp("v4")
    path = gp_workbook.build_workbook(list(calc["solutions"]), str(tmp / "all.xlsx"))
    wb = openpyxl.load_workbook(path)
    plt = wb["_PLT"]
    for r in range(3, plt.max_row + 1):
        kind, where, example = (plt.cell(r, c).value for c in (1, 4, 6))
        if kind in ("nhap", "info"):
            sheet, coord = where.rsplit("!", 1)
            wb[sheet][coord] = example
    filled = tmp / "filled.xlsx"
    wb.save(filled)
    subprocess.run([SOFFICE, f"-env:UserInstallation={(tmp / 'profile').as_uri()}",
                    "--headless", "--convert-to", "xlsx", "--outdir", str(tmp / "out"),
                    str(filled)], check=True, capture_output=True, timeout=240)
    return str(tmp / "out" / "filled.xlsx")


def _cell_of(solution, needle):
    return next(r.cells[-1].value for r in solution.block("eco").rows
                if needle in r.text(1).lower())


def test_word_finance_matches_sheet_for_all(built):
    sols = [s for s in loader_gp.load_gp(built).solutions if not s.noi_vi]
    assert len(sols) == 96
    bad = []
    for s in sols:
        npv, irr = _cell_of(s, "hiện tại thuần"), _cell_of(s, "nội tại")
        f = s.finance
        if f is None or f.npv != pytest.approx(npv, rel=1e-3, abs=0.05):
            bad.append((s.name, "NPV", npv, f and f.npv))
        elif isinstance(irr, (int, float)) and (
                f.irr is None or f.irr * 100 != pytest.approx(irr, abs=0.1)):
            bad.append((s.name, "IRR", irr, f.irr))
    assert not bad, bad


# nhiên liệu -> (ô giá, ô TOE, ô CO2, số đơn vị nhập trên một đơn vị của hệ số)
FUELS = {"LPG": ("D10", "D86", "D67", 1000), "DO": ("D11", "D87", "D68", None),
         "cốc": ("D13", "D89", "D70", 1000), "cám34": ("D15", "D91", "D72", 1000),
         "cám56": ("D16", "D92", "D73", 1000), "khí": ("D17", "D93", "D74", 1000)}
FUEL_OF = {"khí": (30, 34, 35), "cám56": (31, 32, 37, 38, 73, 74), "cám34": (33,),
           "LPG": (40,), "DO": (57, 59, 65, 67, 70, 82, 84, 95)}
MIXED_FUEL = (36, 60, 75, 85)          # trộn điện hoặc hai nhiên liệu: kiểm riêng bên dưới


def _factors(tt, name):
    price, toe, co2, per = FUELS[name]
    per = per or 1e6 / tt["D105"].value                 # lít dầu DO trên một tấn
    return tt[price].value, tt[toe].value / per, tt[co2].value / per


def test_v8_every_fuel_solution_is_checked(specs):
    listed = [n for v in FUEL_OF.values() for n in v] + list(MIXED_FUEL)
    assert sorted(f"GP{n}" for n in listed) == sorted(
        s for s, c in specs.items() if "fuel" in c["keys"])


@pytest.fixture(scope="module")
def values(built, calc):
    """Sheet đã tính theo tên gốc GPnn."""
    wb = openpyxl.load_workbook(built, data_only=True)
    plain = openpyxl.load_workbook(built)
    plt = plain["_PLT"]
    names = {}
    for r in range(3, plt.max_row + 1):
        where = str(plt.cell(r, 4).value or "")
        sid = plt.cell(r, 2).value
        if sid in calc["solutions"] and "!" in where:
            names[calc["solutions"][sid]["sheet"]] = where.rsplit("!", 1)[0]
    out = {sheet: wb[name] for sheet, name in names.items()}
    out[INFO] = wb[INFO]
    return out


@pytest.mark.parametrize("fuel, n", [(f, n) for f, v in FUEL_OF.items() for n in v])
def test_v8_fuel_factors_and_price(values, specs, fuel, n):
    sheet, tt = f"GP{n}", values[INFO]
    keys = specs[sheet]["keys"]
    qty = _key(values, specs, sheet, "fuel") * (1000 if keys["fuel_unit"].startswith("tấn") else 1)
    kwh = _key(values, specs, sheet, "elec") if "elec" in keys else 0.0
    price, toe, co2 = _factors(tt, fuel)
    assert qty > 0
    assert _key(values, specs, sheet, "toe") == pytest.approx(
        qty * toe + kwh * tt["D85"].value, rel=1e-6)
    assert _key(values, specs, sheet, "co2") == pytest.approx(
        qty * co2 + kwh / 1000 * tt["D66"].value, rel=1e-6)
    assert _key(values, specs, sheet, "cost") == pytest.approx(
        (qty * price + kwh * tt["D9"].value) / 1e6, rel=1e-6)


def test_v8_mixed_fuel_solutions(values, specs):
    tt = values[INFO]
    price, toe, co2 = _factors(tt, "DO")
    litres, kwh = _key(values, specs, "GP36", "fuel"), values["GP36"]["D23"].value
    assert _key(values, specs, "GP36", "toe") == pytest.approx(
        litres * toe - kwh * tt["D85"].value, rel=1e-6)
    assert _key(values, specs, "GP36", "cost") == pytest.approx(
        (litres * price - kwh * tt["D9"].value) / 1e6, rel=1e-6)
    coal, gas = _factors(tt, "cám56"), _factors(tt, "khí")
    kg, m3 = values["GP60"]["D17"].value, values["GP60"]["D18"].value
    for i, name in ((0, "cost"), (1, "toe"), (2, "co2")):
        got = _key(values, specs, "GP60", name) * (1e6 if name == "cost" else 1)
        assert got == pytest.approx(kg * coal[i] + m3 * gas[i], rel=1e-6), name
    litres, kwh = _key(values, specs, "GP85", "fuel"), _key(values, specs, "GP85", "elec")
    assert litres > 0 > kwh
    assert _key(values, specs, "GP85", "toe") == pytest.approx(
        litres * toe + kwh * tt["D85"].value, rel=1e-6)
    assert _key(values, specs, "GP85", "co2") == pytest.approx(
        litres * co2 + kwh / 1000 * tt["D66"].value, rel=1e-6)
    off_peak = values["GP85"][next(c for c, v in specs["GP85"]["inputs"].items()
                                   if v[0] == "Giá điện giờ thấp điểm")].value
    assert _key(values, specs, "GP85", "cost") == pytest.approx(
        (litres * price + kwh * off_peak) / 1e6, rel=1e-6)
    biomass = values["GP75"]
    assert _key(values, specs, "GP75", "cost") == pytest.approx(
        (biomass["D9"].value * coal[0] - biomass["D18"].value * biomass["D14"].value
         - biomass["D15"].value * tt["D9"].value) / 1e6, rel=1e-6)
