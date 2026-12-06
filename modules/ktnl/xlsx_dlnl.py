# -*- coding: utf-8 -*-
"""
Sinh file Excel tính toán đi kèm phần Word "Dữ liệu năng lượng".

File gồm các sheet:
    Tổng quan      Tóm tắt theo kỳ, liên kết tới các sheet tính toán, cảnh báo
    Hệ số          Hệ số TOE, khối lượng riêng, hệ số quy đổi theo đơn vị
    Điện 3 giá     Điện ba giá từng kỳ: tổng, giá bình quân, tỷ trọng
    Năng lượng     Tiêu thụ và chi phí từng dạng năng lượng, nước theo tháng
    TOE            Quy đổi TOE theo tháng bằng công thức, đối chiếu với file gốc
    Chi phí - Giá  Cơ cấu chi phí, giá bình quân theo kỳ
    Sản phẩm       Sản lượng theo tháng, nguyên liệu, sản phẩm
    Suất tiêu hao  Suất tiêu hao theo tháng và trung bình kỳ
    Đường cơ sở    Dữ liệu và hồi quy SLOPE/INTERCEPT/RSQ, đồ thị phân tán

Số liệu đầu vào chép từ file DLNL gốc; tổng, tỷ lệ, giá, TOE, suất tiêu hao và
đường cơ sở đều là công thức nên kiểm toán viên kiểm tra và sửa được trực tiếp.
"""
from __future__ import annotations

import math
import os
import statistics
from datetime import datetime

from openpyxl.chart import BarChart, Reference, ScatterChart, Series as XSeries
from openpyxl.chart.trendline import Trendline
from openpyxl.styles import Font

from modules.ktnl import calc
from modules.ktnl.loader_dlnl import MONTHS, TIERS, TIER_LABELS, DlnlData, Period, load_dlnl
from modules.ktnl.vnnum import auto_decimals, clean_unit, is_num, norm_text
from modules.ktnl.xlsx_kit import (FILL_INPUT, FMT_1, FMT_3, FMT_4, FMT_INT, FMT_PCT, FMT_PCT2, FONT_NAME, Sheet,
                                   add_sheet, addr, close_enough, col, new_workbook,
                                   sheet_ref, sum_or_blank)

WATER_NAMES = {"nước", "nuoc", "water"}
ELEC_NAMES = {"điện", "dien", "electricity"}


def _key(name: str) -> str:
    return norm_text(name).lower()


def _is_water(name: str) -> bool:
    return _key(name) in WATER_NAMES


def _lookup(table: dict, name: str):
    """Tra hệ số theo tên nhiên liệu; thử khớp đúng rồi khớp một phần."""
    k = _key(name)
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


def _toe_rule(unit: str) -> tuple[str, str] | None:
    """
    Cách đổi lượng tiêu thụ sang TOE theo đơn vị.

    Returns:
        (mẫu công thức dùng {f} là hệ số TOE và {d} là khối lượng riêng, diễn giải)
        hoặc None nếu chưa biết cách đổi.
    """
    u = _key(unit).replace("³", "3")
    if u == "kwh":
        return "={f}", "TOE/kWh"
    if u == "mwh":
        return "={f}*1000", "TOE/kWh × 1.000"
    if u in {"lít", "lit", "l", "lít/tháng"}:
        return "={f}*{d}/10^6", "TOE/tấn × KLR (kg/m³) / 10⁶"
    if u in {"kg"}:
        return "={f}/1000", "TOE/tấn / 1.000"
    if u in {"tấn", "tan", "t", "tấn hơi"}:
        return "={f}", "TOE/tấn"
    if u in {"m3", "nm3"}:
        return "={f}*{d}/1000", "TOE/tấn × KLR (kg/m³) / 1.000"
    return None


class _Ctx:
    """Toạ độ các ô đã ghi để những sheet sau tham chiếu."""

    def __init__(self):
        self.qty: dict = {}         # (fuel, period, month) -> ô lượng tiêu thụ
        self.qty_tot: dict = {}     # (fuel, period) -> ô tổng lượng
        self.cost_tot: dict = {}    # (fuel, period) -> ô tổng chi phí
        self.k: dict = {}           # fuel -> ô hệ số quy đổi TOE
        self.toe_tot: dict = {}     # period -> ô tổng TOE tính lại
        self.cost_all: dict = {}    # period -> ô tổng chi phí năng lượng và nước
        self.prod_tot: dict = {}    # period -> ô tổng sản lượng
        self.elec_tot: dict = {}    # period -> ô tổng điện


def build_dlnl_xlsx(data: DlnlData, out_path: str) -> dict:
    """
    Ghi file Excel tính toán phần Dữ liệu năng lượng.

    Args:
        data: Dữ liệu đã đọc bằng load_dlnl.
        out_path: Đường dẫn file .xlsx sẽ ghi ra.

    Returns:
        dict: Tên các sheet đã ghi và danh sách ghi chú khi dựng công thức.
    """
    wb = new_workbook()
    used: set[str] = set()
    ctx = _Ctx()
    notes: list[str] = []

    sh_sum = add_sheet(wb, "Tổng quan", used)
    sh_fac = add_sheet(wb, "Hệ số", used)
    fuels = data.active_fuels()
    energy_fuels = [s for s in fuels if not _is_water(s.name)]

    _write_factors(sh_fac, data, energy_fuels, ctx, notes)
    if data.elec_tiers:
        _write_three_prices(add_sheet(wb, "Điện 3 giá", used), data)
    if fuels:
        _write_energy(add_sheet(wb, "Năng lượng", used), data, fuels, ctx)
        _write_toe(add_sheet(wb, "TOE", used), data, energy_fuels, ctx, notes)
        _write_costs(add_sheet(wb, "Chi phí - Giá", used), data, fuels, ctx)
    if data.product_month or data.products or data.materials:
        _write_products(add_sheet(wb, "Sản phẩm", used), data, ctx)
    if data.sec:
        _write_sec(add_sheet(wb, "Suất tiêu hao", used), data, notes)
    regs = calc.baselines(data)
    if regs:
        _write_baseline(add_sheet(wb, "Đường cơ sở", used), data, regs)
    _write_overview(sh_sum, data, ctx, notes)

    wb.save(out_path)
    return {"file": out_path, "sheets": wb.sheetnames, "notes": notes}


def generate_dlnl_xlsx(dlnl_path: str, out_path: str) -> dict:
    """Đọc file DLNL rồi ghi file Excel tính toán."""
    return build_dlnl_xlsx(load_dlnl(dlnl_path), out_path)


# ══════════════════════ Hệ số ══════════════════════

def _write_factors(sh: Sheet, data: DlnlData, fuels, ctx: _Ctx, notes: list[str]):
    sh.title_line("HỆ SỐ QUY ĐỔI NĂNG LƯỢNG")
    sh.note("Hệ số lấy từ sheet 01-Information của file gốc (Công văn 3505/BCT-KHCN). "
            "Hệ số quy đổi k: TOE = lượng tiêu thụ × k.")
    sh.gap()
    r = sh.row
    for i, h in enumerate(["TT", "Dạng năng lượng", "Đơn vị", "Hệ số TOE",
                           "Khối lượng riêng\n(kg/m³)", "Hệ số CO₂", "Hệ số quy đổi k\n(TOE/đơn vị)",
                           "Cách quy đổi"], 1):
        sh.head(r, i, h)
    sh.ws.row_dimensions[r].height = 32
    toe = data.factors.get("toe", {})
    dens = data.factors.get("kl_rieng", {})
    co2 = data.factors.get("co2", {})
    for i, s in enumerate(fuels, 1):
        rr = r + i
        f = _lookup(toe, s.name)
        d = _lookup(dens, s.name)
        sh.put(rr, 1, i, align="center")
        sh.put(rr, 2, s.name)
        sh.put(rr, 3, s.unit, align="center")
        sh.inp(rr, 4, f, FMT_4 if not is_num(f) or f > 0.01 else "0.0000000")
        sh.inp(rr, 5, d, FMT_1)
        sh.inp(rr, 6, _lookup(co2, s.name), FMT_4)
        rule = _toe_rule(s.unit)
        if rule and is_num(f) and ("{d}" not in rule[0] or is_num(d)):
            sh.fx(rr, 7, rule[0].format(f=addr(rr, 4), d=addr(rr, 5)), "0.000000000")
            sh.put(rr, 8, rule[1])
            ctx.k[s.name] = sheet_ref(sh, rr, 7)
        else:
            sh.put(rr, 7, None)
            sh.put(rr, 8, "Chưa xác định được cách quy đổi, nhập k bằng tay", color="C00000")
            notes.append(f"Chưa quy đổi được TOE cho '{s.name}' ({s.unit}); "
                         "nhập hệ số k ở sheet Hệ số nếu cần.")
            ctx.k[s.name] = sheet_ref(sh, rr, 7)
    sh.row = r + len(fuels) + 2
    if data.operating_days or data.operating_hours:
        sh.put(sh.row, 2, "Số ngày hoạt động trong năm")
        sh.inp(sh.row, 4, data.operating_days, FMT_INT)
        sh.row += 1
        sh.put(sh.row, 2, "Số giờ vận hành trong ngày")
        sh.inp(sh.row, 4, data.operating_hours, FMT_1)
        sh.row += 1
    sh.widths(5, 26, 10, 14, 16, 12, 18, 34)


# ══════════════════════ Điện 3 giá ══════════════════════

def _write_three_prices(sh: Sheet, data: DlnlData):
    sh.title_line("TIÊU THỤ ĐIỆN THEO BA KHUNG GIÁ")
    for p in data.periods:
        if not any(is_num(data.elec_tiers.get((p.label, m, t))) for m in p.months for t in TIERS):
            continue
        sh.caption(f"Điện ba giá - {p.short}")
        r = sh.row
        sh.head(r, 1, "Tháng", rs=2)
        sh.head(r, 2, "Điện năng (kWh)", cs=4)
        sh.head(r, 6, "Chi phí (triệu VNĐ)", cs=4)
        sh.head(r, 10, "Giá bình quân\n(VNĐ/kWh)", rs=2)
        for i, t in enumerate(TIERS):
            sh.head(r + 1, 2 + i, TIER_LABELS[t])
            sh.head(r + 1, 6 + i, TIER_LABELS[t])
        sh.head(r + 1, 5, "Tổng")
        sh.head(r + 1, 9, "Tổng")
        sh.ws.row_dimensions[r].height = 30
        first = r + 2
        rr = first
        for m in MONTHS:
            sh.put(rr, 1, m, align="center")
            inside = m in p.months
            for i, t in enumerate(TIERS):
                if inside:
                    sh.inp(rr, 2 + i, data.elec_tiers.get((p.label, m, t)), FMT_INT)
                    sh.inp(rr, 6 + i, data.elec_tier_cost.get((p.label, m, t)), FMT_1)
                else:
                    sh.put(rr, 2 + i, None)
                    sh.put(rr, 6 + i, None)
            if inside:
                sh.fx(rr, 5, f'=IF(COUNT(B{rr}:D{rr}),SUM(B{rr}:D{rr}),"")', FMT_INT)
                sh.fx(rr, 9, f'=IF(COUNT(F{rr}:H{rr}),SUM(F{rr}:H{rr}),"")', FMT_1)
                sh.fx(rr, 10, f'=IF(AND(N(E{rr})>0,N(I{rr})>0),I{rr}*10^6/E{rr},"")', FMT_INT)
            else:
                for c in (5, 9, 10):
                    sh.put(rr, c, None)
            rr += 1
        last = rr - 1
        sh.put(rr, 1, "Tổng", bold=True, align="center")
        for c in range(2, 10):
            sh.fx(rr, c, f"=SUM({col(c)}{first}:{col(c)}{last})",
                  FMT_INT if c < 6 else FMT_1, bold=True)
        sh.fx(rr, 10, f'=IF(AND(E{rr}>0,I{rr}>0),I{rr}*10^6/E{rr},"")', FMT_INT, bold=True)
        tot = rr
        rr += 1
        sh.put(rr, 1, "Tỷ trọng", bold=True, align="center")
        for i in range(3):
            sh.fx(rr, 2 + i, f'=IF($E${tot}>0,{col(2 + i)}{tot}/$E${tot},"")', FMT_PCT2)
            sh.fx(rr, 6 + i, f'=IF($I${tot}>0,{col(6 + i)}{tot}/$I${tot},"")', FMT_PCT2)
        sh.fx(rr, 5, f"=SUM(B{rr}:D{rr})", FMT_PCT)
        sh.fx(rr, 9, f"=SUM(F{rr}:H{rr})", FMT_PCT)
        sh.put(rr, 10, None)
        sh.row = rr + 3
    sh.widths(9, 14, 14, 14, 15, 12, 12, 12, 13, 15)


# ══════════════════════ Năng lượng theo tháng ══════════════════════

def _comparable_formula(sh_title: str, cells_now: dict, cells_prev: dict, months: list[int]) -> str:
    """Công thức so sánh cùng kỳ: tổng các tháng đang có so với cùng tháng kỳ trước."""
    now = [cells_now[m] for m in months if m in cells_now]
    prev = [cells_prev[m] for m in months if m in cells_prev]
    if not now or not prev:
        return ""
    return (f'=IF(SUM({",".join(prev)})>0,'
            f'SUM({",".join(now)})/SUM({",".join(prev)})-1,"")')


def _write_energy(sh: Sheet, data: DlnlData, fuels, ctx: _Ctx):
    sh.title_line("TIÊU THỤ VÀ CHI PHÍ NĂNG LƯỢNG, NƯỚC THEO THÁNG")
    sh.note("Giá bình quân = chi phí × 10⁶ / lượng tiêu thụ. Dòng 'So với kỳ trước': "
            "kỳ dở dang so với cùng các tháng của kỳ trước.")
    sh.gap()
    periods = data.periods
    for s in fuels:
        has_cost = any(is_num(v) for v in s.cost.values())
        per_w = 3 if has_cost else 1
        sh.caption(f"{s.name} ({s.unit})" if s.unit else s.name)
        r = sh.row
        sh.head(r, 1, "Tháng", rs=2 if has_cost else 1)
        for j, p in enumerate(periods):
            c0 = 2 + j * per_w
            if has_cost:
                sh.head(r, c0, p.short, cs=3)
                sh.head(r + 1, c0, f"Lượng\n({s.unit})" if s.unit else "Lượng")
                sh.head(r + 1, c0 + 1, "Chi phí\n(triệu VNĐ)")
                sh.head(r + 1, c0 + 2, "Giá BQ\n(VNĐ/đv)")
            else:
                sh.head(r, c0, f"{p.short}\n({s.unit})" if s.unit else p.short)
        sh.ws.row_dimensions[r + (1 if has_cost else 0)].height = 30
        first = r + (2 if has_cost else 1)
        month_cells: dict[str, dict[int, str]] = {p.label: {} for p in periods}
        for i, m in enumerate(MONTHS):
            rr = first + i
            sh.put(rr, 1, m, align="center")
            for j, p in enumerate(periods):
                c0 = 2 + j * per_w
                if m not in p.months:
                    for k in range(per_w):
                        sh.put(rr, c0 + k, None)
                    continue
                sh.inp(rr, c0, s.qty.get((p.label, m)), FMT_INT)
                ctx.qty[(s.name, p.label, m)] = sheet_ref(sh, rr, c0, absolute=False)
                month_cells[p.label][m] = addr(rr, c0)
                if has_cost:
                    sh.inp(rr, c0 + 1, s.cost.get((p.label, m)), FMT_1)
                    q, cst = addr(rr, c0), addr(rr, c0 + 1)
                    sh.fx(rr, c0 + 2, f'=IF(AND(N({q})>0,N({cst})>0),{cst}*10^6/{q},"")', FMT_INT)
        last = first + 11
        tot = last + 1
        sh.put(tot, 1, "Tổng", bold=True, align="center")
        chg = tot + 1
        sh.put(chg, 1, "So với kỳ trước", bold=True, align="center")
        for j, p in enumerate(periods):
            c0 = 2 + j * per_w
            q_col = col(c0)
            sh.fx(tot, c0, f"=SUM({q_col}{first}:{q_col}{last})", FMT_INT, bold=True)
            ctx.qty_tot[(s.name, p.label)] = sheet_ref(sh, tot, c0)
            if has_cost:
                c_col = col(c0 + 1)
                sh.fx(tot, c0 + 1, f"=SUM({c_col}{first}:{c_col}{last})", FMT_1, bold=True)
                sh.fx(tot, c0 + 2, f'=IF({q_col}{tot}>0,{c_col}{tot}*10^6/{q_col}{tot},"")',
                      FMT_INT, bold=True)
                ctx.cost_tot[(s.name, p.label)] = sheet_ref(sh, tot, c0 + 1)
            if j == 0:
                sh.put(chg, c0, None)
            else:
                prev = periods[j - 1]
                if p.partial:
                    f = _comparable_formula(sh.title, month_cells[p.label],
                                            month_cells[prev.label], p.months)
                else:
                    pc = col(2 + (j - 1) * per_w)
                    f = f'=IF({pc}{tot}>0,{q_col}{tot}/{pc}{tot}-1,"")'
                sh.fx(chg, c0, f, FMT_PCT)
            for k in range(1, per_w):
                sh.put(chg, c0 + k, None)
        if _key(s.name) in ELEC_NAMES:
            for p in periods:
                ctx.elec_tot[p.label] = ctx.qty_tot[(s.name, p.label)]
        if len(periods) > 0:
            _bar_by_month(sh, f"{s.name} theo tháng", first, last, periods, per_w,
                          anchor=f"{col(2 + len(periods) * per_w + 1)}{r}", unit=s.unit)
        sh.row = chg + 3
    sh.widths(15, *([13, 12, 11] * len(periods)))


def _bar_by_month(sh: Sheet, title: str, first: int, last: int, periods, per_w: int,
                  anchor: str, unit: str = ""):
    """Biểu đồ cột theo tháng, mỗi kỳ một chuỗi."""
    ch = BarChart()
    ch.type = "col"
    ch.title = title
    ch.y_axis.title = unit or None
    ch.x_axis.title = "Tháng"
    ch.height, ch.width = 7, 16
    for j, p in enumerate(periods):
        c0 = 2 + j * per_w
        ref = Reference(sh.ws, min_col=c0, min_row=first, max_row=last)
        s = XSeries(ref, title=p.short)
        ch.series.append(s)
    ch.set_categories(Reference(sh.ws, min_col=1, min_row=first, max_row=last))
    sh.ws.add_chart(ch, anchor)


# ══════════════════════ TOE ══════════════════════

def _write_toe(sh: Sheet, data: DlnlData, fuels, ctx: _Ctx, notes: list[str]):
    sh.title_line("NĂNG LƯỢNG QUY ĐỔI VỀ TOE")
    sh.note("TOE từng dạng = lượng tiêu thụ (sheet Năng lượng) × hệ số k (sheet Hệ số). "
            "Cột 'File gốc' là TOE trong sheet 07-Energy để đối chiếu.")
    sh.gap()
    periods = data.periods
    nf = len(fuels)
    per_w = nf + 3
    r = sh.row
    sh.head(r, 1, "Tháng", rs=2)
    for j, p in enumerate(periods):
        c0 = 2 + j * per_w
        sh.head(r, c0, p.short, cs=per_w)
        for i, s in enumerate(fuels):
            sh.head(r + 1, c0 + i, s.name)
        sh.head(r + 1, c0 + nf, "Tổng TOE")
        sh.head(r + 1, c0 + nf + 1, "File gốc")
        sh.head(r + 1, c0 + nf + 2, "Chênh lệch")
    first = r + 2
    for i, m in enumerate(MONTHS):
        rr = first + i
        sh.put(rr, 1, m, align="center")
        for j, p in enumerate(periods):
            c0 = 2 + j * per_w
            if m not in p.months:
                for k in range(per_w):
                    sh.put(rr, c0 + k, None)
                continue
            for k, s in enumerate(fuels):
                q = ctx.qty.get((s.name, p.label, m))
                kk = ctx.k.get(s.name)
                sh.fx(rr, c0 + k, f"=N({q})*N({kk})" if q and kk else "", FMT_1)
            sh.fx(rr, c0 + nf, f"=SUM({col(c0)}{rr}:{col(c0 + nf - 1)}{rr})", FMT_1)
            sh.chk(rr, c0 + nf + 1, data.toe_month.get((p.label, m)), FMT_1)
            t, g = addr(rr, c0 + nf), addr(rr, c0 + nf + 1)
            sh.fx(rr, c0 + nf + 2, f'=IF(ISNUMBER({g}),{t}-{g},"")', FMT_1)
    last = first + 11
    tot = last + 1
    share = tot + 1
    chg = tot + 2
    sh.put(tot, 1, "Tổng", bold=True, align="center")
    sh.put(share, 1, "Tỷ trọng", bold=True, align="center")
    sh.put(chg, 1, "So với kỳ trước", bold=True, align="center")
    for j, p in enumerate(periods):
        c0 = 2 + j * per_w
        for k in range(per_w):
            c = c0 + k
            if k == nf + 1:
                vals = [data.toe_month.get((p.label, m)) for m in p.months]
                nums = [v for v in vals if is_num(v)]
                sh.chk(tot, c, sum(nums) if nums else None, FMT_1, bold=True)
            else:
                sh.fx(tot, c, f"=SUM({col(c)}{first}:{col(c)}{last})", FMT_1, bold=True)
            if k < nf:
                sh.fx(share, c, f'=IF({col(c0 + nf)}{tot}>0,{col(c)}{tot}/{col(c0 + nf)}{tot},"")',
                      FMT_PCT2)
            else:
                sh.put(share, c, None)
            sh.put(chg, c, None)
        ctx.toe_tot[p.label] = sheet_ref(sh, tot, c0 + nf)
        if j > 0 and not p.partial:
            pc = col(2 + (j - 1) * per_w + nf)
            tc = col(c0 + nf)
            sh.fx(chg, c0 + nf, f'=IF({pc}{tot}>0,{tc}{tot}/{pc}{tot}-1,"")', FMT_PCT)

    if not any(is_num(v) for v in data.toe_month.values()):
        notes.append("File gốc không có bảng TOE theo tháng; TOE chỉ tính từ hệ số quy đổi.")
    sh.row = chg + 3
    sh.widths(15, *([12] * (per_w * len(periods))))


# ══════════════════════ Chi phí và giá ══════════════════════

def _write_costs(sh: Sheet, data: DlnlData, fuels, ctx: _Ctx):
    sh.title_line("CHI PHÍ VÀ GIÁ NĂNG LƯỢNG, NƯỚC")
    periods = data.periods
    src_cost = {_key(s.name): s for s in data.costs}
    src_price = {_key(s.name): s for s in data.prices}

    sh.caption("Chi phí năng lượng và nước theo kỳ (triệu VNĐ)")
    r = sh.row
    sh.head(r, 1, "TT")
    sh.head(r, 2, "Năng lượng và nước")
    for j, p in enumerate(periods):
        sh.head(r, 3 + j, p.short)
    first = r + 1
    for i, s in enumerate(fuels):
        rr = first + i
        sh.put(rr, 1, i + 1, align="center")
        sh.put(rr, 2, s.name)
        for j, p in enumerate(periods):
            ref = ctx.cost_tot.get((s.name, p.label))
            if ref:
                sh.fx(rr, 3 + j, f"={ref}", FMT_1)
            else:
                src = src_cost.get(_key(s.name))
                sh.inp(rr, 3 + j, src.qty.get((p.label, 0)) if src else None, FMT_1)
    last = first + len(fuels) - 1
    tot = last + 1
    sh.put(tot, 1, None)
    sh.put(tot, 2, "Tổng", bold=True)
    for j, p in enumerate(periods):
        c = col(3 + j)
        sh.fx(tot, 3 + j, f"=SUM({c}{first}:{c}{last})", FMT_1, bold=True)
        ctx.cost_all[p.label] = sheet_ref(sh, tot, 3 + j)
    sh.row = tot + 2

    sh.caption("Cơ cấu chi phí theo kỳ")
    r2 = sh.row
    sh.head(r2, 1, "TT")
    sh.head(r2, 2, "Năng lượng và nước")
    for j, p in enumerate(periods):
        sh.head(r2, 3 + j, p.short)
    for i, s in enumerate(fuels):
        rr = r2 + 1 + i
        sh.put(rr, 1, i + 1, align="center")
        sh.put(rr, 2, s.name)
        for j in range(len(periods)):
            c = col(3 + j)
            sh.fx(rr, 3 + j, f'=IF({c}${tot}>0,{c}{first + i}/{c}${tot},"")', FMT_PCT2)
    sh.row = r2 + len(fuels) + 3

    sh.caption("Giá bình quân theo kỳ = tổng chi phí × 10⁶ / tổng lượng tiêu thụ")
    r3 = sh.row
    sh.head(r3, 1, "TT", rs=2)
    sh.head(r3, 2, "Năng lượng và nước", rs=2)
    sh.head(r3, 3, "Đơn vị", rs=2)
    for j, p in enumerate(periods):
        sh.head(r3, 4 + 2 * j, p.short, cs=2)
        sh.head(r3 + 1, 4 + 2 * j, "Tính lại")
        sh.head(r3 + 1, 5 + 2 * j, "File gốc")
    for i, s in enumerate(fuels):
        rr = r3 + 2 + i
        sh.put(rr, 1, i + 1, align="center")
        sh.put(rr, 2, s.name)
        sp = src_price.get(_key(s.name))
        sh.put(rr, 3, (sp.unit if sp and sp.unit else f"VNĐ/{s.unit}" if s.unit else ""),
               align="center")
        for j, p in enumerate(periods):
            q = ctx.qty_tot.get((s.name, p.label))
            cst = ctx.cost_tot.get((s.name, p.label))
            f = f'=IF(AND(N({q})>0,N({cst})>0),{cst}*10^6/{q},"")' if q and cst else ""
            sh.fx(rr, 4 + 2 * j, f, FMT_INT)
            sh.chk(rr, 5 + 2 * j, sp.qty.get((p.label, 0)) if sp else None, FMT_INT)
    sh.row = r3 + len(fuels) + 4
    sh.widths(6, 28, *([14] * (2 * len(periods) + 1)))


# ══════════════════════ Sản phẩm, nguyên liệu ══════════════════════

def _write_products(sh: Sheet, data: DlnlData, ctx: _Ctx):
    sh.title_line("SẢN LƯỢNG VÀ NGUYÊN LIỆU")
    periods = data.periods
    unit = data.product_unit or (data.products[0].unit if data.products else "")
    if data.product_month:
        sh.caption(f"Tổng sản lượng theo tháng ({unit})" if unit else "Tổng sản lượng theo tháng")
        r = sh.row
        sh.head(r, 1, "Tháng")
        for j, p in enumerate(periods):
            sh.head(r, 2 + j, p.short)
        first = r + 1
        for i, m in enumerate(MONTHS):
            rr = first + i
            sh.put(rr, 1, m, align="center")
            for j, p in enumerate(periods):
                if m in p.months:
                    sh.inp(rr, 2 + j, data.product_month.get((p.label, m)), FMT_INT)
                else:
                    sh.put(rr, 2 + j, None)
        last = first + 11
        tot = last + 1
        sh.put(tot, 1, "Tổng", bold=True, align="center")
        sh.put(tot + 1, 1, "So với kỳ trước", bold=True, align="center")
        for j, p in enumerate(periods):
            c = col(2 + j)
            sh.fx(tot, 2 + j, f"=SUM({c}{first}:{c}{last})", FMT_INT, bold=True)
            ctx.prod_tot[p.label] = sheet_ref(sh, tot, 2 + j)
            if j and not p.partial:
                pc = col(1 + j)
                sh.fx(tot + 1, 2 + j, f'=IF({pc}{tot}>0,{c}{tot}/{pc}{tot}-1,"")', FMT_PCT)
            else:
                sh.put(tot + 1, 2 + j, None)
        _bar_by_month(sh, "Sản lượng theo tháng", first, last, periods, 1,
                      anchor=f"{col(3 + len(periods))}{r}", unit=unit)
        sh.row = tot + 4

    for items, cap, lab in ((data.materials, "Tiêu thụ nguyên liệu theo kỳ", "Loại nguyên liệu"),
                            (data.products, "Sản lượng theo từng loại sản phẩm", "Loại sản phẩm")):
        if not items:
            continue
        sh.caption(cap)
        r = sh.row
        for i, h in enumerate(["TT", lab, "Đơn vị"], 1):
            sh.head(r, i, h)
        for j, p in enumerate(periods):
            sh.head(r, 4 + j, p.short)
        first = r + 1
        for i, s in enumerate(items):
            rr = first + i
            sh.put(rr, 1, i + 1, align="center")
            sh.put(rr, 2, s.name)
            sh.put(rr, 3, s.unit if not is_num(s.unit) else "", align="center")
            for j, p in enumerate(periods):
                sh.inp(rr, 4 + j, s.qty.get((p.label, 0)), FMT_INT)
        last = first + len(items) - 1
        sh.put(last + 1, 1, None)
        sh.put(last + 1, 2, "Tổng", bold=True)
        sh.put(last + 1, 3, None)
        for j in range(len(periods)):
            c = col(4 + j)
            sh.fx(last + 1, 4 + j, f"=SUM({c}{first}:{c}{last})", FMT_INT, bold=True)
        sh.row = last + 4
    sh.widths(15, 36, 10, *([14] * len(periods)))


# ══════════════════════ Suất tiêu hao ══════════════════════

def _rate_scale(blk) -> float:
    """Hệ số nhân giữa suất tiêu hao trong file gốc và tỷ số năng lượng / sản lượng."""
    ratios = []
    for key, rate in blk.rate.items():
        e, q = blk.energy.get(key), blk.product.get(key)
        if is_num(rate) and is_num(e) and is_num(q) and q and e and rate:
            ratios.append(rate / (e / q))
    if not ratios:
        return 1.0
    k = statistics.median(ratios)
    return float(10 ** round(math.log10(k))) if k > 0 else 1.0


def _avg_mode(blk, data: DlnlData, scale: float) -> str:
    """Suất tiêu hao trung bình của file gốc là trung bình tháng hay tổng/tổng."""
    hits = {"avg": 0, "ratio": 0}
    for p in data.periods:
        ref = blk.avg.get(p.label)
        if not is_num(ref):
            continue
        rates = [v for m in p.months if is_num(v := blk.rate.get((p.label, m)))]
        es = [v for m in p.months if is_num(v := blk.energy.get((p.label, m)))]
        qs = [v for m in p.months if is_num(v := blk.product.get((p.label, m)))]
        if rates and close_enough(sum(rates) / len(rates), ref, 0.002):
            hits["avg"] += 1
        if es and qs and sum(qs) and close_enough(sum(es) / sum(qs) * scale, ref, 0.002):
            hits["ratio"] += 1
    return "ratio" if hits["ratio"] > hits["avg"] else "avg"


def _write_sec(sh: Sheet, data: DlnlData, notes: list[str]):
    sh.title_line("SUẤT TIÊU HAO NĂNG LƯỢNG")
    periods = data.periods
    unit_p = data.product_unit or "sản phẩm"
    max_cols = 1
    for blk in data.sec:
        scale = _rate_scale(blk)
        mode = _avg_mode(blk, data, scale)
        runit = clean_unit(blk.rate_unit)
        d = max(3, auto_decimals(list(blk.rate.values()) + list(blk.avg.values())))
        fmt_rate = "#,##0." + "0" * d
        sh.caption(f"Suất tiêu hao {blk.fuel}" + (f" ({runit})" if runit else ""))
        sh.note(f"Suất tiêu hao = năng lượng / sản lượng"
                + (f" × {scale:,.0f}".replace(",", ".") if scale != 1 else "")
                + ". Trung bình kỳ: "
                + ("tổng năng lượng / tổng sản lượng." if mode == "ratio"
                   else "trung bình cộng các tháng."))
        r = sh.row
        sh.head(r, 1, "Tháng", rs=2)
        for j, p in enumerate(periods):
            c0 = 2 + j * 3
            sh.head(r, c0, p.short, cs=3)
            sh.head(r + 1, c0, f"{blk.fuel}\n({blk.energy_unit})" if blk.energy_unit else blk.fuel)
            sh.head(r + 1, c0 + 1, unit_p)
            sh.head(r + 1, c0 + 2, f"Suất TH\n({runit})" if runit else "Suất TH")
        sh.ws.row_dimensions[r + 1].height = 30
        first = r + 2
        for i, m in enumerate(MONTHS):
            rr = first + i
            sh.put(rr, 1, m, align="center")
            for j, p in enumerate(periods):
                c0 = 2 + j * 3
                if m not in p.months:
                    for k in range(3):
                        sh.put(rr, c0 + k, None)
                    continue
                sh.inp(rr, c0, blk.energy.get((p.label, m)), FMT_INT)
                sh.inp(rr, c0 + 1, blk.product.get((p.label, m)), FMT_INT)
                e, q = addr(rr, c0), addr(rr, c0 + 1)
                mul = f"*{scale:g}" if scale != 1 else ""
                sh.fx(rr, c0 + 2, f'=IF(AND(N({e})>0,N({q})>0),{e}/{q}{mul},"")', fmt_rate)
        last = first + 11
        avg = last + 1
        src = avg + 1
        chg = avg + 2
        sh.put(avg, 1, "Trung bình", bold=True, align="center")
        sh.put(src, 1, "File gốc", bold=True, align="center")
        sh.put(chg, 1, "So với kỳ trước", bold=True, align="center")
        for j, p in enumerate(periods):
            c0 = 2 + j * 3
            ec, qc, rc = col(c0), col(c0 + 1), col(c0 + 2)
            rng = lambda c: f"{c}{first}:{c}{last}"  # noqa: E731
            sh.fx(avg, c0, f'=IFERROR(AVERAGE({rng(ec)}),"")', FMT_INT, bold=True)
            sh.fx(avg, c0 + 1, f'=IFERROR(AVERAGE({rng(qc)}),"")', FMT_INT, bold=True)
            if mode == "ratio":
                mul = f"*{scale:g}" if scale != 1 else ""
                f = (f'=IF(SUMPRODUCT(--ISNUMBER({rng(rc)}),{rng(qc)})>0,'
                     f'SUMPRODUCT(--ISNUMBER({rng(rc)}),{rng(ec)})/'
                     f'SUMPRODUCT(--ISNUMBER({rng(rc)}),{rng(qc)}){mul},"")')
            else:
                f = f'=IFERROR(AVERAGE({rng(rc)}),"")'
            sh.fx(avg, c0 + 2, f, fmt_rate, bold=True)
            sh.put(src, c0, None)
            sh.put(src, c0 + 1, None)
            sh.chk(src, c0 + 2, blk.avg.get(p.label), fmt_rate)
            sh.put(chg, c0, None)
            sh.put(chg, c0 + 1, None)
            if j:
                pc = col(c0 - 1)
                sh.fx(chg, c0 + 2, f'=IF(AND(N({pc}{avg})>0,N({rc}{avg})>0),{rc}{avg}/{pc}{avg}-1,"")', FMT_PCT)
            else:
                sh.put(chg, c0 + 2, None)
        max_cols = max(max_cols, 1 + 3 * len(periods))
        sh.row = chg + 3
    sh.widths(15, *([13, 13, 12] * len(periods)))


# ══════════════════════ Đường cơ sở ══════════════════════

def _fmt_by_scale(values) -> str:
    """FMT_INT nếu giá trị tuyệt đối lớn nhất (trong các số) ≥ 1000, ngược lại FMT_3."""
    nums = [abs(v) for v in values if is_num(v)]
    return FMT_INT if nums and max(nums) >= 1000 else FMT_3


def _write_baseline(sh: Sheet, data: DlnlData, regs):
    sh.title_line("ĐƯỜNG CƠ SỞ NĂNG LƯỢNG")
    sh.note("Hồi quy tuyến tính y = a·x + c theo bình phương nhỏ nhất (SLOPE, INTERCEPT, RSQ), "
            "chỉ lấy các tháng có đủ cả sản lượng và năng lượng. "
            "Khi R² < 0,6 công cụ tự loại dần các điểm lệch nhiều nhất (tối đa 50% số điểm, "
            "giữ tối thiểu 3 điểm): ô năng lượng của các điểm đó được để trống và liệt kê "
            "ở bảng cuối sheet. Muốn loại thêm một tháng, xoá giá trị năng lượng của tháng đó.")
    sh.gap()
    names = list(data.baseline_cols.values())
    x_name = names[0]
    ys = [rg.name for rg in regs]
    rows = data.baseline_rows

    # bảng kết quả đặt trước để dễ xem
    sh.caption("Phương trình đường cơ sở")
    rr0 = sh.row
    for i, h in enumerate(["TT", "Loại năng lượng", "Số điểm (n)", "Hệ số góc (a)",
                           "Hệ số tự do (c)", "R²", "Phương trình",
                           "a (công cụ)", "c (công cụ)", "R² (công cụ)"], 1):
        sh.head(rr0, i, h)
    data_hdr = rr0 + len(regs) + 4
    first = data_hdr + 1
    last = first + len(rows) - 1
    x_col = 3
    for i, rg in enumerate(regs):
        rr = rr0 + 1 + i
        yc = col(4 + i)
        xr = f"${col(x_col)}${first}:${col(x_col)}${last}"
        yr = f"${yc}${first}:${yc}${last}"
        sh.put(rr, 1, i + 1, align="center")
        sh.put(rr, 2, rg.name)
        sh.fx(rr, 3, f"=SUMPRODUCT(--ISNUMBER({xr}),--ISNUMBER({yr}))", FMT_INT)
        a_fmt = FMT_4 if abs(rg.a or 0) >= 0.01 else "0.0000000"
        sh.fx(rr, 4, f'=IFERROR(SLOPE({yr},{xr}),"")', a_fmt)
        sh.fx(rr, 5, f'=IFERROR(INTERCEPT({yr},{xr}),"")', FMT_3)
        sh.fx(rr, 6, f'=IFERROR(RSQ({yr},{xr}),"")', FMT_4)
        # FIXED dùng dấu thập phân theo máy người dùng, TEXT thì phụ thuộc chuỗi định dạng
        a_dec = 4 if abs(rg.a or 0) >= 0.01 else 7
        c_dec = 0 if abs(rg.c or 0) >= 1000 else 3
        sh.fx(rr, 7, f'=IFERROR("y = "&FIXED(D{rr},{a_dec})&"x "&IF(E{rr}<0,"- ","+ ")'
                     f'&FIXED(ABS(E{rr}),{c_dec}),"")', align="left")
        sh.chk(rr, 8, rg.a, a_fmt)
        sh.chk(rr, 9, rg.c, FMT_3)
        sh.chk(rr, 10, rg.r2, FMT_4)

    sh.row = data_hdr - 1
    sh.caption("Dữ liệu dựng đường cơ sở")
    sh.head(data_hdr, 1, "Kỳ")
    sh.head(data_hdr, 2, "Tháng")
    sh.head(data_hdr, x_col, x_name)
    for i, y in enumerate(ys):
        sh.head(data_hdr, 4 + i, y)
    sh.ws.row_dimensions[data_hdr].height = 30
    exc_idx = [{e.get("index") for e in rg.excluded} for rg in regs]
    for k, row in enumerate(rows):
        rr = first + k
        sh.put(rr, 1, row.get("period") or "", align="center")
        sh.put(rr, 2, row.get("month"), align="center")
        sh.inp(rr, x_col, row.get(x_name), FMT_INT)
        for i, y in enumerate(ys):
            if k in exc_idx[i]:
                sh.put(rr, 4 + i, None, fmt=FMT_INT, fill=FILL_INPUT)
            else:
                sh.inp(rr, 4 + i, row.get(y), FMT_INT)

    # đồ thị phân tán có đường xu thế
    for i, rg in enumerate(regs):
        ch = ScatterChart()
        ch.title = f"Đường cơ sở {rg.name}"
        ch.style = 13
        ch.x_axis.title = x_name
        ch.y_axis.title = rg.name
        ch.height, ch.width = 8, 14
        xref = Reference(sh.ws, min_col=x_col, min_row=first, max_row=last)
        yref = Reference(sh.ws, min_col=4 + i, min_row=first, max_row=last)
        s = XSeries(yref, xref, title=rg.name)
        s.marker.symbol = "circle"
        s.graphicalProperties.line.noFill = True
        s.trendline = Trendline(trendlineType="linear", dispEq=True, dispRSqr=True)
        ch.series.append(s)
        sh.ws.add_chart(ch, f"{col(6 + len(ys))}{data_hdr + i * 17}")
    sh.row = last + 2
    if any(rg.excluded for rg in regs):
        sh.caption("Các điểm đã loại khỏi đường cơ sở")
        hr = sh.row
        for i, h in enumerate(["Loại năng lượng", "Kỳ", "Tháng", "Sản lượng", "Giá trị gốc",
                               "Phần dư"], 1):
            sh.head(hr, i, h)
        rr = hr + 1
        for rg in regs:
            x_fmt = _fmt_by_scale(rg.xs)
            y_fmt = _fmt_by_scale(rg.ys)
            for e in rg.excluded:
                sh.put(rr, 1, rg.name)
                sh.put(rr, 2, e.get("period") or "", align="center")
                sh.put(rr, 3, e.get("month"), align="center")
                sh.chk(rr, 4, e.get("x"), x_fmt)
                sh.chk(rr, 5, e.get("y"), y_fmt)
                sh.chk(rr, 6, e.get("residual"), y_fmt)
                rr += 1
        sh.row = rr + 1
    sh.widths(14, 8, 16, *([16] * max(len(ys), 7)))
    sh.ws.column_dimensions["G"].width = max(sh.ws.column_dimensions["G"].width or 0, 30)


# ══════════════════════ Tổng quan ══════════════════════

def _write_overview(sh: Sheet, data: DlnlData, ctx: _Ctx, notes: list[str]):
    sh.title_line("FILE TÍNH TOÁN - DỮ LIỆU NĂNG LƯỢNG", 16)
    info = [("Đơn vị", data.company or "-"),
            ("File dữ liệu gốc", os.path.basename(data.source_file or "") or "-"),
            ("Các kỳ số liệu", ", ".join(p.short for p in data.periods) or "-"),
            ("Kỳ cơ sở", data.base_period.short if data.base_period else "-"),
            ("Ngày lập", datetime.now().strftime("%d/%m/%Y %H:%M"))]
    for k, v in info:
        sh.put(sh.row, 1, k, bold=True)
        sh.put(sh.row, 2, v)
        sh.row += 1
    sh.gap()
    sh.legend()

    periods = data.periods
    sh.caption("Tổng hợp theo kỳ")
    r = sh.row
    sh.head(r, 1, "Chỉ tiêu")
    sh.head(r, 2, "Đơn vị")
    for j, p in enumerate(periods):
        sh.head(r, 3 + j, p.short)
    lines = [("Tổng điện năng tiêu thụ", "kWh", ctx.elec_tot, FMT_INT),
             ("Tổng năng lượng quy đổi", "TOE", ctx.toe_tot, FMT_1),
             ("Tổng chi phí năng lượng và nước", "triệu VNĐ", ctx.cost_all, FMT_1),
             ("Tổng sản lượng", data.product_unit or "", ctx.prod_tot, FMT_INT)]
    rr = r + 1
    rows_written = {}
    for label, unit, refs, fmt in lines:
        if not refs:
            continue
        sh.put(rr, 1, label)
        sh.put(rr, 2, unit, align="center")
        for j, p in enumerate(periods):
            ref = refs.get(p.label)
            sh.fx(rr, 3 + j, f"={ref}" if ref else "", fmt)
        rows_written[label] = rr
        rr += 1
    if "Tổng năng lượng quy đổi" in rows_written and "Tổng sản lượng" in rows_written:
        t, q = rows_written["Tổng năng lượng quy đổi"], rows_written["Tổng sản lượng"]
        sh.put(rr, 1, "Suất tiêu hao năng lượng quy đổi")
        sh.put(rr, 2, f"TOE/{data.product_unit}" if data.product_unit else "TOE/đv", align="center")
        for j in range(len(periods)):
            c = col(3 + j)
            sh.fx(rr, 3 + j, f'=IF(N({c}{q})>0,{c}{t}/{c}{q},"")', "0.000000")
        rr += 1
    sh.row = rr + 1
    sh.note("Nhãn kỳ dở dang chỉ cộng các tháng đã có số liệu, không so sánh trực tiếp với kỳ đủ năm.")
    sh.gap()

    warns = list(data.warnings) + notes
    if warns:
        sh.caption("Cảnh báo khi đọc dữ liệu")
        for w in warns:
            sh.put(sh.row, 1, "•", border=False, align="right")
            c = sh.ws.cell(row=sh.row, column=2, value=w)
            c.font = Font(name=FONT_NAME, size=10, color="C00000")
            sh.row += 1
    sh.widths(36, 14, *([16] * max(4, len(periods))))
