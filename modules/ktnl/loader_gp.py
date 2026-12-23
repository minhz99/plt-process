# -*- coding: utf-8 -*-
"""
Đọc file Excel giải pháp tiết kiệm năng lượng (GP-TKNL).

File nguồn là biểu mẫu "20xx - GP KTNL - <TÊN CÔNG TY>.xlsx", gồm sheet
'Thong tin chung', sheet 'Tong hop' và mỗi giải pháp một sheet tính toán.

Mỗi sheet giải pháp theo cùng một khuôn: bảng thông số kỹ thuật, bảng chi phí
đầu tư, bảng chỉ tiêu kinh tế. Bộ đọc lấy nguyên ba bảng đó để đưa vào Word,
đồng thời tính lại các chỉ tiêu kinh tế để đối chiếu.
"""
from __future__ import annotations

import math
import re
import unicodedata
from contextvars import ContextVar
from dataclasses import dataclass, field

import openpyxl
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import column_index_from_string, get_column_letter

from modules.ktnl import finance
from modules.ktnl.vnnum import (is_num, looks_numeric_text, norm_text, text_num_warnings,
                                vn_num)

GROUP_NAME = {1: "I", 2: "II", 3: "III"}

# file Excel nhập số liệu do công cụ tạo ra (xem gp_workbook.py)
GP1_ID = "noi-vi"
PLT_SHEET = "_PLT"
PLT_MARK = "PLT-GP"
GUIDE_SHEET = "Hướng dẫn"
ERR_NOT_COMPUTED = ("File chưa được tính toán. Hãy mở file bằng Excel, bấm Lưu rồi nạp lại.")

# bộ gom ô số nhập dạng chữ theo từng lần đọc (an toàn đa luồng)
_TEXT_NUMS: ContextVar[dict | None] = ContextVar("ktnl_gp_text_nums", default=None)
_TEXT_KEPT: ContextVar[set | None] = ContextVar("ktnl_gp_text_kept", default=None)
ERR_NO_SUMMARY = ("File giải pháp (GP TKNL) không có sheet tổng hợp giải pháp ('Tong hop') — "
                  "có thể chọn nhầm file dữ liệu năng lượng (DLNL)?")
ERR_NO_SOLUTION = "File giải pháp (GP TKNL) không đọc được giải pháp nào trong sheet tổng hợp."

# chỉ tiêu của bảng tổng hợp -> tên dùng trong cảnh báo
SUMMARY_COLS = {"save_elec_kwh": "Điện tiết kiệm", "save_toe": "Quy đổi TOE",
                "save_co2": "Giảm phát thải CO2", "invest": "Đầu tư",
                "save_cost": "Tiết kiệm chi phí", "payback_months": "Thời gian hoàn vốn"}
# tên giải pháp thuộc loại quản lý, không cần sheet tính toán riêng
# tên có dấu hiệu đầu tư thiết bị thì không coi là giải pháp quản lý
INVEST_NAME = re.compile(r"\bBMS\b|\bEMS\b|\bSCADA\b|hệ thống quản lý|phần mềm|lắp đặt|thay thế|đầu tư",
                         re.IGNORECASE)
MANAGEMENT_NAME = re.compile(r"quản lý|nội vi|đào tạo|nhận thức|bảo dưỡng|\btắt\b.*khi không", re.I)

# vị trí cũ (cột D..I), chỉ dùng khi không nhận ra tiêu đề nào
LEGACY_COLS = {key: col for col, key in enumerate(SUMMARY_COLS, 4)}


# ══════════════════════ Cấu trúc dữ liệu ══════════════════════

@dataclass
class Cellv:
    """Một ô trong bảng giải pháp: giá trị thô kèm số chữ số thập phân."""
    value: object = None
    decimals: int = 0

    @property
    def is_number(self) -> bool:
        """Ô có chứa số hay không."""
        return is_num(self.value)


@dataclass
class Row:
    """Một hàng của bảng giải pháp."""
    cells: list[Cellv] = field(default_factory=list)
    is_group: bool = False     # hàng nhãn nhóm, ví dụ 'Thông tin vận hành'
    is_total: bool = False     # hàng tổng

    def text(self, i: int) -> str:
        """Chuỗi của ô thứ i."""
        if i >= len(self.cells):
            return ""
        v = self.cells[i].value
        return norm_text(v) if v is not None else ""


@dataclass
class Block:
    """Một bảng trong sheet giải pháp."""
    kind: str                      # tech | capex | eco | extra
    title: str = ""
    header: list[str] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    ncols: int = 4
    subheads: list[str] = field(default_factory=list)   # nhãn các cột GIÁ TRỊ nhiều vị trí
    cut_cols: bool = False      # còn vị trí ngoài số cột đọc được


@dataclass
class Solution:
    """Một giải pháp tiết kiệm năng lượng."""
    index: int                      # số thứ tự trong báo cáo
    name: str = ""
    sheet: str | None = None
    group: int | None = None        # nhóm I/II/III
    phases: list[str] = field(default_factory=list)   # giai đoạn dự kiến thực hiện
    location: str = ""

    save_elec_kwh: float | None = None
    save_toe: float | None = None
    save_co2: float | None = None
    invest: float | None = None
    save_cost: float | None = None
    payback_months: float | None = None

    blocks: list[Block] = field(default_factory=list)
    finance: finance.FinanceResult | None = None
    mismatches: list[str] = field(default_factory=list)

    # ── thông tin khi người dùng chọn giải pháp đưa vào báo cáo ──
    orig_index: int | None = None   # số thứ tự trong file Excel (khác index khi đã chọn lại)
    narr: str | None = None         # khoá nội dung mô tả: None tự chọn, "" không dùng
    library_only: bool = False      # thêm từ thư viện, chưa có số liệu trong Excel
    entry_id: str | None = None     # mã mục trong danh mục thư viện
    key: str = ""                   # khoá duy nhất theo số TT gốc: '3', '3-2'...
    auto_index: bool = False        # số TT do công cụ tự gán (ô TT lỗi), không dùng để ghép
    noi_vi: bool = False            # giải pháp nội vi cố định (GP1)
    noi_vi_auto: bool = False       # GP1 do công cụ tự thêm, không có trong file
    rate: float | None = None       # tỷ lệ tiết kiệm (%) của GP1
    base_year: int | None = None    # năm cơ sở ghi ở sheet GP1
    summed: bool = False            # số liệu cộng từ các dòng con 1.1, 1.2...

    @property
    def has_numbers(self) -> bool:
        """Giải pháp đã có số liệu tính toán."""
        return any(is_num(v) for v in (self.invest, self.save_cost, self.save_toe,
                                       self.save_elec_kwh))

    @property
    def is_management(self) -> bool:
        """Giải pháp quản lý, nội vi (nhận theo tên)."""
        name = unicodedata.normalize("NFC", norm_text(self.name))
        return bool(MANAGEMENT_NAME.search(name)) and not INVEST_NAME.search(name)

    @property
    def kind(self) -> str:
        """
        Dạng trình bày của giải pháp.

        A: có đủ ba bảng tính; B: định tính, không bảng tính; C: có bảng nhưng
        thiếu bảng chi phí đầu tư chi tiết; N: chỉ có phần mô tả từ thư viện.
        """
        if self.library_only:
            return "N"
        kinds = {b.kind for b in self.blocks}
        if not kinds:
            return "B"
        if {"tech", "capex", "eco"} <= kinds:
            return "A"
        return "C"

    def block(self, kind: str) -> Block | None:
        """Lấy bảng theo loại."""
        return next((b for b in self.blocks if b.kind == kind), None)

    def extras(self) -> list[Block]:
        """Các bảng phụ ngoài ba bảng chuẩn."""
        return [b for b in self.blocks if b.kind == "extra"]


@dataclass
class GpData:
    """Toàn bộ dữ liệu giải pháp đọc từ một file Excel."""
    company: str = ""
    source_file: str = ""
    solutions: list[Solution] = field(default_factory=list)
    constants: dict = field(default_factory=dict)
    elec_price: float | None = None
    elec_year_kwh: float | None = None
    warnings: list[str] = field(default_factory=list)
    no_summary: bool = False        # file không có sheet tổng hợp giải pháp
    plt: bool = False               # file do công cụ tạo (có sheet _PLT)
    base_year: int | None = None    # năm cơ sở tìm thấy trong 'Thong tin chung'
    excel_numbers: set = field(default_factory=set)   # số TT của mọi giải pháp trong file Excel

    def totals(self) -> dict:
        """Tổng các chỉ tiêu của mọi giải pháp."""
        def s(attr):
            vals = [getattr(x, attr) for x in self.solutions]
            nums = [v for v in vals if is_num(v)]
            return float(sum(nums)) if nums else None
        return {
            "save_elec_kwh": s("save_elec_kwh"),
            "save_toe": s("save_toe"),
            "save_co2": s("save_co2"),
            "invest": s("invest"),
            "save_cost": s("save_cost"),
        }

    def quantified(self) -> list[Solution]:
        """Các giải pháp đã có số liệu tính toán."""
        return [s for s in self.solutions if s.has_numbers]

    def by_group(self) -> dict[int, list[Solution]]:
        """Nhóm giải pháp theo nhóm I/II/III."""
        out: dict[int, list[Solution]] = {}
        for s in self.solutions:
            if s.group:
                out.setdefault(int(s.group), []).append(s)
        return dict(sorted(out.items()))


# ══════════════════════ Hàm đọc ══════════════════════

def _decimals_of(fmt: str) -> int:
    """Suy ra số chữ số thập phân từ định dạng số của Excel."""
    if not fmt or fmt in ("General", "@"):
        return -1
    m = re.search(r"\.(0+)", fmt)
    return len(m.group(1)) if m else 0


def _auto_decimals(v) -> int:
    """Chọn số chữ số thập phân khi ô không có định dạng rõ ràng."""
    if not is_num(v):
        return 0
    if float(v).is_integer():
        return 0
    return 1 if abs(v) >= 1000 else 2


def _txt(ws, r: int, c: int) -> str:
    """Đọc ô dưới dạng chuỗi chuẩn hoá."""
    return norm_text(ws.cell(r, c).value)


def _val(ws, r: int, c: int):
    """Đọc giá trị ô, loại bỏ chuỗi lỗi của Excel."""
    v = ws.cell(r, c).value
    if isinstance(v, str) and v.strip().startswith("#"):
        return None
    return v


def _note_text(ws, r: int, c: int, v) -> None:
    """Ghi nhận ô số bị nhập dạng chữ để báo cảnh báo."""
    if looks_numeric_text(v):
        found = _TEXT_NUMS.get()
        if found is not None:
            found.setdefault((ws.title, ws.cell(r, c).coordinate), norm_text(v))


def _note_kept(sheet: str, coord: str, raw: str) -> None:
    """Ghi nhận ô số nhập dạng chữ vẫn được in nguyên văn vào báo cáo."""
    found, kept = _TEXT_NUMS.get(), _TEXT_KEPT.get()
    if found is None or (sheet, coord) in found:
        return
    found[(sheet, coord)] = raw
    if kept is not None:
        kept.add((sheet, coord))


def _gnum(ws, r: int, c: int):
    """Đọc ô số; chuỗi trông như số được ghi nhận cảnh báo và trả None."""
    v = _val(ws, r, c)
    if is_num(v):
        return v
    _note_text(ws, r, c, v)
    return None


def _cell(ws, wsf, r: int, c: int) -> Cellv:
    """Đọc một ô kèm số chữ số thập phân theo định dạng Excel."""
    v = _val(ws, r, c)
    d = _decimals_of(wsf.cell(r, c).number_format if wsf is not None else "")
    if d < 0:
        d = _auto_decimals(v)
    return Cellv(value=v, decimals=d)


def _row_empty(ws, r: int, cols: list[int]) -> bool:
    """Hàng không có dữ liệu nào trong phạm vi cột đang đọc."""
    return all(_val(ws, r, c) in (None, "") for c in cols)


# Các khuôn cột đã biết của bảng giải pháp; mỗi phần tử là biểu thức khớp tiêu đề.
LAYOUT_TECH = [r"^TT$|^STT$", r"THÔNG SỐ", r"ĐƠN VỊ", r"GIÁ TRỊ"]
LAYOUT_CAPEX = [r"^TT$|^STT$", r"THIẾT BỊ|HẠNG MỤC", r"ĐƠN VỊ", r"SỐ LƯỢNG",
                r"ĐƠN GIÁ", r"THÀNH TIỀN"]


def _match_layout(ws, header_row: int, layout: list[str], max_col: int = 14) -> list[int] | None:
    """
    Tìm vị trí cột theo tên tiêu đề.

    Nhờ vậy bảng có thêm cột phụ (công thức, ký hiệu, ghi chú) vẫn đọc đúng.
    """
    heads = [(c, _txt(ws, header_row, c).upper()) for c in range(1, max_col + 1)]
    cols: list[int] = []
    start = 0
    for pat in layout:
        rx = re.compile(pat, re.I)
        found = None
        for i in range(start, len(heads)):
            c, t = heads[i]
            if t and rx.search(t):
                found = c
                start = i + 1
                break
        if found is None:
            return None
        cols.append(found)
    return cols


def _block_columns(ws, header_row: int) -> tuple[list[int], list[str]]:
    """Chọn khuôn cột phù hợp cho bảng và trả về (danh sách cột, tiêu đề)."""
    for layout in (LAYOUT_CAPEX, LAYOUT_TECH):
        cols = _match_layout(ws, header_row, layout)
        if cols:
            return cols, [_txt(ws, header_row, c) for c in cols]
    last = 1
    for c in range(1, 15):
        if _txt(ws, header_row, c):
            last = c
    cols = list(range(1, last + 1))
    return cols, [_txt(ws, header_row, c) for c in cols]


MAX_VALUE_COLS = 8
_NOTE_WORDS = re.compile(r"^(GHI CHÚ|CÔNG THỨC|KÝ HIỆU|NGUỒN)\b", re.I)
_HEADER_WORDS = re.compile(r"^(S?TT|THÔNG SỐ|ĐƠN VỊ|GIÁ TRỊ|SỐ LƯỢNG|ĐƠN GIÁ|THÀNH TIỀN|"
                           r"THIẾT BỊ|HẠNG MỤC)\b", re.I)


def _subheads(ws, wsf, header_row: int, cols: list[int]) -> list[str]:
    """
    Nhãn vị trí ở dòng ngay dưới tiêu đề bảng kỹ thuật ('Máy 1', 'Máy 2', 'TỔNG').

    Chỉ nhận khi TT, thông số, đơn vị trống và có từ 2 ô chữ liên tiếp kể từ cột
    GIÁ TRỊ; trả danh sách rỗng nếu không phải. Dừng ở ô trống, ở cột có tiêu đề
    riêng và ở nhãn ghi chú. Trả thừa tối đa 1 nhãn để nơi gọi biết bảng bị cắt.
    """
    if cols != _match_layout(ws, header_row, LAYOUT_TECH):
        return []
    r = header_row + 1
    if any(_val(ws, r, c) not in (None, "") for c in cols[:3]):
        return []
    out: list[str] = []
    for c in range(cols[3], cols[3] + MAX_VALUE_COLS + 1):
        v = _val(ws, r, c)
        if v in (None, "") or (c > cols[3] and _val(ws, header_row, c) not in (None, "")):
            break
        formula = wsf.cell(r, c).value if wsf is not None else v
        text = norm_text(v)
        if _NOTE_WORDS.search(text):
            break
        if (not isinstance(v, str) or looks_numeric_text(v) or not re.search(r"[^\W\d_]", text)
                or str(formula).startswith("=") or _HEADER_WORDS.search(text)):
            return []
        out.append(text)
    return out if len(out) >= 2 else []


def _read_block(ws, wsf, header_row: int, cols: list[int], header: list[str],
                title: str, notes: list | None = None, multi: bool = True) -> Block:
    """
    Đọc một bảng bắt đầu từ dòng tiêu đề cho trước.

    Dừng lại khi gặp hai dòng trống liên tiếp, dòng tiêu đề của bảng kế tiếp
    hoặc tiêu đề bảng mới ở cột A.
    """
    subheads = _subheads(ws, wsf, header_row, cols) if multi else []
    r = header_row + 1
    cut = len(subheads) > MAX_VALUE_COLS
    subheads = subheads[:MAX_VALUE_COLS]
    if subheads:
        cols = cols[:3] + list(range(cols[3], cols[3] + len(subheads)))
        header = header[:4] + [""] * (len(subheads) - 1)
        r += 1                      # dòng nhãn vị trí không phải dòng dữ liệu
    blk = Block(kind="extra", title=title, ncols=len(cols), header=header, subheads=subheads,
                cut_cols=cut)
    blanks = 0
    max_row = ws.max_row          # openpyxl duyệt mọi ô mỗi lần gọi max_row
    while r <= max_row:
        a_txt = _txt(ws, r, 1)
        if a_txt.upper() in {"TT", "STT"} or re.match(r"^Bảng\b", a_txt, re.I):
            break
        if _row_empty(ws, r, cols):
            blanks += 1
            if blanks >= 2:
                break
            r += 1
            continue
        blanks = 0
        cells = [_cell(ws, wsf, r, c) for c in cols]
        label = norm_text(cells[1].value) if len(cells) > 1 else ""
        unit = norm_text(cells[2].value) if len(cells) > 2 else ""
        # "Tổng công suất…", "Tổng chi phí bảo dưỡng…" có số TT là dòng thường, không phải dòng tổng
        is_total = bool(re.match(r"^(tổng|cộng)\b", label, re.I)) and not cells[0].is_number
        # hàng nhãn nhóm: không có số thứ tự và không có đơn vị
        is_group = bool(label) and not cells[0].is_number and not unit and not is_total
        if not is_group:
            for i in range(2, len(cols)):
                if notes is None:
                    _note_text(ws, r, cols[i], cells[i].value)
                elif looks_numeric_text(cells[i].value):
                    notes.append((ws.cell(r, cols[i]).coordinate, norm_text(cells[i].value)))
        if is_group:
            for cv in cells[2:]:
                cv.value = None
        blk.rows.append(Row(cells=cells, is_group=is_group, is_total=is_total))
        r += 1
    return blk


# Các dấu hiệu chỉ có ở bảng chỉ tiêu kinh tế. Bảng kỹ thuật có thể nhắc tới
# "hoàn vốn giản đơn" nên dấu hiệu đó không đủ để phân loại.
ECO_HINTS = ("npv", "hiện tại thuần", "irr", "nội tại", "lợi ích/chi phí",
             "chiết khấu", "tuổi thọ tính toán")
ECO_MIN_HINTS = 2


def _classify(blk: Block, seen: set[str]) -> str:
    """
    Nhận dạng loại bảng sau khi đã đọc nội dung.

    Bảng dòng tiền chi tiết được đánh dấu 'skip' vì báo cáo không trình bày.
    """
    h = " ".join(blk.header).upper()
    labels = " | ".join(r.text(1) for r in blk.rows).lower()
    if "NĂM THỨ" in h:
        return "skip"
    if sum(1 for k in ECO_HINTS if k in labels) >= ECO_MIN_HINTS:
        return "eco"
    if "THIẾT BỊ" in h or ("SỐ LƯỢNG" in h and "ĐƠN GIÁ" in h):
        return "capex"
    if "THÔNG SỐ" in h and "tech" not in seen:
        return "tech"
    return "extra"


def _read_solution_sheet(wb, wbf, sheet_name: str, sol: Solution):
    """Đọc ba bảng chuẩn và các bảng phụ trong một sheet giải pháp."""
    ws = wb[sheet_name]
    wsf = wbf[sheet_name] if wbf is not None else None
    titles: dict[int, str] = {}
    max_row = ws.max_row
    for r in range(1, min(max_row, 200) + 1):
        a = _txt(ws, r, 1)
        if re.match(r"^Bảng\b", a, re.I):
            titles[r] = a
    header_rows = [r for r in range(1, min(max_row, 200) + 1)
                   if _is_tt(_txt(ws, r, 1))]
    seen_kinds: set[str] = set()
    for hr in header_rows:
        title = ""
        for rr in range(hr - 1, max(0, hr - 4), -1):
            if rr in titles:
                title = titles[rr]
                break
        cols, header = _block_columns(ws, hr)
        pending: list = []
        blk = _read_block(ws, wsf, hr, cols, header, title, notes=pending)
        if blk.subheads and _classify(blk, set()) == "eco":
            # bảng kinh tế so sánh phương án: cột sau không phải vị trí, chỉ đọc cột đầu
            pending = []
            blk = _read_block(ws, wsf, hr, cols, header, title, notes=pending, multi=False)
        if not blk.rows:
            continue
        kind = _classify(blk, seen_kinds)
        if kind == "skip":
            continue
        for coord, raw in pending:
            _note_kept(ws.title, coord, raw)
        if kind in seen_kinds and kind != "extra":
            kind = "extra"
        blk.kind = kind
        if kind == "capex" and not any(r_.is_total for r_ in blk.rows):
            # dòng 'Tổng đầu tư' nằm ngay dưới bảng, cột TT để trống
            start = hr + len(blk.rows) + 1 + bool(blk.subheads)
            for rr in range(start, min(start + 3, max_row + 1)):
                if re.match(r"^tổng", _txt(ws, rr, cols[1]), re.I):
                    blk.rows.append(Row(cells=[_cell(ws, wsf, rr, c) for c in cols],
                                        is_total=True))
                    break
        seen_kinds.add(kind)
        sol.blocks.append(blk)


def _is_tt(text: str) -> bool:
    """Ô tiêu đề cột số thứ tự: 'TT' hoặc 'STT'."""
    return text.upper() in {"TT", "STT"}


def _summary_kind(text) -> str | None:
    """Chỉ tiêu ứng với một ô tiêu đề của bảng tổng hợp; 'fuel' là cột nhiên liệu."""
    t = norm_text(text).lower().replace("₂", "2")
    if not t or t.startswith("tiềm năng tiết kiệm"):       # tiêu đề nhóm cột
        return None
    if "hoàn vốn" in t:
        return None if "chiết khấu" in t else "payback_months"
    if "co2" in t or "phát thải" in t:
        return "save_co2"
    if re.search(r"\btoe\b|sơ cấp", t):
        return "save_toe"
    if "đầu tư" in t:
        return "invest"
    if "tiết kiệm chi phí" in t or "chi phí tiết kiệm" in t or re.match(r"^chi phí\s*(\(|$)", t):
        return "save_cost"
    if re.search(r"nhiên liệu|^nl\b|^(than|dầu|gas|lpg|cng|củi|hơi)\b", t):
        return "fuel"
    if re.search(r"\bđiện\b|kwh", t):
        return "save_elec_kwh"
    return None


def _summary_columns(ws, hdr: int, data: GpData
                     ) -> tuple[dict[str, int | None], list[tuple[int, str]]]:
    """Dò cột từng chỉ tiêu theo hai hàng tiêu đề; trả thêm danh sách cột nhiên liệu."""
    found: dict[str, int] = {}
    fuels: list[tuple[int, str]] = []
    for c in range(4, min(ws.max_column, 20) + 1):
        title = _txt(ws, hdr, c)
        kind = _summary_kind(title)
        if not kind:
            title = _txt(ws, hdr + 1, c)
            kind = _summary_kind(title)
        if kind == "fuel":
            fuels.append((c, title))
        elif kind:
            found.setdefault(kind, c)
    if not found:
        data.warnings.append("Bảng tổng hợp giải pháp: không nhận ra tiêu đề cột, tạm đọc theo "
                             "vị trí D..I. Hãy soát lại số liệu.")
        return dict(LEGACY_COLS), []
    missing = [name for key, name in SUMMARY_COLS.items() if key not in found]
    if missing:
        data.warnings.append("Bảng tổng hợp giải pháp: không tìm thấy cột "
                             f"{', '.join(missing)} theo tiêu đề; các chỉ tiêu này để trống.")
    return {key: found.get(key) for key in SUMMARY_COLS}, fuels


def _table_rows(ws, start: int, *, note: bool = False, errors: bool = False):
    """
    Các dòng có số TT của một bảng ở sheet tổng hợp.

    Bỏ qua dòng nhóm; dừng ở tiêu đề bảng khác, dòng 'Tổng' hoặc hai dòng trống liền nhau.
    note: ghi nhận ô số TT nhập dạng chữ để cảnh báo.
    errors: trả cả dòng có ô số TT là lỗi công thức ('#REF!'...).
    """
    blanks = 0
    for r in range(start, ws.max_row + 1):
        value, b, c = _val(ws, r, 2), _txt(ws, r, 2), _txt(ws, r, 3)
        if _is_tt(b):
            return
        if is_num(value):
            blanks = 0
            yield r
            continue
        if b.lower().startswith("tổng") or c.lower().startswith("tổng"):
            return
        if errors and _is_error(b):
            blanks = 0
            yield r
            continue
        if note:
            _note_text(ws, r, 2, value)
        blanks = blanks + 1 if not (b or c) else 0
        if blanks >= 2:
            return


def _parse_group(v) -> int | None:
    """Nhóm giải pháp: nhận số, hoặc chữ 'I', 'II', 'III', 'Nhóm II', '2'."""
    if is_num(v):
        return int(v)
    m = re.match(r"^(?:nhóm\s*)?(iii|ii|i|[1-3])\.?$", norm_text(v), re.I)
    if not m:
        return None
    t = m.group(1).lower()
    return int(t) if t.isdigit() else len(t)


def _is_error(text: str) -> bool:
    """Chuỗi là giá trị lỗi của Excel."""
    return text.startswith("#")


PHASE_HINT = re.compile(r"ngắn hạn|trung hạn|dài hạn|giai đoạn|tiến độ|năm thứ", re.I)


def _header_kinds(ws, r: int) -> set[str]:
    """Các chỉ tiêu nhận ra ở hai hàng tiêu đề bắt đầu từ hàng r."""
    out = set()
    for rr in (r, r + 1):
        for c in range(4, min(ws.max_column, 20) + 1):
            kind = _summary_kind(_txt(ws, rr, c))
            if kind in SUMMARY_COLS:
                out.add(kind)
    return out


def _find_header(ws) -> int | None:
    """Hàng tiêu đề của bảng tổng hợp giải pháp."""
    tt_rows = [r for r in range(1, min(ws.max_row, 30) + 1) if _is_tt(_txt(ws, r, 2))]
    hdr = next((r for r in tt_rows if len(_header_kinds(ws, r)) >= 2), None)
    if hdr is None:
        hdr = next((r for r in tt_rows if "GIẢI PHÁP" in _txt(ws, r, 3).upper()), None)
    return hdr


def _find_progress(ws, hdr: int, last: int) -> int | None:
    """Hàng tiêu đề của bảng tiến độ: tìm dưới bảng tổng hợp trước, rồi mới tìm phía trên."""
    def is_progress(r: int) -> bool:
        if not _is_tt(_txt(ws, r, 2)) or len(_header_kinds(ws, r)) >= 2:
            return False
        return ("GIẢI PHÁP" in _txt(ws, r, 3).upper()
                or any(PHASE_HINT.search(_txt(ws, rr, c))
                       for rr in (r, r + 1) for c in range(4, 8)))

    below = range(hdr + 2, min(ws.max_row, last + 30) + 1)
    return next((r for rows in (below, range(1, hdr)) for r in rows if is_progress(r)), None)


def _payback_in_years(ws, hdr: int, col: int | None) -> bool:
    """Tiêu đề cột hoàn vốn ghi đơn vị là năm."""
    if not col:
        return False
    t = f"{_txt(ws, hdr, col)} {_txt(ws, hdr + 1, col)}".lower()
    return bool("hoàn vốn" in t and re.search(r"\bnăm\b", t) and not re.search(r"\btháng\b", t))


def _fix_payback(data: GpData, years_title: bool):
    """Đưa thời gian hoàn vốn ghi theo năm về tháng."""
    def close(a: float, b: float) -> bool:
        # nới 1e-9 để đúng biên 2% không bị loại vì sai số dấu phẩy động
        return abs(a - b) <= 0.02 * abs(b) * (1 + 1e-9)

    changed = []
    for s in data.solutions:
        v = s.payback_months
        if not (is_num(v) and v):
            continue
        years = years_title
        if is_num(s.invest) and s.invest > 0 and is_num(s.save_cost) and s.save_cost > 0:
            y = s.invest / s.save_cost
            if close(v, y * 12):
                years = False
            elif close(v, y):
                years = True
        if years:
            s.payback_months = v * 12
            changed.append(str(s.index))
    if changed:
        data.warnings.append("Đã đổi thời gian hoàn vốn từ năm sang tháng ở giải pháp "
                             f"{', '.join(changed)}.")


def _read_progress(ws, hdr2: int, seen: dict[int, list[Solution]], solutions: list[Solution]):
    """Gán giai đoạn thực hiện: ghép dòng theo tên giải pháp trước, rồi mới theo số TT."""
    def norm(name: str) -> str:
        return " ".join(name.split()).casefold()

    phases = [_txt(ws, hdr2 + 1, c) for c in range(4, 8)]
    rows = []
    for r in _table_rows(ws, hdr2 + 2, errors=True):
        v = _val(ws, r, 2)
        rows.append((r, int(v) if is_num(v) else None, _txt(ws, r, 3)))
    by_name: dict[str, list[Solution]] = {}
    for s in solutions:
        by_name.setdefault(norm(s.name), []).append(s)

    matched: dict[int, Solution] = {}      # hàng -> giải pháp
    named: set[int] = set()                # id các giải pháp đã ghép theo tên
    for same_number in (True, False):
        for r, number, name in rows:
            if r in matched or not name or _is_error(name):
                continue
            free = [x for x in by_name.get(norm(name), []) if id(x) not in named
                    and (not same_number or (not x.auto_index and x.index == number))]
            if free:
                matched[r] = free[0]
                named.add(id(free[0]))
    for r, number, name in rows:           # một giải pháp ghi ở nhiều dòng
        if r not in matched and name:
            namesakes = by_name.get(norm(name), [])
            x = next((x for x in namesakes if not x.auto_index and x.index == number), None)
            if x is None and len(namesakes) == 1 and namesakes[0].auto_index:
                x = namesakes[0]
            if x is not None:
                matched[r] = x

    used: set[int] = set()
    for r, number, name in rows:
        s = matched.get(r)
        if s is None:
            same = [x for x in seen.get(number, []) if not x.auto_index]
            if not same:
                continue
            free = [x for x in same if id(x) not in named]
            if len(same) > 1:
                free = [x for x in free if id(x) not in used]
            if not free:
                continue
            s = free[0]
            used.add(id(s))
        for k, c in enumerate(range(4, 8)):
            if (norm_text(_val(ws, r, c)).lower() == "x" and phases[k]
                    and phases[k] not in s.phases):
                s.phases.append(phases[k])


def _sum_subrows(ws, sol: Solution, row: int, cols: dict) -> int:
    """
    Cộng chỉ tiêu từ các dòng con (1.1, 1.2...) khi dòng giải pháp để trống.

    Số TT của dòng con là chữ, ghi ở cột TT hoặc cột tên; chỉ nhận đúng một cấp con
    (1.1, không nhận 1.1.1). Trả số dòng đã cộng.
    """
    number = re.compile(rf"^{sol.index}\.\d+\.?(?:\s|$)")
    sums: dict = {}
    count = 0
    for r in range(row + 1, ws.max_row + 1):
        b, c = _txt(ws, r, 2), _txt(ws, r, 3)
        if (is_num(_val(ws, r, 2)) and not number.match(b)) or _is_tt(b) \
                or b.lower().startswith("tổng") or c.lower().startswith("tổng"):
            break
        if not (number.match(b) or number.match(c)):
            continue
        values = {attr: _gnum(ws, r, col) for attr, col in cols.items()
                  if col and attr != "payback_months"}
        values = {attr: v for attr, v in values.items() if is_num(v)}
        for attr, v in values.items():
            sums[attr] = sums.get(attr, 0) + v
        count += bool(values)
    for attr, v in sums.items():
        setattr(sol, attr, v)
    if is_num(sol.invest) and is_num(sol.save_cost) and sol.save_cost > 0:
        sol.payback_months = sol.invest / sol.save_cost * 12
    return count


def _read_summary(ws, data: GpData, *, fuel_note: bool = True,
                  row_of: dict | None = None) -> bool:
    """
    Đọc bảng tổng hợp kết quả và bảng tiến độ thực hiện.

    Returns:
        bool: True nếu tiêu đề cột hoàn vốn ghi đơn vị là năm.
    """
    hdr = _find_header(ws)
    if hdr is None:
        data.warnings.append("Không tìm thấy bảng tổng hợp trong sheet 'Tong hop'.")
        return False
    cols, fuels = _summary_columns(ws, hdr, data)
    fuel_used: list[str] = []
    seen: dict[int, list[Solution]] = {}
    last = hdr + 1
    rows = list(_table_rows(ws, hdr + 2, note=True, errors=True))
    numbers = {int(_val(ws, r, 2)) for r in rows if is_num(_val(ws, r, 2))}
    prev = 0
    renumbered: list[Solution] = []
    bad_names: list[str] = []
    for r in rows:
        name = _txt(ws, r, 3)
        if not name:
            continue
        value = _val(ws, r, 2)
        has_numbers = sum(is_num(_val(ws, r, c)) for c in cols.values() if c) >= 2
        if _is_error(name):
            if is_num(value):
                bad_names.append(f"số TT {int(value)}")
            elif has_numbers:
                bad_names.append(f"dòng {r}")
            continue
        if is_num(value):
            index = int(value)
        else:
            # ô TT lỗi công thức: chỉ nhận dòng có số liệu, bỏ dòng nhóm, dòng cộng
            if (not has_numbers
                    or re.match(r"^(tổng|cộng|nhóm\s+(iii|ii|i|[1-3])\b)", name, re.I)):
                continue
            index = prev + 1
            while index in numbers:
                index += 1
            numbers.add(index)
        last = r
        prev = index
        same = seen.setdefault(index, [])
        s = Solution(index=index, name=name,
                     key=f"{index}-{len(same) + 1}" if same else str(index))
        same.append(s)
        if not is_num(value):
            s.auto_index = True
            renumbered.append(s)
        s.group = _parse_group(_val(ws, r, 1))
        for attr, c in cols.items():
            if c:
                setattr(s, attr, _gnum(ws, r, c))
        if ("nội vi" in unicodedata.normalize("NFC", name).casefold()
                and all(getattr(s, attr) is None for attr in SUMMARY_COLS)):
            count = _sum_subrows(ws, s, r, cols)
            if count:
                s.summed = True
                data.warnings.append(f"Giải pháp {index} '{name}' không có số ở dòng chính của "
                                     f"bảng tổng hợp; đã cộng {count} dòng con {index}.x.")
        for c, title in fuels:
            v = _val(ws, r, c)
            if is_num(v) and v and title not in fuel_used:
                fuel_used.append(title)
        data.solutions.append(s)
        if row_of is not None:
            row_of[id(s)] = r
    if renumbered:
        items = ", ".join(f"'{s.name}' ({'tạm đánh số ' if i == 0 else ''}{s.index})"
                          for i, s in enumerate(renumbered))
        data.warnings.append(f"Ô số TT bị lỗi công thức ở các giải pháp: {items}. "
                             "Hãy sửa lại file Excel.")
    if bad_names:
        data.warnings.append("Bỏ qua các dòng có tên giải pháp bị lỗi công thức: "
                             f"{', '.join(bad_names)}. Hãy sửa lại file Excel.")
    for title in fuel_used if fuel_note else ():
        data.warnings.append(f"Bảng tổng hợp có cột nhiên liệu ('{title}') nhưng báo cáo không "
                             "trình bày riêng lượng nhiên liệu tiết kiệm (phần quy đổi TOE đã gồm).")
    for index, same in seen.items():
        if len(same) > 1:
            names = ", ".join(f"'{s.name}'" for s in same)
            data.warnings.append(f"Số TT {index} bị trùng ở {len(same)} giải pháp: {names}. "
                                 "Hãy đánh số lại để ghép đúng sheet.")

    # bảng tiến độ: cùng danh sách giải pháp, các cột giai đoạn đánh dấu 'x'
    hdr2 = _find_progress(ws, hdr, last)
    if hdr2 is not None:
        _read_progress(ws, hdr2, seen, data.solutions)
    return _payback_in_years(ws, hdr, cols.get("payback_months"))


def constant_rows(ws):
    """
    Các dòng của sheet thông tin chung kèm mục chứa nó.

    Yields:
        (mục, hàng, nhãn cột B); mục là 'gia', 'tieu_thu', 'toe', 'co2' hoặc None.
    """
    section = None
    for r in range(1, ws.max_row + 1):
        a = _txt(ws, r, 1)
        b = _txt(ws, r, 2)
        if re.match(r"^\d+$", a):
            low = b.lower()
            section = ("gia" if "giá năng lượng" in low else
                       "tieu_thu" if "lượng tiêu thụ" in low else
                       "toe" if "toe" in low else
                       "co2" if "co2" in low else None)
            continue
        yield section, r, b


def _read_constants(ws, data: GpData):
    """Đọc các hằng số dùng chung: giá điện, lượng tiêu thụ năm cơ sở."""
    for section, r, b in constant_rows(ws):
        d = _val(ws, r, 4)
        if b and not is_num(d):
            _note_text(ws, r, 4, d)
        if not b or not is_num(d):
            continue
        if section == "gia" and b.lower() == "điện":
            data.elec_price = float(d)
        if section == "tieu_thu" and b.lower() == "điện":
            data.elec_year_kwh = float(d)
        if section:
            data.constants.setdefault(section, {})[b.lower()] = float(d)


@dataclass
class _SheetInfo:
    """Kết quả đọc một sheet ứng viên tính toán giải pháp."""
    title: str
    number: int | None              # số ở đầu tên sheet
    visible: bool
    blocks: list[Block] = field(default_factory=list)
    eco: dict = field(default_factory=dict)
    notes: dict = field(default_factory=dict)   # ô số nhập dạng chữ
    kept: set = field(default_factory=set)
    error: str = ""


def _scan_sheets(wb, wbf, skip) -> list[_SheetInfo]:
    """Đọc mỗi sheet (trừ các sheet trong skip) đúng một lần."""
    out = []
    for ws in wb.worksheets:
        if any(ws is x for x in skip):
            continue
        m = re.match(r"^\s*(\d{1,2})\s*[-.\s]", ws.title)
        info = _SheetInfo(title=ws.title, number=int(m.group(1)) if m else None,
                          visible=ws.sheet_state == "visible")
        sol = Solution(index=0)
        token = _TEXT_NUMS.set(info.notes)
        token_k = _TEXT_KEPT.set(info.kept)
        try:
            _read_solution_sheet(wb, wbf, ws.title, sol)
        except Exception as exc:                          # noqa: BLE001
            info.error = str(exc)
        finally:
            _TEXT_KEPT.reset(token_k)
            _TEXT_NUMS.reset(token)
        info.blocks = sol.blocks
        info.eco = _eco_params(sol)
        out.append(info)
    return out


def _near(a, b) -> bool:
    """Hai số khác 0 lệch nhau không quá 1%."""
    return bool(is_num(a) and is_num(b) and a and b and abs(a - b) <= 0.01 * max(abs(a), abs(b)))


def _words(text: str) -> list[str]:
    """Tách từ, viết thường, bỏ dấu."""
    t = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.findall(r"[^\W_]+", t)


def _name_score(name: str, title: str) -> float:
    """Tỷ lệ từ của tên sheet (bỏ số đầu) có trong tên giải pháp."""
    words = _words(re.sub(r"^\s*\d{1,2}(?!\d)[-._\s]*", "", title))
    if not words:
        return 0.0
    have = set(_words(name))
    return sum(w in have for w in words) / len(words)


def _match_sheets(data: GpData, infos: list[_SheetInfo]) -> list[tuple[Solution, _SheetInfo | None]]:
    """
    Ghép giải pháp với sheet tính toán; mỗi sheet thuộc tối đa một giải pháp.

    Bước 1 ghép theo số liệu (khớp cả đầu tư và tiết kiệm chi phí), bước 2 ghép các
    giải pháp còn lại với sheet hiện cùng số TT.

    Returns:
        list: (giải pháp, sheet) đã ghép ở bước 1 mà số ở tên sheet khác số TT hoặc sheet ẩn.
    """
    chosen: dict[int, int] = {}          # vị trí giải pháp -> vị trí sheet
    taken: set[int] = set()

    def assign(cands):
        for _key, i, j in sorted(cands):
            if i not in chosen and j not in taken:
                chosen[i] = j
                taken.add(j)

    sols = data.solutions
    assign([((s.auto_index or x.number != s.index, not x.visible, -_name_score(s.name, x.title), i, j), i, j)
            for i, s in enumerate(sols) for j, x in enumerate(infos)
            if _near(x.eco.get("invest"), s.invest) and _near(x.eco.get("saving"), s.save_cost)])
    by_data = dict(chosen)
    assign([((-(_near(x.eco.get("invest"), s.invest) + _near(x.eco.get("saving"), s.save_cost)),
              i, j), i, j)
            for i, s in enumerate(sols) for j, x in enumerate(infos)
            if not s.auto_index and x.visible and x.number == s.index])
    for i, j in chosen.items():
        sols[i].sheet = infos[j].title
    return [(sols[i], infos[j]) for i, j in sorted(by_data.items())
            if sols[i].auto_index or infos[j].number != sols[i].index or not infos[j].visible]


def _warn_no_sheet(data: GpData, infos: list[_SheetInfo]):
    """Một cảnh báo gộp cho giải pháp đầu tư có số liệu nhưng không ghép được sheet."""
    missing = [s for s in data.solutions
               if not s.sheet and s.has_numbers and not s.is_management]
    if not missing:
        return
    items = ", ".join(f"{s.index} '{norm_text(s.name)}'" for s in missing)
    txt = (f"Không tìm thấy sheet tính toán của giải pháp {items}; "
           "báo cáo sẽ thiếu bảng tính kỹ thuật.")
    if any(s.auto_index for s in missing):
        txt += " Sửa ô TT bị lỗi rồi tạo lại."
    taken = {s.sheet for s in data.solutions if s.sheet}
    unused = [f"'{x.title}'" for x in infos
              if x.visible and x.title not in taken and any(b.kind == "eco" for b in x.blocks)]
    if unused:
        txt += f" Sheet chưa dùng: {', '.join(unused[:5])}."
    data.warnings.append(txt)


ECO_FIELDS = {
    "invest": r"tổng đầu tư",
    "saving": r"tổng tiết kiệm chi phí",
    "om": r"chi phí (sửa chữa|bảo dưỡng|vận hành|thay thế|nâng cấp)",
    "lifetime": r"tuổi thọ",
    "discount": r"hệ số chiết khấu",
}


def _eco_params(sol: Solution) -> dict:
    """Lấy vốn đầu tư, tiết kiệm, chi phí bảo dưỡng, vòng đời và hệ số chiết khấu."""
    out: dict = {}
    blk = sol.block("eco")
    if blk is None:
        return out
    for row in blk.rows:
        label = row.text(1).lower()
        val = row.cells[-1].value if row.cells else None
        if not is_num(val):
            continue
        for key, pat in ECO_FIELDS.items():
            if key not in out and re.search(pat, label):
                out[key] = float(val)
                break
    return out


def _check_sheet_match(sol: Solution) -> str:
    """Mô tả chỗ số liệu trong sheet giải pháp lệch quá 1% so với bảng tổng hợp; rỗng nếu khớp."""
    eco = _eco_params(sol)
    out = []
    for key, total, label, unit in (("invest", sol.invest, "tổng đầu tư", "triệu VNĐ"),
                                    ("saving", sol.save_cost, "tiết kiệm chi phí",
                                     "triệu VNĐ/năm")):
        v = eco.get(key)
        if is_num(v) and is_num(total) and abs(v - total) > 0.01 * max(abs(v), abs(total)):
            out.append(f"{label} {vn_num(v, 2)} so với {vn_num(total, 2)} {unit}")
    if not out:
        return ""
    return f"giải pháp {sol.index} (sheet '{sol.sheet}') {', '.join(out)}"


def _verify_finance(sol: Solution):
    """Tính lại chỉ tiêu kinh tế theo đúng thông số của giải pháp và so với Excel."""
    if not (is_num(sol.invest) and is_num(sol.save_cost) and sol.save_cost > 0):
        return
    eco = _eco_params(sol)
    lifetime = int(eco.get("lifetime") or finance.LIFETIME)
    discount = (eco.get("discount") or finance.DISCOUNT * 100) / 100.0
    sol.finance = finance.analyse(eco.get("invest", sol.invest),
                                  eco.get("saving", sol.save_cost),
                                  om_year1=eco.get("om"),
                                  lifetime=max(1, lifetime), discount=discount)
    if is_num(sol.payback_months) and is_num(sol.finance.simple_payback_months):
        a, b = float(sol.payback_months), sol.finance.simple_payback_months
        if abs(a - b) > max(0.05, abs(a) * 0.01):
            sol.mismatches.append(
                f"Thời gian hoàn vốn giản đơn trong Excel là {a:.2f} tháng, "
                f"tính lại được {b:.2f} tháng.")


# ══════════════════════ File nhập số liệu (_PLT) ══════════════════════

_CELL_REF = re.compile(
    r"(?:(?:'((?:[^']|'')+)'|([^\W\d][\w.]*))!)?"
    r"(?<![A-Za-z_.])\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?(?![\w(])")
_PLT_REF = re.compile(r"^=\s*(?:'((?:[^']|'')+)'|([^'!=]+))!\$?([A-Z]{1,3})\$?(\d+)$")
_MAX_RANGE = 5000       # vùng lớn hơn thế không lan phụ thuộc (bảng của công cụ rất nhỏ)


def _formula_text(value) -> str | None:
    """Chuỗi công thức của một ô (kể cả công thức mảng)."""
    text = getattr(value, "text", value)
    return text if isinstance(text, str) and text.startswith("=") else None


def _plt_target(formula, static) -> tuple[str, str] | None:
    """(sheet, ô) mà một dòng _PLT trỏ tới; None nếu đã bị xoá."""
    text = _formula_text(formula)
    if text is not None:
        if "#REF" in text:
            return None
        m = _PLT_REF.match(text)
        if m:
            return (m.group(1) or m.group(2)).replace("''", "'"), f"{m.group(3)}{m.group(4)}"
    sheet, _, coord = norm_text(static).rpartition("!")
    return (sheet, coord) if sheet and re.fullmatch(r"[A-Z]{1,3}\d+", coord) else None


def _read_plt(wb, wbf) -> dict | None:
    """Sheet ẩn mô tả file do công cụ tạo; None nếu không phải file đó."""
    if PLT_SHEET not in wb.sheetnames or wb[PLT_SHEET]["A1"].value != PLT_MARK:
        return None
    ws = wb[PLT_SHEET]
    wsf = wbf[PLT_SHEET] if wbf is not None and PLT_SHEET in wbf.sheetnames else None
    out: dict = {"computed": is_num(ws["C1"].value), "sols": {}, "info": []}
    for r in range(3, ws.max_row + 1):
        kind, sid, static, label = (ws.cell(r, c).value for c in (1, 2, 4, 5))
        if kind not in ("sheet", "tt", "nhap", "mau", "giu", "info"):
            continue
        ref = _plt_target(wsf.cell(r, 3).value if wsf is not None else None, static)
        if ref is not None and ref[0] not in wb.sheetnames:
            ref = None
        rec = {"ref": ref, "label": norm_text(label), "example": ws.cell(r, 6).value}
        if kind == "info":
            out["info"].append(rec)
            continue
        sol = out["sols"].setdefault(str(sid), {"sheet": None, "tt": None, "name": "",
                                                "nhap": [], "mau": [], "giu": []})
        if kind == "sheet":
            sol["sheet"] = ref[0] if ref else None
        elif kind == "tt":
            sol["tt"], sol["name"] = ref, rec["label"]
        else:
            sol[kind].append(rec)
    return out


def _is_blank(value, example) -> bool:
    """Ô nhập còn trống: rỗng hoặc không phải số (ví dụ là chữ thì nhận chữ)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return True
    if isinstance(example, str):
        return False
    return not is_num(value)


def _dependents(wbf) -> dict:
    """(sheet, ô) -> các ô công thức dùng trực tiếp ô đó."""
    out: dict = {}
    for ws in wbf.worksheets:
        if ws.title == PLT_SHEET:
            continue
        for row in ws.iter_rows():
            for cell in row:
                text = _formula_text(cell.value)
                if text is None:
                    continue
                here = (ws.title, cell.coordinate)
                for m in _CELL_REF.finditer(re.sub(r'"[^"]*"', '""', text)):
                    sheet = (m.group(1) or m.group(2) or ws.title).replace("''", "'")
                    c1, r1 = column_index_from_string(m.group(3)), int(m.group(4))
                    c2 = column_index_from_string(m.group(5)) if m.group(5) else c1
                    r2 = int(m.group(6)) if m.group(6) else r1
                    if (abs(r2 - r1) + 1) * (abs(c2 - c1) + 1) > _MAX_RANGE:
                        continue
                    for rr in range(min(r1, r2), max(r1, r2) + 1):
                        for cc in range(min(c1, c2), max(c1, c2) + 1):
                            out.setdefault((sheet, f"{get_column_letter(cc)}{rr}"),
                                           set()).add(here)
    return out


def _spread(graph: dict, seeds) -> set:
    """Mọi ô công thức phụ thuộc (trực tiếp hoặc gián tiếp) vào các ô gốc."""
    seen: set = set()
    todo = list(seeds)
    while todo:
        for cell in graph.get(todo.pop(), ()):
            if cell not in seen:
                seen.add(cell)
                todo.append(cell)
    return seen


def _blank_dependents(wb, graph: dict, seeds) -> None:
    """
    Xoá giá trị các ô công thức phụ thuộc ô còn trống.

    Excel tính ô trống thành 0 nên nếu không xoá, số 0 (hoặc số tính thiếu) sẽ
    lọt vào báo cáo.
    """
    for sheet, coord in _spread(graph, seeds):
        if sheet not in wb.sheetnames:
            continue
        cell = wb[sheet][coord]
        if not isinstance(cell, MergedCell):
            cell.value = None


def _missing_note(labels: list[str]) -> str:
    """'còn trống 5 ô bắt buộc (a; b; c; ...)'."""
    head = "; ".join(labels[:3]) + ("; ..." if len(labels) > 3 else "")
    return f"còn trống {len(labels)} ô bắt buộc ({head})"


def _same_sample(value, example) -> bool:
    """Ô còn đúng số ví dụ (số thực so tương đối 1e-9)."""
    if is_num(value) and is_num(example):
        return math.isclose(value, example, rel_tol=1e-9)
    return value == example


def _has_example(example) -> bool:
    """Ví dụ ghi trong _PLT không trống."""
    return example is not None and bool(str(example).strip())


def _prepare_plt(wb, wbf, plt: dict) -> dict:
    """
    Tìm ô còn trống, xoá số tính từ ô trống.

    Ô 'mau', 'giu' bị xoá trống cũng tính là ô còn trống.

    Trả {"info": [nhãn ô chung còn trống],
         "sols": {id: ([nhãn trống], số ô còn ví dụ, số ô có ví dụ)}}.
    """
    def value(ref):
        return wb[ref[0]][ref[1]].value

    graph = _dependents(wbf) if wbf is not None else {}
    blank_info = [x for x in plt["info"] if x["ref"] and _is_blank(value(x["ref"]), x["example"])]
    seeds = [x["ref"] for x in blank_info]
    sheets = {s["sheet"] for s in plt["sols"].values() if s["sheet"]}
    missing: dict = {}
    for sid, sol in plt["sols"].items():
        required = sol["nhap"] + [x for x in sol["mau"] + sol["giu"] if _has_example(x["example"])]
        empty = [x for x in required if x["ref"] and _is_blank(value(x["ref"]), x["example"])]
        sample = [x for x in sol["mau"] if x["ref"] and _has_example(x["example"])]
        unchanged = sum(_same_sample(value(x["ref"]), x["example"]) for x in sample)
        seeds += [x["ref"] for x in empty]
        missing[sid] = ([x["label"] for x in empty], unchanged, len(sample))
    info = []
    for x in blank_info:
        sheet, coord = x["ref"]
        always = re.search(r"^(giá điện|điện năm cơ sở)", x["label"], re.I)
        if always or any(c[0] in sheets for c in _spread(graph, [(sheet, coord)])):
            info.append(x["label"])
    _blank_dependents(wb, graph, seeds)
    return {"info": info, "sols": missing}


def _norm_name(name: str) -> str:
    return " ".join(unicodedata.normalize("NFC", str(name or "")).split()).casefold()


def _match_plt(data: GpData, plt: dict, row_of: dict, sum_title: str) -> dict:
    """Ghép giải pháp ở 'Tong hop' với mục trong _PLT: theo tên trước, rồi theo hàng."""
    matched: dict[int, str] = {}        # id(giải pháp) -> mã
    names: dict = {}
    for sid, rec in plt["sols"].items():
        names.setdefault(_norm_name(rec["name"]), []).append(sid)
    count: dict = {}
    for s in data.solutions:
        count[_norm_name(s.name)] = count.get(_norm_name(s.name), 0) + 1
    for s in data.solutions:
        key = _norm_name(s.name)
        if len(names.get(key, ())) == 1 and count[key] == 1:
            matched[id(s)] = names[key][0]
    for s in data.solutions:
        if id(s) in matched:
            continue
        for sid, rec in plt["sols"].items():
            ref = rec["tt"]
            if (ref and sid not in matched.values() and ref[0] == sum_title
                    and int(re.sub(r"\D", "", ref[1])) == row_of.get(id(s))):
                matched[id(s)] = sid
                break
    return matched


def _read_gp1_extras(sol: Solution) -> None:
    """Đọc tỷ lệ, năm cơ sở của GP1 rồi bỏ dòng năm khỏi bảng (tránh in '2.025')."""
    tech = sol.block("tech")
    if tech is None:
        return
    keep = []
    for row in tech.rows:
        label = row.text(1).lower()
        value = row.cells[3].value if len(row.cells) > 3 else None
        if label.startswith("năm cơ sở"):
            if is_num(value) and 2000 <= value <= 2099:
                sol.base_year = int(value)
            continue
        if label.startswith("tỷ lệ tiết kiệm") and is_num(value):
            sol.rate = float(value)
        keep.append(row)
    tech.rows = keep


def _base_year(ws) -> int | None:
    """Năm cơ sở ghi bằng chữ 'năm 20xx' trong sheet thông tin chung."""
    years = set()
    for row in ws.iter_rows(max_row=min(ws.max_row, 200), values_only=True):
        for v in row:
            if not isinstance(v, str):
                continue
            found = [int(y) for y in re.findall(r"năm\s+(20\d\d)(?!\d)",
                                                unicodedata.normalize("NFC", v), re.I)]
            if found and "lượng tiêu thụ" in v.lower():
                return found[0]
            years.update(found)
    return years.pop() if len(years) == 1 else None


def load_gp(path: str, *, strict: bool = False) -> GpData:
    """
    Đọc toàn bộ file Excel giải pháp tiết kiệm năng lượng.

    Args:
        path: Đường dẫn file .xlsx/.xlsm.
        strict: True thì raise ValueError khi thiếu sheet tổng hợp hoặc không có giải pháp nào.

    Returns:
        GpData: Danh sách giải pháp kèm ba bảng tính và chỉ tiêu kinh tế.
    """
    found: dict = {}
    kept: set = set()
    token = _TEXT_NUMS.set(found)
    token_k = _TEXT_KEPT.set(kept)
    try:
        data = _load_gp_body(path, found)
    finally:
        _TEXT_KEPT.reset(token_k)
        _TEXT_NUMS.reset(token)
    if strict:
        if data.no_summary:
            raise ValueError(ERR_NO_SUMMARY)
        if not data.solutions:
            raise ValueError(ERR_NO_SOLUTION)
    return data


def _load_gp_body(path: str, found: dict) -> GpData:
    """Phần đọc thực sự của load_gp."""
    wb = openpyxl.load_workbook(path, data_only=True)
    try:
        wbf = openpyxl.load_workbook(path, data_only=False)
    except Exception:
        wbf = None
    data = GpData(source_file=path)

    def sheet(pattern: str):
        rx = re.compile(pattern, re.I)
        for ws in wb.worksheets:
            if rx.search(ws.title):
                return ws
        return None

    ws_info = sheet(r"Thong\s*tin|Thông\s*tin")
    ws_sum = sheet(r"Tong\s*hop|Tổng\s*hợp")
    plt = _read_plt(wb, wbf)
    state = None
    if plt is not None:
        data.plt = True
        if not plt["computed"]:
            data.warnings.append(ERR_NOT_COMPUTED)
        state = _prepare_plt(wb, wbf, plt)
    if ws_info is not None:
        data.company = _txt(ws_info, 1, 1)
        if plt is not None and data.company.startswith("["):
            data.company = ""
        _read_constants(ws_info, data)
        data.base_year = _base_year(ws_info)
    if ws_sum is None:
        data.warnings.append("Không tìm thấy sheet tổng hợp giải pháp.")
        data.no_summary = True
        data.warnings.extend(text_num_warnings(found, kept=_TEXT_KEPT.get() or set()))
        return data
    if not data.company:
        data.company = _txt(ws_sum, 1, 2)
    row_of: dict = {}
    years_title = _read_summary(ws_sum, data, fuel_note=plt is None, row_of=row_of)
    _fix_payback(data, years_title)
    skip = [ws_sum, ws_info]
    if plt is not None:
        skip += [wb[n] for n in (PLT_SHEET, GUIDE_SHEET) if n in wb.sheetnames]
    infos = _scan_sheets(wb, wbf, skip)

    matched = _match_plt(data, plt, row_of, ws_sum.title) if plt is not None else {}
    # số cộng từ dòng con không ứng với một sheet tính toán nào
    others = [s for s in data.solutions if id(s) not in matched and not s.summed]
    used = {plt["sols"][sid]["sheet"] for sid in matched.values()} if plt is not None else set()
    part = GpData(solutions=others)
    moved = _match_sheets(part, [x for x in infos if x.title not in used])
    if moved:
        pairs = "; ".join(f"giải pháp {s.index} <- '{x.title}'" + ("" if x.visible else " (sheet ẩn)")
                          for s, x in moved)
        data.warnings.append("Đã ghép sheet theo số liệu vì số ở tên sheet không khớp số TT "
                             f"hoặc sheet đang ẩn: {pairs}.")

    by_title = {x.title: x for x in infos}
    deleted: list[Solution] = []
    for s in data.solutions:
        sid = matched.get(id(s))
        if sid is None:
            continue
        sheet_name = plt["sols"][sid]["sheet"]
        if sheet_name in by_title:
            s.sheet = sheet_name
        else:
            deleted.append(s)
            for attr in SUMMARY_COLS:
                setattr(s, attr, None)
            data.warnings.append(f"Sheet tính toán của giải pháp {s.index} "
                                 f"'{s.name}' đã bị xoá.")
        if sid == GP1_ID:
            s.noi_vi, s.key = True, GP1_ID
        else:
            s.entry_id = sid
    _warn_no_sheet(data, infos)

    mismatched = []
    for s in data.solutions:
        if s.sheet:
            info = by_title[s.sheet]
            s.blocks = info.blocks
            for key, raw in info.notes.items():
                found.setdefault(key, raw)
            kept = _TEXT_KEPT.get()
            if kept is not None:
                kept.update(info.kept)
            if any(b.cut_cols for b in info.blocks):
                data.warnings.append(
                    f"Giải pháp {s.index}: bảng kỹ thuật có hơn {MAX_VALUE_COLS} cột vị trí, "
                    f"báo cáo chỉ lấy {MAX_VALUE_COLS} cột đầu.")
            if info.error:
                data.warnings.append(
                    f"Giải pháp {s.index}: lỗi đọc sheet '{s.sheet}': {info.error}")
            else:
                diff = _check_sheet_match(s)
                if diff:
                    mismatched.append(diff)
    if mismatched:
        data.warnings.append("Số liệu trong sheet lệch bảng tổng hợp, kiểm tra có ghép nhầm "
                             f"sheet không: {'; '.join(mismatched)}.")
    if state is not None:
        if state["info"]:
            data.warnings.append(f"Thong tin chung: {_missing_note(state['info'])}.")
        for s in data.solutions:
            sid = matched.get(id(s))
            if sid is None or s in deleted:
                continue
            labels, unchanged, total = state["sols"][sid]
            notes = [_missing_note(labels) + "."] if labels else []
            if unchanged and unchanged == total:
                notes.append("Bảng phụ còn nguyên số ví dụ.")
            elif unchanged:
                notes.append(f"Bảng phụ còn {unchanged}/{total} ô giữ số ví dụ.")
            if notes:
                data.warnings.append(f"Giải pháp {s.index} '{s.name}': {' '.join(notes)}")
            if s.noi_vi:
                _read_gp1_extras(s)
    for s in data.solutions:
        _verify_finance(s)
        if s.mismatches:
            data.warnings.extend(f"Giải pháp {s.index}: {m}" for m in s.mismatches)

    if not data.solutions:
        data.warnings.append("Không đọc được giải pháp nào.")
    ungrouped = [str(s.index) for s in data.solutions if s.group is None]
    if ungrouped:
        data.warnings.append(f"Giải pháp {', '.join(ungrouped)} chưa được phân nhóm "
                             "(cột nhóm ở sheet tổng hợp).")
    data.warnings.extend(text_num_warnings(found, kept=_TEXT_KEPT.get() or set()))
    return data
