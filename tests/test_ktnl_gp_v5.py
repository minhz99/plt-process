# -*- coding: utf-8 -*-
"""Nghiệm thu vòng 5: 6 bảng tính GP83-GP88 cho mô tả đã có, dọn thư viện.

Số kiểm tay viết độc lập theo kế hoạch; phần tính bằng LibreOffice tự skip khi máy không có.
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

from modules.ktnl import catalog, finance, gen_gp, gp_workbook, loader_gp
from tests.test_ktnl_gp_calc import INFO, SOFFICE, TPL, _detail_row, _json, _key
from tests.test_ktnl_gp_v9 import undo_v9
from tests.test_ktnl_gp_v11 import NEW_V11
from tests.test_ktnl_gp_v12 import NEW_V12
from tests.test_ktnl_gp_workbook import fill

NEW_V5 = [f"GP{i}" for i in range(83, 89)]
NARRATIVE_ONLY = "md-06---phoi-hop-cap-than-tu-dong"
HEDGED = ("nhiet-11---eplus---che-pham-sinh-hoc", "lanh-02---beone")
needs_office = pytest.mark.skipif(SOFFICE is None, reason="không có LibreOffice")

# mã băm của GP01-GP82 ở bản c279f7f (capex: đã bỏ dòng tiêu đề; mô tả: trừ đoạn Nguyên lý)
CALC82 = "a0ad804a37231e4df3c3b9357aaf668d84e9b4307257ecdb4da6b848138d84d4"
CAT82 = "2c0990a787b3c67a8bdccc4519c0d083347661d22b1b8d656146314bf85dc8e2"
NARR82 = "99b21f8e0aa824131bf6c842da0ee4622084f1692eac621cb886dc5c417824f1"
CELLS82 = "4dafb8ddfe2e8a89a7801cb2be1b3179ae7cf71a251d12a312e85ae546f68bfe"

# ô cũ được phép đổi: (sheet, ô) -> giá trị trước vòng 5
GP61_B = {"B12": "Điện năng tiêu thụ trước khi thực hiện giải pháp",
          "B14": "Hiệu quả của phim dán cách nhiệt",
          "B17": "Điện năng tiêu thụ của hệ thống điều hòa sau khi thực hiện giải pháp"}
OLD_CELL = {("GP36", "D26"): "=D25/0.85", **{("GP61", c): v for c, v in GP61_B.items()}}

# số kiểm tay (INFO: điện 2000 đ/kWh, dầu 19000 đ/lít, 300 ngày, 24 giờ)
LITRES = 209_300 * 3600 / 42705 / 0.85 / 850 * 1000
HAND = {  # sheet: (điện kWh, dầu lít, chi phí triệu, đầu tư triệu, O&M %)
    "GP83": (100_800, None, 201.6, 250, 3),
    "GP84": (-62_790, LITRES, (LITRES * 19000 - 62_790 * 2000) / 1e6, 62 * 8, 2),
    "GP85": (-209_300 * 1.1 / 0.98, LITRES,
             (LITRES * 19000 - 209_300 * 1.1 / 0.98 * 1166) / 1e6, 131 * 1.5 + 20 * 5, 2),
    "GP86": (45_000, None, 60.0, 120, 5),
    "GP87": (40_089.6, None, 80.1792, 85, 2),
    "GP88": (19_500, None, 39.0, 240, 1),
}

# vòng 6 (1.9.1): chín ghi chú cột E (trước đó đều trống) và một rào đón ở lanh-02
NOTES_V6 = {("GP71", "E12"): "Bình quân trong thời gian máy chạy, không lấy bình quân cả năm",
            ("GP71", "E15"): "Lấy theo bảng dữ liệu của nhà sản xuất ở cùng áp suất",
            ("GP74", "E12"): "Bình quân trong thời gian lò chạy, không lấy bình quân cả năm",
            ("GP76", "E12"): "Bình quân trong thời gian áp dụng, không lấy bình quân cả năm",
            ("GP77", "E12"): "Bình quân trong thời gian Chiller chạy, không lấy bình quân cả năm",
            ("GP82", "E10"): "Lấy từ sổ cấp dầu chia cho giờ chạy",
            ("GP82", "E12"): "Tính tại đầu ra ắc quy, chưa gồm tổn thất sạc",
            ("GP86", "E10"): "Bình quân trong các giờ nắng nóng có phun sương",
            ("GP88", "E12"): "Đo độ rọi thực tế theo giờ để xác định"}
HEDGE_V6 = "Theo nhà cung cấp, điện năng giảm nhờ "


def _sha(o):
    return hashlib.sha256(json.dumps(o, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), default=str).encode()).hexdigest()


def undo_v5(calc, cat, narr, book):
    """Hoàn nguyên đúng các sửa đổi mục B trên bản sao (dùng cả cho mã băm vòng 3)."""
    calc, cat, narr = copy.deepcopy((calc, cat, narr))
    undo_v9(calc, narr)
    sheets = {c["sheet"]: (sid, c) for sid, c in calc["solutions"].items()}
    entries = {e["id"]: e for e in cat["solutions"]}
    gp07, gp61 = sheets["GP07"], sheets["GP61"]
    assert gp07[1]["inputs"]["D13"][2] == 55
    gp07[1]["inputs"]["D13"][2] = 10
    gp61[1]["inputs"]["D14"][0] = GP61_B["B14"]
    [p] = [p for g in entries[gp07[0]]["groups"] for p in g["params"]
           if p["label"] == "Thời gian có tải trung bình"]
    assert p["default"] == 55
    p["default"] = 10
    changed = 0
    for g in entries[gp61[0]]["groups"]:
        for p in g["params"]:
            for old in GP61_B.values():
                if p["label"].startswith(old + " ("):
                    p["label"], changed = old, changed + 1
    assert changed == 3
    for key in HEDGED:
        blocks = narr["items"][key]["de_xuat"]
        a = next(i for i, b in enumerate(blocks) if b.get("text") == "Nguyên lý kỹ thuật") + 1
        z = next(i for i in range(a, len(blocks)) if blocks[i]["t"] == "h")
        del blocks[a:z]
    [b] = [b for b in narr["items"]["lanh-02---beone"]["de_xuat"]
           if b.get("text", "").startswith(HEDGE_V6)]
    assert not re.search(r"\d", b["text"])
    b["text"] = "Điện năng giảm nhờ " + b["text"][len(HEDGE_V6):]
    copy_book = openpyxl.load_workbook(TPL / "gp_calc.xlsx")
    for (sheet, coord), old in OLD_CELL.items():
        copy_book[sheet][coord] = old
    for (sheet, coord), note in NOTES_V6.items():
        assert copy_book[sheet][coord].value == note, (sheet, coord)
        copy_book[sheet][coord] = None
    undo_v9(book=copy_book)
    return calc, cat, narr, copy_book


def _data():
    return (_json("gp_calc.json"), _json("gp_catalog.json"), _json("gp_narrative.json"),
            openpyxl.load_workbook(TPL / "gp_calc.xlsx"))


@pytest.fixture(scope="module")
def specs():
    return {c["sheet"]: c for c in _json("gp_calc.json")["solutions"].values()}


@pytest.fixture(scope="module")
def ids():
    return {c["sheet"]: sid for sid, c in _json("gp_calc.json")["solutions"].items()}


# ═════════════ TC1, TC4 ═════════════

def test_tc1_only_md06_is_narrative_only(ids):
    lib = catalog.load_catalog()["solutions"]
    assert len(lib) == len({e["id"] for e in lib}) == 97
    assert [e["id"] for e in lib if e.get("narrative_only")] == [NARRATIVE_ONLY]
    narr = _json("gp_narrative.json")
    for sheet in NEW_V5:
        sid = ids[sheet]
        assert narr["by_catalog"][sid] == sid == narr["items"][sid]["catalog_id"]


def test_tc4_old_82_only_changed_section_b():
    calc, cat, narr, book = undo_v5(*_data())
    new = {sid for sid, c in calc["solutions"].items() if c["sheet"] in NEW_V5}
    assert len(new) == 6
    new |= {sid for sid, c in calc["solutions"].items() if c["sheet"] in NEW_V11 + NEW_V12}
    old = dict(calc, solutions={k: v for k, v in calc["solutions"].items() if k not in new})
    assert _sha(old) == CALC82
    assert _sha(sorted((e for e in cat["solutions"] if e["id"] not in new),
                       key=lambda e: e["id"])) == CAT82
    assert _sha([{k: v for k, v in narr[n].items() if k not in new}
                 for n in ("items", "by_catalog")]) == NARR82
    assert _sha([[ws.title, [[c.coordinate, c.value] for r in ws.iter_rows() for c in r
                             if c.value is not None]]
                 for ws in book if ws.title not in NEW_V5 + NEW_V11 + NEW_V12]) == CELLS82


def test_section_b_new_values():
    _calc, cat, narr, book = _data()
    assert book["GP36"]["D26"].value == "=D25/('Thong tin chung'!D105/1000)"
    for coord, old in GP61_B.items():
        assert book["GP61"][coord].value.startswith(old + " (")
    assert not [c["item"] for e in cat["solutions"] for c in e.get("capex") or []
                if str(c["item"]).startswith("Bảng tính phân tích kinh tế")]
    for key in HEDGED:
        blocks = narr["items"][key]["de_xuat"]
        a = next(i for i, b in enumerate(blocks) if b.get("text") == "Nguyên lý kỹ thuật") + 1
        z = next(i for i in range(a, len(blocks)) if blocks[i]["t"] == "h")
        text = " ".join(b["text"] for b in blocks[a:z])
        assert "Theo nhà cung cấp" in text and "đối chứng" in text
        assert not re.search(r"\d", text), key


# ═════════════ TC2, TC3: tính bằng LibreOffice ═════════════

@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    if SOFFICE is None:
        pytest.skip("không có LibreOffice")
    base = tmp_path_factory.mktemp("v5")
    calc = _json("gp_calc.json")
    paths = []
    for name in ("base", "blank", "alt"):
        wb = openpyxl.load_workbook(TPL / "gp_calc.xlsx")
        for coord, (_label, example) in calc["info"].items():
            wb[INFO][coord] = example
        for spec in calc["solutions"].values():
            for coord, (_label, kind, example) in spec["inputs"].items():
                if kind == "nhap" and not (name == "blank" and spec["sheet"] in NEW_V5):
                    wb[spec["sheet"]][coord] = example
        if name == "alt":
            for coord, value in INFO_ALT.items():
                wb[INFO][coord] = value
            for sheet, changes in ALT.items():
                for coord, value in changes.items():
                    wb[sheet][coord] = value
        paths.append(base / f"{name}.xlsx")
        wb.save(paths[-1])
    subprocess.run([SOFFICE, f"-env:UserInstallation={(base / 'profile').as_uri()}",
                    "--headless", "--convert-to", "xlsx", "--outdir", str(base / "out"),
                    *map(str, paths)], check=True, capture_output=True, timeout=400)
    return {n: openpyxl.load_workbook(base / "out" / f"{n}.xlsx", data_only=True)
            for n in ("base", "blank", "alt")}


def _eco_row(ws, needle):
    return next(ws.cell(r, 4).value for r in range(1, _detail_row(ws))
                if needle in str(ws.cell(r, 2).value or ""))


def _errors(ws):
    return [(c.coordinate, c.value) for row in ws.iter_rows() for c in row
            if isinstance(c.value, str) and c.value.startswith(("#", "Err:"))]


@pytest.mark.parametrize("sheet", NEW_V5)
def test_tc2_hand_numbers_and_finance(runs, specs, sheet):
    wb = runs["base"]
    ws = wb[sheet]
    elec, litres, cost, invest, om_rate = HAND[sheet]
    assert _errors(ws) == []
    assert _key(wb, specs, sheet, "elec") == pytest.approx(elec, rel=1e-6)
    assert _key(wb, specs, sheet, "cost") == pytest.approx(cost, rel=1e-6)
    assert _key(wb, specs, sheet, "invest") == pytest.approx(invest, rel=1e-6)
    toe, co2 = elec * 0.0001543, elec / 1000 * 0.6187
    if litres is not None:
        assert _key(wb, specs, sheet, "fuel") == pytest.approx(litres, rel=1e-6)
        tonnes = litres * 850 / 1e6
        toe += tonnes * 42705 / 41868
        co2 += tonnes * 73000 * 42705 / 1e9
    assert _key(wb, specs, sheet, "toe") == pytest.approx(toe, rel=1e-6)
    assert _key(wb, specs, sheet, "co2") == pytest.approx(co2, rel=1e-6)
    om = _eco_row(ws, "Chi phí vận hành")
    assert om == pytest.approx(invest * om_rate / 100, rel=1e-9)
    ref = finance.analyse(invest, cost, om_year1=om, lifetime=_eco_row(ws, "Tuổi thọ"),
                          discount=_eco_row(ws, "Hệ số chiết khấu") / 100)
    assert _eco_row(ws, "hiện tại thuần") == pytest.approx(ref.npv, rel=1e-3)
    assert _eco_row(ws, "lợi ích/chi phí") == pytest.approx(ref.bc, rel=1e-3)
    assert _eco_row(ws, "nội tại") == pytest.approx(ref.irr * 100, rel=1e-3)
    assert _eco_row(ws, "hoàn vốn giản đơn") == pytest.approx(invest / cost * 12, rel=1e-3)
    assert _eco_row(ws, "hoàn vốn chiết khấu") == pytest.approx(
        ref.discounted_payback_months, rel=1e-3)


# bộ số thứ hai: đổi cả ô 'nhap' lẫn hệ số 'giu' để công thức không khớp nhờ trùng hợp
INFO_ALT = {"D9": 2300, "D11": 21000, "D106": 280, "D107": 16}
ALT = {
    "GP83": {"D10": 65, "D12": 7, "D13": 33, "D14": 45, "D16": 28, "E27": 3.2},
    "GP84": {"D9": 13, "D10": 22, "D11": 65, "D12": 78, "D14": 3.1, "D15": 8, "D16": 9,
             "E29": 9.5},
    "GP85": {"D8": 1250, "D10": 13, "D11": 22, "D12": 65, "D13": 78, "D15": 95, "D16": 7,
             "D17": 5, "E30": 1.8, "E31": 6},
    "GP86": {"D7": 1400, "D8": 18000, "D10": 320, "D12": 4.5, "D13": 2.6, "D14": 2.2,
             "D15": 1.7, "E27": 150},
    "GP87": {"D10": 70, "D12": 420, "D13": 58, "D14": 2100, "D15": 300, "D17": 390, "D18": 24,
             "D19": 140, "D20": 55, "D21": 75, "E33": 0.32, "E34": 22},
    "GP88": {"D9": 14, "D10": 8, "D12": 55, "D13": 26, "E22": 7.5},
}


def physics(sheet, v):
    """Các đại lượng tính từ nguyên lý vật lý, không đọc công thức trong file Excel."""
    pe, pdo = INFO_ALT["D9"], INFO_ALT["D11"]
    days, hours = INFO_ALT["D106"], INFO_ALT["D106"] * INFO_ALT["D107"]

    def result(kwh, invest, cost=None, litres=None):
        out = dict(elec=kwh, toe=kwh * 0.0001543, co2=kwh / 1000 * 0.6187,
                   cost=kwh * pe / 1e6 if cost is None else cost, invest=invest)
        if litres is not None:
            tonnes = litres * 850 / 1e6
            out["fuel"] = litres
            out["toe"] += tonnes * 42705 / 41868
            out["co2"] += tonnes * 73000 * 42705 / 1e9
        return out

    def water():  # nhiệt hữu ích kWh/năm và lít dầu lò cũ phải đốt
        kj = v["D9" if sheet == "GP84" else "D10"] * 1000 * 4.186 * days
        kj *= (v["D11"] - v["D10"]) if sheet == "GP84" else (v["D12"] - v["D11"])
        eff = v["D12" if sheet == "GP84" else "D13"] / 100
        return kj / 3600, kj / eff / 42705 / 850 * 1000

    if sheet == "GP83":
        run = hours * v["D10"] / 100
        kwh = v["D12"] * v["D13"] * v["D14"] / 100 * v["D16"] / 100 * run
        return result(kwh, v["D12"] * v["D13"] * v["E27"])
    if sheet == "GP84":
        heat, litres = water()
        used = heat * (1 + v["D15"] / 100) / v["D14"]
        size = math.ceil(heat * (1 + v["D15"] / 100) / (days * v["D16"]))
        return result(-used, size * v["E29"], (litres * pdo - used * pe) / 1e6, litres)
    if sheet == "GP85":
        heat, litres = water()
        used = heat * (1 + v["D16"] / 100) / (v["D15"] / 100)
        size = math.ceil(used / (days * v["D17"]))
        return result(-used, size * v["E30"] + v["D10"] * v["E31"],
                      (litres * pdo - used * v["D8"]) / 1e6, litres)
    if sheet == "GP86":
        kwh = (v["D10"] * v["D12"] * v["D13"] / 100 - v["D14"]) * v["D7"]
        return result(kwh, v["E27"], (kwh * pe - v["D15"] * v["D7"] * v["D8"]) / 1e6)
    if sheet == "GP87":
        run = hours * v["D10"] / 100
        kwh = (v["D12"] * v["D13"] - v["D17"] * v["D18"]) / 1000 * run
        return result(kwh, v["D17"] * v["E33"] + v["E34"])
    if sheet == "GP88":
        return result(v["D9"] * v["D10"] * days * v["D12"] / 100, v["D13"] * v["E22"])
    raise AssertionError(sheet)


@pytest.mark.parametrize("sheet", NEW_V5)
def test_tc2_physics_other_inputs(runs, specs, sheet):
    wb, v = runs["alt"], ALT[sheet]
    assert set(v) >= {c for c, i in specs[sheet]["inputs"].items() if i[1] == "nhap"}
    assert all(v[c] != specs[sheet]["inputs"][c][2] for c in v)
    want = physics(sheet, v)
    assert set(specs[sheet]["keys"]) - {"fuel_unit"} == set(want)
    assert _errors(wb[sheet]) == []
    for name, value in want.items():
        assert _key(wb, specs, sheet, name) == pytest.approx(value, rel=1e-6), name
    if sheet == "GP87":
        lux = (v["D17"] * v["D18"] * v["D19"] * v["D20"] / 100 * v["D21"] / 100) / v["D14"]
        assert wb[sheet]["D23"].value == pytest.approx(lux, rel=1e-6)


def test_tc2_gp87_lux_and_gp07_saving(runs, specs):
    assert any(c.value == pytest.approx(209.664) for r in runs["base"]["GP87"] for c in r
               if isinstance(c.value, float))
    share = (_key(runs["base"], specs, "GP07", "elec")
             / runs["base"]["GP07"]["D19"].value)
    assert 0.05 <= share <= 0.40


@pytest.mark.parametrize("sheet", NEW_V5)
def test_tc3_blank_inputs_have_no_error(runs, specs, sheet):
    assert any(v[1] == "nhap" for v in specs[sheet]["inputs"].values())
    assert _errors(runs["blank"][sheet]) == []


# ═════════════ TC5 ═════════════

@needs_office
def test_tc5_round_trip_to_word(tmp_path, ids):
    chosen = [ids[s] for s in NEW_V5]
    res = gp_workbook.build_workbook(chosen, str(tmp_path / "a.xlsx"))
    fill(res, tmp_path / "filled.xlsx")
    subprocess.run([SOFFICE, f"-env:UserInstallation={(tmp_path / 'p').as_uri()}", "--headless",
                    "--convert-to", "xlsx", "--outdir", str(tmp_path / "out"),
                    str(tmp_path / "filled.xlsx")], check=True, capture_output=True, timeout=240)
    out = str(tmp_path / "out" / "filled.xlsx")
    data = loader_gp.load_gp(out, strict=True)
    assert data.warnings == []
    assert [s.entry_id for s in data.solutions if not s.noi_vi] == chosen
    got = gen_gp.generate_gp(out, str(tmp_path / "gp.docx"))
    assert [w for w in got["warnings"] if not w.startswith("Thiếu hình")] == []
    doc = Document(str(tmp_path / "gp.docx"))
    text = "\n".join([p.text for p in doc.paragraphs]
                     + [c.text for t in doc.tables for r in t.rows for c in r.cells])
    text = text.replace("−", "-")
    # điện GP83, 84, 85, 86, 87, 88; dầu; TOE và CO2 âm của GP85
    for number in ("100.800", "-62.790", "-234.929", "45.000", "40.090", "19.500", "24.421",
                   "-15,1", "-80,6"):
        assert number in text, number


def test_tc5_api_download_has_own_sheet_per_solution(ids):
    from tests.test_ktnl_gp_layouts import make_client
    res = make_client().post("/api/ktnl/gp-workbook", json={"ids": [ids[s] for s in NEW_V5]})
    assert res.status_code == 200
    names = openpyxl.load_workbook(io.BytesIO(res.data), read_only=True).sheetnames
    assert [n.split(" - ")[0] for n in names if n[0].isdigit()] == [str(i) for i in range(1, 8)]
