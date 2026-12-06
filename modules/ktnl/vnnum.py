# -*- coding: utf-8 -*-
"""
Định dạng số và chữ theo quy ước tiếng Việt dùng trong báo cáo KTNL.

- Dấu phân cách hàng nghìn: dấu chấm.
- Dấu thập phân: dấu phẩy.
- Giá trị thiếu hiển thị bằng dấu gạch ngang.
"""
from __future__ import annotations

import math
import re
import statistics
import unicodedata
from decimal import Decimal, ROUND_HALF_UP

MISSING = "-"

MONTH_LABELS = [str(i) for i in range(1, 13)]


def is_num(v) -> bool:
    """Kiểm tra giá trị có phải số hữu hạn dùng được để tính toán."""
    if isinstance(v, bool):
        return False
    if not isinstance(v, (int, float)):
        return False
    return not (math.isnan(v) or math.isinf(v))


def half_up(value: float, decimals: int = 0) -> float:
    """Làm tròn nửa lên (giống Excel) thay vì làm tròn nửa về số chẵn của Python."""
    q = Decimal(1).scaleb(-decimals)
    return float(Decimal(repr(float(value))).quantize(q, rounding=ROUND_HALF_UP))


def vn_num(value, decimals: int = 0, missing: str = MISSING) -> str:
    """
    Định dạng một số theo kiểu Việt Nam.

    Args:
        value: Giá trị cần định dạng.
        decimals: Số chữ số sau dấu phẩy.
        missing: Chuỗi trả về khi giá trị không phải số.

    Returns:
        str: Ví dụ vn_num(15313600) -> '15.313.600'; vn_num(2412.446, 1) -> '2.412,4'.
    """
    if not is_num(value):
        return missing
    r = half_up(value, decimals)
    if r == 0:  # bắt cả -0.0
        r = 0.0
    s = f"{r:,.{decimals}f}"
    return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def vn_pct(value, decimals: int = 1, missing: str = MISSING) -> str:
    """Định dạng phần trăm, đã gồm ký hiệu %."""
    if not is_num(value):
        return missing
    return vn_num(value, decimals) + "%"


def vn_int(value, missing: str = MISSING) -> str:
    """Định dạng số nguyên."""
    return vn_num(value, 0, missing)


def trend_word(new, old, flat_pct: float = 1.0) -> str:
    """
    Chọn từ diễn tả xu thế giữa hai giá trị.

    Args:
        new: Giá trị kỳ sau.
        old: Giá trị kỳ trước.
        flat_pct: Ngưỡng phần trăm coi như không đổi.

    Returns:
        str: 'tăng', 'giảm' hoặc 'gần như không đổi'.
    """
    if not (is_num(new) and is_num(old)) or old == 0:
        return "thay đổi"
    pct = (new - old) / abs(old) * 100.0
    if abs(pct) < flat_pct:
        return "gần như không đổi"
    return "tăng" if pct > 0 else "giảm"


def pct_change(new, old):
    """Tính phần trăm thay đổi; trả về None nếu không tính được."""
    if not (is_num(new) and is_num(old)) or old == 0:
        return None
    return (new - old) / abs(old) * 100.0


def norm_text(s) -> str:
    """Chuẩn hoá chuỗi về NFC, bỏ khoảng trắng đầu/cuối và xuống dòng trong ô Excel."""
    if s is None:
        return ""
    s = unicodedata.normalize("NFC", str(s))
    return " ".join(s.split())


def slug(s: str) -> str:
    """Tạo mã không dấu, chỉ gồm chữ thường, số và dấu gạch ngang."""
    s = unicodedata.normalize("NFD", norm_text(s).lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = s.replace("đ", "d")
    out = [c if c.isalnum() else "-" for c in s]
    return "-".join("".join(out).split("-")).strip("-")


def lc(s: str) -> str:
    """
    Viết thường tên riêng để ghép vào giữa câu, nhưng giữ nguyên các từ viết tắt.

    Ví dụ: 'Dầu DO' -> 'dầu DO', 'TOE' -> 'TOE', 'Nước' -> 'nước'.
    """
    s = norm_text(s)
    if not s:
        return ""
    words = s.split(" ")
    out = []
    for i, w in enumerate(words):
        letters = [c for c in w if c.isalpha()]
        is_acronym = len(letters) > 1 and all(c.isupper() for c in letters)
        out.append(w if is_acronym else (w[0].lower() + w[1:] if i == 0 else w))
    return " ".join(out)


def clean_unit(s: str) -> str:
    """Chuẩn hoá đơn vị đọc từ Excel: bỏ khoảng trắng thừa quanh dấu gạch chéo."""
    s = norm_text(s)
    return s.replace(" / ", "/").replace("/ ", "/").replace(" /", "/")


def period_phrase(label: str) -> str:
    """Chuyển nhãn kỳ thành cụm từ dùng giữa câu: 'năm 2025' hoặc 'kỳ 01 - 08/2026'."""
    s = norm_text(label)
    if s.lower().startswith("năm "):
        return "năm " + s[4:]
    return "kỳ " + s


_NUMERIC_TEXT = re.compile(r"^[+\-−]?\s*\d[\d\s.,]*%?$")
TEXT_NUM_LIMIT = 10


def looks_numeric_text(v) -> bool:
    """Chuỗi trông như số (chữ số, . , khoảng trắng, dấu trừ đầu, có thể kèm % cuối)."""
    if not isinstance(v, str):
        return False
    s = norm_text(v)
    return bool(s) and bool(_NUMERIC_TEXT.match(s))


def text_num_warnings(found: dict, limit: int = TEXT_NUM_LIMIT,
                      kept: set | frozenset = frozenset()) -> list[str]:
    """
    Tạo cảnh báo cho các ô số bị nhập dạng chữ.

    Args:
        found: {(tên sheet, toạ độ ô): chuỗi gốc} theo thứ tự gặp.
        limit: Số ô tối đa được nêu tên.
        kept: Tập khoá (sheet, coord) của ô vẫn được giữ và in nguyên văn ra Word.
    """
    items = list(found.items())
    out = []
    for (sheet, coord), raw in items[:limit]:
        if (sheet, coord) in kept:
            fate = "sẽ in nguyên văn, không dùng để tính toán"
        else:
            fate = "đã bỏ qua"
        out.append(f"{sheet}!{coord}: '{raw}' là chữ, không phải số — {fate}. Hãy nhập số thuần.")
    rest = items[limit:]
    if rest:
        n_kept = sum(1 for k, _ in rest if k in kept)
        if n_kept == 0:
            tail = " — đã bỏ qua."
        elif n_kept == len(rest):
            tail = " — sẽ in nguyên văn, không dùng để tính toán."
        else:
            tail = "."
        out.append(f"… và {len(rest)} ô khác là chữ, không phải số{tail}")
    return out


def auto_decimals(values, min_dec: int = 2, max_dec: int = 6, sig: int = 3) -> int:
    """
    Số chữ số thập phân để giá trị điển hình của dãy có ít nhất `sig` chữ số có nghĩa.

    Giá trị điển hình = trung vị của |v| với v là số hữu hạn khác 0 (bỏ None, NaN,
    inf, bool, chuỗi). Kết quả = sig - 1 - floor(log10(trung vị)), kẹp vào
    [min_dec, max_dec]. Dãy rỗng / toàn 0 -> min_dec.

    Raises:
        ValueError: min_dec < 0 hoặc max_dec < min_dec hoặc sig < 1.
    """
    if min_dec < 0 or max_dec < min_dec or sig < 1:
        raise ValueError("Tham số auto_decimals không hợp lệ")
    nums = [abs(v) for v in (values or []) if is_num(v) and v != 0]
    if not nums:
        return min_dec
    ref = statistics.median(nums)
    dec = sig - 1 - math.floor(math.log10(ref))
    return max(min_dec, min(max_dec, dec))
