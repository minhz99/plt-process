# -*- coding: utf-8 -*-
"""
Sinh file Excel mẫu cho hai bộ đọc của KTNL: DLNL (dữ liệu năng lượng) và GP (giải pháp).

Bố cục bám đúng cách `loader_dlnl` và `loader_gp` định vị nhãn trong ô, nên file mẫu
đọc được ngay mà không phát sinh cảnh báo. Mọi ô là giá trị literal (không công thức)
vì bộ đọc mở file với data_only=True; số ví dụ do Python tính sẵn và tự khớp nhau.
Số liệu là số giả định, chỉ để minh hoạ định dạng.
"""
from __future__ import annotations

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from modules.ktnl import finance
from modules.ktnl.xlsx_kit import BORDER, FILL_HEAD, FILL_INPUT, FONT_NAME

# ══════════════════════ Hằng số ví dụ ══════════════════════

GUIDE_SHEET = "Hướng dẫn"
COMPANY_DLNL = "CÔNG TY TNHH ABC (VÍ DỤ)"
COMPANY_GP = "CÔNG TY TNHH ABC (VÍ DỤ)"

PERIODS = [("Năm 2024", 12, 0.94), ("Năm 2025", 12, 1.00), ("01-08/2026", 8, 1.05)]
MONTHS = list(range(1, 13))

TOE_ELEC = 0.0001543            # TOE/kWh
TOE_DO = 1.02                   # TOE/tấn
DENSITY_DO = 845.0              # kg/m3
CO2_ELEC = 0.6592               # tCO2/MWh
ELEC_PRICE = 2000.0             # VNĐ/kWh (GP)

TIER_SHARE = (0.52, 0.20)       # bình thường, cao điểm; thấp điểm là phần còn lại
TIER_PRICE = (1800.0, 3150.0, 1100.0)   # VNĐ/kWh
PRICE_GROWTH = (1.00, 1.03, 1.05)
DO_PRICE = 19000.0              # VNĐ/lít
WATER_PRICE = 11500.0           # VNĐ/m3

FMT_INT = "#,##0"
FMT_1 = "#,##0.0"
FMT_2 = "#,##0.00"
FMT_3 = "#,##0.000"
FMT_5 = "0.00000"


# ══════════════════════ Ghi ô ══════════════════════

def _font(bold: bool = False, italic: bool = False, size: int = 11, color: str | None = None):
    return Font(name=FONT_NAME, size=size, bold=bold, italic=italic, color=color)


def _txt(ws, r: int, c: int, v, *, bold: bool = False, italic: bool = False, size: int = 11,
         border: bool = False, align: str | None = None, wrap: bool = False):
    """Ô chữ thường (không tô nền)."""
    cell = ws.cell(row=r, column=c, value=v)
    cell.font = _font(bold, italic, size)
    if border:
        cell.border = BORDER
    cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
    return cell


def _lab(ws, r: int, c: int, v, *, align: str = "center", wrap: bool = False):
    """Ô nhãn mốc: in đậm, nền xám. Không được đổi chữ vì bộ đọc dựa vào nhãn."""
    cell = ws.cell(row=r, column=c, value=v)
    cell.font = _font(bold=True)
    cell.fill = FILL_HEAD
    cell.border = BORDER
    cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
    return cell


def _inp(ws, r: int, c: int, v, fmt: str | None = None, *, align: str | None = None):
    """Ô nhập số liệu: nền vàng."""
    cell = ws.cell(row=r, column=c, value=v)
    cell.font = _font()
    cell.fill = FILL_INPUT
    cell.border = BORDER
    if fmt:
        cell.number_format = fmt
    if align:
        cell.alignment = Alignment(horizontal=align, vertical="center")
    return cell


def _widths(ws, *ws_: float):
    from openpyxl.utils import get_column_letter
    for i, w in enumerate(ws_, 1):
        ws.column_dimensions[get_column_letter(i)].width = w


# ══════════════════════ Sheet hướng dẫn ══════════════════════

def _guide_sheet(wb: Workbook, title: str, rows: list[tuple[str, str, str]]):
    """Sheet đầu tiên: bảng 'Sheet | Nội dung | Quy tắc nhập'."""
    ws = wb.active
    ws.title = GUIDE_SHEET
    ws.sheet_view.showGridLines = False
    _txt(ws, 1, 1, title, bold=True, size=14)
    _txt(ws, 2, 1, "Số liệu trong file là số giả định, chỉ để minh hoạ định dạng. "
                   "Hãy thay bằng số liệu thực của đơn vị.", italic=True, size=10)
    for c, h in enumerate(("Sheet", "Nội dung", "Quy tắc nhập"), 1):
        _lab(ws, 4, c, h)
    for i, (a, b, c_) in enumerate(rows):
        r = 5 + i
        _txt(ws, r, 1, a, bold=True, border=True, wrap=True)
        _txt(ws, r, 2, b, border=True, wrap=True)
        _txt(ws, r, 3, c_, border=True, wrap=True)
    _widths(ws, 24, 48, 80)
    return ws


# ══════════════════════ Số liệu ví dụ DLNL ══════════════════════

def _prod(m: int, s: float) -> int:
    """Sản lượng tháng m (tấn)."""
    return int(round(s * (800 + 25 * m + ((m * 7) % 5) * 12)))


def _dlnl_numbers() -> list[dict]:
    """
    Số liệu mẫu theo từng kỳ.

    Returns:
        list[dict]: Mỗi kỳ một từ điển gồm label, n (số tháng có số liệu) và các chuỗi
        theo tháng (chỉ số 0..11, None nếu tháng chưa có số liệu).
    """
    out = []
    for pi, (label, n, s) in enumerate(PERIODS):
        d = {"label": label, "n": n, "scale": s, "growth": PRICE_GROWTH[pi],
             "prod": [], "elec": [], "bt": [], "cd": [], "td": [],
             "c_bt": [], "c_cd": [], "c_td": [],
             "do": [], "water": [], "toe": [], "c_elec": [], "c_do": [], "c_water": []}
        for m in MONTHS:
            if m > n:
                for k in ("prod", "elec", "bt", "cd", "td", "c_bt", "c_cd", "c_td", "do",
                          "water", "toe", "c_elec", "c_do", "c_water"):
                    d[k].append(None)
                continue
            prod = _prod(m, s)
            elec = int(60000 + 95 * prod + ((m * 13) % 7 - 3) * 900)
            bt = int(round(elec * TIER_SHARE[0]))
            cd = int(round(elec * TIER_SHARE[1]))
            td = elec - bt - cd
            do = int(3000 + 1.2 * prod + ((m * 5) % 4) * 50)
            water = int(900 + 0.5 * prod + ((m * 3) % 5) * 20)
            g = d["growth"]
            cs = [round(q * p * g / 1e6, 3) for q, p in zip((bt, cd, td), TIER_PRICE)]
            d["prod"].append(prod)
            d["elec"].append(elec)
            d["bt"].append(bt)
            d["cd"].append(cd)
            d["td"].append(td)
            d["c_bt"].append(cs[0])
            d["c_cd"].append(cs[1])
            d["c_td"].append(cs[2])
            d["do"].append(do)
            d["water"].append(water)
            d["toe"].append(round(elec * TOE_ELEC + do * TOE_DO * DENSITY_DO / 1e6, 3))
            d["c_elec"].append(round(sum(cs), 3))
            d["c_do"].append(round(do * DO_PRICE * g / 1e6, 3))
            d["c_water"].append(round(water * WATER_PRICE * g / 1e6, 3))
        out.append(d)
    return out


def _sum(vals) -> float:
    return float(sum(v for v in vals if v is not None))


# ══════════════════════ Các sheet của DLNL ══════════════════════

def _dlnl_information(wb: Workbook):
    ws = wb.create_sheet("01-Information")
    ws.sheet_view.showGridLines = False
    _txt(ws, 1, 1, COMPANY_DLNL, bold=True, size=14)
    sections = [
        ("Nhiệt trị", [("Điện", "kcal/kWh", 860, FMT_INT),
                       ("Dầu DO", "kcal/kg", 10200, FMT_INT)]),
        ("Hệ số phát thải CO2", [("Điện", "tCO2/MWh", CO2_ELEC, "0.0000"),
                                 ("Dầu DO", "tCO2/tấn", 3.16, FMT_2)]),
        ("Hệ số quy đổi TOE", [("Điện", "TOE/kWh", TOE_ELEC, "0.0000000"),
                               ("Dầu DO", "TOE/tấn", TOE_DO, FMT_2)]),
        ("Khối lượng riêng", [("Dầu DO", "kg/m³", DENSITY_DO, FMT_INT)]),
    ]
    r = 3
    for no, (title, items) in enumerate(sections, 1):
        _lab(ws, r, 1, no)
        _lab(ws, r, 2, title, align="left")
        r += 1
        for name, unit, val, fmt in items:
            _txt(ws, r, 2, name, border=True)
            _txt(ws, r, 3, unit, border=True)
            _inp(ws, r, 4, val, fmt)
            r += 1
    _lab(ws, r, 1, 5)
    _lab(ws, r, 2, "Số ngày hoạt động trong năm", align="left")
    _txt(ws, r, 3, "ngày", border=True)
    _inp(ws, r, 4, 300, FMT_INT)
    r += 1
    _txt(ws, r, 2, "Số giờ vận hành trong ngày", border=True)
    _txt(ws, r, 3, "giờ", border=True)
    _inp(ws, r, 4, 16, FMT_INT)
    _widths(ws, 8, 40, 14, 14)


def _dlnl_materials(wb: Workbook, nums: list[dict]):
    ws = wb.create_sheet("02-Materials")
    ws.sheet_view.showGridLines = False
    _txt(ws, 1, 8, "Nguyên liệu sử dụng", bold=True, size=13)
    for c, h in ((8, "TT"), (9, "Loại nguyên liệu"), (10, "Đơn vị")):
        _lab(ws, 3, c, h)
    for i, d in enumerate(nums):
        _lab(ws, 3, 11 + i, d["label"])
    items = [("Nhôm thỏi", "tấn", 0.7), ("Hạt nhựa PP", "tấn", 0.3)]
    for k, (name, unit, share) in enumerate(items):
        r = 4 + k
        _txt(ws, r, 8, k + 1, border=True, align="center")
        _txt(ws, r, 9, name, border=True)
        _txt(ws, r, 10, unit, border=True, align="center")
        for i, d in enumerate(nums):
            _inp(ws, r, 11 + i, round(_sum(d["prod"]) * 1.05 * share, 1), FMT_1)
    rt = 4 + len(items)
    _lab(ws, rt, 9, "Tổng", align="left")
    _lab(ws, rt, 8, None)
    _lab(ws, rt, 10, None)
    for i, d in enumerate(nums):
        _lab(ws, rt, 11 + i, round(_sum(d["prod"]) * 1.05, 1), align="right").number_format = FMT_1
    _widths(ws, 4, 4, 4, 4, 4, 4, 4, 6, 28, 10, 14, 14, 14)


def _dlnl_product(wb: Workbook, nums: list[dict]):
    ws = wb.create_sheet("04-Product")
    ws.sheet_view.showGridLines = False
    _lab(ws, 3, 2, "Tháng")
    _lab(ws, 3, 3, "Đơn vị: tấn", align="left")
    for i, d in enumerate(nums):
        _lab(ws, 4, 3 + i, d["label"])
    for m in MONTHS:
        _lab(ws, 4 + m, 2, m)
        for i, d in enumerate(nums):
            _inp(ws, 4 + m, 3 + i, d["prod"][m - 1], FMT_INT)
    for c, h in ((8, "TT"), (9, "Loại sản phẩm"), (11, "Đơn vị")):
        _lab(ws, 3, c, h)
    for i, d in enumerate(nums):
        _lab(ws, 3, 12 + i, d["label"])
    items = [("Sản phẩm A", "tấn", 0.6), ("Sản phẩm B", "tấn", 0.4)]
    for k, (name, unit, share) in enumerate(items):
        r = 4 + k
        _txt(ws, r, 8, k + 1, border=True, align="center")
        _txt(ws, r, 9, name, border=True)
        _txt(ws, r, 11, unit, border=True, align="center")
        for i, d in enumerate(nums):
            _inp(ws, r, 12 + i, round(_sum(d["prod"]) * share, 1), FMT_1)
    rt = 4 + len(items)
    _lab(ws, rt, 9, "Tổng", align="left")
    for i, d in enumerate(nums):
        _lab(ws, rt, 12 + i, round(_sum(d["prod"]), 1), align="right").number_format = FMT_1
    _widths(ws, 4, 10, 14, 14, 14, 4, 4, 6, 24, 4, 10, 14, 14, 14)


def _dlnl_prices(wb: Workbook, nums: list[dict]):
    ws = wb.create_sheet("06-3 Prices")
    ws.sheet_view.showGridLines = False
    tiers = (("bt", "c_bt", "Bình thường"), ("cd", "c_cd", "Cao điểm"),
             ("td", "c_td", "Thấp điểm"))
    for i, d in enumerate(nums):
        r = 1 + 17 * i
        _lab(ws, r, 1, d["label"])
        _lab(ws, r + 2, 1, "Tháng")
        _lab(ws, r + 2, 2, "Điện theo giờ (kWh)", align="left")
        _lab(ws, r + 2, 6, "Chi phí tiền điện ba giá (triệu VNĐ)", align="left")
        for k, (_q, _c, name) in enumerate(tiers):
            _lab(ws, r + 3, 2 + k, name)
            _lab(ws, r + 3, 6 + k, name)
        _lab(ws, r + 3, 5, "Tổng")
        _lab(ws, r + 3, 9, "Tổng")
        for m in MONTHS:
            rr = r + 3 + m
            _lab(ws, rr, 1, m)
            qs = [d[q][m - 1] for q, _c, _n in tiers]
            cs = [d[c][m - 1] for _q, c, _n in tiers]
            for k in range(3):
                _inp(ws, rr, 2 + k, qs[k], FMT_INT)
                _inp(ws, rr, 6 + k, cs[k], FMT_3)
            _inp(ws, rr, 5, None if qs[0] is None else sum(qs), FMT_INT)
            _inp(ws, rr, 9, None if cs[0] is None else round(sum(cs), 3), FMT_3)
        rt = r + 16
        _lab(ws, rt, 1, "Tổng")
        for k, (q, c, _n) in enumerate(tiers):
            _inp(ws, rt, 2 + k, _sum(d[q]), FMT_INT)
            _inp(ws, rt, 6 + k, round(_sum(d[c]), 3), FMT_3)
        _inp(ws, rt, 5, _sum(d["elec"]), FMT_INT)
        _inp(ws, rt, 9, round(_sum(d["c_elec"]), 3), FMT_3)
    _widths(ws, 10, 14, 14, 14, 14, 14, 14, 14, 14)


def _dlnl_energy(wb: Workbook, nums: list[dict]):
    ws = wb.create_sheet("07-Energy")
    ws.sheet_view.showGridLines = False
    fuels = [("Điện", "kWh", "elec", "c_elec"), ("Dầu DO", "lít", "do", "c_do"),
             ("Nước", "m3", "water", "c_water")]
    r = 1
    for name, unit, q, c in fuels:
        _lab(ws, r, 1, "Thống kê tiêu thụ", align="left")
        _lab(ws, r, 2, name, align="left")
        _lab(ws, r + 2, 1, "Tháng")
        for i, d in enumerate(nums):
            _lab(ws, r + 2, 2 + 2 * i, d["label"])
            _lab(ws, r + 3, 2 + 2 * i, f"Lượng ({unit})", wrap=True)
            _lab(ws, r + 3, 3 + 2 * i, "Chi phí (triệu VNĐ)", wrap=True)
        for m in MONTHS:
            _lab(ws, r + 3 + m, 1, m)
            for i, d in enumerate(nums):
                _inp(ws, r + 3 + m, 2 + 2 * i, d[q][m - 1], FMT_INT)
                _inp(ws, r + 3 + m, 3 + 2 * i, d[c][m - 1], FMT_3)
        _lab(ws, r + 16, 1, "Tổng")
        for i, d in enumerate(nums):
            _inp(ws, r + 16, 2 + 2 * i, _sum(d[q]), FMT_INT)
            _inp(ws, r + 16, 3 + 2 * i, round(_sum(d[c]), 3), FMT_3)
        r += 19
    # khối TOE: dòng dữ liệu nằm ngay dưới tiêu đề
    _lab(ws, r, 1, "Thống kê tiêu thụ", align="left")
    _lab(ws, r, 2, "TOE", align="left")
    _lab(ws, r + 2, 1, "Tháng")
    for i, d in enumerate(nums):
        _lab(ws, r + 2, 2 + i, d["label"])
    for m in MONTHS:
        _lab(ws, r + 2 + m, 1, m)
        for i, d in enumerate(nums):
            _inp(ws, r + 2 + m, 2 + i, d["toe"][m - 1], FMT_3)
    _lab(ws, r + 15, 1, "Tổng")
    for i, d in enumerate(nums):
        _inp(ws, r + 15, 2 + i, round(_sum(d["toe"]), 3), FMT_3)
    r += 18

    n_per = len(nums)
    toe_elec = [_sum(d["elec"]) * TOE_ELEC for d in nums]
    toe_do = [_sum(d["do"]) * TOE_DO * DENSITY_DO / 1e6 for d in nums]

    def avg_price(d, q, c):
        return round(_sum(d[c]) * 1e6 / _sum(d[q]), 0)

    def title(rr, text):
        _lab(ws, rr, 1, text, align="left")

    # bảng giá trung bình
    title(r, "Bảng giá năng lượng và nước trung bình")
    h = r + 2
    for c, t in ((1, "TT"), (2, "Năng lượng"), (3, "Đơn vị")):
        _lab(ws, h, c, t)
    for i, d in enumerate(nums):
        _lab(ws, h + 1, 4 + i, d["label"])
    for k, (name, unit, q, c) in enumerate(fuels):
        rr = h + 2 + k
        _txt(ws, rr, 1, k + 1, border=True, align="center")
        _txt(ws, rr, 2, name, border=True)
        _txt(ws, rr, 3, f"VNĐ/{unit}", border=True)
        for i, d in enumerate(nums):
            _inp(ws, rr, 4 + i, avg_price(d, q, c), FMT_INT)
    r = h + 2 + len(fuels) + 1

    # chi phí
    title(r, "Chi phí năng lượng và nước")
    h = r + 2
    _lab(ws, h, 1, "TT")
    _lab(ws, h, 2, "Năng lượng và nước")
    for i, d in enumerate(nums):
        _lab(ws, h + 1, 3 + i, d["label"])
    for k, (name, unit, q, c) in enumerate(fuels):
        rr = h + 2 + k
        _txt(ws, rr, 1, k + 1, border=True, align="center")
        _txt(ws, rr, 2, name, border=True)
        for i, d in enumerate(nums):
            _inp(ws, rr, 3 + i, round(_sum(d[c]), 3), FMT_3)
    rt = h + 2 + len(fuels)
    _lab(ws, rt, 2, "Tổng", align="left")
    for i, d in enumerate(nums):
        _lab(ws, rt, 3 + i, round(sum(_sum(d[c]) for _n, _u, _q, c in fuels), 3),
             align="right").number_format = FMT_3
    r = rt + 2

    # tổng hợp tiêu thụ
    title(r, "Bảng tổng hợp dữ liệu tiêu thụ")
    h = r + 2
    for c, t in ((1, "TT"), (2, "Năng lượng"), (3, "Đơn vị")):
        _lab(ws, h, c, t)
    for i, d in enumerate(nums):
        _lab(ws, h + 1, 4 + i, d["label"])
    for k, (name, unit, q, c) in enumerate(fuels):
        rr = h + 2 + k
        _txt(ws, rr, 1, k + 1, border=True, align="center")
        _txt(ws, rr, 2, name, border=True)
        _txt(ws, rr, 3, unit, border=True)
        for i, d in enumerate(nums):
            _inp(ws, rr, 4 + i, _sum(d[q]), FMT_INT)
    r = h + 2 + len(fuels) + 1

    # quy đổi TOE: nhãn kỳ ở cột C, E, G; dòng dưới là TOE/% xen kẽ
    title(r, "Bảng quy đổi các dạng năng lượng sang TOE")
    h = r + 2
    _lab(ws, h, 1, "TT")
    _lab(ws, h, 2, "Dạng năng lượng")
    for i, d in enumerate(nums):
        _lab(ws, h, 3 + 2 * i, d["label"])
        _lab(ws, h + 1, 3 + 2 * i, "TOE")
        _lab(ws, h + 1, 4 + 2 * i, "%")
    for k, (name, vals) in enumerate((("Điện", toe_elec), ("Dầu DO", toe_do))):
        rr = h + 2 + k
        _txt(ws, rr, 1, k + 1, border=True, align="center")
        _txt(ws, rr, 2, name, border=True)
        for i in range(n_per):
            tot = toe_elec[i] + toe_do[i]
            _inp(ws, rr, 3 + 2 * i, round(vals[i], 1), FMT_1)
            _inp(ws, rr, 4 + 2 * i, round(vals[i] / tot * 100, 1), FMT_1)
    rt = h + 4
    _lab(ws, rt, 2, "Tổng", align="left")
    for i in range(n_per):
        _lab(ws, rt, 3 + 2 * i, round(toe_elec[i] + toe_do[i], 1),
             align="right").number_format = FMT_1
        _lab(ws, rt, 4 + 2 * i, 100.0, align="right").number_format = FMT_1
    _widths(ws, 22, 18, 18, 18, 18, 18, 18, 10)


def _dlnl_rate(wb: Workbook, nums: list[dict]):
    ws = wb.create_sheet("09-Consumption rate")
    ws.sheet_view.showGridLines = False
    blocks = [("Bảng 1:", "TOE", "Năng lượng (TOE)", "Mức sử dụng (TOE/tấn)", "toe", 5, FMT_5),
              ("Bảng 2:", "Điện", "Điện (kWh)", "Mức sử dụng (kWh/tấn)", "elec", 2, FMT_2)]
    for k, (cap, fuel, e_head, r_head, key, dec, fmt) in enumerate(blocks):
        r = 1 + 18 * k
        _lab(ws, r, 1, cap, align="left")
        _lab(ws, r, 2, fuel, align="left")
        _lab(ws, r + 2, 1, "Tháng")
        for i, d in enumerate(nums):
            c0 = 2 + 3 * i
            _lab(ws, r + 2, c0, d["label"])
            _lab(ws, r + 3, c0, e_head, wrap=True)
            _lab(ws, r + 3, c0 + 1, "Sản lượng (tấn)", wrap=True)
            _lab(ws, r + 3, c0 + 2, r_head, wrap=True)
        rates = []
        for i, d in enumerate(nums):
            rates.append([None if d[key][m - 1] is None
                          else round(d[key][m - 1] / d["prod"][m - 1], dec) for m in MONTHS])
        for m in MONTHS:
            _lab(ws, r + 3 + m, 1, m)
            for i, d in enumerate(nums):
                c0 = 2 + 3 * i
                _inp(ws, r + 3 + m, c0, d[key][m - 1], FMT_3 if key == "toe" else FMT_INT)
                _inp(ws, r + 3 + m, c0 + 1, d["prod"][m - 1], FMT_INT)
                _inp(ws, r + 3 + m, c0 + 2, rates[i][m - 1], fmt)
        _lab(ws, r + 16, 1, "TB")
        for i in range(len(nums)):
            vs = [v for v in rates[i] if v is not None]
            _inp(ws, r + 16, 2 + 3 * i + 2, round(sum(vs) / len(vs), dec), fmt)
    _widths(ws, 10, *([16, 14, 18] * len(nums)))


def _dlnl_baseline(wb: Workbook, nums: list[dict]):
    ws = wb.create_sheet("10-Baseline")
    ws.sheet_view.showGridLines = False
    _txt(ws, 1, 1, "Dữ liệu dựng đường cơ sở: sản lượng và năng lượng theo từng tháng.",
         italic=True, size=10)
    _txt(ws, 2, 1, "Mỗi dòng một tháng; nhãn kỳ chỉ ghi ở dòng đầu của kỳ. Tháng nào chưa có "
                   "số liệu thì không thêm dòng.", italic=True, size=10)
    for c, h in enumerate(("Năm", "Tháng", "Sản lượng (tấn)", "TOE (TOE)", "Điện (kWh)"), 1):
        _lab(ws, 3, c, h)
    r = 4
    for d in nums:
        for m in range(1, d["n"] + 1):
            _lab(ws, r, 1, d["label"] if m == 1 else None)
            _lab(ws, r, 2, m)
            _inp(ws, r, 3, d["prod"][m - 1], FMT_INT)
            _inp(ws, r, 4, d["toe"][m - 1], FMT_3)
            _inp(ws, r, 5, d["elec"][m - 1], FMT_INT)
            r += 1
    _widths(ws, 14, 8, 18, 14, 14)


_DLNL_GUIDE = [
    ("Chung", "Nhãn kỳ số liệu",
     "Ghi dạng 'Năm 2025' (kỳ đủ 12 tháng) hoặc '01-08/2026' / 'T1-T8/2026' (kỳ dở dang). "
     "Cùng một kỳ phải ghi giống nhau ở mọi sheet."),
    ("Chung", "Ô nền xám hoặc in đậm",
     "Là nhãn mốc để công cụ định vị số liệu: không đổi chữ, không đổi tên sheet. "
     "Chỉ riêng nhãn kỳ được đổi theo năm của đơn vị."),
    ("Chung", "Ô nền vàng", "Ô nhập số. Nhập số thuần, không gõ công thức và không kèm đơn vị."),
    ("Chung", "Tháng chưa có số liệu", "Để trống ô, không nhập 0."),
    ("01-Information", "Hệ số nhiệt trị, CO2, quy đổi TOE, khối lượng riêng; số ngày và số giờ vận hành",
     "Mục đánh số 1-5 ở cột A, tên ở cột B, đơn vị ở cột C, giá trị ở cột D. Có thể thêm dòng "
     "nhiên liệu vào cuối mỗi mục (mỗi nhiên liệu cần hệ số TOE; dầu cần khối lượng riêng)."),
    ("02-Materials", "Nguyên liệu sử dụng theo kỳ",
     "Bảng ở cột H-M. Có thể thêm nguyên liệu bằng cách chèn dòng phía trên dòng 'Tổng'."),
    ("04-Product", "Sản lượng theo tháng (cột B-E) và theo loại sản phẩm (cột H-N)",
     "Chèn thêm dòng phía trên dòng 'Tổng' để thêm sản phẩm. Sản lượng tháng của kỳ dở dang "
     "chỉ nhập các tháng đã có."),
    ("06-3 Prices", "Điện ba giá của từng kỳ",
     "Mỗi kỳ một khối, cách nhau 17 dòng. Thêm kỳ mới bằng cách sao chép nguyên một khối. "
     "Cột B-D là kWh, cột F-H là chi phí (triệu VNĐ)."),
    ("07-Energy", "Tiêu thụ và chi phí từng dạng năng lượng, TOE, các bảng tổng hợp",
     "Mỗi khối bắt đầu bằng 'Thống kê tiêu thụ'. Điện theo tháng phải bằng tổng ba khung giờ "
     "ở sheet 06-3 Prices (lệch quá 0,5% công cụ sẽ cảnh báo). Thêm nhiên liệu bằng cách sao "
     "chép nguyên một khối (cách nhau ít nhất một dòng trống)."),
    ("09-Consumption rate", "Mức sử dụng năng lượng (suất tiêu hao) theo tháng",
     "Hai bảng 'Bảng 1:' (TOE) và 'Bảng 2:' (Điện). Dòng 'TB' là trung bình của kỳ. "
     "Có thể thêm bảng cho nhiên liệu khác bằng cách sao chép một khối."),
    ("10-Baseline", "Dữ liệu dựng đường cơ sở (hồi quy năng lượng theo sản lượng)",
     "Từ dòng 4, mỗi dòng một tháng; nhãn kỳ ghi ở dòng đầu mỗi kỳ. Nếu R² < 0,6 công cụ tự "
     "loại các điểm lệch nhiều nhất và ghi chú trong báo cáo."),
]


def write_dlnl_template(path: str) -> str:
    """
    Ghi file Excel mẫu DLNL (dữ liệu năng lượng).

    Args:
        path: Đường dẫn file .xlsx cần ghi.

    Returns:
        str: Chính đường dẫn `path`.
    """
    nums = _dlnl_numbers()
    wb = Workbook()
    _guide_sheet(wb, "MẪU FILE DỮ LIỆU NĂNG LƯỢNG (DLNL)", _DLNL_GUIDE)
    _dlnl_information(wb)
    _dlnl_materials(wb, nums)
    _dlnl_product(wb, nums)
    _dlnl_prices(wb, nums)
    _dlnl_energy(wb, nums)
    _dlnl_rate(wb, nums)
    _dlnl_baseline(wb, nums)
    wb.active = 0
    wb.save(path)
    return path


# ══════════════════════ GP ══════════════════════

def _gp_info(wb: Workbook):
    ws = wb.create_sheet("Thong tin chung")
    ws.sheet_view.showGridLines = False
    _txt(ws, 1, 1, COMPANY_GP, bold=True, size=14)
    sections = [
        ("Giá năng lượng", "VNĐ/kWh", ELEC_PRICE, FMT_INT),
        ("Lượng tiêu thụ năng lượng năm cơ sở", "kWh", 1800000, FMT_INT),
        ("Hệ số quy đổi TOE", "TOE/kWh", TOE_ELEC, "0.0000000"),
        ("Hệ số phát thải CO2", "tCO2/MWh", CO2_ELEC, "0.0000"),
    ]
    r = 3
    for no, (title, unit, val, fmt) in enumerate(sections, 1):
        _lab(ws, r, 1, no)
        _lab(ws, r, 2, title, align="left")
        _txt(ws, r + 1, 2, "Điện", border=True)
        _txt(ws, r + 1, 3, unit, border=True)
        _inp(ws, r + 1, 4, val, fmt)
        r += 2
    _widths(ws, 8, 44, 14, 16)


def _gp_solutions() -> list[dict]:
    """Hai giải pháp ví dụ, số liệu tự khớp nhau."""
    out = []
    for idx, group, name, kwh, invest, phase in (
            (1, 3, "Lắp biến tần cho máy nén khí", 120000, 250.0, 5),
            (2, 1, "Tắt thiết bị khi không sử dụng", 20000, 5.0, 4)):
        save = kwh * ELEC_PRICE / 1e6
        out.append({"index": idx, "group": group, "name": name, "kwh": kwh,
                    "toe": round(kwh * TOE_ELEC, 3),
                    "co2": round(kwh * CO2_ELEC / 1000, 3),
                    "invest": invest, "save": save,
                    "payback": round(invest / save * 12, 2), "phase": phase})
    return out


def _gp_summary(wb: Workbook, sols: list[dict]):
    ws = wb.create_sheet("Tong hop")
    ws.sheet_view.showGridLines = False
    _txt(ws, 1, 1, "TỔNG HỢP CÁC GIẢI PHÁP TIẾT KIỆM NĂNG LƯỢNG", bold=True, size=14)
    heads = ("Nhóm", "TT", "Giải pháp tiết kiệm năng lượng", "Điện tiết kiệm", "TOE", "CO2",
             "Đầu tư", "Tiết kiệm chi phí", "Hoàn vốn")
    units = ("", "", "", "kWh/năm", "TOE/năm", "tấn CO2/năm", "triệu VNĐ", "triệu VNĐ/năm",
             "tháng")
    for c, (h, u) in enumerate(zip(heads, units), 1):
        _lab(ws, 3, c, h, wrap=True)
        _lab(ws, 4, c, u or None, wrap=True)
    for k, s in enumerate(sols):
        r = 5 + k
        _inp(ws, r, 1, s["group"], align="center")
        _inp(ws, r, 2, s["index"], align="center")
        _inp(ws, r, 3, s["name"])
        _inp(ws, r, 4, s["kwh"], FMT_INT)
        _inp(ws, r, 5, s["toe"], FMT_3)
        _inp(ws, r, 6, s["co2"], FMT_3)
        _inp(ws, r, 7, s["invest"], FMT_1)
        _inp(ws, r, 8, s["save"], FMT_1)
        _inp(ws, r, 9, s["payback"], FMT_2)
    rt = 5 + len(sols)
    _lab(ws, rt, 3, "Tổng", align="left")
    for c, key, fmt in ((4, "kwh", FMT_INT), (5, "toe", FMT_3), (6, "co2", FMT_3),
                        (7, "invest", FMT_1), (8, "save", FMT_1)):
        _lab(ws, rt, c, round(sum(s[key] for s in sols), 3), align="right").number_format = fmt

    # bảng tiến độ thực hiện
    r = rt + 3
    _txt(ws, r - 1, 1, "Tiến độ thực hiện (đánh dấu x vào giai đoạn dự kiến)", bold=True)
    _lab(ws, r, 2, "TT")
    _lab(ws, r, 3, "Giải pháp tiết kiệm năng lượng")
    for k, name in enumerate(("Ngắn hạn", "Trung hạn", "Dài hạn")):
        _lab(ws, r + 1, 4 + k, name)
    for k, s in enumerate(sols):
        rr = r + 2 + k
        _txt(ws, rr, 2, s["index"], border=True, align="center")
        _txt(ws, rr, 3, s["name"], border=True)
        for j in range(3):
            _inp(ws, rr, 4 + j, "x" if j == (0 if s["group"] == 1 else 1) else None,
                 align="center")
    _widths(ws, 8, 6, 44, 16, 12, 14, 14, 18, 12)


def _gp_solution_sheet(wb: Workbook, sol: dict):
    ws = wb.create_sheet("1-BT MNK")
    ws.sheet_view.showGridLines = False
    _txt(ws, 1, 1, f"Giải pháp {sol['index']}: {sol['name']}", bold=True, size=13)

    def table(r: int, title: str, heads: list[str]) -> int:
        _txt(ws, r, 1, title, bold=True)
        for c, h in enumerate(heads, 1):
            _lab(ws, r + 1, c, h)
        return r + 2

    # Bảng 1. Thông số kỹ thuật
    power, load, hours, share = 125, 0.8, 4800, 25
    base_kwh = power * load * hours
    r = table(3, "Bảng 1. Thông số kỹ thuật", ["TT", "THÔNG SỐ", "ĐƠN VỊ", "GIÁ TRỊ"])
    _txt(ws, r, 2, "Thông tin vận hành", bold=True, border=True)
    for c in (1, 3, 4):
        _txt(ws, r, c, None, border=True)
    rows = [("Công suất định mức máy nén khí", "kW", power, FMT_INT),
            ("Hệ số tải trung bình", "-", load, FMT_2),
            ("Số giờ vận hành", "giờ/năm", hours, FMT_INT),
            ("Điện năng tiêu thụ hiện tại", "kWh/năm", base_kwh, FMT_INT),
            ("Tỷ lệ tiết kiệm điện sau khi lắp biến tần", "%", share, FMT_1),
            ("Điện năng tiết kiệm", "kWh/năm", sol["kwh"], FMT_INT)]
    for k, (name, unit, val, fmt) in enumerate(rows):
        rr = r + 1 + k
        _txt(ws, rr, 1, k + 1, border=True, align="center")
        _txt(ws, rr, 2, name, border=True)
        _txt(ws, rr, 3, unit, border=True, align="center")
        _inp(ws, rr, 4, val, fmt)
    r = r + 1 + len(rows) + 1        # một dòng trống rồi tới bảng kế tiếp

    # Bảng 2. Chi phí đầu tư
    r = table(r, "Bảng 2. Chi phí đầu tư", ["TT", "HẠNG MỤC", "ĐƠN VỊ", "SỐ LƯỢNG", "ĐƠN GIÁ",
                                            "THÀNH TIỀN"])
    items = [("Biến tần 132 kW và phụ kiện", "bộ", 1, 200.0),
             ("Lắp đặt, cáp điện, hiệu chỉnh", "trọn gói", 1, 50.0)]
    for k, (name, unit, qty, price) in enumerate(items):
        rr = r + k
        _txt(ws, rr, 1, k + 1, border=True, align="center")
        _txt(ws, rr, 2, name, border=True)
        _txt(ws, rr, 3, unit, border=True, align="center")
        _inp(ws, rr, 4, qty, FMT_INT)
        _inp(ws, rr, 5, price, FMT_1)
        _inp(ws, rr, 6, qty * price, FMT_1)
    rr = r + len(items)
    _txt(ws, rr, 1, None, border=True)
    _txt(ws, rr, 2, "Tổng đầu tư", bold=True, border=True)
    for c in (3, 4, 5):
        _txt(ws, rr, c, None, border=True)
    _inp(ws, rr, 6, sol["invest"], FMT_1)
    r = rr + 2

    # Bảng 3. Chỉ tiêu kinh tế
    fin = finance.analyse(sol["invest"], sol["save"], om_year1=5.0, lifetime=10, discount=0.10)
    r = table(r, "Bảng 3. Chỉ tiêu kinh tế", ["TT", "THÔNG SỐ", "ĐƠN VỊ", "GIÁ TRỊ"])
    eco = [("Tổng đầu tư", "triệu VNĐ", sol["invest"], FMT_1),
           ("Tổng tiết kiệm chi phí năng lượng hàng năm", "triệu VNĐ/năm", sol["save"], FMT_1),
           ("Chi phí bảo dưỡng năm đầu", "triệu VNĐ", 5.0, FMT_1),
           ("Tuổi thọ tính toán", "năm", 10, FMT_INT),
           ("Hệ số chiết khấu", "%", 10, FMT_1),
           ("Giá trị hiện tại thuần (NPV)", "triệu VNĐ", round(fin.npv, 1), FMT_1),
           ("Suất hoàn vốn nội tại (IRR)", "%",
            round(fin.irr * 100, 1) if fin.irr is not None else None, FMT_1),
           ("Thời gian hoàn vốn giản đơn", "tháng", sol["payback"], FMT_2)]
    for k, (name, unit, val, fmt) in enumerate(eco):
        rr = r + k
        _txt(ws, rr, 1, k + 1, border=True, align="center")
        _txt(ws, rr, 2, name, border=True)
        _txt(ws, rr, 3, unit, border=True, align="center")
        _inp(ws, rr, 4, val, fmt)
    _widths(ws, 6, 48, 16, 14, 14, 14)


_GP_GUIDE = [
    ("Chung", "Ô nền xám hoặc in đậm",
     "Là nhãn mốc để công cụ định vị số liệu: không đổi chữ ở các ô này, không đổi tên "
     "sheet 'Thong tin chung' và 'Tong hop'."),
    ("Chung", "Ô nền vàng", "Ô nhập số. Nhập số thuần, không gõ công thức và không kèm đơn vị."),
    ("Chung", "Ô chưa có số liệu", "Để trống ô, không nhập 0."),
    ("Thong tin chung", "Giá điện, lượng điện năm cơ sở, hệ số TOE và CO2",
     "Mục đánh số 1-4 ở cột A, tên ở cột B, đơn vị ở cột C, giá trị ở cột D."),
    ("Tong hop", "Bảng tổng hợp giải pháp và bảng tiến độ",
     "Mỗi giải pháp một dòng từ dòng 5; chèn thêm dòng phía trên dòng 'Tổng' để thêm giải pháp. "
     "Hoàn vốn (tháng) = đầu tư / tiết kiệm chi phí × 12. Bảng tiến độ đánh 'x' vào "
     "giai đoạn Ngắn hạn, Trung hạn hoặc Dài hạn."),
    ("Tong hop", "Cột Nhóm: 1, 2 hoặc 3",
     "Nhóm 1 (I): không hoặc ít đầu tư, giải pháp quản lý. Nhóm 2 (II): đầu tư vừa phải. "
     "Nhóm 3 (III): đầu tư lớn. Giải pháp chưa có nhóm sẽ bị cảnh báo."),
    ("N-... (ví dụ '1-BT MNK')", "Sheet tính toán của giải pháp số N",
     "Tên sheet bắt đầu bằng số thứ tự giải pháp (cột TT ở sheet Tong hop), sau đó là dấu '-', "
     "dấu '.' hoặc khoảng trắng. Gồm ba bảng: Thông số kỹ thuật, Chi phí đầu tư, Chỉ tiêu kinh tế; "
     "dòng tiêu đề cột đầu tiên phải là đúng chữ 'TT'. Thêm giải pháp có bảng tính bằng cách "
     "sao chép sheet này và đổi số thứ tự đầu tên sheet."),
    ("Giải pháp quản lý", "Giải pháp không có sheet riêng",
     "Giải pháp 2 ('Tắt thiết bị khi không sử dụng') là giải pháp quản lý, không cần sheet "
     "tính toán: chỉ khai báo ở sheet Tong hop, báo cáo sẽ trình bày dạng định tính."),
]


def write_gp_template(path: str) -> str:
    """
    Ghi file Excel mẫu GP (giải pháp tiết kiệm năng lượng).

    Args:
        path: Đường dẫn file .xlsx cần ghi.

    Returns:
        str: Chính đường dẫn `path`.
    """
    sols = _gp_solutions()
    wb = Workbook()
    _guide_sheet(wb, "MẪU FILE GIẢI PHÁP TIẾT KIỆM NĂNG LƯỢNG (GP TKNL)", _GP_GUIDE)
    _gp_info(wb)
    _gp_summary(wb, sols)
    _gp_solution_sheet(wb, sols[0])
    wb.active = 0
    wb.save(path)
    return path
