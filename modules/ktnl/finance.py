# -*- coding: utf-8 -*-
"""
Phân tích kinh tế đầu tư giải pháp tiết kiệm năng lượng.

Quy ước tính toán lấy đúng theo bảng tính Excel đang dùng:
- Chi phí vận hành, bảo dưỡng năm đầu bằng 2% vốn đầu tư, tăng 10% mỗi năm.
- Tiết kiệm chi phí năng lượng tăng bình quân 5% mỗi năm theo giá năng lượng.
- Hệ số chiết khấu 10%/năm, vòng đời tính toán 6 năm.
- Thời gian hoàn vốn giản đơn không trừ chi phí vận hành.
- Thời gian hoàn vốn chiết khấu nội suy tuyến tính trên dòng NPV cộng dồn.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from modules.ktnl.vnnum import is_num

OM_RATE = 0.02            # chi phí vận hành năm đầu, theo tỷ lệ vốn đầu tư
OM_GROWTH = 0.10          # mức tăng chi phí vận hành mỗi năm
PRICE_ESCALATION = 0.05   # mức tăng giá năng lượng mỗi năm
DISCOUNT = 0.10           # hệ số chiết khấu
LIFETIME = 6              # vòng đời tính toán, năm


@dataclass
class FinanceResult:
    """Kết quả phân tích kinh tế của một giải pháp."""
    invest: float = 0.0
    saving_year1: float = 0.0
    om_year1: float = 0.0
    lifetime: int = LIFETIME
    discount: float = DISCOUNT
    npv: float | None = None
    irr: float | None = None
    bc: float | None = None
    simple_payback_months: float | None = None
    discounted_payback_months: float | None = None
    cashflows: list[float] = field(default_factory=list)
    pv_benefit: float = 0.0
    pv_cost: float = 0.0


def cashflows(invest: float, saving_year1: float, *, om_year1: float | None = None,
              lifetime: int = LIFETIME, om_growth: float = OM_GROWTH,
              escalation: float = PRICE_ESCALATION) -> tuple[list[float], list[float], list[float]]:
    """
    Dựng dòng tiền theo từng năm.

    Returns:
        tuple: (dòng tiền ròng, dòng chi phí vận hành, dòng tiết kiệm);
        phần tử đầu tiên ứng với năm 0 (chỉ có vốn đầu tư).
    """
    om1 = invest * OM_RATE if om_year1 is None else om_year1
    net = [-float(invest)]
    oms = [0.0]
    savings = [0.0]
    for i in range(1, lifetime + 1):
        om = om1 * ((1 + om_growth) ** (i - 1))
        sv = saving_year1 * ((1 + escalation) ** (i - 1))
        oms.append(om)
        savings.append(sv)
        net.append(sv - om)
    return net, oms, savings


def npv(flows: list[float], rate: float = DISCOUNT) -> float:
    """Giá trị hiện tại thuần của một dòng tiền, phần tử đầu ở năm 0."""
    return float(sum(cf / ((1 + rate) ** i) for i, cf in enumerate(flows)))


def irr(flows: list[float], lo: float = -0.95, hi: float = 100.0, tol: float = 1e-7) -> float | None:
    """
    Suất hoàn vốn nội tại, tìm bằng phương pháp chia đôi.

    Trả về None nếu dòng tiền không đổi dấu trong khoảng tìm kiếm.
    """
    f_lo, f_hi = npv(flows, lo), npv(flows, hi)
    if not (is_num(f_lo) and is_num(f_hi)) or f_lo * f_hi > 0:
        return None
    for _ in range(300):
        mid = (lo + hi) / 2
        f_mid = npv(flows, mid)
        if abs(f_mid) < tol:
            return mid
        if f_lo * f_mid <= 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def simple_payback_months(invest: float, saving_year1: float) -> float | None:
    """Thời gian hoàn vốn giản đơn, tính bằng tháng; không trừ chi phí vận hành."""
    if not is_num(saving_year1) or saving_year1 <= 0:
        return None
    return float(invest) / float(saving_year1) * 12.0


def discounted_payback_months(flows: list[float], rate: float = DISCOUNT) -> float | None:
    """
    Thời gian hoàn vốn có chiết khấu, nội suy tuyến tính trên NPV cộng dồn.

    Trả về None nếu trong vòng đời tính toán dòng NPV cộng dồn chưa dương.
    """
    cum = 0.0
    prev = 0.0
    for i, cf in enumerate(flows):
        disc = cf / ((1 + rate) ** i)
        prev = cum
        cum += disc
        if i > 0 and prev < 0 <= cum and disc != 0:
            years = (i - 1) + (-prev / disc)
            return years * 12.0
    return None


def analyse(invest: float, saving_year1: float, *, om_year1: float | None = None,
            lifetime: int = LIFETIME, discount: float = DISCOUNT) -> FinanceResult:
    """
    Tính đầy đủ các chỉ tiêu kinh tế của một giải pháp.

    Args:
        invest: Tổng vốn đầu tư, triệu VNĐ.
        saving_year1: Tiết kiệm chi phí năm đầu, triệu VNĐ/năm.
        om_year1: Chi phí vận hành năm đầu; để None thì lấy 2% vốn đầu tư.
        lifetime: Vòng đời tính toán, năm.
        discount: Hệ số chiết khấu.

    Returns:
        FinanceResult: NPV, IRR, B/C và hai loại thời gian hoàn vốn.
    """
    r = FinanceResult(invest=float(invest or 0), saving_year1=float(saving_year1 or 0),
                      lifetime=lifetime, discount=discount)
    r.om_year1 = r.invest * OM_RATE if om_year1 is None else float(om_year1)
    net, oms, savings = cashflows(r.invest, r.saving_year1, om_year1=r.om_year1,
                                  lifetime=lifetime)
    r.cashflows = net
    r.npv = npv(net, discount)
    r.irr = irr(net)
    r.simple_payback_months = simple_payback_months(r.invest, r.saving_year1)
    r.discounted_payback_months = discounted_payback_months(net, discount)
    r.pv_benefit = float(sum(sv / ((1 + discount) ** i) for i, sv in enumerate(savings)))
    r.pv_cost = r.invest + float(sum(om / ((1 + discount) ** i) for i, om in enumerate(oms)))
    r.bc = (r.pv_benefit / r.pv_cost) if r.pv_cost else None
    return r


def payback_text(months: float | None) -> str:
    """Đổi thời gian hoàn vốn sang chuỗi hiển thị: dưới 36 tháng ghi tháng, trên ghi năm."""
    from modules.ktnl.vnnum import vn_num
    if not is_num(months):
        return "-"
    if months >= 36:
        return f"{vn_num(months / 12.0, 1)} năm"
    return f"{vn_num(months, 1)} tháng"
