# -*- coding: utf-8 -*-
"""
Đọc file Excel dữ liệu năng lượng (DLNL) thành cấu trúc dữ liệu cho phần Word.

File nguồn là biểu mẫu "20xx - DLNL - <TÊN CÔNG TY>.xlsx" đang dùng, gồm các sheet:
01-Information, 02-Materials, 04-Product, 06-3 Prices, 07-Energy,
09-Consumption rate, 10-Baseline.

Bộ đọc định vị theo nhãn trong ô (không theo số dòng cố định) để chịu được
việc người dùng thêm/bớt dòng.
"""
from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import dataclass, field

import openpyxl

from modules.ktnl.vnnum import is_num, looks_numeric_text, norm_text, text_num_warnings, vn_num

MONTHS = list(range(1, 13))
TIERS = ("bt", "cd", "td")
TIER_LABELS = {"bt": "Bình thường", "cd": "Cao điểm", "td": "Thấp điểm"}

# bộ gom ô số nhập dạng chữ theo từng lần đọc (an toàn đa luồng)
_TEXT_NUMS: ContextVar[dict | None] = ContextVar("ktnl_dlnl_text_nums", default=None)
ERR_NO_PERIOD = ("File dữ liệu năng lượng (DLNL) không đọc được kỳ số liệu nào — "
                 "có thể chọn nhầm file giải pháp?")


# ══════════════════════ Cấu trúc dữ liệu ══════════════════════

@dataclass
class Period:
    """Một kỳ số liệu: năm đủ 12 tháng hoặc năm dở dang."""
    label: str                      # nhãn hiển thị, ví dụ 'Năm 2025' hoặc '01-08/2026'
    year: int
    n_months: int = 12
    partial: bool = False
    start: int = 1                  # tháng đầu tiên của kỳ

    @property
    def short(self) -> str:
        """Nhãn ngắn dùng trong tiêu đề cột."""
        return self.label if self.partial else f"Năm {self.year}"

    @property
    def months(self) -> list[int]:
        """Danh sách tháng có trong kỳ."""
        return list(range(self.start, self.last_month + 1))

    @property
    def last_month(self) -> int:
        """Tháng cuối cùng của kỳ."""
        return min(12, self.start + self.n_months - 1)


@dataclass
class Series:
    """Một chuỗi số liệu theo (kỳ, tháng)."""
    name: str
    unit: str = ""
    qty: dict = field(default_factory=dict)      # (period_label, month) -> value
    cost: dict = field(default_factory=dict)     # (period_label, month) -> triệu VNĐ

    def year_sum(self, p: Period, which: str = "qty"):
        """Tổng cả kỳ của chuỗi."""
        src = self.qty if which == "qty" else self.cost
        vals = [src.get((p.label, m)) for m in p.months]
        nums = [v for v in vals if is_num(v)]
        return float(sum(nums)) if nums else None

    def has_data(self) -> bool:
        """Chuỗi có ít nhất một giá trị khác 0."""
        return any(is_num(v) and v != 0 for v in self.qty.values())


@dataclass
class SecBlock:
    """Bảng suất tiêu hao của một dạng năng lượng."""
    fuel: str
    energy_unit: str = ""
    rate_unit: str = ""
    energy: dict = field(default_factory=dict)   # (period, month) -> tiêu thụ
    product: dict = field(default_factory=dict)  # (period, month) -> sản lượng
    rate: dict = field(default_factory=dict)     # (period, month) -> suất tiêu hao
    avg: dict = field(default_factory=dict)      # period -> suất tiêu hao trung bình

    def has_data(self) -> bool:
        """Bảng có số liệu suất tiêu hao khác 0."""
        return any(is_num(v) and v != 0 for v in self.rate.values())


@dataclass
class DlnlData:
    """Toàn bộ dữ liệu năng lượng đọc từ một file Excel."""
    company: str = ""
    source_file: str = ""
    periods: list[Period] = field(default_factory=list)
    base_period: Period | None = None            # kỳ cơ sở: kỳ đủ 12 tháng gần nhất

    elec_tiers: dict = field(default_factory=dict)   # (period, month, tier) -> kWh
    elec_tier_cost: dict = field(default_factory=dict)  # (period, month, tier) -> triệu VNĐ

    fuels: list[Series] = field(default_factory=list)     # điện, dầu DO, nước, ...
    toe_month: dict = field(default_factory=dict)         # (period, month) -> TOE
    product_month: dict = field(default_factory=dict)     # (period, month) -> tổng sản lượng
    product_unit: str = ""

    products: list[Series] = field(default_factory=list)  # từng loại sản phẩm (tổng theo kỳ)
    materials: list[Series] = field(default_factory=list)  # từng loại nguyên liệu
    prices: list[Series] = field(default_factory=list)    # giá trung bình theo kỳ
    costs: list[Series] = field(default_factory=list)     # chi phí theo kỳ
    totals: list[Series] = field(default_factory=list)    # tổng tiêu thụ theo kỳ
    toe_split: list[Series] = field(default_factory=list)  # TOE theo loại năng lượng

    sec: list[SecBlock] = field(default_factory=list)
    baseline_rows: list[dict] = field(default_factory=list)
    baseline_cols: dict = field(default_factory=dict)      # tên cột -> nhãn hiển thị

    factors: dict = field(default_factory=dict)            # hệ số TOE/CO2 theo tên nhiên liệu
    operating_days: float | None = None
    operating_hours: float | None = None

    warnings: list[str] = field(default_factory=list)

    # ── truy vấn tiện dụng ──
    def fuel(self, name: str) -> Series | None:
        """Lấy chuỗi nhiên liệu theo tên (không phân biệt hoa thường)."""
        key = norm_text(name).lower()
        for s in self.fuels:
            if norm_text(s.name).lower() == key:
                return s
        return None

    def active_fuels(self) -> list[Series]:
        """Các dạng năng lượng/nước thực sự có số liệu."""
        return [s for s in self.fuels if s.has_data()]

    def period(self, label: str) -> Period | None:
        """Lấy kỳ theo nhãn."""
        for p in self.periods:
            if p.label == label:
                return p
        return None


# ══════════════════════ Hàm đọc ══════════════════════

def _cell(ws, r: int, c: int):
    """Đọc một ô, trả về None nếu là chuỗi lỗi của Excel."""
    v = ws.cell(r, c).value
    if isinstance(v, str):
        t = v.strip()
        if t.startswith("#") or t in {"-", ""}:
            return None if t != "-" else "-"
        return v
    return v


def _num(ws, r: int, c: int):
    """Đọc một ô và chỉ trả về giá trị nếu là số."""
    v = _cell(ws, r, c)
    if not is_num(v) and looks_numeric_text(v):
        found = _TEXT_NUMS.get()
        if found is not None:
            found.setdefault((ws.title, ws.cell(r, c).coordinate), norm_text(v))
    return float(v) if is_num(v) else None


def _txt(ws, r: int, c: int) -> str:
    """Đọc một ô dưới dạng chuỗi đã chuẩn hoá."""
    return norm_text(ws.cell(r, c).value)


def _find_rows(ws, col: int, pattern: str, limit: int | None = None) -> list[int]:
    """Tìm các dòng mà ô ở cột `col` khớp biểu thức chính quy."""
    out = []
    rx = re.compile(pattern, re.I)
    for r in range(1, (limit or ws.max_row) + 1):
        if rx.search(_txt(ws, r, col)):
            out.append(r)
    return out


def _parse_period_label(label: str) -> Period | None:
    """
    Nhận dạng nhãn kỳ số liệu.

    Chấp nhận 'Năm 2025', '2025', '01-08/2026', 'T1-T8/2026', 'T01-T08/2026'.
    """
    s = norm_text(label)
    if not s:
        return None
    m = re.match(r"^T?0?(\d{1,2})\s*-\s*T?0?(\d{1,2})\s*/\s*(\d{4})$", s, re.I)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= a <= b <= 12:
            # nhãn chuẩn hoá để các sheet viết khác nhau vẫn khớp cùng một kỳ
            return Period(label=f"{a:02d} - {b:02d}/{y}", year=y, n_months=b - a + 1, partial=True,
                          start=a)
    m = re.match(r"^(?:Năm\s*)?(\d{4})$", s, re.I)
    if m:
        y = int(m.group(1))
        if 1990 <= y <= 2100:
            return Period(label=f"Năm {y}", year=y, n_months=12, partial=False)
    return None


def _periods_from_row(ws, row: int, cols: list[int]) -> list[tuple[int, Period]]:
    """
    Đọc các nhãn kỳ nằm trên một dòng tại các cột cho trước.

    Mỗi kỳ chỉ lấy lần xuất hiện đầu tiên, vì các sheet thường có thêm khối phụ
    bên phải lặp lại nhãn năm cho biểu đồ.
    """
    out: list[tuple[int, Period]] = []
    seen: set[str] = set()
    for c in cols:
        p = _parse_period_label(_txt(ws, row, c))
        if p and p.label not in seen:
            seen.add(p.label)
            out.append((c, p))
    return out


# ── 01-Information: hệ số quy đổi ──

def _read_information(ws, data: DlnlData):
    """Đọc các hệ số nhiệt trị, CO2, TOE và số ngày/giờ hoạt động."""
    section = None
    for r in range(1, ws.max_row + 1):
        a = _txt(ws, r, 1)
        b = _txt(ws, r, 2)
        d = _num(ws, r, 4)
        if re.match(r"^\d+$", a):
            low = b.lower()
            if "nhiệt trị" in low:
                section = "nhiet_tri"
            elif "co2" in low:
                section = "co2"
            elif "toe" in low:
                section = "toe"
            elif "khối lượng riêng" in low:
                section = "kl_rieng"
            elif "số ngày hoạt động" in low:
                data.operating_days = d
                section = None
            else:
                section = None
            continue
        if "số giờ vận hành" in b.lower():
            data.operating_hours = d
            continue
        if section and b and d is not None:
            data.factors.setdefault(section, {})[norm_text(b).lower()] = d


# ── 06-3 Prices: điện ba giá ──

def _read_three_prices(ws, data: DlnlData):
    """Đọc các khối điện ba giá, mỗi kỳ một khối."""
    for r in range(1, ws.max_row + 1):
        p = _parse_period_label(_txt(ws, r, 1))
        if not p:
            continue
        if _txt(ws, r + 2, 1).lower() != "tháng":
            continue
        if not data.period(p.label):
            data.periods.append(p)
        last = 0
        for i, m in enumerate(MONTHS):
            rr = r + 4 + i
            if _num(ws, rr, 1) != m:
                continue
            vals = {t: _num(ws, rr, 2 + k) for k, t in enumerate(TIERS)}
            costs = {t: _num(ws, rr, 6 + k) for k, t in enumerate(TIERS)}
            if m >= p.start and any(v for v in vals.values()):
                last = max(last, m)
            for t in TIERS:
                data.elec_tiers[(p.label, m, t)] = vals[t]
                data.elec_tier_cost[(p.label, m, t)] = costs[t]
        if p.partial and last:
            p.n_months = last - p.start + 1


# ── 07-Energy: nhiên liệu, TOE, giá, chi phí ──

def _read_energy(ws, data: DlnlData):
    """Đọc các khối tiêu thụ từng dạng năng lượng, khối TOE và các bảng tổng hợp."""
    for r in _find_rows(ws, 1, r"^Thống kê tiêu thụ"):
        name = ""
        for c in range(2, 8):
            name = _txt(ws, r, c)
            if name:
                break
        if not name:
            continue
        hdr = r + 2
        if _txt(ws, hdr, 1).lower() != "tháng":
            continue
        double = _num(ws, hdr + 1, 1) != 1      # có hàng tiêu đề thứ hai hay không
        first_data = hdr + 2 if double else hdr + 1
        cols = list(range(2, 12))
        pers = _periods_from_row(ws, hdr, cols)
        if not pers:
            continue

        if norm_text(name).upper() == "TOE":
            for i, m in enumerate(MONTHS):
                rr = first_data + i
                if _num(ws, rr, 1) != m:
                    continue
                for c, p in pers:
                    data.toe_month[(p.label, m)] = _num(ws, rr, c)
            continue

        unit = ""
        if double:
            u = _txt(ws, hdr + 1, pers[0][0])
            mu = re.search(r"\(([^)]*)\)", u)
            unit = mu.group(1) if mu else ""
        s = Series(name=name, unit=unit)
        for i, m in enumerate(MONTHS):
            rr = first_data + i
            if _num(ws, rr, 1) != m:
                continue
            for c, p in pers:
                s.qty[(p.label, m)] = _num(ws, rr, c)
                s.cost[(p.label, m)] = _num(ws, rr, c + 1) if double else None
        data.fuels.append(s)

    _read_summary_tables(ws, data)


def _read_summary_tables(ws, data: DlnlData):
    """Đọc bảng giá trung bình, bảng chi phí, bảng tổng tiêu thụ và bảng quy đổi TOE."""
    def read_block(anchor_rx, target, unit_col, value_start_hint):
        rows = _find_rows(ws, 1, anchor_rx)
        if not rows:
            return
        r0 = rows[0]
        hdr = None
        for rr in range(r0 + 1, r0 + 5):
            if _txt(ws, rr, 1).upper() == "TT":
                hdr = rr
                break
        if hdr is None:
            return
        pers = _periods_from_row(ws, hdr + 1, list(range(2, 12)))
        if not pers:
            pers = _periods_from_row(ws, hdr, list(range(2, 12)))
        if not pers:
            return
        rr = hdr + 2
        while rr <= ws.max_row:
            label = _txt(ws, rr, 2)
            tt = _txt(ws, rr, 1)
            if not label and not tt:
                break
            if label.lower().startswith("tổng"):
                break
            if label:
                s = Series(name=label, unit=_txt(ws, rr, unit_col) if unit_col else "")
                for c, p in pers:
                    s.qty[(p.label, 0)] = _num(ws, rr, c)
                target.append(s)
            rr += 1

    read_block(r"^Bảng giá năng lượng", data.prices, 3, 4)
    read_block(r"^Chi phí năng lượng", data.costs, 0, 3)
    read_block(r"^Bảng tổng hợp dữ liệu tiêu thụ", data.totals, 3, 4)

    rows = _find_rows(ws, 1, r"^Bảng quy đổi các dạng năng lượng")
    if rows:
        r0 = rows[0]
        hdr = next((rr for rr in range(r0 + 1, r0 + 5) if _txt(ws, rr, 1).upper() == "TT"), None)
        if hdr:
            pers = _periods_from_row(ws, hdr, list(range(3, 14)))
            rr = hdr + 2
            while rr <= ws.max_row:
                label = _txt(ws, rr, 2)
                if not label:
                    break
                if label.lower().startswith("tổng"):
                    break
                s = Series(name=label, unit="TOE")
                for c, p in pers:
                    s.qty[(p.label, 0)] = _num(ws, rr, c)
                    s.cost[(p.label, 0)] = _num(ws, rr, c + 1)   # cột % đi kèm
                data.toe_split.append(s)
                rr += 1


# ── 02-Materials / 04-Product ──

def _read_month_year_block(ws, data: DlnlData, into: dict) -> str:
    """
    Đọc khối tháng × kỳ ở góc trên trái của sheet nguyên liệu/sản phẩm.

    Returns:
        str: Đơn vị đọc được từ dòng 'Đơn vị : ...' nếu có.
    """
    unit = ""
    rows = _find_rows(ws, 2, r"^Tháng$")
    if not rows:
        return unit
    r0 = rows[0]
    for rr in range(r0, r0 + 3):
        t = _txt(ws, rr, 3)
        m = re.match(r"^Đơn vị\s*:\s*(.*)$", t, re.I)
        if m:
            unit = norm_text(m.group(1))
    hdr = None
    for rr in range(r0, r0 + 4):
        if _periods_from_row(ws, rr, list(range(3, 8))):
            hdr = rr
            break
    if hdr is None:
        return unit
    pers = _periods_from_row(ws, hdr, list(range(3, 8)))
    for i, m in enumerate(MONTHS):
        rr = hdr + 1 + i
        if _num(ws, rr, 2) != m:
            continue
        for c, p in pers:
            into[(p.label, m)] = _num(ws, rr, c)
    return unit


def _read_item_list(ws, label_col: int, unit_col: int, first_value_col: int) -> list[Series]:
    """Đọc bảng danh mục (nguyên liệu hoặc sản phẩm) ở khối bên phải của sheet."""
    out = []
    hdr = None
    for r in range(1, min(ws.max_row, 40) + 1):
        if _txt(ws, r, label_col - 1).upper() in {"STT", "TT"}:
            hdr = r
            break
    if hdr is None:
        return out
    pers = []
    for rr in range(hdr, hdr + 3):
        pers = _periods_from_row(ws, rr, list(range(first_value_col, first_value_col + 6)))
        if pers:
            break
    if not pers:
        return out
    r = hdr + 1
    while r <= ws.max_row:
        name = _txt(ws, r, label_col)
        if name.lower().startswith("tổng"):
            break
        if name:
            s = Series(name=name, unit=_txt(ws, r, unit_col))
            for c, p in pers:
                s.qty[(p.label, 0)] = _num(ws, r, c)
            if any(is_num(v) and v for v in s.qty.values()):
                out.append(s)
        r += 1
        if r > hdr + 30:
            break
    return out


# ── 09-Consumption rate ──

def _read_sec(ws, data: DlnlData):
    """Đọc các bảng suất tiêu hao, mỗi dạng năng lượng một bảng."""
    for r in _find_rows(ws, 1, r"^Bảng\s*\d+\s*:"):
        fuel = ""
        for c in range(2, 9):
            fuel = _txt(ws, r, c)
            if fuel:
                break
        hdr = r + 2
        if _txt(ws, hdr, 1).lower() != "tháng":
            continue
        pers = _periods_from_row(ws, hdr, list(range(2, 20)))
        if not pers:
            continue
        blk = SecBlock(fuel=fuel)
        u = _txt(ws, hdr + 1, pers[0][0])
        mu = re.search(r"\(([^)]*)\)", u)
        blk.energy_unit = mu.group(1) if mu else ""
        ur = _txt(ws, hdr + 1, pers[0][0] + 2)
        mur = re.search(r"\(([^)]*)\)", ur)
        blk.rate_unit = mur.group(1) if mur else ""
        for i, m in enumerate(MONTHS):
            rr = hdr + 2 + i
            if _num(ws, rr, 1) != m:
                continue
            for c, p in pers:
                blk.energy[(p.label, m)] = _num(ws, rr, c)
                blk.product[(p.label, m)] = _num(ws, rr, c + 1)
                blk.rate[(p.label, m)] = _num(ws, rr, c + 2)
        avg_row = hdr + 14
        if _txt(ws, avg_row, 1).upper() in {"TB", "TRUNG BÌNH"}:
            for c, p in pers:
                blk.avg[p.label] = _num(ws, avg_row, c + 2)
        if blk.has_data():
            data.sec.append(blk)


# ── 10-Baseline ──

def _read_baseline(ws, data: DlnlData):
    """Đọc bảng đường cơ sở: sản lượng và từng dạng năng lượng theo tháng."""
    hdr = None
    for r in range(1, min(ws.max_row, 30) + 1):
        if _txt(ws, r, 1).lower() == "năm" and _txt(ws, r, 2).lower() == "tháng":
            hdr = r
            break
    if hdr is None:
        return
    cols = {}
    for c in range(3, ws.max_column + 1):
        t = _txt(ws, hdr, c)
        if not t:
            continue
        cols[c] = t
    data.baseline_cols = dict(cols)
    cur = None
    r = hdr + 1
    while r <= ws.max_row:
        lab = _txt(ws, r, 1)
        if lab:
            p = _parse_period_label(lab)
            if p:
                cur = p.label
        m = _num(ws, r, 2)
        if m is None:
            if cur and not lab and not any(_num(ws, r, c) for c in cols):
                break
            r += 1
            continue
        row = {"period": cur, "month": int(m)}
        for c, name in cols.items():
            row[name] = _num(ws, r, c)
        data.baseline_rows.append(row)
        r += 1
        if r > hdr + 80:
            break


# ══════════════════════ Nhãn kỳ lệch, năm dở dang ══════════════════════

def _stores(data: DlnlData) -> list[tuple[str, dict]]:
    """Mọi bảng số liệu khoá theo (nhãn kỳ, ...), kèm tên bảng để cảnh báo."""
    out = []
    for s in data.fuels:
        out += [("tiêu thụ năng lượng", s.qty), ("tiêu thụ năng lượng", s.cost)]
    out += [("TOE", data.toe_month), ("sản lượng tháng", data.product_month)]
    for name, group in (("sản phẩm", data.products), ("nguyên liệu", data.materials),
                        ("giá năng lượng", data.prices), ("chi phí", data.costs),
                        ("tổng tiêu thụ", data.totals)):
        out += [(name, s.qty) for s in group]
    for s in data.toe_split:
        out += [("quy đổi TOE", s.qty), ("quy đổi TOE", s.cost)]
    for b in data.sec:
        out += [("suất tiêu hao", d) for d in (b.energy, b.product, b.rate)]
    out += [("điện ba giá", data.elec_tiers), ("điện ba giá", data.elec_tier_cost)]
    return out


def _nonzero(v) -> bool:
    return bool(is_num(v) and v != 0)


def _move_key(d: dict, old, new) -> bool:
    """Chuyển một khoá; đích đang có số khác 0 thì giữ đích. Trả True nếu nguồn có số khác 0."""
    v = d.pop(old)
    if not _nonzero(d.get(new)) and (new not in d or is_num(v)):
        d[new] = v
    return _nonzero(v)


def _move_label(data: DlnlData, old: str, new: str) -> set[str]:
    """Chuyển số liệu của nhãn kỳ old sang new ở mọi bảng; trả tên các bảng có số đã chuyển."""
    moved = set()
    for name, d in _stores(data):
        for key in [k for k in d if k[0] == old]:
            if _move_key(d, key, (new,) + key[1:]):
                moved.add(name)
    for b in data.sec:
        if old in b.avg and _move_key(b.avg, old, new):
            moved.add("suất tiêu hao")
    for row in data.baseline_rows:
        if row["period"] == old:
            row["period"] = new
            if any(_nonzero(v) for k, v in row.items() if k not in ("period", "month")):
                moved.add("đường cơ sở")
    return moved


def _align_labels(data: DlnlData):
    """Đưa số liệu ghi nhãn kỳ khác nhau giữa các sheet về đúng kỳ của báo cáo."""
    known = {p.label for p in data.periods}
    used: dict[str, list[str]] = {}          # nhãn lạ -> các bảng có số khác 0
    for name, d in _stores(data):
        for key, v in d.items():
            label = key[0]
            if label is None or label in known:
                continue
            tables = used.setdefault(label, [])
            if _nonzero(v) and name not in tables:
                tables.append(name)
    for b in data.sec:
        for label, v in b.avg.items():
            if label not in known:
                tables = used.setdefault(label, [])
                if _nonzero(v) and "suất tiêu hao" not in tables:
                    tables.append("suất tiêu hao")
    for row in data.baseline_rows:
        if row["period"] is not None and row["period"] not in known:
            used.setdefault(row["period"], [])

    aligned, strange = [], []
    for label, tables in used.items():
        p = _parse_period_label(label)
        if p is None:
            continue
        same = [q for q in data.periods if q.year == p.year]
        if len(same) == 1 and set(same[0].months) & set(p.months):
            moved = _move_label(data, label, same[0].label)
            if moved:
                names = tables + sorted(moved - set(tables))
                aligned.append(f"'{label}' ({', '.join(names)}) được tính vào kỳ "
                               f"'{same[0].label}'")
        elif tables:
            strange.append(f"'{label}' ({', '.join(tables)})")
    if aligned:
        data.warnings.append(f"Nhãn kỳ ghi khác nhau giữa các sheet: {'; '.join(aligned)}. "
                             "Hãy ghi thống nhất.")
    if strange:
        data.warnings.append("Có kỳ không khớp các kỳ của báo cáo nên không đưa vào: "
                             f"{'; '.join(strange)}.")


_SUMMED_NOTE = ("Các bảng cộng sẵn theo kỳ (chi phí, giá, tổng, quy đổi TOE) có thể đã gồm cả "
                "các tháng này.")


def _outside_text(data: DlnlData, p: Period) -> str:
    """Câu cảnh báo về số liệu tháng nằm ngoài kỳ dở dang; rỗng nếu không có."""
    series = [(s.name, s.qty) for s in data.fuels]
    series += [("TOE", data.toe_month), ("sản lượng", data.product_month)]
    months = set(p.months)
    names: list[str] = []
    before = False
    for name, d in series:
        out = [k[1] for k, v in d.items()
               if k[0] == p.label and k[1] not in months and _nonzero(v)]
        if out:
            before = before or min(out) < p.start
            if name not in names:
                names.append(name)
    if not names:
        return ""
    where = (f"ngoài tháng {p.start}-{p.last_month}" if before else f"sau tháng {p.last_month}")
    return f"số liệu {where} không đưa vào báo cáo: {', '.join(names)}. {_SUMMED_NOTE}"


def _fix_partial(data: DlnlData):
    """Đặt lại nhãn và số tháng của kỳ theo tháng cuối thực sự có số liệu."""
    elec = data.fuel("Điện")
    noted: set[str] = set()          # kỳ đã có câu về số liệu ngoài kỳ
    for p in data.periods:
        def last(d: dict) -> int:
            return max((k[1] for k, v in d.items()
                        if k[0] == p.label and k[1] >= p.start and _nonzero(v)), default=0)

        tiers = last(data.elec_tiers)
        chain = last(elec.qty) if elec is not None else 0
        toe, product = last(data.toe_month), last(data.product_month)
        ref = tiers or chain or toe or product
        if not ref:
            continue
        full_year = p.partial and p.start == 1 and ref == 12
        if p.partial:
            written = _parse_period_label(p.label)
            if not full_year and (written is None or ref == written.last_month):
                continue
        elif p is not data.periods[-1] or max(tiers, chain, toe, product) >= 12:
            continue
        new = f"Năm {p.year}" if full_year else f"{p.start:02d} - {ref:02d}/{p.year}"
        months = set(range(p.start, ref + 1))
        if any(q is not p and (q.label == new or (q.year == p.year and months & set(q.months)))
               for q in data.periods):
            continue
        old, was_partial = p.label, p.partial
        p.label, p.n_months, p.partial = new, ref - p.start + 1, not full_year
        _move_label(data, old, new)
        data.baseline_rows = [r for r in data.baseline_rows
                              if r["period"] != new or r["month"] in months]
        if full_year:
            if old != f"01 - 12/{p.year}":
                data.warnings.append(f"Nhãn kỳ '{old}' nhưng số liệu đủ 12 tháng: đã đổi thành "
                                     f"'{new}'.")
            continue
        if was_partial:
            text = f"Nhãn kỳ '{old}' không khớp số liệu: đã đổi thành '{new}'."
        else:
            text = f"Kỳ '{old}' mới có số liệu đến tháng {ref}: đã đổi thành '{new}'"
            text += ", không dùng làm năm cơ sở." if len(data.periods) > 1 else "."
        outside = _outside_text(data, p)
        if outside:
            text += f" {outside[0].upper()}{outside[1:]}"
            noted.add(new)
        data.warnings.append(text)

    # kỳ dở dang không đổi nhãn vẫn phải báo số liệu bị bỏ
    for p in data.periods:
        if p.partial and p.label not in noted:
            outside = _outside_text(data, p)
            if outside:
                data.warnings.append(f"Kỳ '{p.label}': {outside}")


# ══════════════════════ Hàm chính ══════════════════════

def load_dlnl(path: str, *, strict: bool = False) -> DlnlData:
    """
    Đọc toàn bộ file Excel dữ liệu năng lượng.

    Args:
        path: Đường dẫn file .xlsx/.xlsm.
        strict: True thì raise ValueError khi không đọc được kỳ số liệu nào.

    Returns:
        DlnlData: Dữ liệu đã cấu trúc, kèm danh sách cảnh báo ở thuộc tính warnings.
    """
    found: dict = {}
    token = _TEXT_NUMS.set(found)
    try:
        data = _load_dlnl_body(path, found)
    finally:
        _TEXT_NUMS.reset(token)
    if strict and not data.periods:
        raise ValueError(ERR_NO_PERIOD)
    return data


def _load_dlnl_body(path: str, found: dict) -> DlnlData:
    """Phần đọc thực sự của load_dlnl."""
    wb = openpyxl.load_workbook(path, data_only=True)
    data = DlnlData(source_file=path)

    def sheet(pattern: str):
        rx = re.compile(pattern, re.I)
        for ws in wb.worksheets:
            if rx.search(ws.title):
                return ws
        return None

    ws_info = sheet(r"Information")
    ws_mat = sheet(r"Materials")
    ws_prod = sheet(r"Product")
    ws_3p = sheet(r"3\s*Prices")
    ws_en = sheet(r"Energy")
    ws_sec = sheet(r"Consumption\s*rate")
    ws_base = sheet(r"Baseline")

    if ws_info is not None:
        data.company = _txt(ws_info, 1, 1)
        _read_information(ws_info, data)
    if ws_3p is not None:
        _read_three_prices(ws_3p, data)
    else:
        data.warnings.append("Không tìm thấy sheet điện ba giá (06-3 Prices).")
    if ws_en is not None:
        _read_energy(ws_en, data)
        if not data.company:
            data.company = _txt(ws_en, 1, 1)
    else:
        data.warnings.append("Không tìm thấy sheet năng lượng (07-Energy).")
    if ws_prod is not None:
        data.product_unit = _read_month_year_block(ws_prod, data, data.product_month)
        data.products = _read_item_list(ws_prod, 9, 11, 12)
    if ws_mat is not None:
        tmp: dict = {}
        _read_month_year_block(ws_mat, data, tmp)
        data.materials = _read_item_list(ws_mat, 9, 10, 11)
    if ws_sec is not None:
        _read_sec(ws_sec, data)
    if ws_base is not None:
        _read_baseline(ws_base, data)

    # bổ sung kỳ từ các nguồn khác nếu sheet điện ba giá thiếu
    if not data.periods:
        seen: dict[str, Period] = {}
        for s in data.fuels:
            for (label, _m) in s.qty:
                if label not in seen:
                    p = _parse_period_label(label)
                    # nhãn khác chồng tháng với kỳ đã có: để _align_labels gộp vào
                    if p and not any(q.year == p.year and set(q.months) & set(p.months)
                                     for q in seen.values()):
                        seen[label] = p
        data.periods = list(seen.values())
    data.periods.sort(key=lambda p: (p.year, p.partial, p.start))
    _align_labels(data)
    _split_unit_names(data)
    _derive_missing(data)
    _fix_partial(data)

    full = [p for p in data.periods if not p.partial]
    data.base_period = full[-1] if full else (data.periods[-1] if data.periods else None)

    _validate(data)
    data.warnings.extend(text_num_warnings(found))
    return data


_NAME_UNIT = re.compile(r"^(.*?)\s*\(([^()]*)\)\s*$")


def _split_unit(name: str, unit: str = "") -> tuple[str, str]:
    """Tách 'Than (tấn)' thành ('Than', 'tấn'); giữ đơn vị sẵn có nếu đã có."""
    m = _NAME_UNIT.match(name or "")
    if not m or not m.group(1).strip():
        return name, unit
    return m.group(1).strip(), unit or m.group(2).strip()


def _split_unit_names(data: DlnlData):
    """Bỏ đơn vị nằm trong tên nhiên liệu ở các bảng theo kỳ và khối suất tiêu hao."""
    for group in (data.fuels, data.toe_split, data.totals, data.costs, data.prices):
        for s in group:
            s.name, s.unit = _split_unit(s.name, s.unit if not is_num(s.unit) else "")
    for blk in data.sec:
        blk.fuel, blk.energy_unit = _split_unit(blk.fuel, blk.energy_unit)


def _derive_missing(data: DlnlData):
    """
    Dựng lại chuỗi số liệu theo tháng khi sheet 07-Energy theo mẫu cũ không đọc được.

    - Điện: cộng ba khung giờ ở sheet điện ba giá (lượng và chi phí).
    - Nhiên liệu khác, TOE và sản lượng tháng: lấy từ các khối suất tiêu hao.
    """
    derived = []
    if data.fuel("Điện") is None and data.elec_tiers:
        elec = Series("Điện", "kWh")
        for (label, m, _t), v in data.elec_tiers.items():
            if is_num(v):
                elec.qty[(label, m)] = elec.qty.get((label, m), 0.0) + v
        for (label, m, _t), v in data.elec_tier_cost.items():
            if is_num(v):
                elec.cost[(label, m)] = elec.cost.get((label, m), 0.0) + v
        if elec.has_data():
            data.fuels.insert(0, elec)
            derived.append("điện")
    known = {s.name.strip().lower() for s in data.fuels}
    for blk in data.sec:
        key = blk.fuel.strip().lower()
        if key == "toe" or key.startswith("điện") or key in known or not blk.energy:
            continue
        data.fuels.append(Series(blk.fuel, blk.energy_unit, dict(blk.energy)))
        known.add(key)
        derived.append(lc_first(blk.fuel))
    toe_blk = next((b for b in data.sec if b.fuel.strip().upper() == "TOE"), None)
    if not data.toe_month:
        computed = _toe_from_fuels(data)
        if computed:
            data.toe_month.update(computed)
            derived.append("TOE (tính từ hệ số quy đổi)")
        elif toe_blk is not None and toe_blk.energy:
            data.toe_month.update(toe_blk.energy)
            derived.append("TOE")
    if not data.product_month:
        src = toe_blk or (data.sec[0] if data.sec else None)
        if src is not None and src.product:
            data.product_month.update(src.product)
            derived.append("sản lượng")
    if derived:
        data.warnings.append("Sheet 07-Energy/04-Product không theo mẫu mới; số liệu tháng của "
                             + ", ".join(derived) + " được lấy từ sheet điện ba giá và bảng "
                             "suất tiêu hao.")


def _factor(table: dict, name: str):
    """Tra hệ số theo tên nhiên liệu: khớp đúng, khớp một phần, rồi khớp từ đầu."""
    k = norm_text(name).lower()
    if k in table:
        return table[k]
    for key, v in table.items():
        if key and (key in k or k in key):
            return v
    first = k.split()[0] if k else ""
    for key, v in table.items():
        if first and key.split() and key.split()[0] == first:
            return v
    return None


def toe_k(data: DlnlData, name: str, unit: str):
    """Hệ số k (TOE trên một đơn vị tiêu thụ) theo hệ số TOE và khối lượng riêng; None nếu thiếu."""
    f = _factor(data.factors.get("toe", {}), name)
    d = _factor(data.factors.get("kl_rieng", {}), name)
    u = norm_text(unit or "").lower().replace("³", "3")
    if not is_num(f):
        return None
    if u == "kwh":
        return f
    if u == "mwh":
        return f * 1000
    if u in {"lít", "lit", "l"}:
        return f * d / 1e6 if is_num(d) else None
    if u == "kg":
        return f / 1000
    if u in {"tấn", "tan", "t", "tấn hơi"}:
        return f
    if u in {"m3", "nm3"}:
        return f * d / 1000 if is_num(d) else None
    return None


def _toe_from_fuels(data: DlnlData) -> dict:
    """TOE theo tháng = Σ lượng tiêu thụ × k; rỗng nếu có nhiên liệu chưa quy đổi được."""
    fuels = [s for s in data.fuels
             if norm_text(s.name).lower() not in {"nước", "nuoc", "water", "nước sạch"}]
    ks = [toe_k(data, s.name, s.unit) for s in fuels]
    if not fuels or any(k is None for k in ks):
        return {}
    out: dict = {}
    for s, k in zip(fuels, ks):
        for key, v in s.qty.items():
            if is_num(v):
                out[key] = out.get(key, 0.0) + v * k
    return out


def lc_first(text: str) -> str:
    """Viết thường chữ cái đầu."""
    return text[:1].lower() + text[1:] if text else text


def _validate(data: DlnlData):
    """Kiểm tra tính nhất quán cơ bản và ghi cảnh báo."""
    if not data.periods:
        data.warnings.append("Không đọc được kỳ số liệu nào.")
        return
    if not data.base_period:
        data.warnings.append("Không xác định được năm cơ sở.")

    elec = data.fuel("Điện")
    for p in data.periods:
        tier_sum = 0.0
        has_tier = False
        for m in p.months:
            vals = [data.elec_tiers.get((p.label, m, t)) for t in TIERS]
            nums = [v for v in vals if is_num(v)]
            if nums:
                has_tier = True
                tier_sum += sum(nums)
        if elec is not None and has_tier:
            tot = elec.year_sum(p)
            if is_num(tot) and tot and abs(tier_sum - tot) / abs(tot) > 0.005:
                data.warnings.append(
                    f"{p.short}: tổng điện ba giá ({vn_num(tier_sum, 0)} kWh) lệch quá 0,5% "
                    f"so với bảng tiêu thụ điện ({vn_num(tot, 0)} kWh)."
                )

    for p in data.periods:
        toe_vals = [data.toe_month.get((p.label, m)) for m in p.months]
        if not any(is_num(v) for v in toe_vals):
            data.warnings.append(f"{p.short}: thiếu số liệu TOE theo tháng.")

    _check_gaps(data)

    if not data.product_month:
        data.warnings.append("Thiếu số liệu sản lượng theo tháng (sheet 04-Product).")
    if not data.sec:
        data.warnings.append("Không đọc được bảng suất tiêu hao (sheet 09-Consumption rate).")
    if not data.baseline_rows:
        data.warnings.append("Không đọc được dữ liệu đường cơ sở (sheet 10-Baseline).")


def _check_gaps(data: DlnlData):
    """Cảnh báo năm đủ 12 tháng nhưng thiếu số liệu vài tháng."""
    series = [(s.name, s.qty) for s in data.active_fuels()]
    series += [("sản lượng", data.product_month), ("TOE", data.toe_month)]
    for p in data.periods:
        if len(p.months) != 12:
            continue
        for name, values in series:
            row = {m: values.get((p.label, m)) for m in p.months}
            missing = [str(m) for m, v in row.items() if not is_num(v)]
            if missing and any(is_num(v) and v for v in row.values()):
                data.warnings.append(f"{p.short}: {name} thiếu số liệu tháng {', '.join(missing)}; "
                                     "tổng năm và nhận xét tăng/giảm có thể sai.")
