# -*- coding: utf-8 -*-
"""
Tính toán trên dữ liệu năng lượng: đường cơ sở, tỷ trọng, tổng hợp theo kỳ.

Module này không import python-docx: mọi kết quả trả về là số và chuỗi thuần,
để phần sinh Word chỉ còn việc trình bày.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from modules.ktnl.loader_dlnl import TIERS, DlnlData, Period
from modules.ktnl.vnnum import is_num, pct_change, vn_num


@dataclass
class Regression:
    """Kết quả hồi quy tuyến tính của một dạng năng lượng theo sản lượng."""
    name: str
    n: int = 0
    a: float | None = None       # hệ số góc
    c: float | None = None       # hệ số tự do
    r2: float | None = None
    xs: list[float] = field(default_factory=list)
    ys: list[float] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Hồi quy có đủ điểm để dùng được."""
        return self.n >= 3 and self.a is not None

    def equation(self, a_dec: int = 4, c_dec: int | None = None) -> str:
        """
        Chuỗi phương trình dạng 'y = 1,8876x + 438809'.

        Số chữ số của hệ số tự do tự chọn theo độ lớn, để hệ số nhỏ như 69,168
        không bị làm tròn mất ý nghĩa.
        """
        if not self.ok:
            return "-"
        c = self.c or 0.0
        if c_dec is None:
            c_dec = 0 if abs(c) >= 1000 else (3 if abs(c) < 100 else 1)
        sign = "+" if c >= 0 else "-"
        return f"y = {vn_num(self.a, a_dec)}x {sign} {vn_num(abs(c), c_dec)}"

    def quality(self) -> str:
        """Diễn giải mức độ đại diện của đường cơ sở theo R²."""
        if not self.ok or self.r2 is None:
            return "chưa đủ dữ liệu để đánh giá"
        if self.r2 >= 0.8:
            return "quan hệ chặt, đường cơ sở đại diện tốt cho hoạt động sản xuất"
        if self.r2 >= 0.5:
            return ("quan hệ ở mức trung bình, đường cơ sở phản ánh được xu thế chung "
                    "nhưng còn chịu ảnh hưởng của các yếu tố khác ngoài sản lượng")
        return ("quan hệ lỏng, sản lượng chưa giải thích được phần lớn biến động "
                "tiêu thụ năng lượng")


def regress(xs, ys, name: str = "") -> Regression:
    """
    Hồi quy tuyến tính bình phương nhỏ nhất y = a.x + c.

    Chỉ lấy các cặp mà cả hai giá trị đều là số, giống cách Excel vẽ đường
    xu thế trên đồ thị phân tán.
    """
    pts = [(float(x), float(y)) for x, y in zip(xs, ys) if is_num(x) and is_num(y)]
    r = Regression(name=name, n=len(pts))
    if len(pts) < 2:
        return r
    x = np.array([p[0] for p in pts], dtype=float)
    y = np.array([p[1] for p in pts], dtype=float)
    r.xs, r.ys = x.tolist(), y.tolist()
    if np.allclose(x, x[0]):
        return r
    a, c = np.polyfit(x, y, 1)
    yh = a * x + c
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r.a, r.c = float(a), float(c)
    r.r2 = float(1 - ((y - yh) ** 2).sum() / ss_tot) if ss_tot > 0 else None
    return r


def baselines(data: DlnlData, columns: list[str] | None = None) -> list[Regression]:
    """
    Tính đường cơ sở cho từng dạng năng lượng trong sheet 10-Baseline.

    Cột sản lượng là cột đầu tiên của bảng; các cột còn lại là các dạng năng
    lượng. Dạng nào không có đủ số liệu sẽ bị bỏ qua.
    """
    if not data.baseline_rows:
        return []
    names = list(data.baseline_cols.values())
    if not names:
        return []
    x_name = names[0]
    out = []
    for name in (columns or names[1:]):
        if name not in names:
            continue
        xs = [r.get(x_name) for r in data.baseline_rows]
        ys = [r.get(name) for r in data.baseline_rows]
        if not any(is_num(v) and v != 0 for v in ys):
            continue
        out.append(regress(xs, ys, name))
    return [r for r in out if r.ok]


@dataclass
class PeriodStat:
    """Số tổng hợp của một kỳ."""
    period: Period
    energy_toe: float | None = None
    elec_kwh: float | None = None
    elec_cost: float | None = None
    total_cost: float | None = None
    product: float | None = None
    tier_share: dict = field(default_factory=dict)      # tier -> % tiêu thụ
    tier_cost_share: dict = field(default_factory=dict)  # tier -> % chi phí
    peak_month: int | None = None
    peak_value: float | None = None
    low_month: int | None = None
    low_value: float | None = None


def period_stats(data: DlnlData) -> dict[str, PeriodStat]:
    """Tính các số tổng hợp cho mọi kỳ trong dữ liệu."""
    out: dict[str, PeriodStat] = {}
    elec = data.fuel("Điện")
    for p in data.periods:
        st = PeriodStat(period=p)
        toe = [v for m in p.months if is_num(v := data.toe_month.get((p.label, m)))]
        st.energy_toe = float(sum(toe)) if toe else None
        if elec is not None:
            st.elec_kwh = elec.year_sum(p)
            st.elec_cost = elec.year_sum(p, "cost")
            monthly = [(m, data_v) for m in p.months
                       if is_num(data_v := elec.qty.get((p.label, m)))]
            if monthly:
                st.peak_month, st.peak_value = max(monthly, key=lambda kv: kv[1])
                st.low_month, st.low_value = min(monthly, key=lambda kv: kv[1])
        costs = [v for s in data.costs if is_num(v := s.qty.get((p.label, 0)))]
        st.total_cost = float(sum(costs)) if costs else None
        prod = [v for m in p.months if is_num(v := data.product_month.get((p.label, m)))]
        st.product = float(sum(prod)) if prod else None

        tier_tot = {}
        tier_cost = {}
        for t in TIERS:
            vals = [v for m in p.months if is_num(v := data.elec_tiers.get((p.label, m, t)))]
            cvals = [v for m in p.months if is_num(v := data.elec_tier_cost.get((p.label, m, t)))]
            tier_tot[t] = float(sum(vals)) if vals else None
            tier_cost[t] = float(sum(cvals)) if cvals else None
        s_q = sum(v for v in tier_tot.values() if is_num(v))
        s_c = sum(v for v in tier_cost.values() if is_num(v))
        for t in TIERS:
            st.tier_share[t] = (tier_tot[t] / s_q * 100.0) if (s_q and is_num(tier_tot[t])) else None
            st.tier_cost_share[t] = (tier_cost[t] / s_c * 100.0) if (s_c and is_num(tier_cost[t])) else None
        out[p.label] = st
    return out


def yoy(data: DlnlData, stats: dict[str, PeriodStat], attr: str) -> dict[str, float | None]:
    """Tính phần trăm thay đổi so với kỳ trước cho một chỉ tiêu."""
    out: dict[str, float | None] = {}
    prev: PeriodStat | None = None
    for p in data.periods:
        st = stats[p.label]
        cur = getattr(st, attr)
        if prev is not None and not p.partial and not prev.period.partial:
            out[p.label] = pct_change(cur, getattr(prev, attr))
        else:
            out[p.label] = None
        prev = st
    return out


def comparable_pct(data: DlnlData, series_qty: dict, p_now: Period, p_prev: Period):
    """
    So sánh hai kỳ chỉ trên các tháng mà cả hai kỳ đều có số liệu.

    Dùng cho kỳ dở dang: so 8 tháng đầu năm nay với 8 tháng đầu năm trước.
    """
    months = [m for m in p_now.months if m in p_prev.months]
    a = [v for m in months if is_num(v := series_qty.get((p_now.label, m)))]
    b = [v for m in months if is_num(v := series_qty.get((p_prev.label, m)))]
    if len(a) != len(months) or len(b) != len(months) or not months:
        return None, months
    return pct_change(sum(a), sum(b)), months


def toe_share(data: DlnlData, p: Period) -> list[tuple[str, float | None, float | None]]:
    """Tỷ trọng TOE theo từng dạng năng lượng trong một kỳ."""
    rows = []
    tot = 0.0
    for s in data.toe_split:
        v = s.qty.get((p.label, 0))
        if is_num(v):
            tot += v
    for s in data.toe_split:
        v = s.qty.get((p.label, 0))
        pct = (v / tot * 100.0) if (is_num(v) and tot) else None
        rows.append((s.name, v if is_num(v) else None, pct))
    return rows
