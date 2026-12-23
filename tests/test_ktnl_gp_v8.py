# -*- coding: utf-8 -*-
"""Vòng 8 (1.12.0): bảng kỹ thuật nhiều vị trí, đoạn nhóm khi chi phí năng lượng tăng.

Sheet tính toán tự dựng bằng openpyxl, không cần LibreOffice.
"""
from __future__ import annotations

import openpyxl
import pytest
from docx import Document

from modules.ktnl import gp_workbook, loader_gp, localize
from modules.ktnl.gen_gp import generate_gp
from tests.test_ktnl_gp_calc import _json
from tests.test_ktnl_gp_layouts import make_gp, sol

HEAD = ["TT", "THÔNG SỐ", "ĐƠN VỊ", "GIÁ TRỊ"]


def labels(n, total=False):
    return [f"Máy {i}" for i in range(1, n + 1)] + (["TỔNG"] if total else [])


def tech_rows(sub, values=None):
    values = values or [100 + i for i in range(len(sub))]
    return [list(HEAD), [None, None, None, *sub], [1, "Công suất tiêu thụ hiện tại", "kW", *values]]


def sheet_block(rows):
    """Đọc một sheet dựng từ danh sách dòng, trả về Solution."""
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    s = loader_gp.Solution(index=1)
    loader_gp._read_solution_sheet(wb, wb, ws.title, s)
    return s


def gp_file(tmp_path, rows, **first):
    path = tmp_path / "gp.xlsx"
    make_gp(path, [sol(1, **first)])
    wb = openpyxl.load_workbook(path)
    ws = wb.create_sheet("1. Tính toán")
    for r in rows:
        ws.append(r)
    wb.save(path)
    return str(path)


def word_table(docx):
    return next(t for t in Document(docx).tables
                if any(c.text == "THÔNG SỐ" for c in t.rows[0].cells))


# ══════════════ Thuận lợi ══════════════

@pytest.mark.parametrize("n,total", [(2, False), (3, True), (6, False)])
def test_positions_read_and_written_to_word_and_excel(tmp_path, n, total):
    sub = labels(n, total)
    k = len(sub)
    values = [100 + i for i in range(k)]
    path = gp_file(tmp_path, tech_rows(sub, values))
    blk = loader_gp.load_gp(path).solutions[0].block("tech")
    assert blk.subheads == sub and blk.ncols == 3 + k and len(blk.rows) == 1
    assert [c.value for c in blk.rows[0].cells[3:]] == values

    out, xout = str(tmp_path / "o.docx"), str(tmp_path / "o.xlsx")
    generate_gp(path, out, xlsx_out=xout)
    t = word_table(out)
    assert len(t.columns) == 3 + k
    top, low, data = t.rows[0].cells, t.rows[1].cells, t.rows[2].cells
    assert [c.text for c in top] == HEAD[:3] + ["GIÁ TRỊ"] * k
    assert [c.text for c in low[3:]] == sub
    assert all(top[i]._tc is low[i]._tc for i in range(3))
    assert [c.text for c in data[3:]] == [str(v) for v in values]

    ws = openpyxl.load_workbook(xout)["GP02"]
    hr = next(c.row for c in ws["A"] if c.value == "TT")
    assert [ws.cell(hr + 1, 4 + i).value for i in range(k)] == sub
    assert [ws.cell(hr + 2, 4 + i).value for i in range(k)] == values


def test_shipped_sheets_only_multi_position_ones_change(tmp_path):
    specs = _json("gp_calc.json")["solutions"]
    path = gp_workbook.build_workbook(list(specs), str(tmp_path / "all.xlsx"))
    wb = openpyxl.load_workbook(path)
    # sheet trong file tải về tên 'N - ...', N = vị trí giải pháp trong danh sách + 2
    want = [str(i + 2) for i, c in enumerate(specs.values())
            if c["sheet"] in ("GP08", "GP09", "GP52", "GP53")]
    multi = {}
    for ws in wb.worksheets[3:-1]:
        s = loader_gp.Solution(index=0)
        loader_gp._read_solution_sheet(wb, wb, ws.title, s)
        found = [b.subheads for b in s.blocks if b.subheads]
        if found:
            multi[ws.title.split(" - ")[0]] = found[0]
    assert sorted(multi) == sorted(want), multi
    # ô xám khi thiếu số: định dạng có điều kiện còn trong file tải về
    for ws in wb.worksheets[3:-1]:
        assert any("ISERROR(A1)" in rule.formula
                   for cf in ws.conditional_formatting for rule in cf.rules), ws.title


# ══════════════ Trường hợp biên ══════════════

@pytest.mark.parametrize("second", [
    [None, None, None, 1, 2],                 # số
    [None, None, None, "1,5", "2"],           # số nhập dạng chữ
    [None, None, None, "Máy 1"],              # chỉ một ô chữ
    [None, None, None, "Máy 1", None, "Máy 3"],
    [None, "Thông tin vận hành", None, "Máy 1", "Máy 2"],
])
def test_not_a_subhead_row(second):
    blk = sheet_block([HEAD, second, [1, "Công suất", "kW", 5, 6]]).blocks[0]
    assert blk.subheads == [] and blk.ncols == 4
    assert blk.rows[-1].cells[-1].value == 5


def test_formula_row_is_not_a_subhead_row():
    wb, wbf = openpyxl.Workbook(), openpyxl.Workbook()
    for r in tech_rows(labels(2)):
        wb.active.append(r)
        wbf.active.append(r)
    cols = [1, 2, 3, 4]
    assert loader_gp._subheads(wb.active, wbf.active, 1, cols) == labels(2)
    wbf.active["E2"] = '="Máy "&2'
    assert loader_gp._subheads(wb.active, wbf.active, 1, cols) == []


def test_lookup_table_on_the_right_is_not_read():
    rows = tech_rows(labels(2))
    rows[0] += [None, None, "Bảng tra", "Hệ số"]
    rows[1] += [None, "Loại", "Giá trị tra"]
    rows[2] += [None, "A", 9]
    blk = sheet_block(rows).blocks[0]
    assert blk.subheads == labels(2) and blk.ncols == 5
    assert [c.value for c in blk.rows[0].cells[3:]] == [100, 101]
    plain = sheet_block([HEAD + ["Bảng tra", "Hệ số"],
                         [1, "Công suất", "kW", 5, "Loại", "Mức"]]).blocks[0]
    assert plain.subheads == [] and plain.ncols == 4


def test_blank_position_and_row_fact(tmp_path):
    sub = labels(3, True)
    row = sheet_block(tech_rows(sub, [151, None, 256.6, 407.6])).blocks[0].rows[0]
    assert localize.row_fact(row, sub) == \
        "Công suất tiêu thụ hiện tại lần lượt 151 và 256,60 kW"
    path = gp_file(tmp_path, tech_rows(sub, [151, None, 256.6, 407.6]))
    out = str(tmp_path / "o.docx")
    generate_gp(path, out)
    assert [c.text for c in word_table(out).rows[2].cells[3:]] == ["151", "", "256,60", "407,60"]


@pytest.mark.parametrize("values,expected", [
    ([151, 105.5, 256.5], "lần lượt 151 và 105,50 kW"),    # bỏ cột TỔNG
    ([75, 75, 150], ": 75 kW"),                            # bằng nhau: nêu một lần
    ([None, 75, 75], ": 75 kW"),
])
def test_row_fact_skips_total(values, expected):
    sub = labels(2, True)
    row = sheet_block(tech_rows(sub, values)).blocks[0].rows[0]
    assert localize.row_fact(row, sub).endswith(expected)


@pytest.mark.parametrize("head,sub", [
    (HEAD + ["GHI CHÚ"], ["Máy 1", "Theo nhãn máy"]),      # cột sau có tiêu đề riêng
    (HEAD[:3] + ["GIÁ TRỊ", "GIÁ TRỊ SAU"], ["(kW)", "(kW)"]),
])
def test_column_with_own_header_is_not_a_position(head, sub):
    blk = sheet_block([head, [None, None, None, *sub],
                       [1, "Công suất", "kW", 5, 6]]).blocks[0]
    assert blk.subheads == [] and blk.ncols == 4


def test_note_label_ends_positions():
    blk = sheet_block(tech_rows(["Máy 1", "Máy 2", "Ghi chú"], [5, 6, "đo"])).blocks[0]
    assert blk.subheads == ["Máy 1", "Máy 2"] and blk.ncols == 5


@pytest.mark.parametrize("sub", [["Hiện trạng", "Sau cải tạo"], ["Trước", "Sau"],
                                 ["Phương án 1", "Phương án 2"], ["PA1", "PA2"]])
def test_comparison_columns_are_shown_but_not_quoted_as_state(sub):
    blk = sheet_block(tech_rows(sub, [100, 60])).blocks[0]
    assert blk.subheads == sub
    assert localize.facts_from_tech(blk) == ["Công suất tiêu thụ hiện tại: 100 kW"]


def test_more_than_eight_positions_warns(tmp_path):
    data = loader_gp.load_gp(gp_file(tmp_path, tech_rows(labels(9))))
    assert len(data.solutions[0].block("tech").subheads) == 8
    assert any("hơn 8 cột vị trí" in w for w in data.warnings)


def test_row_fact_only_total_has_value():
    sub = labels(2, True)
    row = sheet_block(tech_rows(sub, [None, None, 9])).blocks[0].rows[0]
    assert localize.row_fact(row, sub) is None


def test_economic_comparison_table_keeps_first_column(tmp_path):
    rows = [HEAD, [None, None, None, "Bơm nhiệt + điện trở", "Điện trở"],
            [1, "Tổng vốn đầu tư", "triệu VNĐ", 500, 90],
            [2, "Giá trị hiện tại thuần NPV", "triệu VNĐ", 300, 20],
            [3, "Tỷ suất nội tại IRR", "%", 25, 5]]
    blk = loader_gp.load_gp(gp_file(tmp_path, rows)).solutions[0].block("eco")
    assert blk is not None and blk.subheads == [] and blk.ncols == 4
    assert [r.cells[-1].value for r in blk.rows if r.cells[0].is_number] == [500, 300, 25]


# ══════════════ Đoạn nhóm giải pháp ══════════════

@pytest.mark.parametrize("save,wanted,banned", [
    (-12.5, "triệu VNĐ, chi phí năng lượng tăng 12,5 triệu VNĐ/năm.", "mức tiết kiệm"),
    (12.5, "mang lại mức tiết kiệm 12,5 triệu VNĐ/năm", "tăng"),
])
def test_group_paragraph(tmp_path, save, wanted, banned):
    path = tmp_path / "g.xlsx"
    make_gp(path, [sol(1, invest=200.0, save_cost=save)])
    out = str(tmp_path / "o.docx")
    generate_gp(str(path), out)
    text = next(p.text for p in Document(out).paragraphs
                if p.text.startswith("Đối với các giải pháp 1 và 2,"))
    tail = text[text.index("Tổng mức đầu tư của nhóm"):]
    assert wanted in tail and banned not in tail
    if save < 0:
        assert "hoàn vốn" not in tail and "-12" not in tail
