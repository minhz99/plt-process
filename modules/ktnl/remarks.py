# -*- coding: utf-8 -*-
"""
Mẫu câu nhận xét cho phần Dữ liệu năng lượng.

Mỗi nhóm có nhiều biến thể; biến thể được chọn theo hàm băm của nội dung nên
cùng một bộ số liệu luôn cho ra cùng một câu, tránh lặp từ giữa các mục.
"""
from __future__ import annotations

import hashlib
import re

from modules.ktnl.vnnum import is_num, lc, vn_num, vn_pct

MONTH_NAME = {m: f"tháng {m}" for m in range(1, 13)}


def pick(options: list[str], seed: str) -> str:
    """Chọn một biến thể theo hàm băm của chuỗi seed."""
    if not options:
        return ""
    h = int(hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8], 16)
    return options[h % len(options)]


def trend_sentence(subject: str, unit: str, label_now: str, val_now, label_prev: str,
                   val_prev, pct, *, decimals: int = 0) -> str:
    """Câu so sánh một chỉ tiêu giữa hai kỳ."""
    v = vn_num(val_now, decimals)
    if not is_num(pct):
        return f"{subject} {label_now} là {v} {unit}."
    word = "tăng" if pct > 0 else ("giảm" if pct < 0 else "gần như không đổi")
    if abs(pct) < 1:
        tpl = [
            f"{subject} {label_now} đạt {v} {unit}, gần như không đổi so với {label_prev}.",
            f"{subject} {label_now} là {v} {unit}, tương đương mức của {label_prev}.",
        ]
    else:
        tpl = [
            f"{subject} {label_now} đạt {v} {unit}, {word} {vn_pct(abs(pct), 1)} so với {label_prev}.",
            f"So với {label_prev}, {lc(subject)} {label_now} {word} {vn_pct(abs(pct), 1)}, đạt {v} {unit}.",
            f"{subject} {label_now} là {v} {unit}, {word} {vn_pct(abs(pct), 1)} so với cùng chỉ tiêu của {label_prev}.",
        ]
    return pick(tpl, subject + label_now + str(val_now))


def peak_sentence(subject: str, unit: str, peak_month: int, peak_value,
                  low_month: int | None = None, low_value=None, *, decimals: int = 0) -> str:
    """Câu nêu tháng cao nhất (và thấp nhất nếu có) của một chỉ tiêu."""
    if not is_num(peak_value):
        return ""
    base = (f"Mức tiêu thụ cao nhất rơi vào {MONTH_NAME[peak_month]} với "
            f"{vn_num(peak_value, decimals)} {unit}")
    if low_month and is_num(low_value):
        return base + f", thấp nhất là {MONTH_NAME[low_month]} với {vn_num(low_value, decimals)} {unit}."
    return base + "."


def tier_sentence(shares: dict, cost_shares: dict) -> str:
    """Câu mô tả cơ cấu tiêu thụ và chi phí điện theo ba khung giờ."""
    bt, cd, td = shares.get("bt"), shares.get("cd"), shares.get("td")
    cbt, ccd, ctd = cost_shares.get("bt"), cost_shares.get("cd"), cost_shares.get("td")
    if not all(is_num(v) for v in (bt, cd, td)):
        return ""
    s = (f"Điện năng tiêu thụ tập trung chủ yếu ở khung giờ bình thường với "
         f"{vn_pct(bt, 1)}, tiếp đến là giờ thấp điểm {vn_pct(td, 1)} và giờ cao điểm {vn_pct(cd, 1)}.")
    if all(is_num(v) for v in (cbt, ccd, ctd)):
        s += (f" Tuy chỉ chiếm {vn_pct(cd, 1)} sản lượng, điện giờ cao điểm lại chiếm tới "
              f"{vn_pct(ccd, 1)} tổng chi phí tiền điện, cho thấy dư địa tiết kiệm chi phí "
              f"nếu dịch chuyển được một phần phụ tải ra khỏi khung giờ này.")
    return s


def sec_sentence(fuel: str, rate_unit: str, label_now: str, now, label_prev: str, prev) -> str:
    """Câu nhận xét về suất tiêu hao giữa hai kỳ."""
    if not is_num(now):
        return ""
    if not is_num(prev) or prev == 0:
        return f"Suất tiêu hao {lc(fuel)} {label_now} là {vn_num(now, 3)} {rate_unit}."
    pct = (now - prev) / abs(prev) * 100.0
    word = "tăng" if pct > 0 else "giảm"
    if abs(pct) < 1:
        return (f"Suất tiêu hao {lc(fuel)} {label_now} là {vn_num(now, 3)} {rate_unit}, "
                f"gần như không đổi so với {label_prev}.")
    to_word = "còn" if pct < 0 else "lên"
    return pick([
        (f"Suất tiêu hao {lc(fuel)} {label_now} là {vn_num(now, 3)} {rate_unit}, "
         f"{word} {vn_pct(abs(pct), 1)} so với {label_prev}."),
        (f"So với {label_prev}, suất tiêu hao {lc(fuel)} {label_now} {word} "
         f"{vn_pct(abs(pct), 1)}, {to_word} {vn_num(now, 3)} {rate_unit}."),
    ], fuel + label_now + str(now))


def sec_meaning(improved: bool) -> str:
    """Câu diễn giải ý nghĩa của xu thế suất tiêu hao."""
    if improved:
        return ("Suất tiêu hao giảm cho thấy hiệu quả sử dụng năng lượng trên một đơn vị "
                "sản phẩm đã được cải thiện.")
    return ("Suất tiêu hao tăng cho thấy hiệu quả sử dụng năng lượng trên một đơn vị sản phẩm "
            "chưa được cải thiện, cần rà soát chế độ vận hành và tình trạng thiết bị.")


def cost_structure_sentence(rows: list[tuple[str, float]], total: float | None) -> str:
    """Câu mô tả cơ cấu chi phí năng lượng và nước."""
    items = [(n, v) for n, v in rows if is_num(v) and v > 0]
    if not items or not is_num(total) or not total:
        return ""
    items.sort(key=lambda kv: -kv[1])
    top, top_v = items[0]
    s = (f"Tổng chi phí năng lượng và nước là {vn_num(total, 1)} triệu VNĐ, trong đó "
         f"{lc(top)} chiếm {vn_pct(top_v / total * 100, 1)}")
    if len(items) > 1:
        rest = ", ".join(f"{lc(n)} {vn_pct(v / total * 100, 1)}" for n, v in items[1:4])
        s += f", tiếp theo là {rest}"
    return s + "."


def baseline_sentence(reg, x_unit: str = "sản phẩm") -> str:
    """Câu nhận xét về đường cơ sở năng lượng."""
    if not reg.ok:
        return ""
    return (f"Quan hệ giữa {x_unit} và tiêu thụ {lc(reg.name.split('(')[0].strip())} "
            f"được mô tả bằng phương trình {reg.equation()} với hệ số xác định "
            f"R² = {vn_num(reg.r2, 4)} trên {reg.n} điểm số liệu: {reg.quality()}.")


def baseline_intro() -> str:
    """Đoạn mở đầu mục đường cơ sở."""
    return ("Đường cơ sở năng lượng được xây dựng bằng phương pháp hồi quy tuyến tính giữa "
            "sản lượng sản xuất và lượng năng lượng tiêu thụ theo từng tháng. Phương trình "
            "có dạng y = a.x + c, trong đó y là lượng năng lượng tiêu thụ, x là sản lượng, "
            "a là mức tiêu hao biến đổi theo sản lượng và c là phần tiêu thụ không phụ thuộc "
            "sản lượng. Hệ số xác định R² cho biết mức độ đại diện của đường cơ sở.")


def sec_formula_intro(fuel: str, energy_unit: str, product_unit: str, rate_unit: str) -> str:
    """Câu giới thiệu công thức tính suất tiêu hao."""
    return (f"Suất tiêu hao {lc(fuel)} được tính bằng lượng {lc(fuel)} tiêu thụ "
            f"({energy_unit}) chia cho sản lượng sản xuất trong cùng kỳ ({product_unit}), "
            f"đơn vị {rate_unit}.")


def partial_period_note(label: str, n_months: int) -> str:
    """Ghi chú khi kỳ số liệu chưa đủ 12 tháng."""
    return (f"Số liệu kỳ {label} mới có {n_months} tháng nên chỉ dùng để tham khảo xu thế, "
            f"việc so sánh với các năm trước được thực hiện trên cùng số tháng tương ứng.")


# ══════════════════════ Diễn đạt theo báo cáo mẫu ══════════════════════
# Các báo cáo mẫu gộp nhận xét thành một đoạn "Nhận xét:" liền mạch, dùng các
# cụm như "giai đoạn 2023 - 08/2026", "8 tháng đầu năm 2026". Các hàm dưới đây
# dựng đoạn văn đó từ số liệu; mỗi câu chỉ viết khi số liệu đủ để khẳng định.

def when(p) -> str:
    """Cụm chỉ kỳ dùng giữa câu: 'năm 2025' hoặc '8 tháng đầu năm 2026'."""
    if getattr(p, "partial", False):
        start = getattr(p, "start", 1)
        if start == 1:
            return f"{p.n_months} tháng đầu năm {p.year}"
        if p.n_months == 1:
            return f"tháng {start} năm {p.year}"
        return f"từ tháng {start} đến tháng {start + p.n_months - 1} năm {p.year}"
    return f"năm {p.year}"


def within(p) -> str:
    """'trong năm 2025' hoặc 'từ tháng 3 đến tháng 8 năm 2026' (không kèm 'trong')."""
    w = when(p)
    return w if w.startswith("từ ") else f"trong {w}"


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def span(periods) -> str:
    """Cụm chỉ giai đoạn của toàn bộ số liệu, ví dụ '2023 - 08/2026'."""
    if not periods:
        return ""
    a, b = periods[0], periods[-1]
    end = f"{getattr(b, 'last_month', b.n_months):02d}/{b.year}" if b.partial else str(b.year)
    start = getattr(a, "start", 1)
    begin = f"{start:02d}/{a.year}" if a.partial and start > 1 else str(a.year)
    return str(a.year) if (a is b and not b.partial) else f"{begin} - {end}"


def stage(periods) -> str:
    """'giai đoạn 2023 - 08/2026' hoặc 'năm 2025' khi chỉ có một kỳ."""
    sp = span(periods)
    return f"giai đoạn {sp}" if " - " in sp else f"năm {sp}"


def _sum(vals):
    nums = [v for v in vals if is_num(v)]
    return float(sum(nums)) if nums else None


def _pct(a, b):
    if not (is_num(a) and is_num(b)) or not b:
        return None
    return (a - b) / abs(b) * 100.0


def _move(pct, *, small: float = 1.0) -> str:
    """Từ chỉ mức thay đổi theo phần trăm."""
    if not is_num(pct):
        return ""
    if abs(pct) < small:
        return "gần như không đổi"
    word = "tăng" if pct > 0 else "giảm"
    if abs(pct) >= 20:
        return f"{word} mạnh {vn_pct(abs(pct), 1)}"
    if abs(pct) >= 5:
        return f"{word} {vn_pct(abs(pct), 1)}"
    return f"{word} nhẹ {vn_pct(abs(pct), 1)}"


def _from_first(items: list, value) -> list:
    """Bỏ các phần tử đầu chưa có số liệu (None hoặc 0), ví dụ năm chưa hoạt động."""
    for i, x in enumerate(items):
        v = value(x)
        if v is not None and v != 0:
            return items[i:]
    return []


def yearly_trend(subject: str, unit: str, periods, totals: dict, *, decimals: int = 0) -> str:
    """
    Câu xu thế qua các năm đủ 12 tháng.

    Args:
        totals: nhãn kỳ -> tổng của kỳ.
    """
    full = [p for p in periods if not p.partial and is_num(totals.get(p.label))]
    full = _from_first(full, lambda p: totals[p.label])
    if not full:
        return ""
    if len(full) == 1:
        p = full[0]
        return f"Tổng {lc(subject)} {when(p)} là {vn_num(totals[p.label], decimals)} {unit}."
    vals = [totals[p.label] for p in full]
    steps = [_pct(b, a) for a, b in zip(vals, vals[1:])]
    first, last = full[0], full[-1]
    whole = _pct(vals[-1], vals[0])
    if len(full) == 2 and is_num(whole) and abs(whole) > 1:
        shape = "tăng" if whole > 0 else "giảm"
    elif all(is_num(x) and x > 1 for x in steps):
        shape = "có xu hướng tăng liên tục"
    elif all(is_num(x) and x < -1 for x in steps):
        shape = "có xu hướng giảm liên tục"
    elif all(is_num(x) and abs(x) <= 3 for x in steps):
        shape = "tương đối ổn định"
    else:
        shape = "có sự biến động"
    s = (f"Xét theo từng năm, tổng {lc(subject)} {shape} trong giai đoạn {first.year} - "
         f"{last.year}, từ {vn_num(vals[0], decimals)} {unit} {when(first)} "
         f"{'lên' if vals[-1] >= vals[0] else 'xuống'} {vn_num(vals[-1], decimals)} {unit} "
         f"{when(last)}")
    if is_num(whole) and len(full) > 2:
        s += f" ({_move(whole)} so với {when(first)})"
    big = max(range(len(steps)), key=lambda i: abs(steps[i]) if is_num(steps[i]) else -1)
    if len(steps) > 1 and is_num(steps[big]) and abs(steps[big]) >= 5:
        s += (f"; mức thay đổi rõ nhất là {when(full[big + 1])} "
              f"({_move(steps[big])} so với {when(full[big])})")
    return s + "."


def partial_compare(subject: str, unit: str, p_now, p_prev, qty: dict, *,
                    decimals: int = 0) -> str:
    """Câu so sánh kỳ dở dang với cùng các tháng của kỳ trước."""
    if p_now is None or p_prev is None or not p_now.partial:
        return ""
    months = [m for m in p_now.months
              if is_num(qty.get((p_now.label, m))) and is_num(qty.get((p_prev.label, m)))]
    if not months:
        return ""
    now = _sum(qty.get((p_now.label, m)) for m in months)
    prev = _sum(qty.get((p_prev.label, m)) for m in months)
    pct = _pct(now, prev)
    if not is_num(pct):
        return ""
    avg = now / len(months)
    return (f"{_cap(within(p_now))}, {lc(subject)} đạt {vn_num(now, decimals)} {unit} "
            f"(bình quân {vn_num(avg, decimals)} {unit}/tháng), {_move(pct)} so với "
            f"cùng kỳ năm {p_prev.year}.")


def monthly_pattern(subject: str, unit: str, p, qty: dict, *, decimals: int = 0) -> str:
    """Câu về biến động theo tháng của một kỳ: tháng cao nhất, thấp nhất, mức dao động."""
    pts = [(m, qty.get((p.label, m))) for m in p.months]
    pts = [(m, float(v)) for m, v in pts if is_num(v) and v > 0]
    if len(pts) < 3:
        return ""
    hi = max(pts, key=lambda x: x[1])
    lo = min(pts, key=lambda x: x[1])
    mean = sum(v for _m, v in pts) / len(pts)
    spread = (hi[1] - lo[1]) / mean * 100 if mean else 0
    level = ("dao động không đáng kể" if spread < 15 else
             "có sự dao động nhất định" if spread < 40 else "biến động khá mạnh")
    return (f"{_cap(within(p))}, {lc(subject)} giữa các tháng {level}; cao nhất vào tháng "
            f"{hi[0]} ({vn_num(hi[1], decimals)} {unit}) và thấp nhất vào tháng {lo[0]} "
            f"({vn_num(lo[1], decimals)} {unit}).")


def series_note(subject: str, unit: str, periods, qty: dict, *, base=None,
                decimals: int = 0) -> str:
    """
    Đoạn nhận xét đầy đủ cho một chuỗi số liệu theo tháng và kỳ.

    Gồm xu thế các năm, biến động theo tháng của kỳ cơ sở và so sánh kỳ dở dang.
    """
    totals = {p.label: _sum(qty.get((p.label, m)) for m in p.months) for p in periods}
    parts = [f"Bảng và biểu đồ trên thể hiện {lc(subject)} của Công ty theo từng tháng trong "
             f"{stage(periods)}."]
    parts.append(yearly_trend(subject, unit, periods, totals, decimals=decimals))
    if base is not None:
        parts.append(monthly_pattern(subject, unit, base, qty, decimals=decimals))
    if periods and periods[-1].partial and len(periods) > 1:
        parts.append(partial_compare(subject, unit, periods[-1], periods[-2], qty,
                                     decimals=decimals))
    return " ".join(x for x in parts if x)


def items_note(kind: str, items, periods) -> str:
    """Nhận xét bảng danh mục nguyên liệu/sản phẩm theo kỳ."""
    full = [p for p in periods if not p.partial]
    full = _from_first(full, lambda p: any(s.qty.get((p.label, 0)) for s in items))
    if len(full) < 2 or not items:
        return ""
    periods = periods[periods.index(full[0]):]
    up, down, flat = [], [], []
    for s in items:
        a, b = s.qty.get((full[0].label, 0)), s.qty.get((full[-1].label, 0))
        pct = _pct(b, a)
        if not is_num(pct):
            continue
        (flat if abs(pct) < 3 else up if pct > 0 else down).append((s.name, pct))
    if not (up or down or flat):
        return ""
    what = (f"sản lượng các loại {kind}" if kind == "sản phẩm"
            else f"lượng {kind} sử dụng")
    parts = [f"Trong {stage(periods)}, {what} tại Công ty có sự thay đổi giữa các năm."]
    fmt = lambda xs: ", ".join(f"{lc(n)} ({_move(p)})" for n, p in xs[:4])  # noqa: E731
    yr = f"So với năm {full[0].year}, năm {full[-1].year}"
    if up:
        parts.append(f"{yr} tăng ở {fmt(up)}.")
    if down:
        parts.append(f"{'Ngược lại, giảm' if up else f'{yr} giảm'} ở {fmt(down)}.")
    if flat:
        parts.append(f"Các loại {', '.join(lc(n) for n, _p in flat[:4])} gần như không đổi.")
    return " ".join(parts)


def tier_note(stats: dict, periods) -> str:
    """Nhận xét cơ cấu tiêu thụ và chi phí điện ba giá qua các kỳ."""
    rows = [(p, stats[p.label]) for p in periods
            if p.label in stats and all(is_num(stats[p.label].tier_share.get(t))
                                        for t in ("bt", "cd", "td"))]
    if not rows:
        return ""
    names = {"bt": "giờ bình thường", "cd": "giờ cao điểm", "td": "giờ thấp điểm"}
    last = rows[-1][1]
    order = sorted(("bt", "cd", "td"), key=lambda t: -last.tier_share[t])
    spread = max(max(st.tier_share[t] for _p, st in rows) - min(st.tier_share[t] for _p, st in rows)
                 for t in ("bt", "cd", "td"))
    stable = ("duy trì ổn định, biến động không đáng kể giữa các năm" if spread < 3
              else "có sự dịch chuyển nhất định giữa các năm")
    s = (f"Cơ cấu điện năng tiêu thụ theo ba khung giờ trong {stage(periods)} {stable}; "
         f"{names[order[0]]} chiếm tỷ trọng lớn nhất ({vn_pct(last.tier_share[order[0]], 1)} "
         f"{within(rows[-1][0])}), tiếp đến là {names[order[1]]} "
         f"({vn_pct(last.tier_share[order[1]], 1)}) và {names[order[2]]} "
         f"({vn_pct(last.tier_share[order[2]], 1)}).")
    cd, ccd = last.tier_share.get("cd"), last.tier_cost_share.get("cd")
    if is_num(cd) and is_num(ccd) and ccd > cd:
        s += (f" Do đơn giá giờ cao điểm cao hơn các khung giờ còn lại nên điện giờ cao điểm "
              f"tuy chỉ chiếm {vn_pct(cd, 1)} điện năng nhưng chiếm tới {vn_pct(ccd, 1)} chi phí "
              f"tiền điện; dịch chuyển được phụ tải ra khỏi khung giờ này sẽ giảm đáng kể "
              f"chi phí.")
    return s


def cost_note(rows_by_period: list[tuple], periods) -> str:
    """
    Nhận xét cơ cấu chi phí năng lượng và nước.

    Args:
        rows_by_period: [(period, [(tên, chi phí), ...]), ...]
    """
    shares = []
    for p, rows in rows_by_period:
        tot = _sum(v for _n, v in rows)
        if tot:
            shares.append((p, {n: v / tot * 100 for n, v in rows if is_num(v)}, tot))
    if not shares:
        return ""
    p, last, tot = shares[-1]
    order = sorted(last.items(), key=lambda kv: -kv[1])
    lead = "áp đảo" if order[0][1] >= 60 else "lớn nhất"
    s = (f"Tổng chi phí năng lượng và nước {when(p)} là {vn_num(tot, 1)} triệu VNĐ, trong đó "
         f"{lc(order[0][0])} chiếm tỷ trọng {lead} với {vn_pct(order[0][1], 1)}")
    if len(order) > 1:
        s += ", tiếp theo là " + ", ".join(f"{lc(n)} {vn_pct(v, 1)}" for n, v in order[1:4])
    s += "."
    if len(shares) > 1:
        key = order[0][0]
        vals = [sh.get(key) for _p, sh, _t in shares if is_num(sh.get(key))]
        if vals and max(vals) - min(vals) < 3:
            s += (f" Cơ cấu chi phí gần như không đổi qua các năm, cho thấy {lc(key)} là yếu tố "
                  f"chi phối chính đến chi phí năng lượng của Công ty.")
        else:
            s += (f" Tỷ trọng chi phí {lc(key)} thay đổi trong khoảng {vn_pct(min(vals), 1)} - "
                  f"{vn_pct(max(vals), 1)} qua các kỳ.")
    return s


def sec_note(term: str, fuel: str, rate_unit: str, periods, avgs: dict, *,
             decimals: int = 3) -> str:
    """Nhận xét mức sử dụng (suất tiêu hao) năng lượng qua các kỳ."""
    pts = [(p, avgs.get(p.label)) for p in periods
           if is_num(avgs.get(p.label)) and avgs.get(p.label) != 0]
    if not pts:
        return ""
    subj = f"{term} {lc(fuel)}"
    parts = []
    full = [(p, v) for p, v in pts if not p.partial]
    if len(full) >= 2:
        steps = ", ".join(f"{vn_num(v, decimals)} {rate_unit} ({when(p)})" for p, v in full)
        whole = _pct(full[-1][1], full[0][1])
        parts.append(f"{subj[:1].upper() + subj[1:]} bình quân lần lượt là {steps}, "
                     f"{_move(whole)} trong {stage([p for p, _v in full])}.")
        if is_num(whole) and abs(whole) >= 1:
            parts.append("Mức sử dụng năng lượng trên một đơn vị sản phẩm giảm cho thấy hiệu "
                         "quả sử dụng năng lượng đã được cải thiện." if whole < 0 else
                         "Mức sử dụng năng lượng trên một đơn vị sản phẩm tăng cho thấy hiệu quả "
                         "sử dụng năng lượng chưa được cải thiện, cần rà soát chế độ vận hành, "
                         "cơ cấu sản phẩm và tình trạng thiết bị.")
    elif full:
        p, v = full[0]
        parts.append(f"{subj[:1].upper() + subj[1:]} bình quân {when(p)} là "
                     f"{vn_num(v, decimals)} {rate_unit}.")
    last = pts[-1]
    if last[0].partial and full:
        pct = _pct(last[1], full[-1][1])
        parts.append(f"{_cap(within(last[0]))}, {subj} bình quân là {vn_num(last[1], decimals)} "
                     f"{rate_unit}, {_move(pct)} so với {when(full[-1][0])}.")
    return " ".join(parts)


BASELINE_EXPLAIN = [
    "Dựa vào đường cơ sở năng lượng trên có thể đánh giá, dự đoán lượng điện, tổng TOE hay "
    "các dạng năng lượng khác sẽ tiêu thụ khi biết kế hoạch sản lượng, với độ phù hợp của "
    "mô hình thể hiện qua hệ số R².",
    "Hệ số “c” là năng lượng nền - năng lượng tiêu thụ khi hệ thống hoạt động không tải "
    "(thiết bị hoạt động nhưng không sản xuất ra sản phẩm). Thực tế ở bất kỳ quá trình nào "
    "cũng tồn tại một tổn thất năng lượng không tải nhất định như dây chuyền vẫn chạy khi "
    "không ra sản phẩm, đèn vẫn bật khi nghỉ giải lao, rò rỉ khí nén hay các thiết bị phụ trợ "
    "vẫn hoạt động. Trong điều hành sản xuất cần giảm hệ số c đến mức tối thiểu bằng cách "
    "quản lý hiệu quả các thiết bị hoạt động không tải.",
    "Hệ số góc “a” chính là mức sử dụng năng lượng biên, cho biết lượng năng lượng cần tốn "
    "thêm khi sản xuất thêm một đơn vị sản phẩm.",
    "Các điểm nằm phía trên đường cơ sở là những tháng sử dụng năng lượng kém hiệu quả, các "
    "điểm nằm phía dưới là những tháng sử dụng hiệu quả. Mục tiêu trong giai đoạn tiếp theo "
    "là đưa các điểm phía trên về bằng hoặc thấp hơn đường cơ sở. Để đường cơ sở có độ chính "
    "xác cao hơn, Công ty cần tiếp tục thống kê số liệu trong nhiều năm với nhiều mức sản "
    "lượng khác nhau.",
    "Từ đó, bộ phận quản lý năng lượng có hai hướng nâng cao hiệu quả sử dụng năng lượng:",
    "- Giảm năng lượng nền (hệ số c) thông qua quản lý vận hành, bật/tắt thiết bị hợp lý, "
    "kiểm tra bảo dưỡng định kỳ, tuyên truyền và đào tạo nâng cao nhận thức tiết kiệm "
    "năng lượng;",
    "- Giảm hệ số năng lượng (hệ số a) thông qua đầu tư cải tiến kỹ thuật, thay đổi công nghệ.",
]


def baseline_note(regs, x_label: str) -> str:
    """Nhận xét chung về các đường cơ sở đã dựng."""
    ok = [r for r in regs if r.ok]
    if not ok:
        return ""
    def nm(r):
        n = r.name.split("(")[0].strip()
        return "năng lượng quy đổi (TOE)" if n.upper() == "TOE" else lc(n)
    lst = [nm(r) for r in ok[:4]]
    names = lst[0] if len(lst) == 1 else ", ".join(lst[:-1]) + " và " + lst[-1]
    pos = all(is_num(r.a) and r.a > 0 for r in ok)
    s = (f"Qua các đường cơ sở năng lượng được xây dựng theo mức tiêu thụ {names}, "
         + ("có thể thấy mối quan hệ thuận chiều giữa "
            f"{lc(x_label)} và mức tiêu thụ năng lượng của Công ty: khi sản lượng tăng, nhu cầu "
            "sử dụng năng lượng cũng tăng tương ứng." if pos else
            f"mối quan hệ giữa {lc(x_label)} và mức tiêu thụ năng lượng chưa thể hiện rõ xu "
            "hướng thuận chiều, cần xem xét thêm các yếu tố ảnh hưởng ngoài sản lượng."))
    for r in ok:
        s += (f" Với {nm(r)}, R² = {vn_num(r.r2, 4)} cho thấy "
              f"{r.quality()}.")
    return s


def _trim_dec(v) -> int:
    """Số chữ số thập phân khi nêu toạ độ điểm: số lớn lấy nguyên, số nhỏ lấy hai chữ số."""
    return 0 if is_num(v) and abs(v) >= 100 else 2


def baseline_trim_note(reg, x_unit: str = "", y_unit: str = "") -> str:
    """Ghi chú các điểm bị loại khỏi đường cơ sở (rỗng nếu không loại điểm nào)."""
    exc = list(getattr(reg, "excluded", None) or [])
    warn = getattr(reg, "trim_warning", "") or ""
    if not exc and not warn:
        return ""
    parts = []
    if exc:
        items = []
        for e in exc:
            m = re.search(r"(\d{4})", str(e.get("period") or ""))
            if e.get("month") is not None and m:
                where = f"tháng {int(e['month'])}/{m.group(1)}"
            elif e.get("month") is not None:
                where = f"tháng {int(e['month'])}"
            else:
                where = f"điểm số {int(e.get('index', 0)) + 1}"
            xu = f" {x_unit}" if x_unit else ""
            yu = f" {y_unit}" if y_unit else ""
            items.append(f"{where} (x = {vn_num(e.get('x'), _trim_dec(e.get('x')))}{xu}, "
                         f"y = {vn_num(e.get('y'), _trim_dec(e.get('y')))}{yu})")
        lst = items[0] if len(items) == 1 else ", ".join(items[:-1]) + " và " + items[-1]
        parts.append(
            f"Ghi chú: R² ban đầu của đường cơ sở là {vn_num(reg.r2_all, 4)} trên "
            f"{reg.n_all} điểm, thấp hơn ngưỡng 0,6. Công cụ đã loại {len(exc)} điểm có độ "
            f"lệch lớn nhất so với đường hồi quy: {lst}. Sau khi loại, R² đạt "
            f"{vn_num(reg.r2, 4)} trên {reg.n} điểm.")
    if warn:
        parts.append("Tuy vậy R² vẫn thấp hơn 0,6 nên đường cơ sở chỉ mang tính tham khảo."
                     if exc else
                     "Ghi chú: R² của đường cơ sở thấp hơn 0,6 và không thể cải thiện trong "
                     "giới hạn cho phép nên đường cơ sở chỉ mang tính tham khảo.")
    return " ".join(parts)
