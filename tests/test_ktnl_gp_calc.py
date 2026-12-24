# -*- coding: utf-8 -*-
"""Nghiệm thu bảng tính giải pháp (gp_calc.xlsx + gp_calc.json + gp_catalog.json).

Phần cấu trúc chạy được không cần LibreOffice; phần số tính lại bằng LibreOffice
(tự skip khi máy không có soffice).
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path

import openpyxl
import pytest
from openpyxl.utils import column_index_from_string, get_column_letter

from modules.ktnl import finance, loader_gp

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT / "static" / "ktnl-template"
SOFFICE = shutil.which("soffice") or shutil.which("libreoffice")

TOE_E = 0.0001543          # TOE/kWh
CO2_E = 0.6187             # tấn CO2/MWh
INFO = "Thong tin chung"
SHEETS = [f"GP{i:02d}" for i in range(1, 97)]
OLD_SHEETS = SHEETS[:67]          # mã băm chỉ tính trên GP01-GP67

# mã băm tính từ bản trước khi sửa: nhãn bảng kinh tế (bỏ chữ 'cám' thêm ở GP37), keys trừ GP52/53
ECO_LABELS_SHA = "828c5682887a9c22f9be45d2a0bfe20fc24d202d3a18c2f764626a7ef5a0a3c0"
KEYS_SHA = "bc0f73a7b75afe11d870f1896acae7180c53be6dc906a8e41d47ba5d6fadff98"

# ô 'nhap' được phép không có công thức nào dùng
UNUSED_OK = {
    "GP29": {"D11", "D17", "D18"}, "GP31": {"D9"}, "GP32": {"D7", "D9"},
    "GP46": {"D20", "D22", "D26", "D28", "D32", "D34"}, "GP52": {"D12"},
    "GP55": {"D7", "D9"}, "GP58": {"D7"}, "GP59": {"D7", "D10"}, "GP60": {"D7"},
    "GP65": {"D10"}, "GP56": {"D40"},
    # chỉ mô tả thiết bị, không công thức nào dùng
    "GP02": {"D11"},        # chỉ mô tả thiết bị (công suất định mức máy nén)
    "GP23": {"D11"},        # chỉ mô tả thiết bị (công suất định mức bơm)
    "GP35": {"D13"},        # chỉ mô tả thiết bị (hiệu suất lò)
}

# ô điện tiêu thụ hiện tại (kWh/năm) để so với điện tiết kiệm
BASELINE = {
    "GP01": "D15", "GP02": "D18", "GP03": "D14", "GP04": "D17", "GP05": "D19", "GP07": "D19",
    "GP08": "D21", "GP09": "D21", "GP10": "D11", "GP11": "D12", "GP12": "D26+D27",
    "GP13": "D16", "GP15": "D12", "GP16": "D13", "GP17": "D15", "GP18": "D14",
    "GP19": "D15", "GP20": "D13", "GP21": "D13", "GP22": "D18", "GP23": "D15",
    "GP24": "D15", "GP25": "D13", "GP26": "D13", "GP27": "D13", "GP28": "D14",
    "GP29": "D15", "GP41": "D15", "GP42": "D16", "GP44": "D12", "GP45": "D15",
    "GP48": "D14", "GP50": "D7", "GP51": "D17", "GP52": "D18", "GP53": "D18",
    "GP54": "D17", "GP55": "D11", "GP61": "D12", "GP62": "D15", "GP63": "D15",
    "GP64": "D12",
    "GP80": "D9",
}

# điện âm (tăng thêm) hoặc trộn điện với nhiên liệu: kiểm riêng ở test_ktnl_gp_v3.py (GP95: v12)
MIXED = ("GP69", "GP70", "GP75", "GP82", "GP84", "GP85", "GP95")


def _json(name: str):
    with open(TPL / name, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def calc():
    return _json("gp_calc.json")


@pytest.fixture(scope="module")
def specs(calc):
    return {c["sheet"]: c for c in calc["solutions"].values()}


@pytest.fixture(scope="module")
def book():
    return openpyxl.load_workbook(TPL / "gp_calc.xlsx")


@pytest.fixture(scope="module")
def catalog_data():
    cat = _json("gp_catalog.json")
    ids = {c["sheet"]: sid for sid, c in _json("gp_calc.json")["solutions"].items()}
    by_id = {e["id"]: e for e in cat["solutions"]}
    return {sheet: by_id[sid] for sheet, sid in ids.items()}, cat["solutions"]


# ══════════════════════ Hàm kiểm (dùng cả cho ca bắt buộc fail) ══════════════════════

_REF = re.compile(r"(?<![A-Za-z_!'])\$?([A-Z]{1,2})\$?(\d+)(?::\$?([A-Z]{1,2})\$?(\d+))?(?![\d(])")
_OTHER_SHEET = re.compile(r"'[^']+'!\$?[A-Z]+\$?\d+(?::\$?[A-Z]+\$?\d+)?")


def used_cells(ws) -> set:
    used = set()
    for row in ws.iter_rows():
        for cell in row:
            if not (isinstance(cell.value, str) and cell.value.startswith("=")):
                continue
            for a, b, c, d in _REF.findall(_OTHER_SHEET.sub("", cell.value)):
                for r in range(int(b), int(d or b) + 1):
                    for k in range(column_index_from_string(a),
                                   column_index_from_string(c or a) + 1):
                        used.add(f"{get_column_letter(k)}{r}")
    return used


def unused_inputs(wb, specs) -> list:
    bad = []
    for sheet, spec in specs.items():
        used = used_cells(wb[sheet])
        bad += [(sheet, coord) for coord, v in spec["inputs"].items()
                if v[1] == "nhap" and coord not in used
                and coord not in UNUSED_OK.get(sheet, set())]
    return bad


def harmonic_key_errors(specs) -> list:
    """GP52/53: TOE, CO2 phải lấy cột tổng các vị trí."""
    want = {"GP52": ("G28", "G29"), "GP53": ("F28", "F29")}
    return [s for s, (toe, co2) in want.items()
            if (specs[s]["keys"]["toe"], specs[s]["keys"]["co2"]) != (toe, co2)]


def inverter_errors(wb) -> list:
    """Công suất máy lắp biến tần phải CHIA hiệu suất biến tần."""
    return [s for s in ("GP05", "GP07")
            if "/D23%" not in wb[s]["D26"].value or "*D23%" in wb[s]["D26"].value]


def declared_errors(wb, calc) -> list:
    bad = []
    for spec in calc["solutions"].values():
        ws = wb[spec["sheet"]]
        inputs = spec["inputs"]
        coords = list(inputs) + list(spec.get("assume", []))
        for expr in spec["keys"].values():
            coords += re.findall(r"(?<![a-z0-9/])[A-Z]{1,2}\d+", str(expr))
        for coord in coords:
            cell = ws[coord]
            if isinstance(cell, openpyxl.cell.cell.MergedCell):
                bad.append((spec["sheet"], coord, "ô con của vùng gộp"))
        for coord, (_label, kind, example) in inputs.items():
            value = ws[coord].value
            if kind in ("mau", "giu"):
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    bad.append((spec["sheet"], coord, f"{kind} không phải số: {value!r}"))
                elif not math.isclose(value, example, rel_tol=1e-9, abs_tol=1e-9):
                    bad.append((spec["sheet"], coord, f"ví dụ {example} khác ô {value}"))
            elif kind == "nhap":
                if isinstance(value, str) and value.startswith("="):
                    bad.append((spec["sheet"], coord, "ô nhập đang là công thức"))
                if coord in spec.get("assume", []):
                    bad.append((spec["sheet"], coord, "nhap nằm trong assume"))
            else:
                bad.append((spec["sheet"], coord, f"loại lạ {kind}"))
    return bad


# ══════════════════════ TC1..TC3: cấu trúc ══════════════════════

def test_tc1_sheets(book, specs):
    assert [n for n in book.sheetnames if n != INFO] == SHEETS
    assert sorted(specs) == SHEETS


def test_tc1_economic_labels_unchanged(book):
    out = []
    for sheet in OLD_SHEETS:
        sol = loader_gp.Solution(index=1)
        loader_gp._read_solution_sheet(book, None, sheet, sol)
        block = sol.block("eco")
        assert block is not None, sheet
        out.append([sheet, [r.text(1).replace("than cám", "than") for r in block.rows]])
    blob = json.dumps(out, ensure_ascii=False, sort_keys=True).encode("utf-8")
    assert hashlib.sha256(blob).hexdigest() == ECO_LABELS_SHA


def test_tc1_keys_only_harmonic_changed(specs):
    keys = {s: c["keys"] for s, c in specs.items()
            if s in OLD_SHEETS and s not in ("GP52", "GP53")}
    # vòng 9: GP36 thêm khoá điện (bơm nước ngưng) — bỏ đúng khoá đó rồi so mã băm cũ
    keys["GP36"] = dict(keys["GP36"])
    assert keys["GP36"].pop("elec") == "-D23"
    blob = json.dumps(keys, ensure_ascii=False, sort_keys=True).encode("utf-8")
    assert hashlib.sha256(blob).hexdigest() == KEYS_SHA
    assert harmonic_key_errors(specs) == []


def test_tc2_declared_cells(book, calc):
    assert declared_errors(book, calc) == []


def test_tc3_no_orphan_input(book, specs):
    assert unused_inputs(book, specs) == []


def _f(book, sheet, coord) -> str:
    return str(book[sheet][coord].value).replace("'Thong tin chung'!", "TT!")


@pytest.mark.parametrize("sheet, coord, formula", [
    ("GP03", "D23", "=D16*(D20+D13)/(D12+D13)"),
    ("GP13", "K13", "=D14"), ("GP13", "K20", "=D14"),
    ("GP18", "M22", "=SUM(M6:M21)"),
    ("GP24", "D15", "=M13"), ("GP24", "D20", "=Q13"), ("GP24", "D23", "=R13"),
    ("GP24", "P18", "=D17"), ("GP62", "D15", "=M13"), ("GP62", "P18", "=D17"),
    ("GP32", "D16", "=D15*TT!D92"), ("GP32", "D17", "=D15*TT!D73"),
    ("GP37", "D21", "=D20/TT!D54/D13%"), ("GP37", "D33", "=D31/TT!D54/D13%"),
    ("GP37", "D37", "=D34*TT!D92/1000"), ("GP37", "D38", "=D34/1000*TT!D73"),
    ("GP37", "D44", "=TT!D16"), ("GP38", "D8", "=TT!D16"),
    ("GP39", "D29", "=MIN(D26,D27)*D7*D8*D9%"),
    ("GP41", "D19", "=D18*D17*MIN(D14,D7*D8*D9%)"),
    ("GP43", "E8", "=TT!D107"), ("GP43", "E9", "=TT!D106"), ("GP43", "E15", "=0.0225/(E12/1000)"),
    ("GP44", "D19", "=D15/(100+D15)*100"), ("GP45", "D21", "=(D19-D12)/D19*100"),
    ("GP49", "E29", "=50%*SUM(E27:E28)"), ("GP50", "D7", "=TT!D28"),
    ("GP56", "D42", "=D41*D9"),
    ("GP56", "D69", "=HLOOKUP(D64:D64,D73:AB87,8,TRUE)"),
    ("GP56", "D70", "=HLOOKUP(D64:D64,D73:AB87,15,TRUE)"),
    ("GP61", "F16", "=D9"),
    ("GP64", "D12", "=D11*D7/24*D8*D9%"), ("GP64", "D14", "=D13*D7/24*D8*D9%"),
    ("GP64", "D15", "=D16/D12*100"),
    ("GP67", "D25", "=D23*D8*D9%/1000*D24%"), ("GP67", "D29", "=D27/1000*TT!D87"),
    ("GP67", "D30", "=D27/1000*TT!D68"), ("GP67", "D28", "=D27/TT!D105*1000"),
    ("GP02", "D42", "=F38"),
])
def test_structure_formula(book, sheet, coord, formula):
    assert _f(book, sheet, coord) == formula


def test_structure_misc(book):
    assert inverter_errors(book) == []
    assert "($D$12+$D$13)" in _f(book, "GP18", "J14")
    assert book["GP13"]["D28"].value == 1 and book["GP13"]["C12"].value == "động cơ"
    assert book["GP59"]["C27"].value == "VNĐ/lít"
    assert all(book["GP03"][f"{c}{r}"].value is None for c in "GHI" for r in range(9, 19))
    assert book["GP03"]["M10"].value is None
    assert book["GP39"]["W54"].value == 20 and "$D$46/100" in book["GP39"]["C59"].value
    for coord in ("D49", "D50", "D51"):
        assert "INDEX($D$" in book["GP39"][coord].value
    assert [book["GP47"][c].value for c in ("D8", "D9", "D10")] == [1166, 1814, 3348]
    assert [book["GP58"][c].value for c in ("D11", "D12")] == [3348, 1166]
    for r in range(14, 20):
        assert _f(book, "GP43", f"H{r + 14}") == f"=H{r}"
        assert _f(book, "GP43", f"I{r + 14}") == f"=I{r}"


@pytest.mark.parametrize("sheet, coords, kind", [
    ("GP13", [f"H{r}" for r in range(8, 20)], "mau"),
    ("GP16", [f"L{r}" for r in range(6, 21)], "mau"),
    ("GP19", [f"I{r}" for r in range(6, 24)] + ["H29", "I29", "J29", "H31", "H32"], "mau"),
    ("GP26", [f"L{r}" for r in range(6, 21)], "mau"),
    ("GP28", [f"M{r}" for r in range(7, 38)], "mau"),
    ("GP43", [f"{c}{r}" for c in "HI" for r in range(14, 20)] + ["L14"], "mau"),
    ("GP57", [f"L{r}" for r in range(6, 18)], "mau"),
    ("GP64", ["J6"], "mau"),
    ("GP05", ["D17"], "nhap"), ("GP23", ["D13"], "nhap"), ("GP57", ["D13"], "nhap"),
    ("GP64", ["D7"], "nhap"), ("GP35", ["D12", "D14"], "nhap"),
    ("GP51", ["D16"], "nhap"), ("GP51", ["D15", "D21"], "giu"),
    ("GP02", ["D11"], "nhap"), ("GP35", ["D13"], "nhap"),
    ("GP23", ["E28"], "nhap"), ("GP64", ["E22"], "nhap"),
])
def test_structure_declared_kind(specs, sheet, coords, kind):
    inputs = specs[sheet]["inputs"]
    assert {c: inputs.get(c, [None, None])[1] for c in coords} == {c: kind for c in coords}


def test_structure_formula_cells_not_inputs(specs):
    for sheet, coord in (("GP02", "D42"), ("GP37", "D15"), ("GP40", "D17"), ("GP43", "E15"),
                         ("GP45", "D21"), ("GP50", "D7"), ("GP51", "D17")):
        assert coord not in specs[sheet]["inputs"], (sheet, coord)


# ══════════════════════ TC11: danh mục ══════════════════════

def test_tc11_counts(catalog_data):
    _by_sheet, entries = catalog_data
    for e in entries:
        params = [p for g in e["groups"] for p in g["params"]]
        assert e["n_params"] == len(params), e["id"]
        assert e["n_inputs"] == sum(1 for p in params if p["input"]), e["id"]


def _params(entry) -> dict:
    return {p["label"]: p for g in entry["groups"] for p in g["params"]}


def test_tc11_synced_labels(catalog_data):
    by_sheet, _ = catalog_data
    assert not [k for k in _params(by_sheet["GP02"]) if "rò rỉ" in k.lower()]
    p35 = _params(by_sheet["GP35"])
    assert p35["Nhiệt độ nước cấp lò"]["input"] is True
    assert "Hệ số tải trung bình" not in p35
    assert _params(by_sheet["GP13"])["Số động cơ bơm"]["unit"] == "động cơ"


@pytest.mark.parametrize("sheet", ["GP02", "GP35", "GP51"])
def test_tc11_rewritten_blocks_match_sheet(book, catalog_data, sheet):
    labels = {" ".join(str(c.value).split()) for c in book[sheet]["B"] if c.value}
    inputs = [k for k, p in _params(catalog_data[0][sheet]).items() if p["input"]]
    assert not [k for k in inputs if " ".join(k.split()) not in labels]


@pytest.mark.parametrize("sheet, label", [
    ("GP37", "Nhiệt độ hơi bão hòa"), ("GP40", "Nhiệt độ hơi bão hòa"),
    ("GP43", "Hệ số truyền nhiệt của lớp panel"),
    ("GP45", "Tổng % tiết kiệm sau khi thực hiện giải pháp"),
    ("GP50", "Tiêu thụ điện năm cơ sở"), ("GP51", "Điện năng tiêu thụ hiện tại"),
])
def test_tc11_formula_params_not_inputs(catalog_data, sheet, label):
    p = _params(catalog_data[0][sheet])[label]
    assert p["input"] is False and p["default"] is None


# ══════════════════════ TC12: bắt buộc fail ══════════════════════

def test_tc12_detects_reverted_harmonic_key(specs):
    bad = copy.deepcopy(specs)
    bad["GP52"]["keys"]["toe"] = "D28"
    assert harmonic_key_errors(bad) == ["GP52"]


def test_tc12_detects_reverted_inverter_formula():
    wb = openpyxl.load_workbook(TPL / "gp_calc.xlsx")
    wb["GP07"]["D26"] = wb["GP07"]["D26"].value.replace("/D23%", "*D23%")
    assert inverter_errors(wb) == ["GP07"]


def test_tc12_detects_orphan_input(book, specs):
    bad = copy.deepcopy(specs)
    bad["GP23"]["inputs"]["Z99"] = ["Ô mồ côi", "nhap", 1]
    assert unused_inputs(book, bad) == [("GP23", "Z99")]


def test_tc12_detects_formula_in_mau_cell(calc):
    wb = openpyxl.load_workbook(TPL / "gp_calc.xlsx")
    wb["GP57"]["L6"] = "=1+1"
    assert [(s, c) for s, c, _ in declared_errors(wb, calc)] == [("GP57", "L6")]


# ══════════════════════ Tính bằng LibreOffice ══════════════════════

LOAD_ZERO = {("GP24", "J12"): 0, ("GP24", "K12"): 0, ("GP62", "J12"): 0, ("GP62", "K12"): 0,
             ("GP62", "M23"): 0, ("GP62", "N23"): 0, ("GP62", "P23"): 0}
VARIANTS = {
    "base": {},
    "a": {("GP30", "D12"): 15, ("GP35", "D11"): 9, ("GP51", "D9"): 60, ("GP41", "D14"): 1000,
          ("GP05", "D17"): 80, ("GP23", "D13"): 92, ("GP39", "D45"): 1, ("GP56", "D64"): 10,
          ("GP64", "D7"): 12, ("GP61", "D9"): 100, **LOAD_ZERO},
    "b": {("GP30", "D13"): 200, ("GP39", "D45"): 10, ("GP56", "D64"): 16},
    "t20": {("GP30", "D13"): 20}, "t38": {("GP30", "D13"): 38},
    "t500": {("GP30", "D13"): 500}, "t371": {("GP30", "D13"): 371},
    "s1": {("GP30", "D12"): 1}, "s76": {("GP30", "D12"): 7.6},
    "s50": {("GP30", "D12"): 50}, "s305": {("GP30", "D12"): 30.5},
}


@pytest.fixture(scope="module")
def results(tmp_path_factory, calc):
    """Điền ví dụ cả 67 sheet, tính lại một lần cho mọi biến thể."""
    if SOFFICE is None:
        pytest.skip("không có LibreOffice")
    base = tmp_path_factory.mktemp("gpcalc")
    wb = openpyxl.load_workbook(TPL / "gp_calc.xlsx")
    for coord, (_label, example) in calc["info"].items():
        wb[INFO][coord] = example
    for spec in calc["solutions"].values():
        for coord, (_label, kind, example) in spec["inputs"].items():
            if kind == "nhap":
                wb[spec["sheet"]][coord] = example
    paths = []
    for name, changes in VARIANTS.items():
        saved = {key: wb[key[0]][key[1]].value for key in changes}
        for (sheet, coord), value in changes.items():
            wb[sheet][coord] = value
        paths.append(base / f"{name}.xlsx")
        wb.save(paths[-1])
        for (sheet, coord), value in saved.items():
            wb[sheet][coord] = value
    out = base / "out"
    subprocess.run([SOFFICE, f"-env:UserInstallation={(base / 'profile').as_uri()}",
                    "--headless", "--convert-to", "xlsx", "--outdir", str(out),
                    *map(str, paths)], check=True, capture_output=True, timeout=480)
    return {name: openpyxl.load_workbook(out / f"{name}.xlsx", data_only=True)
            for name in VARIANTS}


@pytest.fixture(scope="module")
def val(results):
    return results["base"]


def _key(wb, specs, sheet, name) -> float:
    expr = specs[sheet]["keys"][name]
    ws = wb[sheet]

    def get(m):
        v = ws[m.group(0)].value
        assert isinstance(v, (int, float)), (sheet, name, m.group(0), v)
        return repr(float(v))

    return float(eval(re.sub(r"[A-Z]{1,2}\d+", get, expr), {"__builtins__": {}}))  # 'D26-D46'


def _eco(wb, sheet, needle):
    ws = wb[sheet]
    for r in range(1, ws.max_row + 1):
        if needle in str(ws.cell(r, 2).value or ""):
            return ws.cell(r, 4).value
    raise AssertionError((sheet, needle))


def _detail_row(ws) -> int:
    for r in range(1, ws.max_row + 1):
        if str(ws.cell(r, 2).value or "").startswith("Năm thứ"):
            return r
    return ws.max_row + 1


def test_tc4_keys_npv_bc_numeric(val, specs):
    for sheet, spec in specs.items():
        for name, expr in spec["keys"].items():
            if name != "fuel_unit":
                assert math.isfinite(_key(val, specs, sheet, name)), (sheet, name, expr)
        for needle in ("hiện tại thuần", "lợi ích/chi phí"):
            assert isinstance(_eco(val, sheet, needle), (int, float)), (sheet, needle)


def test_tc4_no_formula_errors(val):
    bad = [(sheet, c.coordinate, c.value) for sheet in SHEETS for row in val[sheet].iter_rows()
           for c in row if isinstance(c.value, str) and c.value.startswith(("#", "Err:"))]
    assert not bad, bad[:20]


def test_tc5_saving_below_baseline(val, specs):
    checked = 0
    for sheet, spec in specs.items():
        if "elec" not in spec["keys"] or sheet in ("GP36", "GP38", "GP40", "GP47", "GP58", *MIXED):
            continue
        saving = _key(val, specs, sheet, "elec")
        assert saving > 0, sheet
        if sheet in BASELINE:
            total = sum(val[sheet][c].value for c in BASELINE[sheet].split("+"))
            assert saving < total, (sheet, saving, total)
            checked += 1
    assert checked == len(BASELINE)


def test_tc5_electric_factors(val, specs):
    for sheet, spec in specs.items():
        if "elec" not in spec["keys"] or sheet in ("GP36", "GP38", "GP40", "GP47", "GP58", *MIXED):
            continue
        kwh = _key(val, specs, sheet, "elec")
        assert _key(val, specs, sheet, "toe") == pytest.approx(kwh * TOE_E, rel=1e-6), sheet
        assert _key(val, specs, sheet, "co2") == pytest.approx(kwh / 1000 * CO2_E, rel=1e-6), sheet


def test_tc6_fuel_factors(val, specs):
    ncv_coal, ncv_do = 20934, 42705                        # kJ/kg
    coal_toe, coal_co2 = ncv_coal / 41868, 95000 * ncv_coal / 1e9
    for sheet, tonnes in (("GP32", _key(val, specs, "GP32", "fuel")),
                          ("GP37", _key(val, specs, "GP37", "fuel") / 1000)):
        assert _key(val, specs, sheet, "toe") == pytest.approx(tonnes * coal_toe, rel=1e-6), sheet
        assert _key(val, specs, sheet, "co2") == pytest.approx(tonnes * coal_co2, rel=1e-6), sheet
    tonnes = _key(val, specs, "GP67", "fuel") * 850 / 1e6     # lít -> tấn dầu DO
    assert _key(val, specs, "GP67", "toe") == pytest.approx(tonnes * ncv_do / 41868, rel=1e-6)
    assert _key(val, specs, "GP67", "co2") == pytest.approx(tonnes * 73000 * ncv_do / 1e9, rel=1e-6)


# ── tự tính độc lập từ nguyên lý vật lý ──

def test_phys_gp23_motor_replacement(val, specs):
    kwh = 68.5 * (1 - 88 / 96.4) * 24 * 300 * 0.85           # cùng công suất đầu trục
    assert _key(val, specs, "GP23", "elec") == pytest.approx(kwh, rel=1e-9)


def test_phys_gp57_solar_water_heater(val, specs):
    days = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    daily = (5600, 6605, 6616, 6220, 5561, 5438, 5190, 5361, 5215, 5180, 4993, 5161)  # Wh/m2/ngày
    annual = sum(d * q for d, q in zip(days, daily)) * 300 / 365 / 1000       # kWh/m2/năm
    assert val["GP57"]["D10"].value == pytest.approx(annual, rel=1e-6)
    useful_kj = annual * 100 * 0.5 * 3600
    kg = useful_kj / (42705 * 0.85)
    assert val["GP57"]["D14"].value / 100 / 3600 == pytest.approx(annual * 0.5, rel=1e-6)   # TC7
    assert _key(val, specs, "GP57", "fuel") == pytest.approx(kg / 0.85, rel=1e-6)
    assert _key(val, specs, "GP57", "toe") == pytest.approx(kg * 42705 / 41.868e6, rel=1e-6)


def test_phys_gp64_pump_motor(results, specs):
    ws = results["base"]["GP64"]
    old_day, new_day = ws["D11"].value, ws["D13"].value
    assert 0 < new_day < old_day <= 110 * 24                  # không vượt công suất định mức
    hours = 24 * 300 * 0.70
    saving = (old_day - new_day) / 24 * hours                # công suất trung bình x giờ
    assert _key(results["base"], specs, "GP64", "elec") == pytest.approx(saving, rel=1e-9)
    assert ws["D12"].value == pytest.approx(old_day / 24 * hours, rel=1e-9)
    assert ws["D15"].value == pytest.approx((1 - new_day / old_day) * 100, rel=1e-9)
    assert _key(results["a"], specs, "GP64", "elec") == pytest.approx(saving / 2, rel=1e-9)


def test_phys_gp67_biogas(val, specs):
    gas_m3_day = 1000 * 30 * 28 / 1000 * 0.35
    heat_mj_year = gas_m3_day * (0.55 * 36.356) * 300 * 0.5 * 0.90
    litres = heat_mj_year / (42.705 * 0.85) / 0.85
    assert _key(val, specs, "GP67", "fuel") == pytest.approx(litres, rel=1e-6)
    assert _key(val, specs, "GP67", "cost") == pytest.approx(litres * 19000 / 1e6, rel=1e-6)


def test_phys_gp35_pressure_reduction(val, specs):
    # bảng hơi bão hoà: 8 bar tuyệt đối 170,4 oC / 2768,3 kJ/kg; 7,5 bar 167,8 oC / 2765,7
    share = (2768.3 - 2765.7) / (2768.3 - 125.7) + (170.4 - 167.8) / 22 * 0.01
    ws = val["GP35"]
    s = 1 - ws["D18"].value / ws["D14"].value
    assert 0.0015 <= s <= 0.0030                               # TC7
    assert s == pytest.approx(share, rel=0.07)
    m3 = 417 * s * 24 * 0.60 * 300
    assert _key(val, specs, "GP35", "fuel") == pytest.approx(m3, rel=1e-9)


def test_phys_gp51_capacitor(val, specs):
    loss = 400 * 0.8 * 0.03                                    # kW
    saved = loss * (1 - (0.8 / 0.95) ** 2)
    kwh = saved * 8 * 300 * 0.40
    assert _key(val, specs, "GP51", "elec") == pytest.approx(kwh, rel=1e-9)
    assert _key(val, specs, "GP51", "cost") == pytest.approx(kwh * 2000 / 1e6 + 25, rel=1e-9)


def test_phys_gp39_waste_heat_power(val, specs):
    q = 1.1 * 0.80 * (3644 / 60 * (285 - 68) + 5636 / 60 * (333 - 90))     # kW nhiệt
    power = q * 0.85 * 0.98 * 0.45 * 0.99 * 0.99
    kwh = min(power, round(power, -3)) * 24 * 300 * 0.85
    assert _key(val, specs, "GP39", "elec") == pytest.approx(kwh, rel=1e-9)
    assert _key(val, specs, "GP39", "invest") == pytest.approx(12 * 2.2e6 * 26000 / 1e6, rel=1e-9)


def test_tc7_samples(val, specs):
    assert val["GP45"]["D21"].value == pytest.approx(6 / 106 * 100, rel=1e-6)
    share = _key(val, specs, "GP02", "elec") / val["GP02"]["D18"].value
    assert share == pytest.approx(1 - 1.012 / 1.048, rel=1e-6)


def test_saving_physics_other(val, specs):
    cop = val["GP44"]
    assert cop["D19"].value == pytest.approx(cop["D15"].value / (100 + cop["D15"].value) * 100)
    gp41 = 1651 * 12 * 365 * 0.70 * 0.04 - 0.55 * 50 * 1500
    assert _key(val, specs, "GP41", "elec") == pytest.approx(gp41, rel=1e-9)


# ── TC8: đổi ô nhập thì kết quả đổi ──

@pytest.mark.parametrize("variant, sheet, name", [
    ("a", "GP30", "fuel"), ("b", "GP30", "fuel"), ("a", "GP35", "fuel"), ("a", "GP51", "elec"),
    ("a", "GP41", "elec"), ("a", "GP05", "elec"), ("a", "GP23", "elec"),
])
def test_tc8_input_changes_result(results, specs, variant, sheet, name):
    before = _key(results["base"], specs, sheet, name)
    after = _key(results[variant], specs, sheet, name)
    assert abs(after - before) > 1e-6 * abs(before)


def test_tc8_gp30_bilinear(results):
    def lerp(x, x0, x1, y0, y1):
        return y0 + (y1 - y0) * (x - x0) / (x1 - x0)

    # bảng kJ/h: nhiệt độ 93/121 oC, cỡ van 10,2/15,2/20,3 cm
    at = {15.2: (1646, 3482), 20.3: (2321, 5064), 10.2: (1150, 2427)}      # 93 oC, 149 oC
    at121 = {k: lerp(121, 93, 149, *v) for k, v in at.items()}

    def loss(temp, size):
        lo, hi = (10.2, 15.2) if size < 15.2 else (15.2, 20.3)
        col = []
        for s in (lo, hi):
            col.append(lerp(temp, 93, 121, at[s][0], at121[s]))
        return lerp(size, lo, hi, *col)

    assert results["base"]["GP30"]["D15"].value == pytest.approx(loss(120, 20), rel=1e-9)
    assert results["a"]["GP30"]["D15"].value == pytest.approx(loss(120, 15), rel=1e-9)


@pytest.mark.parametrize("outside, edge", [("t20", "t38"), ("t500", "t371"),
                                           ("s1", "s76"), ("s50", "s305")])
def test_tc8_gp30_clamped(results, specs, outside, edge):
    got = results[outside]["GP30"]["D15"].value
    assert isinstance(got, (int, float)) and got > 0
    assert got == pytest.approx(results[edge]["GP30"]["D15"].value, rel=1e-9)


def test_gp61_area_doubles_saving(results, specs):
    assert results["base"]["GP61"]["D9"].value == 50 and results["a"]["GP61"]["D9"].value == 100
    before = _key(results["base"], specs, "GP61", "elec")
    assert before > 0
    assert _key(results["a"], specs, "GP61", "elec") == pytest.approx(2 * before, rel=1e-9)


# ── bảng kinh tế: không ô lỗi, "Không hoàn vốn", IRR ──

def economic_errors(wb) -> list:
    """Ô lỗi (#N/A, #NUM!, ...) phía trên bảng dòng tiền chi tiết."""
    return [(s, c.coordinate, c.value) for s in SHEETS
            for row in wb[s].iter_rows(max_row=_detail_row(wb[s]) - 1) for c in row
            if isinstance(c.value, str) and c.value.startswith(("#", "Err:"))]


def payback_errors(wb) -> list:
    bad = []
    for s in SHEETS:
        npv = _eco(wb, s, "hiện tại thuần")
        payback = _eco(wb, s, "hoàn vốn chiết khấu")
        if npv < 0:
            ok = payback == "Không hoàn vốn"
        else:
            ok = isinstance(payback, (int, float))
        if not ok:
            bad.append((s, npv, payback))
    return bad


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_economic_table_no_errors(results, variant):
    assert economic_errors(results[variant]) == []


@pytest.mark.parametrize("variant", ["base", "a", "b"])
def test_no_payback_text_when_npv_negative(results, variant):
    assert payback_errors(results[variant]) == []


def test_negative_npv_case_exists(val):
    assert _eco(val, "GP64", "hiện tại thuần") < 0
    assert _eco(val, "GP64", "hoàn vốn chiết khấu") == "Không hoàn vốn"


def test_detail_irr_not_below_minus_99(val):
    bad = [(s, c.coordinate, c.value) for s in SHEETS for row in val[s].iter_rows()
           if any("IRR" in str(c.value or "") for c in row[1:2])
           for c in row[2:] if isinstance(c.value, (int, float)) and c.value < -99]
    assert bad == []


def test_economic_checks_detect_bad_values(results):
    """Bắt buộc fail: ô #N/A và số năm thay cho "Không hoàn vốn" phải bị bắt."""
    wb = results["base"]
    cells = [wb["GP64"].cell(r, 4) for r in range(1, _detail_row(wb["GP64"]))
             if "hoàn vốn chiết khấu" in str(wb["GP64"].cell(r, 2).value or "")]
    old = cells[0].value
    try:
        cells[0].value = 11
        assert [b[0] for b in payback_errors(wb)] == ["GP64"]
        cells[0].value = "#N/A"
        assert [(s, c) for s, c, _ in economic_errors(wb)] == [("GP64", cells[0].coordinate)]
    finally:
        cells[0].value = old


# ── không còn nhãn "Bảng phụ" ──

def placeholder_labels(data) -> list:
    if isinstance(data, dict):
        return [x for k, v in data.items() for x in placeholder_labels(k) + placeholder_labels(v)]
    if isinstance(data, list):
        return [x for v in data for x in placeholder_labels(v)]
    if isinstance(data, str) and "bảng phụ" in unicodedata.normalize("NFC", data).lower():
        return [data]
    return []


@pytest.mark.parametrize("name", ["gp_calc.json", "gp_catalog.json"])
def test_no_placeholder_labels(name):
    assert placeholder_labels(_json(name)) == []


def test_placeholder_label_detected(calc):
    bad = copy.deepcopy(calc)
    next(iter(bad["solutions"].values()))["inputs"]["Z1"] = ["Bảng phụ L6", "mau", 1]
    assert placeholder_labels(bad) == ["Bảng phụ L6"]


# ── TC9: kinh tế GP39, GP56 khớp finance.analyse ──

ECO_CELLS = {  # invest, cost, om, life, rate, irr, npv, bc
    "GP39": ("D40", "D43", "D44", "D45", "D46", "D49", "D50", "D51"),
    "GP56": ("D59", "D62", "D63", "D64", "D65", "D68", "D69", "D70"),
}


@pytest.mark.parametrize("variant, sheet, life", [
    ("a", "GP39", 1), ("b", "GP39", 10), ("base", "GP39", 20),
    ("a", "GP56", 10), ("b", "GP56", 16), ("base", "GP56", 25),
])
def test_tc9_matches_finance(results, variant, sheet, life):
    ws = results[variant][sheet]
    invest, cost, om, years, rate, irr, npv, bc = (ws[c].value for c in ECO_CELLS[sheet])
    assert years == life
    ref = finance.analyse(invest, cost, om_year1=om, lifetime=life, discount=rate / 100)
    assert npv == pytest.approx(ref.npv, rel=1e-3)
    assert bc == pytest.approx(ref.bc, rel=1e-3)
    assert irr == pytest.approx(ref.irr * 100, rel=1e-3)


# ── TC10: động cơ không dùng ──

@pytest.mark.parametrize("sheet", ["GP24", "GP62"])
def test_tc10_unused_motor(results, specs, sheet):
    wb = results["a"]
    ws = wb[sheet]
    errors = [c.coordinate for row in ws.iter_rows(max_row=_detail_row(ws) - 1) for c in row
              if isinstance(c.value, str) and c.value.startswith("#")]
    assert errors == []
    motors = [(23.1, 70.378, 74.783), (10.8, 52.212, 71.258), (32.5, 73.28, 80.545),
              (16.9, 71.258, 75.735), (25.6, 72.206, 79.288)]     # kW, η cũ, η mới
    kwh = sum(k * (1 - old / new) for k, old, new in motors) * 24 * 300 * 0.85
    assert _key(wb, specs, sheet, "elec") == pytest.approx(kwh, rel=1e-6)
    assert _key(wb, specs, sheet, "toe") == pytest.approx(kwh * TOE_E, rel=1e-6)
    assert _key(wb, specs, sheet, "co2") == pytest.approx(kwh / 1000 * CO2_E, rel=1e-6)


@pytest.mark.skipif(SOFFICE is None, reason="không có LibreOffice")
def test_tc4_built_workbook_of_all_solutions(tmp_path, calc):
    """File người dùng tải về (đổi tên sheet, xoá ô nhập) sau khi điền ví dụ vẫn tính được."""
    from modules.ktnl import gp_workbook
    path = gp_workbook.build_workbook(list(calc["solutions"]), str(tmp_path / "all.xlsx"))
    wb = openpyxl.load_workbook(path)
    plt = wb["_PLT"]
    for r in range(3, plt.max_row + 1):
        kind, where, example = (plt.cell(r, c).value for c in (1, 4, 6))
        if kind in ("nhap", "info"):
            sheet, coord = where.rsplit("!", 1)
            wb[sheet][coord] = example
    filled = tmp_path / "filled.xlsx"
    wb.save(filled)
    subprocess.run([SOFFICE, f"-env:UserInstallation={(tmp_path / 'profile').as_uri()}",
                    "--headless", "--convert-to", "xlsx", "--outdir", str(tmp_path / "out"),
                    str(filled)], check=True, capture_output=True, timeout=180)
    got = openpyxl.load_workbook(tmp_path / "out" / "filled.xlsx", data_only=True)
    bad = [(ws.title, c.coordinate, c.value) for ws in got for row in ws.iter_rows() for c in row
           if c.value in ("#REF!", "#NAME?", "#DIV/0!", "#VALUE!")]
    assert not bad, bad[:20]
