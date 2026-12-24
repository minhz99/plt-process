# -*- coding: utf-8 -*-
"""Vòng 10 (1.14.0): bộ tính công thức `xlsx_calc` (toán tử, hàm, lỗi, vòng lặp, ghi file)."""
from __future__ import annotations

import math
import zipfile

import openpyxl
import pytest
from openpyxl.styles import Font, PatternFill

from modules.ktnl.xlsx_calc import Calc, XlError, write_cached

# Bảng dữ liệu dùng chung: A = số tăng dần, B = chữ, C = số tương ứng; E1 trống.
DATA = {"A1": 10, "A2": 20, "A3": 30, "B1": "Táo", "B2": "cam", "B3": "12",
        "C1": 1, "C2": 2, "C3": 3, "D1": True, "D2": "=1/0"}


def run(formula: str, **cells):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    for coord, value in {**DATA, **cells, "Z1": formula}.items():
        ws[coord] = value
    out = Calc(wb).value("S", "Z1")
    return out.code if isinstance(out, XlError) else out


def check(formula, want):
    got = run(formula)
    if isinstance(want, bool):
        assert got is want, (formula, got)
    elif isinstance(want, str):
        assert got == want, (formula, got)
    else:
        assert type(got) in (int, float), (formula, got)
        assert got == pytest.approx(want, rel=1e-7), (formula, got)


@pytest.mark.parametrize("formula, want", [
    # thứ tự ưu tiên và kết hợp
    ("=1+2*3", 7), ("=(1+2)*3", 9), ("=10-4-3", 3), ("=100/10/5", 2),
    ("=-2^2", 4), ("=0-2^2", -4), ("=2^3^2", 64), ("=2*3^2", 18), ("=2^-1", 0.5),
    ("=--3", 3), ("=+5-+2", 3), ('=1&2+3', "15"), ('="a"&"b"="AB"', True),
    ("=1+1=2", True),
    # phần trăm
    ("=50%", 0.5), ("=200*10%", 20), ("=-50%", -0.5), ("=A1%", 0.1), ("=2^200%", 4),
    # so sánh
    ("=1<2", True), ("=2<=1", False), ("=2>=2", True), ("=1<>1", False),
    ('="abc"="ABC"', True), ('="a"<"B"', True), ('=999<"1"', True), ('="zzz"<TRUE', True),
    ("=TRUE=1", False), ("=0.1+0.2=0.3", True),
    # ô trống
    ("=E1+1", 1), ("=E1", 0), ('=E1&"x"', "x"), ('=E1=""', True), ("=E1=0", True),
    ("=E1*5", 0),
    # chữ
    ('="12"+1', 13), ('="50%"*2', 1), ("=B3*2", 24), ('="abc"+1', "#VALUE!"),
    ("=B1*2", "#VALUE!"), ('="a""b"', 'a"b'), ("=1.5&\"\"", "1.5"), ('=2&""', "2"),
    ('=TRUE&""', "TRUE"), ("=D1+1", 2),
])
def test_operators(formula, want):
    check(formula, want)


@pytest.mark.parametrize("formula, want", [
    ("=1/0", "#DIV/0!"), ("=A1/E1", "#DIV/0!"), ("=D2+1", "#DIV/0!"), ('=D2&"x"', "#DIV/0!"),
    ("=D2=1", "#DIV/0!"), ("=-D2", "#DIV/0!"), ("=SUM(A1,D2)", "#DIV/0!"),
    ("=SUM(D1:D2)", "#DIV/0!"), ("=IF(D2,1,2)", "#DIV/0!"), ("=#N/A", "#N/A"),
    ("=#N/A+1/0", "#N/A"), ("=0^0", "#NUM!"), ("=0^-1", "#DIV/0!"), ("=(-8)^0.5", "#NUM!"),
    ("=10^400", "#NUM!"), ("=1E308*10", "#NUM!"), ("=NOSUCHFUNC(1)", "#NAME?"),
    ("=TenVung+1", "#NAME?"), ("=KhongCo!A1", "#REF!"), ("=#REF!+1", "#REF!"),
    ("=1+", "#NAME?"),
])
def test_errors_propagate(formula, want):
    check(formula, want)


@pytest.mark.parametrize("formula, want", [
    ('=IF(A1>5,"to","nhỏ")', "to"), ('=IF(A1>50,"to","nhỏ")', "nhỏ"),
    ("=IF(FALSE,1)", False), ("=IF(TRUE,,9)", 0), ("=IF(FALSE,9,)", 0),
    ("=IF(TRUE,1,1/0)", 1), ("=IF(FALSE,1/0,2)", 2), ("=IF(TRUE,7,NOSUCH())", 7),
    ("=IFERROR(1/0,5)", 5), ("=IFERROR(D2,5)", 5), ("=IFERROR(A1,5)", 10),
    ("=IFERROR(NOSUCH(),5)", 5), ('=IFERROR(1/0,"")', ""),
    ("=AND(TRUE,1)", True), ("=AND(TRUE,0)", False), ("=AND(A1:A3)", True),
    ("=OR(FALSE,0)", False), ("=OR(FALSE,A1>5)", True), ("=OR(B1:B2)", "#VALUE!"),
    ("=NOT(TRUE)", False), ("=NOT(0)", True), ('=NOT("x")', "#VALUE!"),
    ("=SUM(A1:A3)", 60), ("=SUM(A1:E3)", "#DIV/0!"), ("=SUM(A1:C3)", 66),
    ('=SUM("5",TRUE,1)', 7), ('=SUM("x")', "#VALUE!"), ("=SUM(E1:E3)", 0),
    ("=MIN(A1:C3)", 1), ("=MAX(A1:C3)", 30), ("=MIN(E1:E3)", 0), ("=MAX(-5,-2)", -2),
    ("=AVERAGE(A1:C3)", 11), ("=AVERAGE(B1:B3)", "#DIV/0!"), ("=AVERAGE(1,2,6)", 3),
    ("=INDEX(A1:C3,2,3)", 2), ("=INDEX(A1:A3,3)", 30), ("=INDEX(A1:C1,3)", 1),
    ("=SUM(INDEX(A1:C3,0,1))", 60), ("=INDEX(A1:C3,4,1)", "#REF!"),
    ("=INDEX(A1:C3,-1,1)", "#VALUE!"),
    ("=MATCH(20,A1:A3,0)", 2), ("=MATCH(25,A1:A3)", 2), ("=MATCH(25,A1:A3,1)", 2),
    ("=MATCH(30,A1:A3,1)", 3), ("=MATCH(9,A1:A3,1)", "#N/A"), ("=MATCH(25,A1:A3,0)", "#N/A"),
    ('=MATCH("CAM",B1:B3,0)', 2), ("=MATCH(12,B1:B3,0)", "#N/A"),
    ("=VLOOKUP(20,A1:C3,3,FALSE)", 2), ("=VLOOKUP(29,A1:C3,3)", 2),
    ('=VLOOKUP(10,A1:C3,2,0)', "Táo"), ("=VLOOKUP(5,A1:C3,2,TRUE)", "#N/A"),
    ("=VLOOKUP(25,A1:C3,2,FALSE)", "#N/A"), ("=VLOOKUP(10,A1:C3,4,FALSE)", "#REF!"),
    ("=VLOOKUP(10,A1:C3,0,FALSE)", "#VALUE!"),
    ('=HLOOKUP("táo",B1:C3,2,FALSE)', "cam"), ("=HLOOKUP(10,A1:C3,3,FALSE)", 30),
    # giá trị theo tài liệu Excel
    ("=LOG10(1000)", 3), ("=LOG10(0)", "#NUM!"), ("=LN(86)", 4.4543473), ("=LN(-1)", "#NUM!"),
    ("=EXP(1)", 2.71828183), ("=EXP(2)", 7.3890561), ("=EXP(1000)", "#NUM!"),
    ("=ABS(-4)", 4), ("=ABS(4)", 4), ("=SQRT(16)", 4), ("=SQRT(-1)", "#NUM!"),
    ("=PI()", math.pi), ("=SIN(PI()/2)", 1), ("=SIN(30*PI()/180)", 0.5), ("=SIN(1.047)", 0.8659266),
    ("=COS(1.047)", 0.5001711), ("=COS(60*PI()/180)", 0.5), ("=TAN(0.785)", 0.99920399),
    ("=ACOS(-0.5)", 2.0943951), ("=ACOS(2)", "#NUM!"),
    ("=ROUND(2.15,1)", 2.2), ("=ROUND(2.149,1)", 2.1), ("=ROUND(-1.475,2)", -1.48),
    ("=ROUND(2.5,0)", 3), ("=ROUND(-2.5,0)", -3), ("=ROUND(21.5,-1)", 20),
    ("=ROUND(1.005,2)", 1.01),
    ("=ROUNDUP(3.2,0)", 4), ("=ROUNDUP(3.14159,3)", 3.142), ("=ROUNDUP(-3.14159,1)", -3.2),
    ("=ROUNDUP(31415.92654,-2)", 31500),
    ("=ROUNDDOWN(3.2,0)", 3), ("=ROUNDDOWN(76.9,0)", 76), ("=ROUNDDOWN(3.14159,3)", 3.141),
    ("=ROUNDDOWN(-3.14159,1)", -3.1), ("=ROUNDDOWN(31415.92654,-2)", 31400),
    ("=NPV(10%,-10000,3000,4200,6800)", 1188.4434), ("=ROUND()", "#VALUE!"),
])
def test_functions(formula, want):
    check(formula, want)


@pytest.mark.parametrize("flows, guess, want", [
    ([-70000, 12000, 15000, 18000, 21000, 26000], None, 0.0866309),
    ([-70000, 12000, 15000, 18000, 21000], None, -0.0212448),
    ([-70000, 12000, 15000], -0.1, -0.4435069),
    ([-100, 110], None, 0.1),
    ([100, 200], None, "#NUM!"),
    ([-100, -200], None, "#NUM!"),
])
def test_irr(flows, guess, want):
    cells = {f"H{i}": v for i, v in enumerate(flows, 1)}
    tail = "" if guess is None else f",{guess}"
    got = run(f"=IRR(H1:H{len(flows)}{tail})", **cells)
    assert got == (want if isinstance(want, str) else pytest.approx(want, rel=1e-5))


def test_npv_range_skips_blank_and_text():
    got = run("=NPV(8%,H1:H6)+H7", H1=8000, H2="x", H3=9200, H4=10000, H6=12000, H7=-40000)
    want = sum(v / 1.08 ** i for i, v in enumerate((8000, 9200, 10000, 12000), 1)) - 40000
    assert got == pytest.approx(want)


@pytest.mark.parametrize("cells", [
    {"H1": "=H1"}, {"H1": "=H2", "H2": "=H1"}, {"H1": "=H2+1", "H2": "=H3", "H3": "=H1"},
    {"H1": "=SUM(H1:H3)", "H2": 1},
])
def test_cycle_is_ref_error(cells):
    assert run("=H1", **cells) == "#REF!"


def test_cycle_in_untaken_branch_and_shared_dependency_is_not_a_cycle():
    assert run("=H1", H1="=IF(FALSE,H1,3)") == 3
    assert run("=H1+H2", H1="=H2+H3", H2="=H3*2", H3="=1+1") == 10


def test_long_chains_do_not_overflow():
    wb = openpyxl.Workbook()
    ws = wb.active
    n = 20000
    ws["A1"] = 1
    for r in range(2, n + 1):
        ws.cell(r, 1, f"=A{r - 1}+1")
        ws.cell(r, 2, f"=B{r + 1}" if r < n else "=B2")      # vòng rất dài
    calc = Calc(wb)
    assert calc.value(ws.title, f"A{n}") == n
    assert calc.value(ws.title, "B2").code == "#REF!"


def test_cross_sheet_quotes_case_and_absolute():
    wb = openpyxl.Workbook()
    main = wb.active
    main.title = "Main"
    for title, value in (("So lieu", 2), ("It's", 3), ("Du_lieu", 4)):
        ws = wb.create_sheet(title)
        ws["A1"], ws["A2"] = value, value * 10
    main["A1"] = "='So lieu'!$A$1+'It''s'!A$2+Du_lieu!$A1"
    main["A2"] = "=SUM('So lieu'!A1:A2)+SUM(du_LIEU!$A$1:$A$2)"
    main["A3"] = "=a1"
    calc = Calc(wb)
    assert [calc.value("Main", c) for c in ("A1", "A2", "A3")] == [36, 66, 36]
    assert calc.value("Main", "Q9") is None


def test_implicit_intersection():
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in range(1, 5):
        ws.cell(r, 1, r * 12)
    ws["B2"], ws["B9"] = "=A1:A4/12", "=A1:A4/12"
    calc = Calc(wb)
    assert calc.value(ws.title, "B2") == 2
    assert calc.value(ws.title, "B9").code == "#VALUE!"


def test_refs_include_every_branch():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"] = "=IF(B1,C1,SUM(D1:D2))"
    assert sorted(Calc(wb).refs("S", 1, 1)) == [("S", 1, 2), ("S", 1, 3), ("S", 1, 4),
                                                ("S", 2, 4)]


def test_formula_text_is_never_executed(tmp_path):
    mark = tmp_path / "x"
    got = run(f'=__import__("os").mkdir("{mark}")')
    assert got == "#NAME?" and not mark.exists()


def test_write_cached_keeps_formulas_format_and_hidden_sheet(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Số liệu & <1>"
    ws["A1"] = 4
    ws["B1"] = "=A1/3"
    ws["B2"] = '="chữ <&> "&A1'
    ws["B3"] = "=1/0"
    ws["B4"] = "=A1>1"
    ws["B5"] = '=""'
    ws["B1"].number_format = "0.000"
    ws["B1"].font = Font(bold=True)
    ws["B1"].fill = PatternFill("solid", fgColor="FFFF00")
    ws.merge_cells("C1:D1")
    hidden = wb.create_sheet("_an")
    hidden["A1"] = "='Số liệu & <1>'!B1*3"
    hidden.sheet_state = "hidden"
    wb.calculation.fullCalcOnLoad = True
    path = str(tmp_path / "a.xlsx")
    wb.save(path)
    with zipfile.ZipFile(path) as z:
        before = {n: z.read(n) for n in z.namelist()}

    write_cached(path, Calc(wb).all_formulas())

    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None and sorted(z.namelist()) == sorted(before)
        for name in before:
            if not name.startswith("xl/worksheets/sheet"):
                assert z.read(name) == before[name], name
    values = openpyxl.load_workbook(path, data_only=True)
    v = values[ws.title]
    assert v["B1"].value == pytest.approx(4 / 3, rel=1e-15)
    assert [v[c].value for c in ("A1", "B2", "B3", "B4")] == [4, "chữ <&> 4", "#DIV/0!", True]
    assert v["B3"].data_type == "e" and not v["B5"].value
    assert values["_an"]["A1"].value == pytest.approx(4)
    f = openpyxl.load_workbook(path)
    assert f[ws.title]["B1"].value == "=A1/3" and f["_an"]["A1"].value == hidden["A1"].value
    assert f["_an"].sheet_state == "hidden"
    cell = f[ws.title]["B1"]
    assert cell.number_format == "0.000" and cell.font.b
    assert cell.fill.fgColor.rgb.endswith("FFFF00")
    assert [str(r) for r in f[ws.title].merged_cells.ranges] == ["C1:D1"]
    assert f.calculation.fullCalcOnLoad
