# -*- coding: utf-8 -*-
"""
Gợi ý giải pháp TKNL từ hồ sơ khảo sát (thiết bị, số đo, câu khảo sát).

Luật khớp nằm trong `gp_goi_y.json`. Mỗi gợi ý phải có căn cứ từ thiết bị hoặc câu khảo sát;
thiếu số liệu thì hạ mức "can_xac_nhan" kèm câu hỏi, không tự suy ra số.
"""
from __future__ import annotations

import functools
import json
import math
import os
import re
import unicodedata

from modules.ktnl import catalog, gp_engine, gp_workbook
from modules.ktnl.loader_gp import GP1_ID

RULES_FILE = "gp_goi_y.json"
MAX_DEVICES = 2000
MAX_SENTENCES = 2000
MAX_TEXT = 2000
MAX_NAME = 200

SYSTEMS = {"chieu_sang", "dieu_hoa", "chiller", "lanh", "bom", "quat", "khi_nen", "lo_hoi", "dien",
           "nuoc_thai", "dong_co", "nang_luong_tai_tao", "quan_ly", "khac"}
# khoá số của thiết bị: (nhãn, đơn vị, giá trị lớn nhất chấp nhận)
NUMBERS = {"so_luong": ("số lượng", "", 100000), "p_dinh_muc_kw": ("công suất định mức", " kW", 1e6),
           "p_do_kw": ("công suất đo", " kW", 1e6), "gio_ngay": ("số giờ chạy", " giờ/ngày", 24),
           "ngay_nam": ("số ngày chạy", " ngày/năm", 366),
           "he_so_su_dung": ("hệ số sử dụng", " %", 100), "tai_pct": ("mức tải", " %", 200),
           "cosphi": ("hệ số công suất", "", 1), "thdi_pct": ("sóng hài dòng điện", " %", 1000),
           "thdu_pct": ("sóng hài điện áp", " %", 100)}
QUESTIONS = {"bien_tan": "đã có biến tần hoặc điều khiển tốc độ chưa",
             "so_thiet_bi": "có bao nhiêu máy cùng loại trong cụm",
             "tai_pct": "mức tải thực tế bao nhiêu phần trăm",
             "cosphi": "hệ số công suất đo được bao nhiêu",
             "thdi_pct": "tổng biến dạng sóng hài dòng điện đo được bao nhiêu",
             "p_do_kw": "công suất điện đo được bao nhiêu kW",
             "p_dinh_muc_kw": "công suất định mức bao nhiêu kW",
             "gio_ngay": "chạy bao nhiêu giờ mỗi ngày"}
_OPS = {"=": lambda a, b: a == b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
        ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}

def _strip(text: str) -> str:
    """Bỏ dấu, giữ nguyên số ký tự (đầu vào đã ở dạng NFC)."""
    return "".join(unicodedata.normalize("NFD", c)[0] for c in text).replace("đ", "d")


def _clean(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text[:MAX_TEXT]).split())


def _rx(source: str) -> tuple:
    """Mẫu cho câu còn dấu và cho câu gõ không dấu, tra theo cờ `có dấu`."""
    return (re.compile(_strip(source)), re.compile(source))


# Phủ định xét trên câu còn dấu ("chưa thấy" khác "chưa thay")
_PERCEIVE_SRC = (r"(?:không|chưa) (?:hề )?(?:phát hiện|có|thấy|ghi nhận|xuất hiện|bị)\b"
                 r"|không (?:còn|sử dụng|dùng|xảy ra)\b")
# "không/chưa ..." đứng trước từ khoá, không bị chen bởi vế nguyên nhân hay hệ quả
_NEG_BEFORE = _rx(r"(?:" + _PERCEIVE_SRC + r")"
                  r"(?:(?!\b(?:nên|vì|do|phải|để|khiến|làm|gây|mà|biến tần)\b).){0,35}$"
                  r"|\b(?:không|chưa)(?: được| hề)? *$")
# "đã xử lý xong": chỉ loại này mới bị "vẫn còn" hoặc "một phần" lật lại
_DONE_BEFORE = _rx(
    r"đã (?:được )?(?:khắc phục|xử lý|bọc|lắp)"
    r"|đã (?:được )?(?:thay|chuyển)[^,]{0,40}?(?:toàn bộ|hoàn toàn|hết(?! hạn))"
    r"|(?:toàn bộ|hoàn toàn) (?:là )?(?:đèn )?led"
    r"|(?:toàn bộ|100 ?%)[^,]{0,30}?đã (?:được )?(?:thay|chuyển)")
_DONE_AFTER = _rx(
    r"(?<!chưa )(?<!không )đã (?:được )?(?:khắc phục|bọc|xử lý|lắp|thay(?!(?: thế)? dần)"
    r"|chuyển(?!(?: đổi)? dần))")
_REPLACED = _rx(r"(?<!chưa )đã (?:được )?thay(?: thế)?(?! dần)[^,]*? bằng\b")
_DONE_WORD = _rx(r"(?<!chưa )đã (?:được )?$")
_DONE_VERBS = ("boc", "chuyen", "thay", "lap", "khac phuc", "xu ly")
_NEG_AFTER = _rx(r"không (?:đáng kể|phát hiện|xảy ra)|không (?:có|còn) (?:nữa|hiện tượng)")
_PARTIAL = _rx(r"một phần|một số|(?<![\d.,])(?!100)\d{1,2}(?:[.,]\d+)? ?%"
               r"|đã (?:được )?lắp(?: đặt)?[^,]{0,30}?(?:từ|năm \d|cách đây)")
_STILL_BEFORE = _rx(r"vẫn (?:còn|đang)[^,]{0,30}$")
_STILL_AFTER = _rx(r"^[^,]{0,20}vẫn (?:còn|đang)")
# vế sau dấu phẩy có vị ngữ riêng thì không còn là phần liệt kê của phủ định trước đó
_NEW_CLAIM = _rx(r"\b(?:nhiều|lớn|nặng|vẫn|đang|có|bị|phát hiện|xuất hiện)\b")
_LIST_LEAD = re.compile(r" *(?:(?:\S+ ){0,4}(?:va|hay|hoac|cung nhu) )?")
# phủ định lan qua dấu phẩy: "không phát hiện ...", hoặc "không có" + hiện tượng xấu
_LISTING = _rx(r"(?:không|chưa) (?:hề )?(?:phát hiện|thấy|ghi nhận|xuất hiện|bị)\b|không (?:còn|xảy ra)\b"
               r"|(?:không|chưa) có (?:hiện tượng|tình trạng|dấu hiệu|vết|chỗ|điểm|rò|xì|hở|hư|sự cố)")
# vế mở đầu bằng thao tác vận hành là một câu kể mới
_ACTION_LEAD = re.compile(r" *(?:khep|tiet luu|xa bo|dong bot)\b")
_SENTENCE_END = re.compile(r"[.;!?](?!\d)|\btuy nhiên\b|\bnhưng\b")
_COMMA = re.compile(r",(?!\d)")
# "dàn bay hơi" của máy lạnh không phải bẫy hơi
_NOISE = re.compile(r"(?:dan|nhiet do|ap suat) bay hoi")
# máy nén lạnh không phải máy nén khí: che đi, trừ khi xét luật lạnh công nghiệp
_COLD = re.compile(r"may nen(?= (?:lanh|nh3|amoniac|kho lanh|chiller)\b)")
_HAVE = r"(?:đã có|đã trang bị|đã lắp(?: đặt)?|đã đầu tư|đã áp dụng|đang vận hành)"
_HAVE_GAP = r"(?:(?!kế hoạch|dự định|ý định|chủ trương|chưa|không)[^,]){0,40}?"

# Máy cùng một cụm: xét theo thứ tự, nhóm đầu tiên khớp; không khớp thì theo tên bỏ số hiệu
_KINDS = [(kind, re.compile(r"\b(?:" + words + r")\b")) for kind, words in (
    ("tủ bơm", "tu bom|tu dien bom|tu cap nguon bom"),
    ("máy nén khí", "may nen khi|may nen truc vit|tram khi nen|may nen piston"),
    ("bơm giải nhiệt", "bom giai nhiet|bom nuoc giai nhiet|bom cooling|bom lam mat chiller"),
    ("bơm nước lạnh", "bom nuoc lanh|bom chilled|bom lanh chiller"),
    ("bơm nước thải", "bom nuoc thai"), ("bơm giếng", "bom gieng|bom chim"),
    ("bơm tăng áp", "bom tang ap"), ("bơm trung chuyển", "bom trung chuyen"),
    ("bơm tuần hoàn", "bom tuan hoan"), ("máy biến áp", "may bien ap|mba"))]


def _pattern(words) -> re.Pattern | None:
    if not words:
        return None
    words = sorted({_strip(w) for w in words}, key=lambda w: (-len(w), w))
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(map(re.escape, words)) + r")(?![a-z0-9])")


def _phrases(words) -> tuple:
    """(mẫu không dấu, {dạng không dấu: cách viết có dấu}) cho từ khoá khảo sát."""
    exact: dict = {}
    for word in words or ():
        if _strip(word) != word:
            exact.setdefault(_strip(word), set()).add(word)
    return _pattern(words), exact


def _search(phrases: tuple, part: str, plain: str, accented: bool):
    """Các chỗ khớp; từ viết có dấu trong luật thì câu có dấu phải khớp đúng dấu."""
    pattern, exact = phrases
    for m in pattern.finditer(plain) if pattern else ():
        wanted = exact.get(m.group())
        if not (accented and wanted) or part[m.start():m.end()] in wanted:
            yield m


@functools.lru_cache(maxsize=2)
def _load_rules(path: str, mtime: float) -> dict:
    with open(path, encoding="utf-8") as f:
        items = json.load(f)["items"]
    for rule in items.values():
        rule["_tk"] = _pattern(rule.get("tu_khoa"))
        rule["_kg"] = _pattern(rule.get("khong_gom"))
        rule["_ks"] = _phrases(rule.get("khao_sat"))
        context = rule.get("ngu_canh") or {}
        rule["_chung"] = {_strip(w) for w in context.get("tu_chung", ())}
        rule["_nc"] = _phrases(context.get("can"))
        rule["_so_may"] = _pattern((rule.get("dung_so_may") or {}).get("tu_khoa"))
        have = rule.get("da_co")
        if have:
            objects = r"\b(?:" + "|".join(map(re.escape, have)) + r")\b"
            rule["_co"] = _rx(rf"(?<!chưa )(?<!không ){_HAVE}{_HAVE_GAP}{objects}"
                              rf"|{objects}{_HAVE_GAP}(?<!chưa )(?<!không ){_HAVE}")
    return items


def load_rules(calc_dir: str = gp_workbook.CALC_DIR) -> dict:
    path = os.path.join(calc_dir, RULES_FILE)
    return _load_rules(path, os.path.getmtime(path))


def _vn(value) -> str:
    if isinstance(value, bool):
        return "có" if value else "không"
    text = f"{value:,.2f}".rstrip("0").rstrip(".")
    return text.translate(str.maketrans(",.", ".,"))


def _devices(raw, warnings: list) -> list:
    """Chuẩn hoá danh sách thiết bị; giá trị sai thì cảnh báo và coi là chưa biết."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        warnings.append("'thiet_bi' phải là một mảng; đã bỏ qua.")
        return []
    if len(raw) > MAX_DEVICES:
        warnings.append(f"Chỉ xét {MAX_DEVICES} thiết bị đầu tiên.")
    out = []
    for i, item in enumerate(raw[:MAX_DEVICES], 1):
        if not isinstance(item, dict):
            warnings.append(f"Thiết bị thứ {i} không phải đối tượng; đã bỏ qua.")
            continue
        name, kind, source = (_clean(item.get(k))[:MAX_NAME] if isinstance(item.get(k), str) else ""
                              for k in ("ten", "loai", "nguon"))
        dev = {"ten": name or kind or f"Thiết bị {i}", "nguon": source}

        def warn(key, why):
            warnings.append(f"{dev['ten']}: '{key}' {why}; coi là chưa biết.")

        system = item.get("he_thong")
        if system is not None and not (isinstance(system, str) and system in SYSTEMS):
            warn("he_thong", "không thuộc danh sách hệ thống")
            system = None
        dev["he_thong"] = system
        for key, (_label, _unit, top) in NUMBERS.items():
            value = item.get(key)
            if value is not None:
                value = gp_engine._number(value)
                if value is None:
                    warn(key, "không phải số")
                elif not 0 <= value <= top:
                    warn(key, "nằm ngoài khoảng hợp lý")
                    value = None
            dev[key] = value
        vfd = item.get("bien_tan")
        if vfd is not None and not isinstance(vfd, bool):
            warn("bien_tan", "phải là true hoặc false")
            vfd = None
        dev["bien_tan"] = vfd
        rated, measured = dev["p_dinh_muc_kw"], dev["p_do_kw"]
        if rated and measured is not None and measured > 1.3 * rated:
            warnings.append(f"{dev['ten']}: công suất đo {_vn(measured)} kW lớn hơn 1,3 lần định "
                            f"mức {_vn(rated)} kW; không dùng hai số này.")
            dev["p_dinh_muc_kw"] = dev["p_do_kw"] = None
        text = _strip(f"{name} {kind}".lower())
        dev["_text"] = text
        out.append(dev)
    return out


def _sentences(raw, warnings: list) -> list:
    """[(câu gốc, có dấu, [đoạn: [(vế còn dấu, vế không dấu)]])]; vế cách nhau bởi dấu phẩy."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        warnings.append("'khao_sat' phải là một mảng câu; đã bỏ qua.")
        return []
    if len(raw) > MAX_SENTENCES:
        warnings.append(f"Chỉ xét {MAX_SENTENCES} câu khảo sát đầu tiên.")
    out, bad = [], 0
    for item in raw[:MAX_SENTENCES]:
        if not isinstance(item, str):
            bad += 1
            continue
        text = _clean(item)
        low = text.lower()
        segments = [[(part, _NOISE.sub(lambda m: " " * len(m.group()), _strip(part)))
                     for part in _COMMA.split(segment)] for segment in _SENTENCE_END.split(low)]
        out.append((text, _strip(low) != low, segments))
    if bad:
        warnings.append(f"Bỏ qua {bad} câu khảo sát không phải chuỗi.")
    return out


def _negated(part: str, m: re.Match, accented: bool) -> bool:
    """Từ khoá khớp tại `m` trong vế này bị phủ định hoặc nói về việc đã làm xong."""
    before, after = part[:m.start()], part[m.end():]
    if _NEG_BEFORE[accented].search(before) or _NEG_AFTER[accented].search(after):
        return True
    replaced = _REPLACED[accented].search(part)
    done = (_DONE_BEFORE[accented].search(before) or _DONE_AFTER[accented].search(after)
            or (replaced and replaced.start() <= m.start())
            or (m.group().startswith(_DONE_VERBS) and _DONE_WORD[accented].search(before)))
    return bool(done) and not (_PARTIAL[accented].search(part)
                               or _STILL_BEFORE[accented].search(before)
                               or _STILL_AFTER[accented].search(after))


def _survey_hits(rule: dict, sentences: list) -> list:
    """Các câu có dấu hiệu khẳng định, đúng ngữ cảnh hệ thống."""
    hits = []
    for text, accented, segments in sentences:
        if not rule.get("dung_he_thong"):
            segments = [[(part, _COLD.sub(lambda m: " " * len(m.group()), plain))
                         for part, plain in seg] for seg in segments]
        context = any(True for seg in segments for part, plain in seg
                      for _ in _search(rule["_nc"], part, plain, accented))
        found = False
        for segment in segments:
            listed = False  # đang ở trong chuỗi liệt kê sau "không phát hiện ..."
            for part, plain in segment:
                claim = _NEW_CLAIM[accented].search(part)
                for m in _search(rule["_ks"], part, plain, accented):
                    carried = listed and not claim and not _ACTION_LEAD.match(plain) \
                        and _LIST_LEAD.fullmatch(plain[:m.start()])
                    if (m.group() in rule["_chung"] and not context) or carried \
                            or _negated(part, m, accented):
                        continue
                    found = True
                listed = bool(_LISTING[accented].search(part)
                              or (listed and not claim and len(part.split()) <= 4))
        if found:
            hits.append(text)
    return hits


def _already_has(rule: dict, sentences: list) -> bool:
    return "_co" in rule and any(
        rule["_co"][accented].search(part) and not _PARTIAL[accented].search(part)
        for _, accented, segments in sentences for seg in segments for part, _ in seg)


def _matches(rule: dict, dev: dict) -> bool:
    if rule["_tk"] is None or not rule["_tk"].search(dev["_text"]):
        return False
    if rule["_kg"] is not None and rule["_kg"].search(dev["_text"]):
        return False
    if dev["he_thong"] in rule["he_thong"]:
        return True
    return dev["he_thong"] in (None, "khac") and not rule.get("dung_he_thong")


def _check(cond: dict, value):
    """True / False / None (chưa biết)."""
    return None if value is None else _OPS[cond["phep"]](value, cond["gia_tri"])


def _count(devs: list):
    if any(d["so_luong"] is None for d in devs):
        return None
    return int(sum(d["so_luong"] for d in devs))


def _check_count(cond: dict, devs: list):
    """Điều kiện số máy; chưa đủ `so_luong` thì chỉ kết luận được từ cận dưới (mỗi dòng ≥ 1 máy)."""
    count = _count(devs)
    if count is not None:
        return _check(cond, count)
    least = int(sum(d["so_luong"] or 1 for d in devs))
    if cond["phep"] in (">", ">="):
        return True if _check(cond, least) else None
    return False if least > cond["gia_tri"] else None


def _cond_text(cond: dict) -> str:
    key = cond["khoa"]
    label = {"bien_tan": "biến tần", "so_thiet_bi": "số máy"}.get(key) or NUMBERS[key][0]
    unit = NUMBERS.get(key, ("", "", 0))[1]
    if key == "bien_tan":
        return "đã có biến tần" if cond["gia_tri"] else "chưa có biến tần"
    phep = {"=": "bằng", "<": "dưới", "<=": "không quá", ">": "trên", ">=": "từ"}[cond["phep"]]
    return f"{label} {phep} {_vn(cond['gia_tri'])}{unit}"


def _is_cluster(rule: dict) -> bool:
    """Luật phụ thuộc số máy trong cụm ("ít nhất một máy" thì không tính)."""
    return any(c["khoa"] == "so_thiet_bi" and not (c["phep"] == ">=" and c["gia_tri"] <= 1)
               for c in rule["dieu_kien"])


def _kind(text: str) -> str | None:
    return next((k for k, rx in _KINDS if rx.search(text)), None)


def _named_in(hits: list, matched: list) -> list:
    """Chỉ giữ thiết bị mà câu khảo sát gọi đúng kiểu hoặc đúng tên; không có thì trả rỗng."""
    texts = [_strip(text.lower()) for text in hits]
    kinds = {k for k, rx in _KINDS for t in texts if rx.search(t)}
    return [(i, d) for i, d in matched
            if _kind(d["_text"]) in kinds or any(_strip(d["ten"].lower()) in t for t in texts)]


def _clusters(matched: list) -> list:
    groups: dict = {}
    for i, dev in matched:
        kind = _kind(dev["_text"]) or " ".join(re.sub(r"\bso\b|[\d#().-]+", " ", dev["_text"]).split())
        groups.setdefault((dev["he_thong"], kind), []).append((i, dev))
    return list(groups.values())


def _select(rule: dict, matched: list) -> dict:
    """
    Lọc một nhóm thiết bị theo điều kiện; số máy đếm trước khi lọc biến tần.

    Trả {"devs", "unknown": [điều kiện bắt buộc chưa biết], "failed": lý do loại hoặc None}.
    """
    conds = rule["dieu_kien"]
    per_device = [c for c in conds if c["khoa"] != "so_thiet_bi" and c["bat_buoc"]]
    sure, maybe, rejected = [], [], []
    for i, dev in matched:
        states = [(c, _check(c, dev.get(c["khoa"]))) for c in per_device]
        bad = [c for c, s in states if s is False]
        if bad:
            rejected.append((dev, bad[0]))
        elif any(s is None for _, s in states):
            maybe.append((i, dev, [c for c, s in states if s is None]))
        else:
            sure.append((i, dev))
    if not sure and not maybe:
        dev, cond = rejected[0]
        more = f" và {len(rejected) - 1} thiết bị khác" if len(rejected) > 1 else ""
        key = cond["khoa"]
        if key == "bien_tan":
            actual = "đã có biến tần" if dev[key] else "chưa có biến tần"
        else:
            actual = f"{NUMBERS[key][0]} {_vn(dev[key])}{NUMBERS[key][1]}"
        return {"devs": [], "unknown": [], "failed":
                f"{dev['ten']}{more}: {actual}, trong khi cần {_cond_text(cond)}. {cond['ly_do']}"}
    # luật cho máy chưa biến tần vẫn đếm máy đã biến tần trong cụm; trượt điều kiện khác thì không
    members = [d for _, d in matched
               if all((c["khoa"] == "bien_tan" and not c["gia_tri"]) or _check(c, d.get(c["khoa"])) is not False
                      for c in per_device)]
    states = [(c, _check_count(c, members)) for c in conds if c["khoa"] == "so_thiet_bi"]
    for cond, state in states:
        if state is False and cond["bat_buoc"]:
            count = sum(int(d["so_luong"] or 1) for d in members)
            return {"devs": [], "unknown": [], "failed":
                    f"Có {count} máy cùng loại, trong khi cần {_cond_text(cond)}. {cond['ly_do']}"}
    # cụm máy còn máy chưa rõ thì cả cụm phải hỏi lại
    use_maybe = maybe if not sure or _is_cluster(rule) else []
    devs = sorted(sure + [(i, d) for i, d, _ in use_maybe], key=lambda pair: pair[0])
    return {"devs": devs, "failed": None,
            "unknown": [c for _, _, cs in use_maybe for c in cs]
            + [c for c, s in states if s is None],
            "wrong_size": any(s is False for _, s in states)}


def _describe(dev: dict) -> str:
    parts = []
    for key in ("so_luong", "p_dinh_muc_kw", "p_do_kw", "gio_ngay", "tai_pct", "cosphi", "thdi_pct"):
        if dev[key] is not None:
            label, unit, _ = NUMBERS[key]
            parts.append(f"{label} {_vn(dev[key])}{unit}")
    if dev["bien_tan"] is not None:
        parts.append("đã có biến tần" if dev["bien_tan"] else "chưa có biến tần")
    source = f" (nguồn: {dev['nguon']})" if dev["nguon"] else ""
    return f"{dev['ten']}: {', '.join(parts) or 'chưa có số liệu'}{source}."


def _potential(devs: list) -> float:
    total = 0.0
    for d in devs:
        kw = d["p_do_kw"] if d["p_do_kw"] is not None else d["p_dinh_muc_kw"]
        total += (kw or 0) * (d["gio_ngay"] or 0) * (d["so_luong"] or 1)
    return total


def _fill(cells: dict, filters: dict, devs: list, station: list) -> tuple[dict, dict]:
    """
    Ô nhập lấy chắc chắn được từ thiết bị: {ô: số}, {ô: nguồn}.

    `station` là mọi máy của cụm (dùng khi đếm số máy). `filters` {ô: "từ" | "!từ"} chỉ lấy thiết bị
    có (hoặc không có) từ đó trong tên/loại, "^từ" là tên mở đầu bằng từ đó; ô cộng dồn để trống nếu có máy bị bỏ ra.
    """
    values, sources = {}, {}
    for cell, spec in cells.items():
        value = source = None
        word = filters.get(cell, "")
        everyone = station if spec == "so_luong*tong" else devs
        pool = everyone
        if word:
            has = re.compile(r"\b" + re.escape(word.lstrip("!^")) + r"\b")
            find = has.match if word.startswith("^") else has.search
            pool = [d for d in everyone if bool(find(d["_text"])) != word.startswith("!")]
        units = []
        for d in pool:
            units += [d] * min(int(d["so_luong"] or 1), 20)
        if spec.endswith("*tong"):
            key = spec[:-5]
            parts = [(d["so_luong"], 1 if key == "so_luong" else d[key]) for d in pool]
            if len(pool) != len(everyone):
                parts = []
            if parts and all(n is not None and v is not None for n, v in parts):
                value = sum(n * v for n, v in parts)
                source = f"tổng của {', '.join(d['ten'] for d in pool[:5])}: {key}"
        elif "#" in spec:
            key, n = spec.split("#")
            if int(n) <= len(units) and units[int(n) - 1][key] is not None:
                value = units[int(n) - 1][key]
                source = f"{units[int(n) - 1]['ten']}: {key}"
        else:
            found = {d[spec] for d in pool}
            if len(found) == 1 and None not in found:
                value = found.pop()
                source = f"{pool[0]['ten']}: {spec}"
        if value is not None:
            values[cell] = value
            sources[cell] = source
    return values, sources


def _evaluate(sid: str, rule: dict, devices: list, sentences: list, industry) -> dict | None:
    """Một gợi ý (chưa có ô nhập), một mục không phù hợp {"ly_do"}, hoặc None."""
    wanted = rule.get("nganh")
    if wanted and industry and industry not in wanted:
        return None
    if _already_has(rule, sentences):
        return None
    matched = [(i, d) for i, d in enumerate(devices) if _matches(rule, d)]
    if rule["_so_may"] is not None:  # từ khoá chỉ nhận khi có đúng số máy (vị trí lọc)
        limited = [(i, d) for i, d in matched if rule["_so_may"].search(d["_text"])
                   and all(_check(c, d.get(c["khoa"])) is not False for c in rule["dieu_kien"]
                           if c["bat_buoc"] and c["khoa"] != "so_thiet_bi")]
        if sum(int(d["so_luong"] or 1) for _, d in limited) != rule["dung_so_may"]["so_may"]:
            matched = [(i, d) for i, d in matched if not rule["_so_may"].search(d["_text"])]
    hits = _survey_hits(rule, sentences)
    vague = False  # câu khảo sát không cho biết nói về máy nào trong nhiều kiểu máy
    if matched and hits and rule.get("can_dau_hieu"):
        named = _named_in(hits, matched)
        systems = {d["he_thong"] for _, d in matched}
        kinds = {_kind(d["_text"]) for d in devices if d["he_thong"] in systems}
        vague = not named and len(kinds) > 1
        matched = named or matched
    if not matched and not hits:
        # câu phủ định ("đã lắp điện mặt trời") là đã có câu trả lời, không hỏi lại
        answered = any(True for _, accented, segments in sentences for seg in segments
                       for part, plain in seg
                       for _ in _search(rule["_ks"], part, plain, accented))
        if rule.get("luon_hoi") and devices and not answered:
            return {"muc": "can_xac_nhan", "diem": 0,
                    "ly_do": ["Hồ sơ chưa có thông tin để kết luận; nên hỏi đơn vị."],
                    "can_xac_nhan": [rule["luon_hoi"]], "_devs": [], "_idx": set(), "_station": []}
        return None
    station: list = []
    if matched:
        groups = _clusters(matched) if _is_cluster(rule) else [matched]
        options = [(_select(rule, group), group) for group in groups]
        usable = [o for o in options if not o[0]["failed"]]
        if not usable:
            return {"loai_tru": options[0][0]["failed"]}
        chosen, group = min(usable, key=lambda o: (
            bool(o[0]["unknown"]), -_potential([d for _, d in o[0]["devs"]])))
        station = [d for _, d in group]
    else:
        chosen = {"devs": [], "unknown": [c for c in rule["dieu_kien"] if c["bat_buoc"]]}
    vague = vague or chosen.get("wrong_size", False)
    unknown = chosen["unknown"]
    devs = [d for _, d in chosen["devs"]]
    proven = [c for c in rule["dieu_kien"] if c["bat_buoc"] and devs and c not in unknown]
    # công suất đo dưới nửa định mức là lý do để hỏi mức tải, không tự suy ra mức tải
    low = [d for d in devs if d["tai_pct"] is None and d["p_do_kw"] is not None
           and d["p_dinh_muc_kw"] and d["p_do_kw"] < 0.5 * d["p_dinh_muc_kw"]] \
        if any(c["khoa"] == "tai_pct" for c in rule["dieu_kien"]) else []
    if rule.get("can_dau_hieu") and not hits and not any(
            c["khoa"] in ("tai_pct", "cosphi", "thdi_pct") for c in proven):
        if not low:
            return None
        devs = low  # chỉ những máy có số đo thấp là có căn cứ

    score = (2 if devs else 0) + (3 if hits else 0) + 2 * len(proven)
    reasons = [_describe(d) for d in devs[:5]]
    if len(devs) > 5:
        reasons.append(f"Và {len(devs) - 5} thiết bị cùng loại khác.")
    reasons += [f"Đạt điều kiện {_cond_text(c)}: {c['ly_do']}" for c in proven]
    ask = []
    for cond in rule["dieu_kien"]:
        if cond["bat_buoc"] or not devs:
            continue
        states = ([_check_count(cond, station)] if cond["khoa"] == "so_thiet_bi"
                  else [_check(cond, d[cond["khoa"]]) for d in devs])
        if True in states:
            score += 1
        elif None in states:
            unknown = unknown + [cond]
        else:
            score -= 1
            reasons.append(f"Lưu ý: chưa đạt {_cond_text(cond)}. {cond['ly_do']}")
    reasons += [f"Khảo sát ghi nhận: \"{text[:300]}\"" for text in hits[:3]]
    for key in dict.fromkeys(c["khoa"] for c in unknown):
        names = [d["ten"] for d in devs if key != "so_thiet_bi" and d.get(key) is None
                 and not (key == "tai_pct" and d in low)][:5]
        if key == "tai_pct" and low and not names:
            continue  # hỏi kèm số đo ở dưới
        ask.append(f"{', '.join(names) + ': ' if names else ''}{QUESTIONS[key]}? ({key})")
    ask += [f"{d['ten']}: công suất đo {_vn(d['p_do_kw'])} kW dưới một nửa định mức "
            f"{_vn(d['p_dinh_muc_kw'])} kW; xác nhận mức tải thực tế? (tai_pct)" for d in low[:5]]
    if vague:
        ask.append("Xác định máy áp dụng và công suất từng máy trước khi tính.")
    if not devs:
        ask.append("Xác nhận thiết bị cụ thể liên quan: tên, số lượng, công suất, giờ chạy.")
    elif not hits and not proven:
        ask.append("Kiểm tra tại hiện trường: " + rule["dau_hieu"])
    if wanted and not industry:
        ask.append("Đơn vị có thuộc ngành phù hợp với giải pháp này không? (nganh)")
    mandatory_unknown = any(c["bat_buoc"] for c in chosen["unknown"])
    strong = (devs and not mandatory_unknown and (proven or hits) and not vague and not rule.get("than_trong")
              and not (wanted and not industry))
    return {"muc": "manh" if strong else "can_xac_nhan", "diem": score, "ly_do": reasons,
            "can_xac_nhan": ask, "_devs": devs, "_vague": vague,
            # luật cụm: trùng khi cùng cụm máy, dù chọn máy khác nhau trong cụm
            "_idx": {i for i, d in enumerate(devices)
                     if any(d is x for x in (station if _is_cluster(rule) else devs))},
            "_station": station if _is_cluster(rule) else devs}


def _industry(raw, rules: dict, warnings: list):
    """Mã ngành đã biết ("Nhà máy" → "nha_may"); không nhận ra thì coi là chưa biết."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    code = "_".join(re.split(r"[\s_-]+", _strip(_clean(raw).lower())))
    known = {"benh_vien", "nha_may", "toa_nha", "khach_san", "truong_hoc", "van_phong", "sieu_thi"}
    known.update(n for r in rules.values() for n in r.get("nganh") or ())
    if code in known:
        return code
    warnings.append(f"Không nhận ra ngành '{_clean(raw)[:MAX_NAME]}'; coi là chưa biết.")
    return None


def suggest(ho_so, toi_da=None, *, catalog_path: str = catalog.CATALOG_PATH,
            calc_dir: str = gp_workbook.CALC_DIR) -> dict:
    """
    Gợi ý giải pháp cho một hồ sơ khảo sát.

    Args:
        ho_so: {"nganh", "thiet_bi": [...], "khao_sat": [câu], ...}; khoá lạ được bỏ qua.
        toi_da: số giải pháp tối đa trả về (None là tất cả).

    Raises:
        ValueError: ho_so không phải đối tượng hoặc toi_da không phải số nguyên dương.
    """
    if not isinstance(ho_so, dict):
        raise ValueError("Hồ sơ (ho_so) phải là một đối tượng JSON.")
    if toi_da is not None and (type(toi_da) is not int or toi_da < 1):
        raise ValueError("Số giải pháp tối đa (toi_da) phải là số nguyên dương.")
    warnings: list[str] = []
    devices = _devices(ho_so.get("thiet_bi"), warnings)
    sentences = _sentences(ho_so.get("khao_sat"), warnings)
    rules = load_rules(calc_dir)
    industry = _industry(ho_so.get("nganh"), rules, warnings)
    entries = {e["id"]: e for e in catalog.load_catalog(catalog_path).get("solutions", [])}

    found, rejected = [], []
    for order, (sid, entry) in enumerate(entries.items()):
        rule = rules.get(sid)
        if rule is None or sid == GP1_ID:
            continue
        result = _evaluate(sid, rule, devices, sentences, industry)
        if result is None:
            continue
        if "loai_tru" in result:
            rejected.append({"id": sid, "ly_do": result["loai_tru"]})
            continue
        result.update(id=sid, ten=entry["name"], nhom_danh_muc=entry.get("category_name") or "")
        result["_key"] = (result["muc"] != "manh", bool(rule.get("than_trong")), -result["diem"],
                          -_potential(result["_devs"]), order)
        found.append(result)
    found.sort(key=lambda r: r["_key"])

    kept: list = []
    for item in found:
        group = rules[item["id"]].get("nhom_trung")
        rival = group and next(
            (k for k in kept if rules[k["id"]].get("nhom_trung") == group
             and (not k["_idx"] or not item["_idx"] or k["_idx"] & item["_idx"])), None)
        if rival:
            rival["thay_the"].append(item["id"])
        else:
            item["thay_the"] = []
            kept.append(item)

    base = {"muc": "manh" if devices or sentences else "can_xac_nhan", "diem": 1, "_devs": [],
            "ly_do": ["Giải pháp quản lý nội vi áp dụng cho mọi đơn vị."], "can_xac_nhan": [],
            "thay_the": [], "id": GP1_ID, "ten": gp_workbook.GP1_NAME, "nhom_danh_muc": ""}
    output = []
    for item in [base, *kept][:toi_da]:
        sid = item["id"]
        rule = rules[sid]
        schema = gp_engine.input_schema(sid, catalog_path=catalog_path, calc_dir=calc_dir)["o"]
        cells = {o["o"] for o in schema}
        devs = item["_devs"]
        fill = {c: spec for c, spec in rule["dien_o"].items() if c in cells
                # chưa rõ máy nào thì không điền công suất và số máy
                and not (item.get("_vague") and (spec.startswith("p_") or spec.endswith("*tong")))}
        values, sources = _fill(fill,
                                rule.get("loc_o") or {}, devs, item["_station"]) if devs else ({}, {})
        output.append({
            "id": sid, "ten": item["ten"], "nhom_danh_muc": item["nhom_danh_muc"],
            "muc": item["muc"], "diem": item["diem"], "thiet_bi": [d["ten"] for d in devs],
            "ly_do": item["ly_do"], "can_xac_nhan": item["can_xac_nhan"],
            "nhap": values, "nguon_nhap": sources,
            "thieu": [{"o": o["o"], "nhan": o["nhan"], "don_vi": o["don_vi"]} for o in schema
                      if o["loai"] == "nhap" and o["o"] not in values],
            "thay_the": item["thay_the"], "than_trong": rule.get("than_trong"),
            "do_xac_minh": rule["do_xac_minh"]})
    return {"giai_phap": output, "khong_phu_hop": rejected, "canh_bao": warnings}
