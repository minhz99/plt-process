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

import re
from contextvars import ContextVar
from dataclasses import dataclass, field

import openpyxl

from modules.ktnl import finance
from modules.ktnl.vnnum import is_num, looks_numeric_text, norm_text, text_num_warnings

GROUP_NAME = {1: "I", 2: "II", 3: "III"}

# bộ gom ô số nhập dạng chữ theo từng lần đọc (an toàn đa luồng)
_TEXT_NUMS: ContextVar[dict | None] = ContextVar("ktnl_gp_text_nums", default=None)
_TEXT_KEPT: ContextVar[set | None] = ContextVar("ktnl_gp_text_kept", default=None)
ERR_NO_SUMMARY = ("File giải pháp (GP TKNL) không có sheet tổng hợp giải pháp ('Tong hop') — "
                  "có thể chọn nhầm file dữ liệu năng lượng (DLNL)?")
ERR_NO_SOLUTION = "File giải pháp (GP TKNL) không đọc được giải pháp nào trong sheet tổng hợp."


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

    @property
    def has_numbers(self) -> bool:
        """Giải pháp đã có số liệu tính toán."""
        return any(is_num(v) for v in (self.invest, self.save_cost, self.save_toe,
                                       self.save_elec_kwh))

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


def _read_block(ws, wsf, header_row: int, cols: list[int], header: list[str],
                title: str, notes: list | None = None) -> Block:
    """
    Đọc một bảng bắt đầu từ dòng tiêu đề cho trước.

    Dừng lại khi gặp hai dòng trống liên tiếp, dòng tiêu đề của bảng kế tiếp
    hoặc tiêu đề bảng mới ở cột A.
    """
    blk = Block(kind="extra", title=title, ncols=len(cols), header=header)
    r = header_row + 1
    blanks = 0
    while r <= ws.max_row:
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
    for r in range(1, min(ws.max_row, 200) + 1):
        a = _txt(ws, r, 1)
        if re.match(r"^Bảng\b", a, re.I):
            titles[r] = a
    header_rows = [r for r in range(1, min(ws.max_row, 200) + 1)
                   if _txt(ws, r, 1).upper() == "TT"]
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
            start = hr + len(blk.rows) + 1
            for rr in range(start, min(start + 3, ws.max_row + 1)):
                if re.match(r"^tổng", _txt(ws, rr, cols[1]), re.I):
                    blk.rows.append(Row(cells=[_cell(ws, wsf, rr, c) for c in cols],
                                        is_total=True))
                    break
        seen_kinds.add(kind)
        sol.blocks.append(blk)


def _read_summary(ws, data: GpData):
    """Đọc bảng tổng hợp kết quả và bảng tiến độ thực hiện."""
    hdr = None
    for r in range(1, min(ws.max_row, 30) + 1):
        if _txt(ws, r, 2).upper() == "TT" and "GIẢI PHÁP" in _txt(ws, r, 3).upper():
            hdr = r
            break
    if hdr is None:
        data.warnings.append("Không tìm thấy bảng tổng hợp trong sheet 'Tong hop'.")
        return
    r = hdr + 2
    while r <= ws.max_row:
        name = _txt(ws, r, 3)
        idx = _gnum(ws, r, 2)
        if not name or norm_text(name).lower().startswith("tổng"):
            break
        if not is_num(idx):
            r += 1
            continue
        s = Solution(index=int(idx), name=name)
        grp = _val(ws, r, 1)
        s.group = int(grp) if is_num(grp) else None
        s.save_elec_kwh = _gnum(ws, r, 4)
        s.save_toe = _gnum(ws, r, 5)
        s.save_co2 = _gnum(ws, r, 6)
        s.invest = _gnum(ws, r, 7)
        s.save_cost = _gnum(ws, r, 8)
        s.payback_months = _gnum(ws, r, 9)
        data.solutions.append(s)
        r += 1

    # bảng tiến độ: cùng danh sách giải pháp, các cột giai đoạn đánh dấu 'x'
    hdr2 = None
    for rr in range(r, min(ws.max_row, r + 30) + 1):
        if _txt(ws, rr, 2).upper() == "TT" and "GIẢI PHÁP" in _txt(ws, rr, 3).upper():
            hdr2 = rr
            break
    if hdr2 is None:
        return
    phases = [_txt(ws, hdr2 + 1, c) for c in range(4, 8)]
    by_index = {s.index: s for s in data.solutions}
    rr = hdr2 + 2
    while rr <= ws.max_row:
        idx = _val(ws, rr, 2)
        if not is_num(idx):
            break
        s = by_index.get(int(idx))
        if s is not None:
            for k, c in enumerate(range(4, 8)):
                if norm_text(_val(ws, rr, c)).lower() == "x" and k < len(phases) and phases[k]:
                    s.phases.append(phases[k])
        rr += 1


def _read_constants(ws, data: GpData):
    """Đọc các hằng số dùng chung: giá điện, lượng tiêu thụ năm cơ sở."""
    section = None
    for r in range(1, ws.max_row + 1):
        a = _txt(ws, r, 1)
        b = _txt(ws, r, 2)
        d = _val(ws, r, 4)
        if re.match(r"^\d+$", a):
            low = b.lower()
            section = ("gia" if "giá năng lượng" in low else
                       "tieu_thu" if "lượng tiêu thụ" in low else
                       "toe" if "toe" in low else
                       "co2" if "co2" in low else None)
            continue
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


def _match_sheets(wb, data: GpData):
    """Ghép mỗi giải pháp với sheet tính toán theo số thứ tự ở đầu tên sheet."""
    by_num: dict[int, str] = {}
    for ws in wb.worksheets:
        if ws.sheet_state != "visible":
            continue
        m = re.match(r"^\s*(\d{1,2})\s*[-.\s]", ws.title)
        if m:
            by_num.setdefault(int(m.group(1)), ws.title)
    for s in data.solutions:
        s.sheet = by_num.get(s.index)


ECO_FIELDS = {
    "invest": r"tổng đầu tư",
    "saving": r"tổng tiết kiệm chi phí",
    "om": r"chi phí (sửa chữa|bảo dưỡng|vận hành)",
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
    if ws_info is not None:
        data.company = _txt(ws_info, 1, 1)
        _read_constants(ws_info, data)
    if ws_sum is None:
        data.warnings.append("Không tìm thấy sheet tổng hợp giải pháp.")
        data.no_summary = True
        data.warnings.extend(text_num_warnings(found, kept=_TEXT_KEPT.get() or set()))
        return data
    if not data.company:
        data.company = _txt(ws_sum, 1, 2)
    _read_summary(ws_sum, data)
    _match_sheets(wb, data)

    for s in data.solutions:
        if s.sheet:
            try:
                _read_solution_sheet(wb, wbf, s.sheet, s)
            except Exception as exc:                      # noqa: BLE001
                data.warnings.append(f"Giải pháp {s.index}: lỗi đọc sheet '{s.sheet}': {exc}")
        _verify_finance(s)
        if s.mismatches:
            data.warnings.extend(f"Giải pháp {s.index}: {m}" for m in s.mismatches)

    if not data.solutions:
        data.warnings.append("Không đọc được giải pháp nào.")
    for s in data.solutions:
        if s.group is None:
            data.warnings.append(
                f"Giải pháp {s.index} chưa được phân nhóm (cột nhóm ở sheet tổng hợp).")
    data.warnings.extend(text_num_warnings(found, kept=_TEXT_KEPT.get() or set()))
    return data
