# -*- coding: utf-8 -*-
"""
Đưa nội dung mô tả mẫu của thư viện về đúng báo cáo đang sinh.

Mỗi file mô tả trong thư viện được viết cho một công trình cụ thể: tên giải
pháp, mã thiết bị (M2CWPR-U101, AHU13...), tên nhà máy, xưởng, số đo... Chèn
nguyên văn vào báo cáo khác dễ gây nhầm tên thiết bị. Module này:

- Thay tên giải pháp mẫu (thường đặt trong ngoặc kép) bằng tên giải pháp của
  báo cáo, thay "Công ty <tên riêng>" bằng tên công ty của báo cáo.
- Bỏ các câu còn dính mã thiết bị, tên công trình, danh sách số hiệu thiết bị;
  bảng số liệu của công trình mẫu được thay bằng khung nhắc.
- Phần hiện trạng chỉ giữ câu mang tính nguyên lý (không số liệu, không tên
  riêng) và dựng đoạn hiện trạng từ chính số liệu của giải pháp trong báo cáo.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from modules.ktnl.vnnum import is_num, norm_text, vn_num

# Tên công trình, khu vực, đơn vị xuất hiện trong thư viện mẫu. Khi dựng lại
# thư viện (tools/build_narratives.py) có thêm tên riêng mới thì bổ sung vào
# đây; test `test_library_has_no_site_terms` sẽ báo các tên còn sót.
SITE_NAMES = (
    "Bắc Hội", "Cầu Đỏ", "Sân Bay", "Yên Phụ", "Imperial", "Vĩnh Sơn", "TKV",
    "Chiller V2", "LRF", "HRF", "xưởng PA", "xưởng DCC", "xưởng C", "Xưởng nhôm",
    "MNM", "Hoàng Quốc Việt", "Giải Phóng", "Đức Thanh", "Đại học Điện Lực",
    "Đại học Xây dựng", "vắc xin", "Vắc xin", "Tổng Công ty",
)

# Ký hiệu kỹ thuật chung, không phải mã thiết bị của một công trình.
_GENERIC_CODES = re.compile(
    r"^(?:CO2|SO2|CH4|N2|H2|O2|NOx|SOx|IE\d|IEC[\d\-]+|R-?\d+[A-Z]?|RS\d+[A-Z]?|"
    r"T\d+(?:-\d+W)?|IP\d+[A-Z]?(?:/IP\d+)?|\d+(?:[.,]\d+)?(?:W|kW|HP|T|V|kV|A|P|C)|"
    r"[A-Z]\d|\d+[A-Z])$")
_CODE = re.compile(r"(?<![\w\-])([A-Z][A-Z0-9]*[\-~]?[A-Z0-9]*\d[A-Z0-9\-~]*|\d+[A-Z]+\d+)(?![\w\-])")
# Danh sách số hiệu thiết bị cụ thể: "Chiller 01, 02, 06", "trạm số 3", "AHU số 7".
_NUMBERED = re.compile(
    r"\b(?:Chillers?|AHU|CWP|trạm|Trạm|máy biến áp|biến áp|MBA|xưởng|Xưởng|dây chuyền|Dây chuyền)"
    r"\s+(?:số\s+)?\d+(?:\.\d+)?(?:\s*(?:,|và|~|-)\s*\d+(?:\.\d+)?)*\b")
_COMPANY = re.compile(r"\b(?:Công ty|công ty)\s+(?:TNHH|Cổ phần|CP|cổ phần)\b")
_QUOTED = re.compile(r"[“\"]([^”\"]{12,})[”\"]")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[“\"(]?[A-ZĐÂĂÊÔƠƯÀ-Ỹ])")
_HAS_DIGIT = re.compile(r"\d")
_WORD = re.compile(r"[a-z0-9à-ỹđ]+")


@dataclass
class Context:
    """Thông tin của báo cáo dùng để thay vào nội dung mẫu."""
    name: str                       # tên giải pháp trong báo cáo
    company: str = "Công ty"        # tên công ty dùng trong câu văn
    location: str = ""              # vị trí thực hiện
    title: str = ""                 # tên giải pháp của file mẫu
    index: int | None = None        # số thứ tự giải pháp trong báo cáo
    facts: list[str] = field(default_factory=list)   # thông số vận hành chính
    category: str = ""              # nhóm thư viện của giải pháp


def site_terms(text: str) -> list[str]:
    """Các mã thiết bị, tên công trình riêng còn nằm trong một đoạn chữ."""
    text = text or ""
    out = [m.group(1) for m in _CODE.finditer(text) if not _GENERIC_CODES.match(m.group(1))]
    out += [m.group(0) for m in _NUMBERED.finditer(text)]
    out += [n for n in SITE_NAMES if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text)]
    return out


def _words(s: str) -> set[str]:
    return set(_WORD.findall((s or "").lower()))


def _is_title(quoted: str, title: str) -> bool:
    """Chuỗi trong ngoặc kép là tên giải pháp mẫu (cho phép viết khác đôi chút)."""
    a, b = _words(quoted), _words(title)
    if not a or not b:
        return False
    return len(a & b) / len(a | b) >= 0.5


_QUOTE_CHARS = ' “”"'


def _quote(name: str) -> str:
    return f"“{norm_text(name).strip(_QUOTE_CHARS)}”"


def _rewrite(text: str, ctx: Context) -> str:
    """Thay tên giải pháp mẫu và tên công ty mẫu bằng thông tin của báo cáo."""
    def q(m):
        inner = m.group(1)
        if _is_title(inner, ctx.title) or site_terms(inner):
            return _quote(ctx.name)
        return m.group(0)
    text = _QUOTED.sub(q, text)
    if ctx.title:
        text = text.replace(ctx.title, norm_text(ctx.name))
    m = _COMPANY.search(text)
    while m:
        end = _name_end(text, m.end())
        text = text[:m.start()] + ctx.company + text[end:]
        m = _COMPANY.search(text, m.start() + len(ctx.company))
    return text


def _name_end(text: str, pos: int) -> int:
    """
    Vị trí kết thúc tên riêng bắt đầu từ pos.

    Tên công ty viết hoa chữ đầu từng từ ("Vật tư - TKV", "Xi măng Vĩnh Sơn"):
    nhận từ viết hoa, dấu gạch, và từ viết thường nếu từ ngay sau viết hoa.
    """
    toks = list(re.finditer(r"\s+(\S+)", text[pos:]))
    end = pos
    for i, t in enumerate(toks):
        w = t.group(1)
        nxt = toks[i + 1].group(1) if i + 1 < len(toks) else ""
        if w == "-" or w[:1].isupper() or (w[:1].islower() and w.isalpha()
                                            and (nxt[:1].isupper() or nxt == "-")):
            end = pos + t.end()
            if w != "-" and not w[-1].isalnum():          # dấu câu dính cuối từ: dừng, giữ dấu
                end -= 1 if w[-1] in ",.;:)" else 0
                break
        else:
            break
    return end


def _clean_text(text: str, ctx: Context, *, generic_only: bool) -> str:
    """
    Viết lại một đoạn và bỏ các câu còn dính chi tiết của công trình mẫu.

    generic_only: chỉ giữ câu không có chữ số (dùng cho hiện trạng, nơi số
        liệu luôn thuộc về công trình mẫu).
    """
    keep = []
    for sent in _SENT_SPLIT.split(_rewrite(text, ctx)):
        probe = sent.replace(_quote(ctx.name), "")
        if site_terms(probe):
            continue
        # hiện trạng: số liệu luôn của công trình mẫu; câu dẫn "... như sau:" mất bảng/số đi kèm
        if generic_only and (_HAS_DIGIT.search(probe) or probe.rstrip().endswith(":")):
            continue
        keep.append(sent)
    return " ".join(keep).strip()


def _table_text(blk: dict) -> str:
    cells = [c.get("t", "") for row in blk.get("header", []) for c in row]
    cells += [c for r in blk.get("rows", []) for c in r]
    return " ".join([blk.get("caption", "")] + cells)


def localize(blocks: list[dict], ctx: Context, *, generic_only: bool = False) -> list[dict]:
    """
    Bản sao các khối nội dung mẫu đã đưa về báo cáo hiện tại.

    Args:
        blocks: Các khối của thư viện (p, b, h, note, ph, table).
        ctx: Thông tin báo cáo.
        generic_only: Bỏ cả câu có số liệu và mọi bảng (cho phần hiện trạng).
    """
    out: list[dict] = []
    for blk in blocks:
        t = blk["t"]
        if t == "table":
            if generic_only:
                continue
            if site_terms(_table_text(blk)):
                out.append({"t": "ph", "text": f"Bảng số liệu: {blk.get('caption', '')} — "
                                               "bảng của công trình mẫu, thay bằng số liệu "
                                               "khảo sát thực tế"})
            else:
                out.append(blk)
        elif t == "b":
            items = [_clean_text(x, ctx, generic_only=generic_only) for x in blk["items"]]
            items = [x for x in items if x]
            if items:
                out.append({**blk, "items": items})
        elif t == "ph":
            out.append(blk)
        else:
            txt = _clean_text(blk.get("text", ""), ctx, generic_only=generic_only)
            if txt:
                out.append({**blk, "text": txt})
    # tiêu đề phụ bị bỏ hết nội dung phía sau thì bỏ luôn
    while out and out[-1]["t"] == "h":
        out.pop()
    return out


_TRAILING = re.compile(r"(?:\s*(?:\btại|\bcủa|\bcấp cho|\bcho|\bở|:|-|,|\(\s*\)))+\s*$")


def generic_name(name: str) -> str:
    """
    Tên giải pháp bỏ mã thiết bị, số hiệu và tên công trình của file mẫu.

    Dùng cho giải pháp thêm từ thư viện, vốn mang tên đặt cho công trình mẫu.
    """
    out = norm_text(name)
    # ngoặc đơn chứa chi tiết công trình thì bỏ cả ngoặc: "(bơm 5P01 - Yên Phụ)"
    out = re.sub(r"\s*\([^()]*\)", lambda m: "" if site_terms(m.group(0)) else m.group(0), out)
    for term in sorted(set(site_terms(out)), key=len, reverse=True):
        out = re.sub(rf"(?<!\w){re.escape(term)}(?!\w)", "", out)
    out = re.sub(r"\(\s*[-,]?\s*\)", "", out)
    out = re.sub(r"\s*[-–]\s*(?=\))", "", out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    prev = None
    while prev != out:
        prev, out = out, _TRAILING.sub("", out).strip()
    return out or norm_text(name)


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


# hệ thống được khảo sát theo nhóm thư viện
SYSTEM_BY_CATEGORY = {
    "khi-nen": "hệ thống khí nén",
    "bom": "hệ thống bơm",
    "quat": "hệ thống quạt",
    "nhiet": "hệ thống nhiệt",
    "lanh": "hệ thống điều hòa không khí và làm lạnh",
    "chieu-sang": "hệ thống chiếu sáng",
    "dien": "hệ thống điện",
}
OTHER_SYSTEM = "khu vực dự kiến thực hiện giải pháp"
RESULT_LEAD = "Kết quả kiểm tra thực tế cho thấy "


def _lower_first(text: str) -> str:
    """Viết thường chữ đầu, trừ tên riêng và chữ viết tắt."""
    first = text.split(maxsplit=1)[0].strip(",.;:()") if text.strip() else ""
    if (sum(c.isupper() for c in first) >= 2 or any(c.isdigit() for c in first)
            or first == "Chiller" or text.startswith(("Công ty", "Ban lãnh đạo"))):
        return text
    return text[:1].lower() + text[1:]


def current_state(lib_blocks: list[dict], ctx: Context) -> list[dict]:
    """
    Phần hiện trạng: thông số của chính báo cáo, câu nguyên lý của mẫu và khung nhắc.

    Hiện trạng của file mẫu chứa số lượng, công suất, số đo của công trình khác
    nên chỉ giữ các câu không số liệu, không tên riêng.
    """
    out: list[dict] = []
    if ctx.facts:
        where = f" {ctx.location[:1].lower() + ctx.location[1:]}" if ctx.location else ""
        items = []
        for fact in ctx.facts[:FACT_LIMIT]:
            label, sep, value = fact.rpartition(": ")
            items.append(f"{_lower_first(label)} {value}" if sep else _lower_first(fact))
        if len(items) == 1:
            listed = items[0]
        elif any(" lần lượt " in x for x in items):
            listed = "; ".join(items)     # mỗi mục đã có dấu phẩy bên trong
        else:
            listed = ", ".join(items[:-1]) + " và " + items[-1]
        system = SYSTEM_BY_CATEGORY.get(ctx.category, OTHER_SYSTEM)
        out.append({"t": "p", "text": f"Qua quá trình khảo sát, đơn vị Kiểm toán ghi nhận "
                                      f"{system} tại {ctx.company}{where} có "
                                      f"{'các ' if len(items) > 1 else ''}thông số vận hành "
                                      f"chính: {listed}."})
    library = localize(lib_blocks, ctx, generic_only=True)
    for i, blk in enumerate(library):
        if blk["t"] == "p":
            library[i] = {**blk, "text": RESULT_LEAD + _lower_first(blk["text"])}
            break
    out += library
    no = f" của giải pháp số {ctx.index}" if ctx.index is not None else ""
    out.append({"t": "ph", "text": f"Bổ sung ảnh hiện trường và kết quả đo{no}"})
    return out


_NO_UNIT = {"", "-", "–", "—"}


def _with_unit(val: str, unit: str) -> str:
    """'0,80' + '-' -> '0,80'; '25,0' + '%' -> '25,0%'; '125' + 'kW' -> '125 kW'."""
    u = norm_text(unit)
    if u in _NO_UNIT:
        return val
    if u == "%":
        return val + "%"
    return f"{val} {u}"


# dòng là kết quả sau giải pháp, không thuộc hiện trạng
_AFTER_WORDS = ("tiết kiệm", "sau khi", "sau cải tạo", "sau giải pháp")


# dòng là hệ số quy đổi, đơn giá, giả thiết: không phải thông số đo tại hiện trường
_NOT_STATE_WORDS = ("nhiệt dung riêng", "khối lượng riêng", "nhiệt trị", "hệ số quy đổi",
                    "hệ số phát thải", "hệ số chiết khấu", "hiệu suất biến tần", "giá điện",
                    "đơn giá", "tỷ giá", "giả thiết", "giả định", "dự kiến", "quy đổi",
                    "phát thải")
FACT_LIMIT = 6


_TOTAL_HEAD = re.compile(r"^(tổng|tổng cộng|cộng)\b", re.I)
_COMPARE_HEAD = re.compile(r"^(trước|sau|hiện trạng|hiện tại|phương án|pa)(?![^\W\d_])", re.I)


def _value_cells(row, subheads=()) -> list:
    """Các ô số của hàng; bảng nhiều vị trí thì lấy mọi cột trừ cột TỔNG."""
    if not subheads or any(_COMPARE_HEAD.search(h) for h in subheads):
        # cột so sánh trước/sau, phương án: không phải vị trí, chỉ lấy cột đầu
        cells = row.cells[3:4]
    else:
        cells = [c for c, h in zip(row.cells[3:], subheads) if not _TOTAL_HEAD.search(h)]
    return [c for c in cells if is_num(c.value)]


def row_fact(row, subheads=()) -> str | None:
    """
    'Tên: giá trị đơn vị' của một hàng bảng kỹ thuật; None nếu không phải hàng thông số.

    Nhiều vị trí có giá trị khác nhau: 'Tên lần lượt a, b và c đơn vị'.
    """
    if row.is_group or row.is_total or len(row.cells) < 4:
        return None
    label, unit = row.text(1), row.text(2)
    values = [vn_num(c.value, c.decimals) for c in _value_cells(row, subheads)]
    if not label or not values:
        return None
    if len(set(values)) == 1:
        return f"{_cap(label)}: {_with_unit(values[0], unit)}"
    if norm_text(unit) == "%":
        values = [v + "%" for v in values]
        unit = ""
    listed = ", ".join(values[:-1]) + " và " + values[-1]
    return f"{_cap(label)} lần lượt {_with_unit(listed, unit)}"


def _shows_zero(cell) -> bool:
    """Số in ra chỉ toàn chữ số 0 (không có gì để nêu trong hiện trạng)."""
    return not re.search(r"[1-9]", vn_num(cell.value, cell.decimals))


def facts_from_tech(tech, limit: int = FACT_LIMIT) -> list[str]:
    """
    Các thông số đầu vào của bảng tính kỹ thuật, dạng 'Tên: giá trị đơn vị'.

    Lấy nhóm đầu tiên của bảng (thường là thông tin vận hành) và các nhóm nối
    tiếp có nhãn "hiện trạng"; dừng ở nhóm khác hoặc khi đủ `limit`.
    """
    if tech is None:
        return []
    out: list[str] = []
    groups = 0
    for r in tech.rows:
        if r.is_group:
            groups += 1
            if groups > 1 and "hiện trạng" not in r.text(1).lower():
                break
            continue
        fact = row_fact(r, tech.subheads)
        label = r.text(1).lower()
        if (fact is None or label.startswith("chọn") or all(map(_shows_zero, _value_cells(r, tech.subheads)))
                or any(w in label for w in _AFTER_WORDS + _NOT_STATE_WORDS)):
            continue
        out.append(fact)
        if len(out) >= limit:
            break
    return out


__all__ = ["Context", "SITE_NAMES", "site_terms", "localize", "current_state", "generic_name",
           "facts_from_tech", "row_fact"]
