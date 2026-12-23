# -*- coding: utf-8 -*-
"""Vòng 9 (1.13.0): phụ kiện GP24/GP62 đúng 10%, bỏ bảng nháp, tỉ lệ theo số nhập, điện GP36.

Số kiểm tính độc lập với công thức Excel; phần tính bằng LibreOffice tự skip khi máy không có.
"""
from __future__ import annotations

import re
import subprocess

import openpyxl
import pytest
from docx import Document

from modules.ktnl import gen_gp, gp_workbook, loader_gp
from modules.ktnl.vnnum import vn_num
from tests.test_ktnl_gp_calc import INFO, SOFFICE, TPL, _json, _key
from tests.test_ktnl_gp_workbook import fill

needs_office = pytest.mark.skipif(SOFFICE is None, reason="không có LibreOffice")

BOM = "bom-05---thay-dong-co-phu-hop-voi-nang-suat"
KHAC = "khac-11---thay-dong-co-phu-hop-voi-nang-suat"
GP36 = "nhiet-07---thu-hoi-nuoc-ngung"

# GP24/GP62: (dòng đầu tiền động cơ, ô tổng đầu tư)
MOTOR = {"GP24": (45, "D30"), "GP62": (29, "D40")}
# giá trị trước vòng 9 (giống nhau ở GP24 và GP62)
OLD_O = [78, 74, 89, 79, 87, 82]
OLD_Q = [6.7, 26.8, 9.9, 6.6, 8.9, 5.1]
OLD_DRAFT = {"T7": "$", "U7": "Đầu tư", "V7": "Hoàn vốn", "V8": "=U8/T8*12",
             **{f"T{r}": f"=R{r - 1}*1600/1000000" for r in range(8, 14)},
             **{f"U{r}": f"=N{r - 1}*2" for r in range(8, 14)}}

VALVE_OLD = " và giảm tổn thất điều tiết qua van"
VALVE_NOTE = (" Mức tiết kiệm nêu trong giải pháp chỉ gồm phần tăng hiệu suất động cơ; phần giảm "
              "tổn thất điều tiết qua van chưa tính, cần đo lưu lượng và cột áp để xác định.")
CAUTIONS = {
    BOM: "Động cơ đã tính ở giải pháp này thì không tính lại ở giải pháp thay động cơ non tải.",
    KHAC: "Động cơ bơm giếng đã tính ở giải pháp thay động cơ bơm giếng thì không tính lại ở "
          "giải pháp này.",
}


def _after(narr, sid, title):
    blocks = narr["items"][sid]["de_xuat"]
    [i] = [i for i, b in enumerate(blocks) if b.get("text") == title]
    return blocks[i + 1]


def undo_v9(calc=None, narr=None, book=None):
    """Hoàn nguyên tại chỗ đúng các sửa đổi vòng 9 (để so mã băm cũ)."""
    if calc is not None:
        assert calc["solutions"][GP36]["keys"].pop("elec") == "-D23"
    if narr is not None:
        basis = _after(narr, BOM, "Cơ sở tiết kiệm năng lượng")
        assert basis["text"].endswith(VALVE_NOTE)
        head = basis["text"][:-len(VALVE_NOTE)]
        first, rest = head.split(". ", 1)
        basis["text"] = f"{first}{VALVE_OLD}. {rest}"
        for sid, text in CAUTIONS.items():
            assert _after(narr, sid, "Lưu ý khi triển khai và vận hành")["items"].pop() == text
    if book is not None:
        for sheet, price, first, last in (("GP24", "E50", 45, 49), ("GP62", "E34", 29, 33)):
            ws = book[sheet]
            assert ws[price].value == f"=IFERROR(SUM(F{first}:F{last})*10%/D{price[1:]},0)"
            ws[price] = f"=SUM(F{first}:F{last})*10%"
            for coord, value in OLD_DRAFT.items():
                assert ws[coord].value is None, (sheet, coord)
                ws[coord] = value
            for i in range(6):
                assert ws[f"O{18 + i}"].value == f"=IFERROR(O{7 + i}/P{18 + i}*100,0)"
                assert ws[f"Q{18 + i}"].value == f"=S{7 + i}"
                ws[f"O{18 + i}"], ws[f"Q{18 + i}"] = OLD_O[i], OLD_Q[i]
        assert book["GP62"]["R6"].value == "ΔE\n(kWh)"
        book["GP62"]["R6"] = "E\n(kWh)"


def _specs():
    return {c["sheet"]: c for c in _json("gp_calc.json")["solutions"].values()}


# bộ số khác ví dụ: tổng số lượng động cơ 11 (ví dụ là 6), đơn giá, công suất, hiệu suất đều khác
ALT_INFO = {"D9": 2300, "D106": 280}
ALT_QTY, ALT_PRICE = [3, 2, 4, 1, 1], [20.5, 11, 30, 18.2, 7]
ALT_M = [65, 60, 70, 68, 75, 72]        # hiệu suất cũ
ALT_N = [80, 78, 84, 82, 86, 88]        # hiệu suất mới
ALT_OLD_KW = [18, 9, 28, 14, 21, 30]    # công suất tiêu thụ hiện tại
ALT_NEW_PDM = [22, 15, 37, 18.5, 30, 45]


def _alt_cells(sheet):
    first = MOTOR[sheet][0]
    out = {"D7": 20, "D9": 70, "D11": 40, "D12": ALT_OLD_KW[0], "D17": ALT_NEW_PDM[0]}
    for i in range(6):
        out[f"M{18 + i}"], out[f"N{18 + i}"] = ALT_M[i], ALT_N[i]
        if i:
            out[f"K{7 + i}"], out[f"P{18 + i}"] = ALT_OLD_KW[i], ALT_NEW_PDM[i]
            out[f"J{7 + i}"] = 50
    for i, (q, p) in enumerate(zip(ALT_QTY, ALT_PRICE)):
        out[f"D{first + i}"], out[f"E{first + i}"] = q, p
    return out


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    if SOFFICE is None:
        pytest.skip("không có LibreOffice")
    base = tmp_path_factory.mktemp("v9")
    calc = _json("gp_calc.json")
    paths = []
    for name in ("base", "alt"):
        wb = openpyxl.load_workbook(TPL / "gp_calc.xlsx")
        for coord, (_label, example) in calc["info"].items():
            wb[INFO][coord] = example
        for sheet, spec in _specs().items():
            if sheet in ("GP24", "GP62", "GP36"):
                for coord, (_label, kind, example) in spec["inputs"].items():
                    if kind == "nhap":
                        wb[sheet][coord] = example
        if name == "alt":
            for coord, value in ALT_INFO.items():
                wb[INFO][coord] = value
            for sheet in MOTOR:
                for coord, value in _alt_cells(sheet).items():
                    wb[sheet][coord] = value
        paths.append(base / f"{name}.xlsx")
        wb.save(paths[-1])
    subprocess.run([SOFFICE, f"-env:UserInstallation={(base / 'profile').as_uri()}",
                    "--headless", "--convert-to", "xlsx", "--outdir", str(base / "out"),
                    *map(str, paths)], check=True, capture_output=True, timeout=400)
    return {n: openpyxl.load_workbook(base / "out" / f"{n}.xlsx", data_only=True)
            for n in ("base", "alt")}


@pytest.mark.parametrize("sheet", list(MOTOR))
def test_accessory_is_ten_percent_with_other_numbers(runs, sheet):
    wb, (first, total) = runs["alt"], MOTOR[sheet]
    ws = wb[sheet]
    motors = sum(q * p for q, p in zip(ALT_QTY, ALT_PRICE))
    acc = first + 5
    assert ws[f"D{acc}"].value == sum(ALT_QTY) == 11
    assert ws[f"F{acc}"].value == pytest.approx(motors * 0.10, rel=1e-9)
    assert ws[total].value == pytest.approx(motors * 1.10 * 1.12, rel=1e-9)
    kwh = sum(k * (1 - m / n) for k, m, n in zip(ALT_OLD_KW, ALT_M, ALT_N)) * 20 * 280 * 0.70
    assert _key(wb, _specs(), sheet, "elec") == pytest.approx(kwh, rel=1e-6)


@pytest.mark.parametrize("sheet", list(MOTOR))
def test_example_investment_and_saving(runs, sheet):
    wb, specs = runs["base"], _specs()
    assert _key(wb, specs, sheet, "invest") == pytest.approx(254.28, abs=0.005)
    assert _key(wb, specs, sheet, "elec") == pytest.approx(74_720, abs=1)


@pytest.mark.parametrize("sheet", list(MOTOR))
def test_ratio_columns_follow_inputs(runs, sheet):
    ws = runs["alt"][sheet]
    for i in range(6):
        new_kw = ALT_OLD_KW[i] * ALT_M[i] / ALT_N[i]
        assert ws[f"O{18 + i}"].value == pytest.approx(new_kw / ALT_NEW_PDM[i] * 100, rel=1e-9)
        assert ws[f"Q{18 + i}"].value == pytest.approx((1 - ALT_M[i] / ALT_N[i]) * 100, rel=1e-9)


@pytest.mark.parametrize("sheet", list(MOTOR))
def test_draft_table_removed_and_delta_header(sheet):
    ws = openpyxl.load_workbook(TPL / "gp_calc.xlsx")[sheet]
    assert [c.coordinate for r in ws["T5:V13"] for c in r
            if c.value is not None or c.has_style and c.border.left.style] == []
    assert ws["R6"].value == "ΔE\n(kWh)"


def test_narrative_no_double_count():
    narr = _json("gp_narrative.json")
    for sid, text in CAUTIONS.items():
        items = _after(narr, sid, "Lưu ý khi triển khai và vận hành")["items"]
        assert items.count(text) == 1
    basis = _after(narr, BOM, "Cơ sở tiết kiệm năng lượng")["text"]
    assert VALVE_OLD not in basis and basis.endswith(VALVE_NOTE)


# ═════════════ GP36: điện chạy bơm trong bảng Tổng hợp và Word ═════════════

def _word(tmp_path, ids):
    built = gp_workbook.build_workbook(ids, str(tmp_path / "a.xlsx"))
    fill(built, tmp_path / "filled.xlsx")
    subprocess.run([SOFFICE, f"-env:UserInstallation={(tmp_path / 'p').as_uri()}", "--headless",
                    "--convert-to", "xlsx", "--outdir", str(tmp_path / "out"),
                    str(tmp_path / "filled.xlsx")], check=True, capture_output=True, timeout=240)
    out = str(tmp_path / "out" / "filled.xlsx")
    data = loader_gp.load_gp(out, strict=True)
    gen_gp.generate_gp(out, str(tmp_path / "gp.docx"))
    return out, data, Document(str(tmp_path / "gp.docx"))


@needs_office
def test_gp36_summary_and_word(tmp_path):
    out, data, doc = _word(tmp_path, [GP36, BOM])
    wb = openpyxl.load_workbook(out, data_only=True)
    [ws] = [w for w in wb if w["B23"].value == "Tiêu thụ điện trong năm"]
    pump = ws["D23"].value
    assert pump > 0
    by_id = {s.entry_id: s for s in data.solutions if not s.noi_vi}
    assert by_id[GP36].save_elec_kwh == pytest.approx(-pump, rel=1e-9)
    # tổng gồm cả giải pháp nội vi tự thêm vào file
    assert by_id[BOM].save_elec_kwh > 0
    total = sum(s.save_elec_kwh or 0 for s in data.solutions if s is not by_id[GP36]) - pump
    assert data.totals()["save_elec_kwh"] == pytest.approx(total, rel=1e-9)

    [table] = [t for t in doc.tables if t.rows[-1].cells[0].text == "Tổng"
               and "Điện" in t.rows[1].cells[2].text]
    column = [r.cells[2].text.replace("−", "-") for r in table.rows]
    assert vn_num(-pump, 1).replace("−", "-") in column
    assert column[-1] == vn_num(total, 1).replace("−", "-")
    text = "\n".join(p.text for p in doc.paragraphs).replace("−", "-")
    assert not re.search(r"tiết kiệm[^.;]{0,20}-\d[\d.,]* kWh", text)


@needs_office
def test_gp36_alone_never_says_negative_saving(tmp_path):
    _out, _data, doc = _word(tmp_path, [GP36])
    text = "\n".join(p.text for p in doc.paragraphs).replace("−", "-")
    bad = [s for s in re.split(r"(?<=\.)\s", text) if re.search(r"tiết kiệm[^;]{0,20}-\d", s)]
    assert bad == []


@pytest.mark.parametrize("kwh,wanted", [
    (-500.0, "TOE/năm (đã trừ phần điện tăng thêm 500"),
    (500.0, "tiềm năng tiết kiệm 500"),
])
def test_total_sentence_when_electricity_increases(tmp_path, monkeypatch, kwh, wanted):
    from tests.test_ktnl_gp_layouts import make_gp, sol
    path = tmp_path / "g.xlsx"
    make_gp(path, [sol(1, invest=200.0, save_cost=50.0)])
    totals = loader_gp.GpData.totals
    monkeypatch.setattr(loader_gp.GpData, "totals",
                        lambda self: {**totals(self), "save_elec_kwh": kwh})
    out = str(tmp_path / "o.docx")
    gen_gp.generate_gp(str(path), out)
    text = next(p.text for p in Document(out).paragraphs if p.text.startswith("Tổng hợp lại"))
    assert wanted in text and "-500" not in text
