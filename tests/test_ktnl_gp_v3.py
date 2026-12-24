# -*- coding: utf-8 -*-
"""Nghiệm thu vòng 3: 15 giải pháp GP68-GP82 (TC1-TC17).

Công thức vật lý viết lại độc lập ở đây; không đọc công thức trong file Excel.
Phần tính lại bằng LibreOffice tự skip khi máy không có soffice.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import re
import subprocess

import openpyxl
import pytest
from docx import Document

from modules.ktnl import catalog, finance, gen_gp, gp_workbook, loader_gp, narrative
from tests.test_ktnl_gp_calc import (INFO, SOFFICE, TPL, _detail_row, _json, _key,
                                     declared_errors, unused_inputs)
from tests.test_ktnl_gp_layouts import make_client
from tests.test_ktnl_gp_v11 import NEW_V11
from tests.test_ktnl_gp_v12 import NEW_V12
from tests.test_ktnl_gp_v5 import NEW_V5, undo_v5
from tests.test_ktnl_gp_workbook import fill

NEW = [f"GP{i}" for i in range(68, 83)]
OLD = [f"GP{i:02d}" for i in range(1, 68)]
needs_office = pytest.mark.skipif(SOFFICE is None, reason="không có LibreOffice")

# mã băm tính từ bản trước vòng 3, đã áp đúng các sửa đổi ở mục 7b của kế hoạch.
# Vòng 5: OLD_CAT, OLD_NARR tính lại từ bản c279f7f (bỏ dòng capex là tiêu đề bảng, không xét
# đoạn Nguyên lý của nhiet-11/lanh-02); các sửa còn lại được hoàn nguyên bằng undo_v5.
OLD_CALC = "2dab0d168f0dcaef0f6b9d6e0859e18acb7ee27645ccb0c9a119ca796d125e3d"
OLD_CAT = "bbdd88683fce16c58c8c5013f768fd47675689b3d6a1f937fed5e9a5972b0a28"
OLD_NARR = "8e08f245f153bdc20ad933c307cda5921ffefbc961167ccd42b6c152cb1576cf"
OLD_ORDER = "76b4fb781d34d9401be5a41bf87fc78fa281385c2da8420a831b9297cdadf278"
OLD_CELLS = "bb0391fa6d4dcdaba6c91d1b5d5b6d61bed0824ce9c3d219f029a2c25d590a99"


def _sha(o):
    return hashlib.sha256(json.dumps(o, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), default=str).encode()).hexdigest()


@pytest.fixture(scope="module")
def calc():
    return _json("gp_calc.json")


@pytest.fixture(scope="module")
def cat():
    return _json("gp_catalog.json")


@pytest.fixture(scope="module")
def narr():
    return _json("gp_narrative.json")


@pytest.fixture(scope="module")
def book():
    return openpyxl.load_workbook(TPL / "gp_calc.xlsx")


@pytest.fixture(scope="module")
def specs(calc):
    return {c["sheet"]: c for c in calc["solutions"].values()}


@pytest.fixture(scope="module")
def ids(calc):
    return {c["sheet"]: sid for sid, c in calc["solutions"].items()}


# ═════════════ TC1..TC3 ═════════════

def test_tc1_counts(book, calc, cat, narr, ids):
    assert [n for n in book.sheetnames if n != INFO] == OLD + NEW + NEW_V5 + NEW_V11 + NEW_V12
    assert sorted(ids) == OLD + NEW + NEW_V5 + NEW_V11 + NEW_V12 and len(calc["solutions"]) == 96
    assert len(cat["solutions"]) == 96
    assert len(narr["by_catalog"]) == 96 and len(narr["items"]) == 97
    assert len(cat["order"]) == len(set(cat["order"])) == 97
    assert all(narr["by_catalog"][ids[s]] == ids[s] == narr["items"][ids[s]]["catalog_id"]
               for s in NEW)


def test_tc1_old_relative_order(cat, ids):
    new = {ids[s] for s in NEW + NEW_V11 + NEW_V12}
    assert _sha([i for i in cat["order"] if i not in new]) == OLD_ORDER


def test_tc2_category_counts():
    assert [c["count"] for c in catalog.categories()] == [15, 12, 8, 17, 14, 5, 9, 5, 12]
    assert len(catalog.load_catalog()["solutions"]) == 97


def test_tc3_old_content_unchanged(book, calc, cat, narr, ids):
    new = {ids[s] for s in NEW + NEW_V5 + NEW_V11 + NEW_V12}
    calc, cat, narr, book = undo_v5(calc, cat, narr, book)
    old_calc = dict(calc, solutions={k: v for k, v in calc["solutions"].items() if k not in new})
    assert _sha(old_calc) == OLD_CALC
    assert _sha(sorted((e for e in cat["solutions"] if e["id"] not in new),
                       key=lambda e: e["id"])) == OLD_CAT
    assert _sha([{k: v for k, v in narr["items"].items() if k not in new},
                 {k: v for k, v in narr["by_catalog"].items() if k not in new}]) == OLD_NARR
    cells = [[ws.title, [[c.coordinate, c.value] for r in ws.iter_rows() for c in r
                         if c.value is not None]] for ws in book if ws.title not in NEW + NEW_V5 + NEW_V11 + NEW_V12]
    assert _sha(cells) == OLD_CELLS


# ═════════════ TC4, TC9, TC10, TC11 ═════════════

@pytest.mark.parametrize("sheet", NEW)
def test_tc4_reader_finds_three_tables(book, sheet):
    sol = loader_gp.Solution(index=1)
    loader_gp._read_solution_sheet(book, None, sheet, sol)
    assert {"tech", "capex", "eco"} <= {b.kind for b in sol.blocks}
    assert sol.kind == "A"


def test_tc9_inputs(book, calc, specs):
    new = {s: specs[s] for s in NEW}
    assert declared_errors(book, {"solutions": new}) == []
    assert unused_inputs(book, new) == []
    for sheet, spec in new.items():
        ws, inputs = book[sheet], spec["inputs"]
        labels = [v[0] for v in inputs.values()]
        assert len(labels) == len(set(labels)), sheet
        assert not set(inputs) & set(spec.get("assume", [])), sheet
        for coord, (_l, kind, _e) in inputs.items():
            assert kind in ("nhap", "giu"), (sheet, coord)
            if kind == "nhap":
                assert ws[coord].value is None, (sheet, coord)
        # mọi đơn giá của bảng đầu tư là ô nhập
        head = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 2).value == "THIẾT BỊ")
        r, units = head + 1, []
        while str(ws.cell(r, 2).value) != "Tổng đầu tư":
            units.append(f"E{r}")
            r += 1
        assert units and all(inputs[u][1] == "nhap" for u in units), (sheet, units)


def _life_cell(ws) -> str:
    return next(f"D{r}" for r in range(1, ws.max_row + 1)
                if str(ws.cell(r, 2).value or "").startswith("Tuổi thọ"))


def _validation(ws, coord):
    return [(v.type, str(v.formula1), str(v.formula2)) for v in ws.data_validations.dataValidation
            if coord in v.sqref]


@pytest.mark.parametrize("sheet", NEW + ["GP39"])
def test_tc10_life_validation_1_20(book, sheet):
    ws = book[sheet]
    assert _validation(ws, _life_cell(ws)) == [("whole", "1", "20")]


def test_tc10_gp56_keeps_1_25(book):
    assert _validation(book["GP56"], _life_cell(book["GP56"])) == [("whole", "1", "25")]


def _labels(calc, cat):
    for spec in calc["solutions"].values():
        yield from (v[0] for v in spec["inputs"].values())
    for e in cat["solutions"]:
        for g in e["groups"]:
            yield g["label"]
            yield from (p["label"] for p in g["params"])
        yield from (c["item"] for c in e.get("capex") or [])


def _bad_labels(labels):
    return [t for t in labels if re.search(r"(?<!\d)(?:19|20)\d\d(?!\d)", t) or "biên tần" in t]


def test_tc11_no_year_or_typo_in_labels(calc, cat):
    assert _bad_labels(_labels(calc, cat)) == []
    assert _bad_labels(["Giá năm 2025", "Lắp biên tần"]) == ["Giá năm 2025", "Lắp biên tần"]


# ═════════════ Tính bằng LibreOffice ═════════════

TOE_E, CO2_E = 0.0001543, 0.6187
NCV_DO, NCV_COAL, RHO_DO = 42705, 20934, 850
INFO_BASE = {"D9": 2000, "D11": 19000, "D16": 4000, "D28": 5_000_000, "D106": 300, "D107": 24}
INFO_ALT = {"D9": 2300, "D11": 21000, "D16": 4500, "D28": 6_000_000, "D106": 280, "D107": 16}

# bộ số thứ hai: đổi cả ô 'nhap' lẫn hệ số 'giu' để công thức không khớp nhờ trùng hợp
ALT = {
    "GP68": {"D7": 1900, "D9": 800, "D10": 1200, "D11": 75, "D12": 700, "D13": 0.8},
    "GP69": {"D7": 250, "D8": 3600, "D9": 1200, "D11": 800, "D12": 90, "D13": 2, "D14": 1.5},
    "GP70": {"D10": 70, "D12": 110, "D13": 80, "D15": 55, "D16": 70, "D17": 2.2},
    "GP71": {"D10": 70, "D12": 22, "D13": 8.1, "D15": 6.4},
    "GP72": {"D11": 7, "D12": 5, "D13": 6, "D14": 8, "D15": 15, "D16": 0.13, "D17": 0.7,
             "D18": 70},
    "GP73": {"D10": 90, "D12": 60, "D13": 20, "D14": 4, "D15": 9, "D16": 40, "D17": 75,
             "D18": 80, "D19": 0.7, "D21": 5},
    "GP74": {"D10": 75, "D12": 15, "D13": 8, "D14": 10, "D15": 40, "D16": 82, "D18": 80},
    "GP75": {"D9": 2_000_000, "D10": 75, "D12": 85, "D13": 15500, "D14": 1800, "D15": 50000},
    "GP76": {"D10": 45, "D12": 350, "D14": 1.5, "D15": 4.0, "D16": 5000},
    "GP77": {"D10": 55, "D12": 500, "D13": 3.5, "D15": 6.5},
    "GP78": {"D7": 7000, "D9": 3, "D10": 45, "D12": 2000, "D13": 15000, "D14": 500,
             "D15": 11000},
    "GP79": {"D7": 16, "D10": 80, "D11": 280, "D13": 90, "D14": 100, "D15": 30},
    "GP80": {"D11": 4},
    "GP81": {"D7": 7000, "D9": 90, "D10": 50, "D11": 55, "D13": 75, "D14": 5},
    "GP82": {"D7": 8, "D8": 3000, "D10": 4, "D12": 7, "D13": 85, "D14": 40},
}


def physics(sheet, v, t, life):
    """v: ô nhập của sheet; t: Thong tin chung; trả các đại lượng tính từ vật lý."""
    hours = t["D106"] * t["D107"]
    pe, pdo, pcoal = t["D9"], t["D11"], t["D16"]
    age = min(max(life, 1), 20)

    def electric(kwh, cost=None):
        return dict(elec=kwh, toe=kwh * TOE_E, co2=kwh / 1000 * CO2_E,
                    cost=kwh * pe / 1e6 if cost is None else cost)

    def coal(kg):
        return dict(fuel=kg, toe=kg / 1000 * NCV_COAL / 41868,
                    co2=kg / 1000 * 95000 * NCV_COAL / 1e9, cost=kg * pcoal / 1e6)

    def diesel(litres, kwh):
        tonnes = litres * RHO_DO / 1e6
        return dict(fuel=litres, elec=kwh, toe=tonnes * NCV_DO / 41868 + kwh * TOE_E,
                    co2=tonnes * 73000 * NCV_DO / 1e9 + kwh / 1000 * CO2_E,
                    cost=(litres * pdo + kwh * pe) / 1e6)

    def tsat(p):
        return 1810.94 / (8.14019 - math.log10((p + 1.013) * 750.062)) - 244.485

    if sheet == "GP68":
        total = v["D9"] * v["D10"] * (1 - v["D13"] / 100 * (age - 1) / 2)
        used = total * v["D11"] / 100
        return electric(used, (used * v["D7"] + (total - used) * v["D12"]) / 1e6)
    if sheet == "GP69":
        out = v["D11"] * v["D13"] * v["D7"] * (1 - v["D14"] / 100 * (age - 1) / 2)
        charge = out / (v["D12"] / 100)
        return electric(out - charge, (out * v["D8"] - charge * v["D9"]) / 1e6)
    if sheet == "GP70":
        run = hours * v["D10"] / 100
        heat_kwh = v["D12"] * run * v["D15"] / 100 * v["D16"] / 100
        kg = heat_kwh * 3600 / NCV_DO / (v["D13"] / 100)
        return diesel(kg / RHO_DO * 1000, -v["D17"] * run)
    if sheet == "GP71":
        return electric(v["D12"] * (v["D13"] - v["D15"]) * hours * v["D10"] / 100)
    if sheet == "GP72":
        area = math.pi * (v["D12"] / 1000) ** 2 / 4
        kg_s = v["D17"] * area * (v["D13"] + 1.013) * 1e5 * 0.0404 / math.sqrt(293)
        open_s = hours * 3600 / (v["D15"] * 60) * v["D14"]          # giây van mở mỗi năm
        return electric(kg_s / 1.2 * open_s * v["D18"] / 100 * v["D11"] * v["D16"])
    if sheet == "GP73":
        kgh = 0.52443 * v["D19"] * math.pi * v["D14"] ** 2 / 4 * (v["D15"] + 1.013)
        steam = (kgh * v["D16"] / 100 * v["D12"] * (v["D13"] - v["D21"]) / 100
                 * hours * v["D10"] / 100)
        enthalpy = 2591 + 1.04 * tsat(v["D15"]) - 4.19 * v["D18"]
        return coal(steam * enthalpy / NCV_COAL / (v["D17"] / 100))
    if sheet == "GP74":
        blow = v["D12"] * 1000 * v["D13"] / (100 - v["D13"])
        heat = blow * 4.19 * (tsat(v["D14"]) - v["D15"]) * v["D18"] / 100
        return coal(heat * hours * v["D10"] / 100 / NCV_COAL / (v["D16"] / 100))
    if sheet == "GP75":
        useful = v["D9"] * NCV_COAL * v["D10"] / 100
        bio = useful / (v["D12"] / 100) / v["D13"]
        kwh = -v["D15"]
        return dict(fuel=v["D9"], elec=kwh,
                    toe=(v["D9"] * NCV_COAL - bio * v["D13"]) / 1000 / 41868 + kwh * TOE_E,
                    co2=v["D9"] / 1000 * 95000 * NCV_COAL / 1e9 + kwh / 1000 * CO2_E,
                    cost=(v["D9"] * pcoal - bio * v["D14"] + kwh * pe) / 1e6)
    if sheet == "GP76":
        return electric(v["D12"] * hours * v["D10"] / 100 * v["D14"] * v["D15"] / 100 - v["D16"])
    if sheet == "GP77":
        thermal = v["D12"] * 3.517
        return electric((thermal / v["D13"] - thermal / v["D15"]) * hours * v["D10"] / 100)
    if sheet == "GP78":
        k2 = (v["D10"] / 100) ** 2
        old, new = v["D12"] + v["D13"] * k2, v["D14"] + v["D15"] * k2
        return electric((old - new) * v["D7"] / 1000 * v["D9"])
    if sheet == "GP79":
        old = v["D10"] * v["D11"]
        new = v["D13"] * v["D14"] * (100 - v["D15"]) / 100
        return electric((old - new) * v["D7"] * t["D106"] / 1000)
    if sheet == "GP80":
        return electric(t["D28"] * v["D11"] / 100)
    if sheet == "GP81":
        def kw(q, eff):
            return q / 60 * 101.325 * 3.5 * ((1 + v["D10"] / 101.325) ** 0.2857 - 1) / eff
        old = kw(v["D9"], v["D11"] / 100)
        new = kw(v["D9"] * (100 - v["D14"]) / 100, v["D13"] / 100)
        return electric((old - new) * v["D7"])
    if sheet == "GP82":
        run = v["D7"] * v["D8"]
        out = diesel(run * v["D10"], -run * v["D12"] / (v["D13"] / 100))
        out["cost"] += v["D14"]
        return out
    raise AssertionError(sheet)


def _capex(sheet, v, inputs):
    """Vốn đầu tư (triệu VNĐ) tính từ số lượng thiết bị và đơn giá."""
    price = {c: v[c] for c in v if c.startswith("E")}
    p = [price[c] for c in sorted(price, key=lambda c: int(c[1:]))]
    qty = {"GP68": lambda: [v["D9"]], "GP69": lambda: [v["D11"]], "GP72": lambda: [v["D11"]],
           "GP73": lambda: [v["D12"], v["D12"] * v["D13"] / 100], "GP78": lambda: [v["D9"]],
           "GP79": lambda: [v["D13"], 1], "GP82": lambda: [v["D7"]]}.get(sheet, lambda: [1])()
    assert len(qty) == len(p), sheet
    return sum(a * b for a, b in zip(qty, p))


def _values(spec, changes):
    v = {c: e for c, (_l, _k, e) in spec["inputs"].items()}
    v.update(changes)
    return v


# DOE Steam Tip 1: lỗ 1/8 in, 100 và 150 psig; lỗ 1/4 in, 100 psig -> lb/h
DOE1 = [(3.175, 100, 52.8), (3.175, 150, 75.8), (6.35, 100, 211.0)]
BAR_PER_PSI, KG_PER_LB = 0.0689476, 0.45359237


@pytest.fixture(scope="module")
def runs(tmp_path_factory, calc, specs):
    """Một lần gọi LibreOffice cho mọi biến thể; chỉ đổi ô của 15 sheet mới và Thong tin chung."""
    if SOFFICE is None:
        pytest.skip("không có LibreOffice")
    base = tmp_path_factory.mktemp("v3")
    wb = openpyxl.load_workbook(TPL / "gp_calc.xlsx")
    for coord, (_label, example) in calc["info"].items():
        wb[INFO][coord] = example
    for spec in calc["solutions"].values():
        for coord, (_label, kind, example) in spec["inputs"].items():
            if kind == "nhap":
                wb[spec["sheet"]][coord] = example
    units = {(s, c): specs[s]["inputs"][c][2] * 100 for s in NEW
             for c in specs[s]["inputs"] if c.startswith("E")}
    variants = {
        "base": {},
        "alt": {**{(s, c): x for s, d in ALT.items() for c, x in d.items()},
                **{(INFO, c): x for c, x in INFO_ALT.items()}},
        "life1": {(s, _life_cell(wb[s])): 1 for s in NEW},
        "life20": {(s, _life_cell(wb[s])): 20 for s in NEW},
        "dear": units,
    }
    for i, (d, psig, _lb) in enumerate(DOE1):
        variants[f"doe{i}"] = {("GP73", "D14"): d, ("GP73", "D15"): psig * BAR_PER_PSI}
    variants["doe0"].update({("GP74", "D12"): 100_000 * KG_PER_LB / 1000, ("GP74", "D13"): 6,
                             ("GP74", "D14"): 100 * BAR_PER_PSI, ("GP74", "D15"): 140 / 9,
                             })
    paths = []
    for name, changes in variants.items():
        saved = {k: wb[k[0]][k[1]].value for k in changes}
        for (s, c), x in changes.items():
            wb[s][c] = x
        paths.append(base / f"{name}.xlsx")
        wb.save(paths[-1])
        for (s, c), x in saved.items():
            wb[s][c] = x
    out = base / "out"
    subprocess.run([SOFFICE, f"-env:UserInstallation={(base / 'profile').as_uri()}",
                    "--headless", "--convert-to", "xlsx", "--outdir", str(out),
                    *map(str, paths)], check=True, capture_output=True, timeout=480)
    return {n: openpyxl.load_workbook(out / f"{n}.xlsx", data_only=True) for n in variants}


@pytest.mark.parametrize("variant", ["base", "alt"])
@pytest.mark.parametrize("sheet", NEW)
def test_tc5_physics(runs, specs, sheet, variant):
    spec, wb = specs[sheet], runs[variant]
    v = _values(spec, ALT[sheet] if variant == "alt" else {})
    t = INFO_ALT if variant == "alt" else INFO_BASE
    life = wb[sheet][_life_cell(wb[sheet])].value
    want = physics(sheet, v, t, life)
    want["invest"] = _capex(sheet, v, spec["inputs"])
    assert set(spec["keys"]) - {"fuel_unit"} == set(want)
    for name, value in want.items():
        assert _key(wb, specs, sheet, name) == pytest.approx(value, rel=1e-6), name


def test_tc5_base_info_matches_json(calc):
    assert {c: calc["info"][c][1] for c in INFO_BASE} == INFO_BASE


@pytest.mark.parametrize("i", range(3))
def test_tc6_gp73_matches_doe_tip1(runs, i):
    ws = runs[f"doe{i}"]["GP73"]
    assert ws["D19"].value == 0.72
    assert ws["D24"].value / KG_PER_LB == pytest.approx(DOE1[i][2], rel=0.02)


def test_tc6_gp74_matches_doe_tip10(runs):
    ws = runs["doe0"]["GP74"]
    assert ws["B22"].value.startswith("Nhiệt lượng thu hồi")
    mmbtu = ws["D22"].value / 1.055056 / 1e6                       # kJ/h -> MMBtu/h
    assert mmbtu * (1 - 0.06) == pytest.approx(1.5, rel=0.03)


def _eco_row(ws, needle):
    return next(ws.cell(r, 4).value for r in range(1, _detail_row(ws))
                if needle in str(ws.cell(r, 2).value or ""))


@pytest.mark.parametrize("variant", ["base", "life1", "life20"])
@pytest.mark.parametrize("sheet", NEW)
def test_tc7_matches_finance(runs, specs, sheet, variant):
    ws = runs[variant][sheet]
    invest = _key(runs[variant], specs, sheet, "invest")
    saving = _key(runs[variant], specs, sheet, "cost")
    om = _eco_row(ws, "Chi phí vận hành")
    life = _eco_row(ws, "Tuổi thọ")
    rate = _eco_row(ws, "Hệ số chiết khấu")
    om_rate = {"GP68": 1, "GP69": 1, "GP73": 40, "GP80": 10}.get(sheet, 2)
    assert om == pytest.approx(invest * om_rate / 100, rel=1e-9)
    if variant != "base":
        assert life == int(variant[4:])
    ref = finance.analyse(invest, saving, om_year1=om, lifetime=life, discount=rate / 100)
    assert _eco_row(ws, "hiện tại thuần") == pytest.approx(ref.npv, rel=1e-3)
    assert _eco_row(ws, "lợi ích/chi phí") == pytest.approx(ref.bc, rel=1e-3)
    irr = _eco_row(ws, "nội tại")
    want = (ref.cashflows[1] / invest - 1) if life == 1 else ref.irr
    if want is None or want * 100 < -99:
        assert irr == "-"
    else:
        assert irr == pytest.approx(want * 100, rel=1e-3)
    payback = _eco_row(ws, "hoàn vốn chiết khấu")
    if ref.npv < 0:
        assert payback == "Không hoàn vốn"
    else:
        assert payback == pytest.approx(ref.discounted_payback_months, rel=1e-3)
    assert _eco_row(ws, "hoàn vốn giản đơn") == pytest.approx(invest / saving * 12, rel=1e-3)


def _errors_above_flows(ws):
    return [(c.coordinate, c.value) for row in ws.iter_rows(max_row=_detail_row(ws) - 1)
            for c in row if isinstance(c.value, str) and c.value.startswith(("#", "Err:"))]


@pytest.mark.parametrize("sheet", NEW)
def test_tc8_example_profitable_and_expensive_case(runs, sheet):
    assert _eco_row(runs["base"][sheet], "hiện tại thuần") > 0
    ws = runs["dear"][sheet]
    assert _eco_row(ws, "hiện tại thuần") < 0
    assert _eco_row(ws, "hoàn vốn chiết khấu") == "Không hoàn vốn"
    assert _errors_above_flows(ws) == []


# ═════════════ TC12..TC15 ═════════════

@needs_office
def test_tc12_workbook_with_all_89(tmp_path):
    all_ids = [e["id"] for e in catalog.load_catalog()["solutions"]]
    assert len(all_ids) == 97
    path = gp_workbook.build_workbook(all_ids, str(tmp_path / "all.xlsx"))
    fill(path, tmp_path / "filled.xlsx")
    subprocess.run([SOFFICE, f"-env:UserInstallation={(tmp_path / 'p').as_uri()}", "--headless",
                    "--convert-to", "xlsx", "--outdir", str(tmp_path / "out"),
                    str(tmp_path / "filled.xlsx")], check=True, capture_output=True, timeout=300)
    got = openpyxl.load_workbook(tmp_path / "out" / "filled.xlsx", data_only=True)
    bad = [(ws.title, c.coordinate, c.value) for ws in got for row in ws.iter_rows() for c in row
           if c.value in ("#REF!", "#NAME?", "#DIV/0!", "#VALUE!")]
    assert not bad, bad[:20]


@pytest.mark.parametrize("count, status", [(120, 200), (121, 400), (500, 400)])
def test_tc13_id_limit(count, status):
    pool = [e["id"] for e in catalog.load_catalog()["solutions"]]
    res = make_client().post("/api/ktnl/gp-workbook", json={"ids": (pool * 6)[:count]})
    assert res.status_code == status
    if status == 200:
        assert "_PLT" in openpyxl.load_workbook(io.BytesIO(res.data), read_only=True).sheetnames
    else:
        assert "120" in res.get_json()["error"]


@needs_office
def test_tc14_round_trip_to_word(tmp_path, ids):
    chosen = [ids["GP69"], ids["GP72"], ids["GP82"]]
    path = gp_workbook.build_workbook(chosen, str(tmp_path / "a.xlsx"))
    fill(path, tmp_path / "filled.xlsx")
    out = tmp_path / "out"
    subprocess.run([SOFFICE, f"-env:UserInstallation={(tmp_path / 'p').as_uri()}", "--headless",
                    "--convert-to", "xlsx", "--outdir", str(out),
                    str(tmp_path / "filled.xlsx")], check=True, capture_output=True, timeout=180)
    data = loader_gp.load_gp(str(out / "filled.xlsx"), strict=True)
    assert data.warnings == []
    res = gen_gp.generate_gp(str(out / "filled.xlsx"), str(tmp_path / "gp.docx"))
    assert [w for w in res["warnings"] if not w.startswith("Thiếu hình")] == []
    loc = {s["name"]: s["location"] for s in res["solutions"]}
    assert loc[catalog.match(data.solutions[2].name).entry["name"]] == "Hệ thống khí nén"
    doc = Document(str(tmp_path / "gp.docx"))
    text = "\n".join([p.text for p in doc.paragraphs]
                     + [c.text for t in doc.tables for r in t.rows for c in r.cells])
    # GP69: 129.000 - 129.000/0,85 ; GP82: -5*2000*6/0,88
    for number in ("-22.765", "-68.182"):
        assert number in text.replace("−", "-"), number


@pytest.mark.parametrize("sheet", NEW)
def test_tc15_name_matches_own_id(cat, ids, sheet):
    entry = next(e for e in cat["solutions"] if e["id"] == ids[sheet])
    m = catalog.match(entry["name"])
    assert m.ok and m.entry["id"] == ids[sheet]


def test_tc15_gp72_category_guess(cat, ids):
    name = next(e["name"] for e in cat["solutions"] if e["id"] == ids["GP72"])
    assert catalog.guess_category(name) == "khi-nen"
    assert catalog.location_for(None, name) == "Hệ thống khí nén"


@pytest.mark.parametrize("sheet, category", [
    ("GP69", "dien"), ("GP73", "nhiet"), ("GP78", "dien"), ("GP80", "dien"), ("GP81", "quat"),
    ("GP82", "khac")])
def test_category_guess_new_names(cat, ids, sheet, category):
    name = next(e["name"] for e in cat["solutions"] if e["id"] == ids[sheet])
    assert catalog.guess_category(name) == category


def test_category_guess_evaporator_is_not_steam_trap():
    assert catalog.guess_category("Vệ sinh thiết bị bay hơi") is None


# ═════════════ TC16 ═════════════

HEADINGS = ["Nguyên lý kỹ thuật", "Cơ sở tiết kiệm năng lượng", "Nội dung thực hiện",
            "Lưu ý khi triển khai và vận hành"]
MUST_NOTE = {
    "GP68": ["kết cấu mái", "phòng cháy", "đăng ký", "bán điện dư", "chống phát ngược",
             "Biến tần"],
    "GP69": ["chỉ là chi phí", "phòng cháy", "chênh giá"],
    "GP71": ["suất công suất", "catalogue"],
    "GP75": ["nguồn cung", "độ ẩm", "tro", "bụi", "giấy phép môi trường"],
    "GP76": ["độ ẩm"],
    "GP78": ["đến hạn"],
    "GP80": ["cộng trùng", "nội vi", "quản lý tòa nhà"],
    "GP81": ["oxy hòa tan", "vi sinh"],
}
BRANDS = re.compile(r"Atlas|Ingersoll|Daikin|Trane|Carrier|Huawei|Sungrow|Tesla|Spirax|Toyota|"
                    r"Komatsu|chúng tôi|như bảng|đoàn kiểm toán|\b(?:19|20)\d\d\b|"
                    r"\b(?:số|trạm|xưởng|Chiller|MBA)\s+\d|\b[A-Z]{2,}[- ]?\d{2,}\b(?<!ISO 50001)",
                    0)


def _flat(blocks):
    for b in blocks:
        yield from b["items"] if b["t"] == "b" else [b.get("text", "")]


@pytest.mark.parametrize("sheet", NEW)
def test_tc16_narrative_structure(narr, cat, ids, sheet):
    rec = narr["items"][ids[sheet]]
    name = next(e["name"] for e in cat["solutions"] if e["id"] == ids[sheet])
    assert rec["title"] == name and rec["source"] == "" and rec["full_report"] is False
    assert rec["flags"] == [] and rec["stats"] == {}
    ht, dx = rec["hien_trang"], rec["de_xuat"]
    assert [b["t"] for b in ht] == ["p", "p"]
    assert not any(re.search(r"\d", t) or t.rstrip().endswith(":") for t in _flat(ht))
    assert 40 <= narrative.words(ht) <= 200 and 120 <= narrative.words(dx) <= 600
    assert dx[0] == {"t": "p", "text": "Từ hiện trạng nêu trên, đơn vị Kiểm toán đề xuất Công ty "
                                       f"thực hiện giải pháp: “{name}”."}
    heads = [i for i, b in enumerate(dx) if b["t"] == "h"]
    assert [dx[i]["text"] for i in heads] == HEADINGS
    assert dx[heads[2] + 1]["t"] == "b" and dx[heads[3] + 1]["t"] == "b"
    assert dx[-1]["t"] == "ph" and dx[-1]["text"].startswith("Bổ sung phương án cụ thể: ")
    assert [t for t in [*_flat(ht), *_flat(dx)] if BRANDS.search(t)] == []


def _missing_notes(dx, sheet):
    start = next(i for i, b in enumerate(dx) if b.get("text") == HEADINGS[3])
    notes = "\n".join(_flat(dx[start + 1:])).lower()
    return [w for w in MUST_NOTE[sheet] if w.lower() not in notes]


@pytest.mark.parametrize("sheet", sorted(MUST_NOTE))
def test_tc16_required_notes(narr, ids, sheet):
    assert _missing_notes(narr["items"][ids[sheet]]["de_xuat"], sheet) == []


def test_tc16_topic_statements(narr, ids, book):
    text = {s: "\n".join(_flat(narr["items"][ids[s]]["de_xuat"])) for s in NEW}
    assert "CO2" in text["GP75"] and "bằng không" in text["GP75"].replace("bằng 0", "bằng không")
    assert "mê tan" in text["GP75"] and "đinitơ oxit" in text["GP75"]
    assert "chuyển đổi nhiên liệu" in text["GP75"].lower()
    principle = text["GP80"].split(HEADINGS[0])[1].split(HEADINGS[1])[0]
    assert "ISO 50001" in principle
    # ghi chú ô E theo quyết định điều phối
    notes = {s: " | ".join(str(c.value) for c in book[s]["E"] if c.value) for s in NEW}
    assert "Giả định bơm chỉ chạy khi máy nén có tải" in notes["GP70"]
    assert "Cập nhật khi biểu giá" in notes["GP69"]
    assert "Suy giảm lấy bình quân" in notes["GP68"]


def test_tc16_checkers_reject_bad_text(narr, ids):
    """Bắt buộc fail: thương hiệu, năm, mã thiết bị phải bị bắt; thiếu lưu ý bị phát hiện."""
    for bad in ("Bộ biến tần Huawei", "từ năm 2025", "trạm 2", "máy GA90 cũ"):
        assert BRANDS.search(bad), bad
    broken = copy.deepcopy(narr["items"][ids["GP81"]]["de_xuat"])
    start = next(i for i, b in enumerate(broken) if b.get("text") == HEADINGS[3])
    broken[start + 1]["items"] = broken[start + 1]["items"][1:]        # bỏ lưu ý oxy hoà tan
    assert _missing_notes(broken, "GP81") != []


# ═════════════ TC17 ═════════════

def test_tc17_health_version():
    assert make_client().get("/api/ktnl/health").get_json()["version"] == "1.17.0"
