# -*- coding: utf-8 -*-
"""
Dựng file Excel để người dùng nhập số liệu cho các giải pháp đã chọn.

File gồm sheet hướng dẫn, 'Thong tin chung', 'Tong hop', sheet GP1 nội vi, mỗi
giải pháp đã chọn một sheet tính toán (lấy từ `gp_calc.xlsx`) và sheet ẩn
`_PLT` ghi ánh xạ sheet -> mã thư viện để bộ đọc (`loader_gp`) ghép lại đúng.
"""
from __future__ import annotations

import json
import os
import re

import openpyxl
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Font

from modules.ktnl import catalog, finance
from modules.ktnl.loader_gp import (GP1_ID, GUIDE_SHEET, PLT_MARK, PLT_SHEET, constant_rows)
from modules.ktnl.vnnum import norm_text
from modules.ktnl.xlsx_kit import (FILL_INPUT, FMT_1, FMT_2, FMT_INT, FONT_NAME, Sheet,
                                   safe_sheet_title)

PLT_VERSION = 1
GP1_SHEET = "1 - GP noi vi"
INFO_SHEET = "Thong tin chung"
SUM_SHEET = "Tong hop"
MAX_IDS = 120
MAX_COMPANY = 200
CALC_DIR = os.path.join("static", "ktnl-template")

GP1_NAME = "Tăng cường quản lý nội vi và bảo dưỡng thiết bị"
GP1_RATE = 1
GP1_INVEST = 200
NO_COMPANY = "[Nhập tên công ty]"
GREY_ERROR = "D9D9D9"

NOTE_EXAMPLE = "Ví dụ: {}"
NOTE_SAMPLE = "Số ví dụ, hãy thay bằng số thực tế"
NOTE_ASSUME = "Công thức có đơn giá/hệ số giả định, kiểm tra lại"

GUIDE = [
    "HƯỚNG DẪN NHẬP SỐ LIỆU GIẢI PHÁP TIẾT KIỆM NĂNG LƯỢNG",
    "Ô nền vàng là ô cần nhập hoặc thay số; rê chuột vào ô để xem ví dụ.",
    "Ô không nền vàng có sẵn giá trị giả định hoặc công thức, chỉ sửa khi cần.",
    "Nhập sheet 'Thong tin chung' trước, sau đó nhập sheet của từng giải pháp.",
    "Ô vàng không dùng đến thì nhập 0.",
    "Ô xám nhạt là chưa đủ số liệu, sẽ tự tính khi điền xong.",
    "Sheet 'Tong hop': sửa được cột Nhóm (1, 2, 3) và dấu x tiến độ thực hiện.",
    "Bấm Enable Editing, nhập xong bấm Lưu bằng Excel rồi nạp lại file vào công cụ.",
    "Không sửa, không xoá sheet ẩn của công cụ.",
]

_ADDR = re.compile(r"\$?[A-Z]{1,3}\$?\d+")


def clean_company(text: str) -> str:
    """Tên công ty an toàn để ghi vào ô: không thành công thức, cắt độ dài."""
    text = re.sub(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]", " ", str(text or ""))
    text = " ".join(text.split())
    return text.lstrip("=+-@ ")[:MAX_COMPANY].strip()


def _check_ids(ids, entries: dict) -> list[str]:
    """Kiểm tra danh sách mã giải pháp; bỏ trùng và bỏ GP1."""
    if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
        raise ValueError("Danh sách giải pháp (ids) phải là một mảng chuỗi.")
    if len(ids) > MAX_IDS:
        raise ValueError(f"Chỉ chọn được tối đa {MAX_IDS} giải pháp.")
    out = []
    for sid in ids:
        if sid == GP1_ID or sid in out:
            continue
        if sid not in entries:
            raise ValueError(f"Giải pháp '{sid[:80]}' không có trong thư viện.")
        out.append(sid)
    return out


def _short_title(number: int, name: str, used: set[str]) -> str:
    """Tên sheet 'N - <tên rút gọn>', cắt ở ranh giới từ."""
    prefix = f"{number} - "
    room = 31 - len(prefix)
    words = norm_text(name)
    if len(words) > room:
        cut = words[:room + 1]
        words = (cut.rsplit(" ", 1)[0] if " " in cut else cut[:room]).rstrip(" ,;-–(")
    return safe_sheet_title(prefix + words, used)


def _note(cell, text: str) -> None:
    """Gắn ghi chú nhỏ cho ô."""
    cell.comment = Comment(text, "PLT", width=220, height=60)


def _grey_errors(ws) -> None:
    """Làm mờ các ô lỗi (chưa nhập số liệu nên chia cho 0...)."""
    ref = f"A1:{openpyxl.utils.get_column_letter(ws.max_column)}{ws.max_row}"
    ws.conditional_formatting.add(ref, FormulaRule(formula=["ISERROR(A1)"],
                                                   font=Font(color=GREY_ERROR)))


def _quoted(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"


def _prefix(expr: str, title: str) -> str:
    """Thêm tên sheet vào mọi địa chỉ ô của biểu thức ('D26-D46', '-D44', '0')."""
    return _ADDR.sub(lambda m: f"{_quoted(title)}!{m.group(0)}", str(expr))


def _info_cells(ws) -> dict:
    """Vị trí giá điện, điện năm cơ sở, hệ số TOE, CO2 và nhãn từng dòng thông tin chung."""
    out: dict = {"labels": {}}
    for section, r, label in constant_rows(ws):
        if not label:
            continue
        low = label.lower()
        if section == "gia":
            out["labels"][f"D{r}"] = f"Giá {low}"
        elif section == "tieu_thu":
            out["labels"][f"D{r}"] = f"{label} năm cơ sở"
        else:
            out["labels"][f"D{r}"] = label
        if low == "điện" and section:
            out[section] = f"D{r}"
    missing = [k for k in ("gia", "tieu_thu", "toe", "co2") if k not in out]
    if missing:
        raise ValueError("File mẫu gp_calc.xlsx thiếu dữ liệu điện ở sheet thông tin chung.")
    return out


def _fill_info(ws, info: dict, cells: dict, company: str) -> list[tuple]:
    """Ghi tên công ty, để trống các ô cần nhập; trả các dòng cho _PLT."""
    head = ws["A1"]
    head.value = company or NO_COMPANY
    head.data_type = "s"
    if not company:
        head.fill = FILL_INPUT
    rows = []
    for coord, (label, example) in info.items():
        cell = ws[coord]
        cell.value = None
        cell.fill = FILL_INPUT
        _note(cell, NOTE_EXAMPLE.format(example))
        rows.append(("info", "", INFO_SHEET, coord, cells["labels"].get(coord, label), example))
    return rows


def _fill_solution(ws, spec: dict) -> list[tuple]:
    """Đánh dấu ô nhập của một sheet giải pháp; trả (loại, ô, nhãn, ví dụ)."""
    rows = []
    for coord, (label, kind, example) in spec.get("inputs", {}).items():
        cell = ws[coord]
        if kind == "nhap":
            cell.value = None
            cell.fill = FILL_INPUT
            _note(cell, NOTE_EXAMPLE.format(example))
        elif kind == "mau":
            cell.fill = FILL_INPUT
            _note(cell, NOTE_SAMPLE)
            if isinstance(cell.value, (int, float)):
                example = cell.value        # _PLT giữ đúng số trong ô, không làm tròn
        elif kind == "giu" and isinstance(cell.value, (int, float)):
            example = cell.value            # chỉ ghi _PLT để phát hiện ô bị xoá trống
        else:
            continue
        rows.append((kind, coord, label, example))
    for coord in spec.get("assume", []):
        _note(ws[coord], NOTE_ASSUME)
    return rows


def _generic_sheet(ws, name: str, cells: dict) -> dict:
    """
    Sheet tính toán chung cho giải pháp chỉ có mô tả, đúng khuôn bộ đọc.

    Trả cấu hình như một mục của gp_calc.json.
    """
    sh = Sheet(ws)
    info = _quoted(INFO_SHEET)
    sh.put(1, 1, f"={info}!A1", bold=True, border=False)
    sh.put(3, 2, name, bold=True, border=False)

    def head(r: int, title: str, labels: list[str]):
        sh.put(r - 1, 1, title, bold=True, border=False)
        for c, text in enumerate(labels, 1):
            sh.head(r, c, text)

    def row(r: int, no, label: str, unit: str, value, fmt: str = FMT_INT):
        sh.put(r, 1, no, align="center")
        sh.put(r, 2, label, wrap=True)
        sh.put(r, 3, unit, align="center")
        sh.put(r, 4, value, fmt=fmt)

    table = ["TT", "THÔNG SỐ", "ĐƠN VỊ", "GIÁ TRỊ"]
    head(6, "Bảng 1. Tính toán tiềm năng tiết kiệm năng lượng", table)
    row(7, 1, "Điện năng tiêu thụ hiện tại", "kWh/năm", None)
    row(8, 2, "Điện năng tiêu thụ sau giải pháp", "kWh/năm", None)
    row(9, 3, "Nhiên liệu tiết kiệm quy đổi", "TOE/năm", 0, FMT_1)
    row(10, 4, "Giảm phát thải CO2 từ nhiên liệu", "tấn/năm", 0, FMT_1)
    row(11, 5, "Tiết kiệm chi phí nhiên liệu", "triệu VNĐ/năm", 0, FMT_1)
    row(12, 6, "Điện năng tiết kiệm", "kWh/năm", "=D7-D8")
    row(13, 7, "Năng lượng tiết kiệm quy đổi", "TOE/năm",
        f"=D12*{info}!{cells['toe']}+D9", FMT_1)
    row(14, 8, "Giảm phát thải khí CO2", "tấn/năm",
        f"=D12/1000*{info}!{cells['co2']}+D10", FMT_1)
    row(15, 9, "Tiết kiệm chi phí", "triệu VNĐ/năm",
        f"=D12*{info}!{cells['gia']}/1000000+D11", FMT_1)

    head(18, "Bảng 2. Ước tính chi phí đầu tư",
         ["TT", "THIẾT BỊ", "ĐƠN VỊ", "SỐ LƯỢNG", "ĐƠN GIÁ\n(Triệu VNĐ)",
          "THÀNH TIỀN\n(Triệu VNĐ)"])
    for c, v in enumerate((1, "Thiết bị và lắp đặt", "trọn bộ", 1, None, "=D19*E19"), 1):
        sh.put(19, c, v, fmt=FMT_1 if c >= 5 else None)
    for c, v in enumerate((None, "Tổng đầu tư", None, None, None, "=SUM(F19:F19)"), 1):
        sh.put(20, c, v, fmt=FMT_1 if c == 6 else None, bold=True)

    head(23, "Bảng 3. Phân tích kinh tế", table)
    row(24, 1, "Tổng đầu tư", "triệu VNĐ", "=F20", FMT_1)
    row(25, 2, "Tổng tiết kiệm chi phí năng lượng hàng năm", "triệu VNĐ/năm", "=D15", FMT_1)
    row(26, 3, "Tuổi thọ tính toán", "năm", finance.LIFETIME)
    row(27, 4, "Hệ số chiết khấu", "%", finance.DISCOUNT * 100, FMT_1)
    row(28, 5, "Thời gian hoàn vốn giản đơn", "tháng", '=IFERROR(D24/D25*12,"")', FMT_1)
    sh.widths(6, 52, 16, 16, 16, 18)
    return {"keys": {"elec": "D12", "toe": "D13", "co2": "D14", "cost": "D15", "invest": "F20"},
            "inputs": {"D7": ["Điện năng tiêu thụ hiện tại", "nhap", 100000],
                       "D8": ["Điện năng tiêu thụ sau giải pháp", "nhap", 80000],
                       "E19": ["Đơn giá thiết bị và lắp đặt", "nhap", 100]}}


def _gp1_sheet(ws, cells: dict) -> list[tuple]:
    """Sheet tính toán của giải pháp nội vi."""
    sh = Sheet(ws)
    info = _quoted(INFO_SHEET)
    sh.put(1, 1, f"Giải pháp 1: {GP1_NAME}", bold=True, border=False)
    sh.put(3, 1, "Bảng 1. Tính toán tiềm năng tiết kiệm của giải pháp quản lý nội vi",
           bold=True, border=False)
    for c, text in enumerate(("TT", "THÔNG SỐ", "ĐƠN VỊ", "GIÁ TRỊ"), 1):
        sh.head(4, c, text)
    rows = [
        ("Tổng điện năng tiêu thụ năm cơ sở", "kWh/năm", f"={info}!{cells['tieu_thu']}", FMT_INT),
        ("Giá điện", "VNĐ/kWh", f"={info}!{cells['gia']}", FMT_INT),
        ("Tỷ lệ tiết kiệm", "%", GP1_RATE, "General"),
        ("Năm cơ sở", "năm", None, "0"),
        ("Điện năng tiết kiệm", "kWh/năm", "=D5*D7/100", FMT_INT),
        ("Năng lượng tiết kiệm quy đổi", "TOE/năm", f"=D9*{info}!{cells['toe']}", FMT_1),
        ("Giảm phát thải khí CO2", "tấn/năm", f"=D9/1000*{info}!{cells['co2']}", FMT_1),
        ("Tiết kiệm chi phí", "triệu VNĐ/năm", "=D9*D6/1000000", FMT_1),
        ("Tổng đầu tư", "triệu VNĐ", GP1_INVEST, FMT_1),
        ("Thời gian hoàn vốn giản đơn", "tháng", '=IFERROR(D13/D12*12,"")', FMT_2),
    ]
    for i, (label, unit, value, fmt) in enumerate(rows, 1):
        r = 4 + i
        sh.put(r, 1, i, align="center")
        sh.put(r, 2, label, wrap=True)
        sh.put(r, 3, unit, align="center")
        sh.put(r, 4, value, fmt=fmt)
    for coord in ("D7", "D8", "D13"):
        ws[coord].fill = FILL_INPUT
    _note(ws["D8"], NOTE_EXAMPLE.format(2025))
    sh.widths(6, 48, 16, 18)
    return [("nhap", "D8", "Năm cơ sở", 2025),
            ("giu", "D7", "Tỷ lệ tiết kiệm", GP1_RATE),     # chỉ để phát hiện bị xoá trống
            ("giu", "D13", "Tổng đầu tư", GP1_INVEST)]


GP1_KEYS = {"elec": "D9", "toe": "D10", "co2": "D11", "cost": "D12", "invest": "D13"}


def _summary_sheet(ws, sols: list[dict]) -> None:
    """Sheet 'Tong hop' liên kết công thức tới từng sheet giải pháp, kèm bảng tiến độ."""
    sh = Sheet(ws)
    sh.put(1, 1, "TỔNG HỢP CÁC GIẢI PHÁP TIẾT KIỆM NĂNG LƯỢNG", bold=True, border=False)
    heads = ("Nhóm", "TT", "Giải pháp tiết kiệm năng lượng", "Điện tiết kiệm",
             "Nhiên liệu tiết kiệm", "Đơn vị nhiên liệu", "TOE", "CO2", "Đầu tư",
             "Tiết kiệm chi phí", "Hoàn vốn")
    units = ("", "", "", "kWh/năm", "", "", "TOE/năm", "tấn CO2/năm", "triệu VNĐ",
             "triệu VNĐ/năm", "tháng")
    for c, (h, u) in enumerate(zip(heads, units), 1):
        sh.head(3, c, h)
        sh.head(4, c, u)
    columns = {"elec": (4, FMT_INT), "fuel": (5, FMT_1), "toe": (7, FMT_1), "co2": (8, FMT_1),
               "invest": (9, FMT_1), "cost": (10, FMT_1)}
    for i, sol in enumerate(sols, 1):
        r = 4 + i
        sh.put(r, 1, sol["group"], fill=FILL_INPUT, align="center")
        sh.put(r, 2, i, align="center")
        sh.put(r, 3, sol["name"], wrap=True)
        for c in range(4, 12):
            sh.put(r, c, None)
        for key, (c, fmt) in columns.items():
            if key in sol["keys"]:
                sh.put(r, c, f'=IFERROR({_prefix(sol["keys"][key], sol["sheet"])},"")', fmt=fmt)
        if "fuel" in sol["keys"]:
            sh.put(r, 6, sol["keys"].get("fuel_unit") or None, align="center")
        sh.put(r, 11, f'=IFERROR(IF(J{r}>0,I{r}/J{r}*12,""),"")', fmt=FMT_1)

    last = 4 + len(sols)
    total = last + 1
    for c in range(1, 12):
        sh.put(total, c, None, bold=True)
    sh.put(total, 3, "Tổng", bold=True)
    for c, fmt in ((4, FMT_INT), (7, FMT_1), (8, FMT_1), (9, FMT_1), (10, FMT_1)):
        letter = openpyxl.utils.get_column_letter(c)
        sh.put(total, c, f"=SUM({letter}5:{letter}{last})", fmt=fmt, bold=True)

    r = total + 3
    sh.put(r - 1, 1, "Tiến độ thực hiện (đánh dấu x vào giai đoạn dự kiến)", bold=True,
           border=False)
    sh.head(r, 2, "TT")
    sh.head(r, 3, "Giải pháp tiết kiệm năng lượng")
    for k, phase in enumerate(("Ngắn hạn", "Trung hạn", "Dài hạn")):
        sh.head(r + 1, 4 + k, phase)
    for i, sol in enumerate(sols, 1):
        rr = r + 1 + i
        sh.put(rr, 2, i, align="center")
        sh.put(rr, 3, sol["name"], wrap=True)
        for k in range(3):
            sh.put(rr, 4 + k, f'=IF($A{4 + i}={k + 1},"x","")', fill=FILL_INPUT,
                   align="center")
    sh.widths(8, 6, 50, 16, 14, 12, 12, 12, 12, 16, 12)


def _guide_sheet(ws) -> None:
    """Sheet hướng dẫn ngắn."""
    for i, text in enumerate(GUIDE, 1):
        ws.cell(i, 1, text).font = Font(name=FONT_NAME, size=12, bold=i == 1)
    ws.cell(2, 1).fill = FILL_INPUT
    ws.column_dimensions["A"].width = 90


def _plt_sheet(ws, rows: list[tuple]) -> None:
    """
    Sheet ẩn: loại | mã | tham chiếu | sheet!ô | nhãn | ví dụ.

    Cột tham chiếu là công thức nên Excel tự cập nhật khi đổi tên sheet, chèn dòng.
    """
    ws["A1"], ws["B1"], ws["C1"] = PLT_MARK, PLT_VERSION, "=1+1"
    for c, h in enumerate(("loại", "mã", "tham chiếu", "ô", "nhãn", "ví dụ"), 1):
        ws.cell(2, c, h)
    for r, (kind, sid, sheet, coord, label, example) in enumerate(rows, 3):
        values = (kind, sid, f"={_quoted(sheet)}!{coord}", f"{sheet}!{coord}", label, example)
        for c, v in enumerate(values, 1):
            cell = ws.cell(r, c, v)
            if c in (2, 4, 5) or (c == 6 and isinstance(v, str)):
                cell.data_type = "s"
    ws.sheet_state = "hidden"


def _fit_width(ws) -> None:
    """In khổ dọc, vừa một trang theo chiều rộng."""
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def build_workbook(ids, out_path: str, *, company: str = "",
                   catalog_path: str = catalog.CATALOG_PATH, calc_dir: str = CALC_DIR) -> str:
    """
    Tạo file Excel nhập số liệu cho các giải pháp đã chọn (GP nội vi luôn có).

    Args:
        ids: Mã giải pháp trong thư viện, theo thứ tự chọn.
        company: Tên công ty, ghi vào A1 của 'Thong tin chung'.

    Returns:
        str: Đường dẫn file đã ghi.

    Raises:
        ValueError: danh sách mã không hợp lệ.
    """
    entries = {e["id"]: e for e in catalog.load_catalog(catalog_path).get("solutions", [])}
    ids = _check_ids(ids, entries)
    with open(os.path.join(calc_dir, "gp_calc.json"), encoding="utf-8") as f:
        calc = json.load(f)
    specs = calc["solutions"]
    wb = openpyxl.load_workbook(os.path.join(calc_dir, "gp_calc.xlsx"))

    keep = {specs[i]["sheet"] for i in ids if i in specs} | {INFO_SHEET}
    removed = [n for n in wb.sheetnames if n not in keep]
    for name in removed:
        del wb[name]
    for name, defined in list(wb.defined_names.items()):
        if any(x in str(defined.attr_text) for x in removed):
            del wb.defined_names[name]

    info_ws = wb[INFO_SHEET]
    cells = _info_cells(info_ws)
    plt_rows = _fill_info(info_ws, calc["info"], cells, clean_company(company))

    guide = wb.create_sheet(GUIDE_SHEET)
    total_ws = wb.create_sheet(SUM_SHEET)
    gp1_ws = wb.create_sheet(GP1_SHEET)
    used = {n.lower() for n in (GUIDE_SHEET, INFO_SHEET, SUM_SHEET, GP1_SHEET, PLT_SHEET)}
    used |= {n.lower() for n in wb.sheetnames}

    sols = [{"id": GP1_ID, "name": GP1_NAME, "sheet": GP1_SHEET, "group": 1, "keys": GP1_KEYS,
             "inputs": _gp1_sheet(gp1_ws, cells)}]
    order = [guide, info_ws, total_ws, gp1_ws]
    for number, sid in enumerate(ids, 2):
        name = entries[sid]["name"]
        title = _short_title(number, name, used)
        spec = specs.get(sid)
        if spec is None:
            ws = wb.create_sheet(title)
            spec = _generic_sheet(ws, name, cells)
        else:
            ws = wb[spec["sheet"]]
            old = re.compile(rf"'?\b{re.escape(spec['sheet'])}\b'?!")
            ws.title = title
            for row in ws.iter_rows():
                for cell in row:
                    if isinstance(cell.value, str) and cell.value.startswith("="):
                        cell.value = old.sub(lambda _m: _quoted(title) + "!", cell.value)
        sols.append({"id": sid, "name": name, "sheet": ws.title, "group": 2,
                     "keys": spec["keys"], "inputs": _fill_solution(ws, spec)})
        order.append(ws)

    _guide_sheet(guide)
    _summary_sheet(total_ws, sols)
    for i, sol in enumerate(sols):
        plt_rows.append(("sheet", sol["id"], sol["sheet"], "A1", "", None))
        plt_rows.append(("tt", sol["id"], SUM_SHEET, f"C{5 + i}", sol["name"], None))
        plt_rows += [(kind, sol["id"], sol["sheet"], coord, label, example)
                     for kind, coord, label, example in sol["inputs"]]
    for ws in [total_ws, *order[3:]]:
        _grey_errors(ws)
    plt_ws = wb.create_sheet(PLT_SHEET)
    _plt_sheet(plt_ws, plt_rows)

    wb._sheets = order + [plt_ws]
    wb.active = wb.sheetnames.index(INFO_SHEET)
    for ws in wb.worksheets:
        ws.sheet_view.tabSelected = ws.title == INFO_SHEET
        if ws.sheet_state == "visible":
            _fit_width(ws)
    wb.calculation.fullCalcOnLoad = True
    wb.save(out_path)
    return out_path
