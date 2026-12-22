# -*- coding: utf-8 -*-
"""
Mẫu câu nhận xét cho phần Dữ liệu năng lượng.

Nhận xét nêu xu hướng (tăng, giảm, ổn định, biến động), giai đoạn cao thấp và
nguyên nhân ở mức khả năng; mỗi đoạn tối đa một con số, ưu tiên tỷ lệ phần trăm.
Số liệu chi tiết đã có trong bảng và biểu đồ.
"""
from __future__ import annotations

import re

from modules.ktnl.vnnum import is_num, lc, vn_pct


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


def _trend_word(pct) -> str:
    """Từ chỉ chiều và mức thay đổi theo phần trăm, không kèm số."""
    if not is_num(pct):
        return ""
    if abs(pct) < 1:
        return "gần như không đổi"
    word = "tăng" if pct > 0 else "giảm"
    if abs(pct) >= 20:
        return f"{word} mạnh"
    if abs(pct) >= 5:
        return word
    return f"{word} nhẹ"


def _from_first(items: list, value) -> list:
    """Bỏ các phần tử đầu chưa có số liệu (None hoặc 0), ví dụ năm chưa hoạt động."""
    for i, x in enumerate(items):
        v = value(x)
        if v is not None and v != 0:
            return items[i:]
    return []


def _shape(full: list, vals: list) -> str:
    """Dạng diễn biến của một chuỗi giá trị theo các năm đủ (cần từ hai năm)."""
    steps = [_pct(b, a) for a, b in zip(vals, vals[1:])]
    whole = _pct(vals[-1], vals[0])
    if len(full) == 2 and is_num(whole) and abs(whole) > 1:
        return "tăng" if whole > 0 else "giảm"
    if not all(is_num(x) for x in steps):
        return "có sự biến động"
    if all(x > 1 for x in steps):
        return "có xu hướng tăng liên tục"
    if all(x < -1 for x in steps):
        return "có xu hướng giảm liên tục"
    if all(abs(x) <= 3 for x in steps):
        return "tương đối ổn định"
    moves = [x > 0 for x in steps if abs(x) > 1]
    if moves and all(moves):
        return "có xu hướng tăng"
    if moves and not any(moves):
        return "có xu hướng giảm"
    if sum(a != b for a, b in zip(moves, moves[1:])) == 1:
        pick_turn = max if moves[0] else min
        turn = full[vals.index(pick_turn(vals))].year
        return (f"tăng đến năm {turn} rồi giảm trở lại" if moves[0]
                else f"giảm đến năm {turn} rồi tăng trở lại")
    return "có sự biến động"


def _whole_change(first, last, pct) -> str:
    """Vế nêu tỷ lệ thay đổi của năm cuối so với năm đầu (rỗng nếu dưới 1%)."""
    if not is_num(pct) or abs(pct) < 1:
        return ""
    word = "tăng" if pct > 0 else "giảm"
    return f", năm {last.year} {word} {vn_pct(abs(pct), 1)} so với năm {first.year}"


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
        return (f"Số liệu đủ 12 tháng mới có năm {full[0].year} nên chưa đủ cơ sở đánh giá "
                "xu thế theo năm.")
    vals = [totals[p.label] for p in full]
    first, last = full[0], full[-1]
    s = (f"Xét theo từng năm, tổng {lc(subject)} {_shape(full, vals)} trong giai đoạn "
         f"{first.year} - {last.year}")
    if vals[-1] == 0:
        return s + f", đến năm {last.year} không còn phát sinh."
    return s + _whole_change(first, last, _pct(vals[-1], vals[0])) + "."


def partial_compare(subject: str, unit: str, p_now, p_prev, qty: dict, *,
                    decimals: int = 0, with_pct: bool = True) -> str:
    """Câu so sánh kỳ dở dang với cùng các tháng của kỳ trước."""
    if p_now is None or p_prev is None or not p_now.partial:
        return ""
    months = [m for m in p_now.months
              if is_num(qty.get((p_now.label, m))) and is_num(qty.get((p_prev.label, m)))]
    if not months:
        return ""
    pct = _pct(_sum(qty.get((p_now.label, m)) for m in months),
               _sum(qty.get((p_prev.label, m)) for m in months))
    if not is_num(pct):
        return ""
    extra = f" (khoảng {vn_pct(abs(pct), 1)})" if with_pct and abs(pct) >= 1 else ""
    return (f"{_cap(within(p_now))}, {lc(subject)} {_trend_word(pct)}{extra} so với "
            f"cùng kỳ năm {p_prev.year}.")


def _correlation(pairs: list) -> float | None:
    """Hệ số tương quan tuyến tính; None khi chưa đủ 6 cặp hoặc một chuỗi không đổi."""
    if len(pairs) < 6:
        return None
    mx = sum(x for x, _y in pairs) / len(pairs)
    my = sum(y for _x, y in pairs) / len(pairs)
    sxx = sum((x - mx) ** 2 for x, _y in pairs)
    syy = sum((y - my) ** 2 for _x, y in pairs)
    if sxx <= 0 or syy <= 0:
        return None
    return sum((x - mx) * (y - my) for x, y in pairs) / (sxx * syy) ** 0.5


def _cause(p, qty: dict, driver: dict | None) -> str:
    """Câu nguyên nhân ở mức khả năng, dựa trên việc số liệu có đi cùng sản lượng không."""
    pairs = []
    for m in p.months:
        x, y = (driver or {}).get((p.label, m)), qty.get((p.label, m))
        if is_num(x) and is_num(y):
            pairs.append((float(x), float(y)))
    r = _correlation(pairs)
    if r is None:
        return "Biến động này có thể do kế hoạch sản xuất và yếu tố mùa vụ."
    if r >= 0.6:
        return ("Diễn biến theo tháng khá tương đồng với sản lượng, có thể do mức tiêu thụ "
                "phụ thuộc vào kế hoạch sản xuất.")
    return ("Diễn biến theo tháng chưa đi cùng sản lượng, có thể do yếu tố mùa vụ, cơ cấu "
            "sản phẩm hoặc phụ tải nền.")


def _busiest_run(pts: list) -> tuple[int, int] | None:
    """Cụm ba tháng liên tiếp có bình quân cao nhất (cần từ 6 tháng số liệu)."""
    if len(pts) < 6:
        return None
    values = dict(pts)
    runs = [(sum(values[m + i] for i in range(3)), m) for m in values
            if m + 1 in values and m + 2 in values]
    if not runs:
        return None
    _total, start = max(runs, key=lambda x: x[0])
    return start, start + 2


def monthly_pattern(subject: str, unit: str, p, qty: dict, *, decimals: int = 0,
                    driver: dict | None = None) -> str:
    """Câu về biến động theo tháng của một kỳ: mức dao động, tháng cao và thấp."""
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
    s = f"{_cap(within(p))}, {lc(subject)} giữa các tháng {level}"
    if spread < 15:
        return s + "."
    s += f"; cao nhất vào tháng {hi[0]} và thấp nhất vào tháng {lo[0]}."
    run = _busiest_run(pts)
    if run:
        s += (f" Các tháng {run[0]}, {run[0] + 1} và {run[1]} là giai đoạn liên tiếp có mức cao "
              "hơn cả.")
    return s + " " + _cause(p, qty, driver)


def series_note(subject: str, unit: str, periods, qty: dict, *, base=None,
                decimals: int = 0, driver: dict | None = None) -> str:
    """
    Đoạn nhận xét đầy đủ cho một chuỗi số liệu theo tháng và kỳ.

    Gồm xu thế các năm, biến động theo tháng của kỳ cơ sở và so sánh kỳ dở dang.
    driver: sản lượng theo (nhãn kỳ, tháng) để gợi ý nguyên nhân.
    """
    totals = {p.label: _sum(qty.get((p.label, m)) for m in p.months) for p in periods}
    parts = [f"Bảng và biểu đồ trên thể hiện {lc(subject)} của Công ty theo từng tháng trong "
             f"{stage(periods)}."]
    yearly = yearly_trend(subject, unit, periods, totals, decimals=decimals)
    parts.append(yearly)
    if base is not None:
        parts.append(monthly_pattern(subject, unit, base, qty, decimals=decimals,
                                     driver=driver))
    if periods and periods[-1].partial and len(periods) > 1:
        parts.append(partial_compare(subject, unit, periods[-1], periods[-2], qty,
                                     decimals=decimals, with_pct="%" not in yearly))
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
        pct = _pct(s.qty.get((full[-1].label, 0)), s.qty.get((full[0].label, 0)))
        if not is_num(pct):
            continue
        (flat if abs(pct) < 3 else up if pct > 0 else down).append(s.name)
    if not (up or down or flat):
        return ""
    what = (f"sản lượng các loại {kind}" if kind == "sản phẩm"
            else f"lượng {kind} sử dụng")
    state = "có sự thay đổi" if (up or down) else "nhìn chung ổn định"
    parts = [f"Trong {stage(periods)}, {what} tại Công ty {state} giữa các năm."]
    fmt = lambda xs: ", ".join(lc(n) for n in xs[:4])  # noqa: E731
    yr = f"So với năm {full[0].year}, năm {full[-1].year}"
    if up:
        parts.append(f"{yr} tăng ở {fmt(up)}.")
    if down:
        parts.append(f"{'Ngược lại, giảm' if up else f'{yr} giảm'} ở {fmt(down)}.")
    if flat:
        parts.append(f"Các loại {fmt(flat)} gần như không đổi.")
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
    s = f"Cơ cấu điện năng tiêu thụ theo ba khung giờ trong {stage(periods)}"
    full = [st for p, st in rows if not p.partial]
    if len(full) >= 2:
        spread = max(max(st.tier_share[t] for st in full) - min(st.tier_share[t] for st in full)
                     for t in ("bt", "cd", "td"))
        s += (" duy trì ổn định giữa các năm; " if spread < 3
              else " có sự dịch chuyển nhất định giữa các năm; ")
    else:
        s += " cho thấy "
    s += (f"{names[order[0]]} chiếm tỷ trọng lớn nhất ({vn_pct(last.tier_share[order[0]], 1)} "
          f"{within(rows[-1][0])}), tiếp đến là {names[order[1]]} và {names[order[2]]}.")
    cd, ccd = last.tier_share.get("cd"), last.tier_cost_share.get("cd")
    if is_num(cd) and is_num(ccd) and ccd > cd:
        s += (" Do đơn giá giờ cao điểm cao hơn nên khung giờ này có tỷ trọng chi phí lớn hơn "
              "tỷ trọng điện năng, cho thấy còn dư địa dịch chuyển phụ tải để giảm chi phí "
              "tiền điện.")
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
    full = [x for x in shares if not x[0].partial]
    p, last, _tot = (full or shares)[-1]
    order = sorted(last.items(), key=lambda kv: -kv[1])
    key = order[0][0]
    lead = "áp đảo" if order[0][1] >= 60 else "lớn nhất"
    s = (f"Trong tổng chi phí năng lượng và nước {when(p)}, {lc(key)} chiếm tỷ trọng {lead} "
         f"với {vn_pct(order[0][1], 1)}")
    if len(order) > 1:
        s += ", tiếp theo là " + ", ".join(lc(n) for n, _v in order[1:4])
    s += "."
    if len(full) > 1:
        years = [x[0] for x in full]
        s += f" Xét theo các năm đủ số liệu, tổng chi phí {_shape(years, [x[2] for x in full])}."
        vals = [sh.get(key) for _p, sh, _t in full]
        if all(is_num(v) for v in vals):
            if max(vals) - min(vals) < 3:
                s += (f" Cơ cấu chi phí gần như không đổi, cho thấy {lc(key)} là yếu tố chi "
                      "phối chính đến chi phí năng lượng của Công ty.")
            else:
                s += f" Tỷ trọng chi phí {lc(key)} {_shape(years, vals)}."
    return s


def sec_note(term: str, fuel: str, rate_unit: str, periods, avgs: dict, *,
             decimals: int = 3, energy: dict | None = None,
             product: dict | None = None) -> str:
    """
    Nhận xét mức sử dụng năng lượng qua các kỳ.

    Kỳ dở dang chỉ so tổng năng lượng / tổng sản lượng trên cùng các tháng của kỳ
    liền trước, nên cần `energy` và `product` theo (nhãn kỳ, tháng).
    """
    pts = [(p, avgs.get(p.label)) for p in periods
           if is_num(avgs.get(p.label)) and avgs.get(p.label) != 0]
    if not pts:
        return ""
    subj = f"{term} {lc(fuel)}"
    parts = []
    full = [(p, v) for p, v in pts if not p.partial]
    if len(full) >= 2:
        years = [p for p, _v in full]
        vals = [v for _p, v in full]
        whole = _pct(vals[-1], vals[0])
        parts.append(f"{_cap(subj)} bình quân {_shape(years, vals)} trong {stage(years)}"
                     f"{_whole_change(years[0], years[-1], whole)}.")
        if is_num(whole) and abs(whole) >= 1:
            parts.append("Điều này cho thấy hiệu quả sử dụng năng lượng có xu hướng cải thiện."
                         if whole < 0 else
                         "Điều này cho thấy hiệu quả sử dụng năng lượng chưa được cải thiện, "
                         "có thể do cơ cấu sản phẩm, chế độ vận hành hoặc tình trạng thiết bị.")
    elif full:
        parts.append(f"{_cap(subj)} mới có số liệu đủ năm {full[0][0].year} nên chưa đủ cơ sở "
                     "đánh giá xu thế theo năm.")
    last = periods[-1]
    if last.partial and len(periods) > 1 and energy and product:
        prev = periods[-2]
        months = [m for m in last.months
                  if all(is_num(d.get((p.label, m))) for d in (energy, product)
                         for p in (last, prev))]
        sums = [(_sum(energy[(p.label, m)] for m in months),
                 _sum(product[(p.label, m)] for m in months)) for p in (last, prev)]
        if months and all(e and q for e, q in sums):
            pct = _pct(sums[0][0] / sums[0][1], sums[1][0] / sums[1][1])
            if is_num(pct):
                extra = (f" (khoảng {vn_pct(abs(pct), 1)})"
                         if abs(pct) >= 1 and "%" not in " ".join(parts) else "")
                parts.append(f"{_cap(within(last))}, {subj} {_trend_word(pct)}{extra} so với "
                             f"cùng kỳ năm {prev.year}.")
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

    def join(lst):
        return lst[0] if len(lst) == 1 else ", ".join(lst[:-1]) + " và " + lst[-1]

    pos = (all(is_num(r.a) and r.a > 0 for r in ok)
           and any(is_num(r.r2) and r.r2 >= 0.5 for r in ok))
    s = (f"Qua các đường cơ sở năng lượng được xây dựng theo mức tiêu thụ "
         f"{join([nm(r) for r in ok[:4]])}, "
         + ("có thể thấy mối quan hệ thuận chiều giữa "
            f"{lc(x_label)} và mức tiêu thụ năng lượng của Công ty: khi sản lượng tăng, nhu cầu "
            "sử dụng năng lượng cũng tăng tương ứng." if pos else
            f"mối quan hệ giữa {lc(x_label)} và mức tiêu thụ năng lượng chưa thể hiện rõ xu "
            "hướng thuận chiều, cần xem xét thêm các yếu tố ảnh hưởng ngoài sản lượng."))
    groups: dict[str, list[str]] = {}
    for r in ok:
        groups.setdefault(r.quality(), []).append(nm(r))
    for quality, names in groups.items():
        s += f" Với {join(names)}, {quality}."
    return s


def excluded_months(reg) -> str:
    """Liệt kê tháng/năm của các điểm bị loại khỏi đường cơ sở."""
    items = []
    for e in getattr(reg, "excluded", None) or []:
        m = re.search(r"(\d{4})", str(e.get("period") or ""))
        if e.get("month") is not None and m:
            items.append(f"tháng {int(e['month'])}/{m.group(1)}")
        elif e.get("month") is not None:
            items.append(f"tháng {int(e['month'])}")
        else:
            items.append(f"điểm số {int(e.get('index', 0)) + 1}")
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + " và " + items[-1]


def baseline_trim_note(reg) -> str:
    """Ghi chú các điểm bị loại khỏi đường cơ sở (rỗng nếu không loại điểm nào)."""
    exc = list(getattr(reg, "excluded", None) or [])
    warn = getattr(reg, "trim_warning", "") or ""
    if not exc and not warn:
        return ""
    parts = []
    if exc:
        parts.append(
            f"Khi xây dựng đường cơ sở, đơn vị Kiểm toán đã loại {len(exc)} điểm có độ lệch "
            "lớn so với xu thế chung (đánh dấu trên biểu đồ).")
    if warn:
        parts.append("Tuy vậy R² vẫn còn thấp nên đường cơ sở chỉ mang tính tham khảo."
                     if exc else
                     "Ghi chú: R² của đường cơ sở còn thấp và không thể cải thiện trong giới "
                     "hạn cho phép nên đường cơ sở chỉ mang tính tham khảo.")
    return " ".join(parts)
