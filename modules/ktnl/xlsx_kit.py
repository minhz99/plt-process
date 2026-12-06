# -*- coding: utf-8 -*-
"""
Bộ dựng file Excel tính toán đi kèm báo cáo Word.

Quy ước trình bày chung cho cả hai file DLNL và GP-TKNL:
- Ô nền vàng nhạt là số liệu đầu vào, chép từ file Excel gốc; có thể sửa.
- Ô nền trắng là công thức, tự tính lại khi đầu vào thay đổi.
- Ô nền xanh nhạt là giá trị đối chiếu (số trong file gốc hoặc số công cụ đã tính),
  chỉ để so sánh, không tham gia tính toán.
"""
from __future__ import annotations

import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from modules.ktnl.vnnum import is_num, norm_text

FONT_NAME = "Times New Roman"
FILL_HEAD = PatternFill("solid", fgColor="D9D9D9")
FILL_INPUT = PatternFill("solid", fgColor="FFF2CC")
FILL_CHECK = PatternFill("solid", fgColor="DDEBF7")
FILL_TOTAL = PatternFill("solid", fgColor="F2F2F2")
THIN = Side(style="thin", color="808080")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

FMT_INT = "#,##0"
FMT_1 = "#,##0.0"
FMT_2 = "#,##0.00"
FMT_3 = "#,##0.000"
FMT_4 = "#,##0.0000"
FMT_PCT = "0.0%"
FMT_PCT2 = "0.00%"

LEGEND = [
    ("Ô nền vàng", FILL_INPUT, "Số liệu đầu vào chép từ file Excel gốc, có thể sửa để tính lại."),
    ("Ô nền trắng", None, "Công thức, tự cập nhật khi số liệu đầu vào thay đổi."),
    ("Ô nền xanh", FILL_CHECK, "Giá trị đối chiếu (số trong file gốc), không tham gia tính toán."),
]


def col(c: int) -> str:
    """Chữ cái của cột thứ c (đếm từ 1)."""
    return get_column_letter(c)


def addr(r: int, c: int, absolute: bool = False) -> str:
    """Địa chỉ ô, ví dụ B5 hoặc $B$5."""
    if absolute:
        return f"${col(c)}${r}"
    return f"{col(c)}{r}"


def sheet_ref(ws: Worksheet | str, r: int, c: int, absolute: bool = True) -> str:
    """Tham chiếu ô ở sheet khác, ví dụ 'Điện 3 giá'!$B$5."""
    title = ws if isinstance(ws, str) else ws.title
    return f"'{title}'!{addr(r, c, absolute)}"


def safe_sheet_title(name: str, used: set[str]) -> str:
    """Tên sheet hợp lệ: tối đa 31 ký tự, không chứa ký tự cấm, không trùng."""
    base = re.sub(r"[\[\]:*?/\\']", "-", norm_text(name)).strip() or "Sheet"
    base = base[:31]
    title, k = base, 2
    while title.lower() in used:
        suffix = f" ({k})"
        title = base[:31 - len(suffix)] + suffix
        k += 1
    used.add(title.lower())
    return title


class Sheet:
    """
    Bọc một worksheet, giữ con trỏ dòng hiện tại để viết lần lượt từng khối.

    Mọi hàm ghi trả về toạ độ ô để các khối sau dựng công thức tham chiếu.
    """

    def __init__(self, ws: Worksheet):
        self.ws = ws
        self.row = 1
        ws.sheet_view.showGridLines = False

    @property
    def title(self) -> str:
        """Tên sheet."""
        return self.ws.title

    # ── ghi ô ──
    def put(self, r: int, c: int, value, *, fmt: str | None = None, bold: bool = False,
            fill: PatternFill | None = None, border: bool = True, align: str | None = None,
            wrap: bool = False, italic: bool = False, color: str | None = None):
        """Ghi một ô kèm định dạng."""
        cell = self.ws.cell(row=r, column=c, value=value)
        cell.font = Font(name=FONT_NAME, size=11, bold=bold, italic=italic, color=color)
        if fmt:
            cell.number_format = fmt
        if fill is not None:
            cell.fill = fill
        if border:
            cell.border = BORDER
        h = align or ("left" if isinstance(value, str) and not str(value).startswith("=") else None)
        cell.alignment = Alignment(horizontal=h, vertical="center", wrap_text=wrap)
        return cell

    def inp(self, r: int, c: int, value, fmt: str | None = None, **kw):
        """Ghi ô đầu vào (nền vàng). Giá trị không phải số được để trống."""
        v = float(value) if is_num(value) else (value if isinstance(value, str) and value else None)
        return self.put(r, c, v, fmt=fmt, fill=FILL_INPUT, **kw)

    def fx(self, r: int, c: int, formula: str, fmt: str | None = None, **kw):
        """Ghi ô công thức."""
        return self.put(r, c, formula, fmt=fmt, align=kw.pop("align", "right"), **kw)

    def chk(self, r: int, c: int, value, fmt: str | None = None, **kw):
        """Ghi ô giá trị đối chiếu (nền xanh)."""
        v = float(value) if is_num(value) else value
        return self.put(r, c, v, fmt=fmt, fill=FILL_CHECK, **kw)

    def head(self, r: int, c: int, text: str, *, cs: int = 1, rs: int = 1):
        """Ô tiêu đề bảng, có thể gộp ô."""
        for rr in range(r, r + rs):
            for cc in range(c, c + cs):
                self.put(rr, cc, None, fill=FILL_HEAD)
        cell = self.put(r, c, text, bold=True, fill=FILL_HEAD, align="center", wrap=True)
        if cs > 1 or rs > 1:
            self.ws.merge_cells(start_row=r, start_column=c, end_row=r + rs - 1,
                                end_column=c + cs - 1)
        return cell

    # ── khối văn bản ──
    def title_line(self, text: str, size: int = 14):
        """Dòng tiêu đề lớn của sheet."""
        cell = self.ws.cell(row=self.row, column=1, value=text)
        cell.font = Font(name=FONT_NAME, size=size, bold=True, color="1F4E79")
        self.row += 2

    def caption(self, text: str):
        """Tiêu đề một bảng."""
        cell = self.ws.cell(row=self.row, column=1, value=text)
        cell.font = Font(name=FONT_NAME, size=12, bold=True)
        self.row += 1

    def note(self, text: str, italic: bool = True, color: str = "595959"):
        """Dòng ghi chú."""
        cell = self.ws.cell(row=self.row, column=1, value=text)
        cell.font = Font(name=FONT_NAME, size=10, italic=italic, color=color)
        self.row += 1

    def gap(self, n: int = 1):
        """Bỏ trống n dòng."""
        self.row += n

    def widths(self, *ws: float, start: int = 1):
        """Đặt độ rộng các cột liên tiếp."""
        for i, w in enumerate(ws):
            self.ws.column_dimensions[col(start + i)].width = w

    def legend(self):
        """Chú thích ý nghĩa màu nền."""
        for label, fill, text in LEGEND:
            self.put(self.row, 1, label, fill=fill, bold=True)
            c = self.ws.cell(row=self.row, column=2, value=text)
            c.font = Font(name=FONT_NAME, size=10, italic=True)
            self.row += 1
        self.row += 1


def new_workbook() -> Workbook:
    """Workbook trống, đã bỏ sheet mặc định."""
    wb = Workbook()
    wb.remove(wb.active)
    return wb


def add_sheet(wb: Workbook, name: str, used: set[str]) -> Sheet:
    """Thêm sheet với tên an toàn."""
    return Sheet(wb.create_sheet(safe_sheet_title(name, used)))


def sum_or_blank(cells: list[str]) -> str:
    """Công thức SUM trên danh sách ô rời rạc."""
    return "=SUM(" + ",".join(cells) + ")" if cells else ""


def close_enough(a, b, rel: float = 0.005) -> bool:
    """Hai số gần bằng nhau trong sai số tương đối cho trước."""
    if not (is_num(a) and is_num(b)):
        return False
    a, b = float(a), float(b)
    return abs(a - b) <= max(1e-9, rel * max(abs(a), abs(b)))
