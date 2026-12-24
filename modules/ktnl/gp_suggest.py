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

SYSTEMS = {"chieu_sang", "dieu_hoa", "chiller", "bom", "quat", "khi_nen", "lo_hoi", "dien",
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

# Phủ định xét trên câu còn dấu ("chưa thấy" khác "chưa thay")
_NEG_BEFORE = re.compile(
    r"không (?:phát hiện|có|thấy|còn|xuất hiện|ghi nhận|bị)"
    r"|chưa (?:thấy|phát hiện|ghi nhận|xuất hiện)"
    r"|đã (?:được )?(?:khắc phục|xử lý|bọc|lắp)"
    r"|đã (?:được )?(?:thay|chuyển)[^,]{0,40}?(?:toàn bộ|hoàn toàn|hết(?! hạn))"
    r"|(?:toàn bộ|hoàn toàn) (?:là )?(?:đèn )?led"
    r"|(?:toàn bộ|100 ?%)[^,]{0,30}?đã (?:được )?(?:thay|chuyển)")
_NEG_AFTER = re.compile(
    r"(?<!chưa )(?<!không )đã (?:được )?(?:khắc phục|bọc|xử lý|lắp|thay(?!(?: thế)? dần)"
    r"|chuyển(?!(?: đổi)? dần))|không (?:đáng kể|phát hiện)|không (?:có|còn) (?:nữa|hiện tượng)")
_STILL = re.compile(r"vẫn (?:còn|đang)")
_CLAUSE = re.compile(r"[.;!?](?!\d)|,(?!\d)|\btuy nhiên\b|\bnhưng\b")
# "dàn bay hơi" của máy lạnh không phải bẫy hơi
_NOISE = re.compile(r"(?:dan|nhiet do|ap suat) bay hoi")


def _strip(text: str) -> str:
    """Bỏ dấu, giữ nguyên số ký tự (đầu vào đã ở dạng NFC)."""
    return "".join(unicodedata.normalize("NFD", c)[0] for c in text).replace("đ", "d")


def _clean(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text[:MAX_TEXT]).split())


def _pattern(words) -> re.Pattern | None:
    if not words:
        return None
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(map(re.escape, words)) + r")(?![a-z0-9])")


@functools.lru_cache(maxsize=2)
def _load_rules(path: str, mtime: float) -> dict:
    with open(path, encoding="utf-8") as f:
        items = json.load(f)["items"]
    for rule in items.values():
        rule["_tk"] = _pattern(rule.get("tu_khoa"))
        rule["_kg"] = _pattern(rule.get("khong_gom"))
        rule["_ks"] = _pattern(rule.get("khao_sat"))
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
    """[(câu gốc, [(vế còn dấu, vế không dấu)])]."""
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
        clauses = []
        for part in _CLAUSE.split(text.lower()):
            plain = _NOISE.sub(lambda m: " " * len(m.group()), _strip(part))
            clauses.append((part, plain))
        out.append((text, clauses))
    if bad:
        warnings.append(f"Bỏ qua {bad} câu khảo sát không phải chuỗi.")
    return out


def _survey_hits(rule: dict, sentences: list) -> list:
    """Các câu có dấu hiệu khẳng định (không bị phủ định)."""
    pattern, hits = rule["_ks"], []
    if pattern is None:
        return hits
    for text, clauses in sentences:
        for part, plain in clauses:
            m = pattern.search(plain)
            if m and (_STILL.search(part) or not (_NEG_BEFORE.search(part[:m.start()])
                                                  or _NEG_AFTER.search(part[m.end():]))):
                hits.append(text)
                break
    return hits


def _matches(rule: dict, dev: dict) -> bool:
    if rule["_tk"] is None or not rule["_tk"].search(dev["_text"]):
        return False
    if rule["_kg"] is not None and rule["_kg"].search(dev["_text"]):
        return False
    return dev["he_thong"] in (None, "khac") or dev["he_thong"] in rule["he_thong"]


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


def _select(rule: dict, matched: list) -> dict:
    """
    Lọc thiết bị theo điều kiện.

    Trả {"devs", "unknown": [điều kiện bắt buộc chưa biết], "failed": lý do loại hoặc None}.
    """
    conds = rule["dieu_kien"]
    per_device = [c for c in conds if c["khoa"] != "so_thiet_bi" and c["bat_buoc"]]
    cluster = [c for c in conds if c["khoa"] == "so_thiet_bi"]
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
    if rejected and not sure and not maybe:
        dev, cond = rejected[0]
        more = f" và {len(rejected) - 1} thiết bị khác" if len(rejected) > 1 else ""
        key = cond["khoa"]
        if key == "bien_tan":
            actual = "đã có biến tần" if dev[key] else "chưa có biến tần"
        else:
            actual = f"{NUMBERS[key][0]} {_vn(dev[key])}{NUMBERS[key][1]}"
        return {"devs": [], "unknown": [], "failed":
                f"{dev['ten']}{more}: {actual}, trong khi cần {_cond_text(cond)}. {cond['ly_do']}"}
    everyone = sure + [(i, d) for i, d, _ in maybe]
    for devs, unknown in ((sure, []), (everyone, [c for _, _, cs in maybe for c in cs])):
        if not devs:
            continue
        states = [(c, _check_count(c, [d for _, d in devs])) for c in cluster]
        if not any(s is False for _, s in states):
            return {"devs": devs, "failed": None,
                    "unknown": unknown + [c for c, s in states if s is None]}
    if not everyone:
        return {"devs": [], "unknown": cluster + per_device, "failed": None}
    left = [d for _, d in everyone]
    count = sum(int(d["so_luong"] or 1) for d in left)
    cond = next(c for c in cluster if _check_count(c, left) is False)
    return {"devs": [], "unknown": [], "failed":
            f"Có {count} máy phù hợp loại, trong khi cần {_cond_text(cond)}. {cond['ly_do']}"}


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


def _fill(cells: dict, devs: list) -> tuple[dict, dict]:
    """Ô nhập lấy chắc chắn được từ thiết bị: {ô: số}, {ô: nguồn}."""
    units = []
    for d in devs:
        units += [d] * min(int(d["so_luong"] or 1), 20)
    values, sources = {}, {}
    for cell, spec in cells.items():
        value = source = None
        if spec.endswith("*tong"):
            key = spec[:-5]
            parts = [(d["so_luong"], 1 if key == "so_luong" else d[key]) for d in devs]
            if parts and all(n is not None and v is not None for n, v in parts):
                value = sum(n * v for n, v in parts)
                source = f"tổng của {', '.join(d['ten'] for d in devs[:5])}: {key}"
        elif "#" in spec:
            key, n = spec.split("#")
            if int(n) <= len(units) and units[int(n) - 1][key] is not None:
                value = units[int(n) - 1][key]
                source = f"{units[int(n) - 1]['ten']}: {key}"
        else:
            found = {d[spec] for d in devs}
            if len(found) == 1 and None not in found:
                value = found.pop()
                source = f"{devs[0]['ten']}: {spec}"
        if value is not None:
            values[cell] = value
            sources[cell] = source
    return values, sources


def _evaluate(sid: str, rule: dict, devices: list, sentences: list, industry) -> dict | None:
    """Một gợi ý (chưa có ô nhập), một mục không phù hợp {"ly_do"}, hoặc None."""
    wanted = rule.get("nganh")
    if wanted and industry and industry not in wanted:
        return None
    matched = [(i, d) for i, d in enumerate(devices) if _matches(rule, d)]
    hits = _survey_hits(rule, sentences)
    if not matched and not hits:
        # câu phủ định ("đã lắp điện mặt trời") là đã có câu trả lời, không hỏi lại
        answered = rule["_ks"] is not None and any(
            rule["_ks"].search(plain) for _, clauses in sentences for _, plain in clauses)
        if rule.get("luon_hoi") and devices and not answered:
            return {"muc": "can_xac_nhan", "diem": 0,
                    "ly_do": ["Hồ sơ chưa có thông tin để kết luận; nên hỏi đơn vị."],
                    "can_xac_nhan": [rule["luon_hoi"]], "_devs": [], "_idx": set()}
        return None
    if matched:
        chosen = _select(rule, matched)
        if chosen["failed"]:
            return {"loai_tru": chosen["failed"]}
    else:
        chosen = {"devs": [], "unknown": [c for c in rule["dieu_kien"] if c["bat_buoc"]]}
    devs = [d for _, d in chosen["devs"]]
    unknown = chosen["unknown"]
    proven = [c for c in rule["dieu_kien"] if c["bat_buoc"] and devs and c not in unknown]
    if rule.get("can_dau_hieu") and not hits and not any(
            c["khoa"] in ("tai_pct", "cosphi", "thdi_pct") for c in proven):
        return None

    score = (2 if devs else 0) + (3 if hits else 0) + 2 * len(proven)
    reasons = [_describe(d) for d in devs[:5]]
    if len(devs) > 5:
        reasons.append(f"Và {len(devs) - 5} thiết bị cùng loại khác.")
    reasons += [f"Đạt điều kiện {_cond_text(c)}: {c['ly_do']}" for c in proven]
    ask = []
    for cond in rule["dieu_kien"]:
        if cond["bat_buoc"] or not devs:
            continue
        states = ([_check_count(cond, devs)] if cond["khoa"] == "so_thiet_bi"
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
        names = [d["ten"] for d in devs if key != "so_thiet_bi" and d.get(key) is None][:5]
        ask.append(f"{', '.join(names) + ': ' if names else ''}{QUESTIONS[key]}? ({key})")
    if not devs:
        ask.append("Xác nhận thiết bị cụ thể liên quan: tên, số lượng, công suất, giờ chạy.")
    elif not hits and not proven:
        ask.append("Kiểm tra tại hiện trường: " + rule["dau_hieu"])
    if wanted and not industry:
        ask.append("Đơn vị có thuộc ngành phù hợp với giải pháp này không? (nganh)")
    mandatory_unknown = any(c["bat_buoc"] for c in chosen["unknown"])
    strong = (devs and not mandatory_unknown and (proven or hits) and not rule.get("than_trong")
              and not (wanted and not industry))
    return {"muc": "manh" if strong else "can_xac_nhan", "diem": score, "ly_do": reasons,
            "can_xac_nhan": ask, "_devs": devs, "_idx": {i for i, _ in chosen["devs"]}}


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
    industry = ho_so.get("nganh")
    industry = industry.strip() if isinstance(industry, str) and industry.strip() else None
    devices = _devices(ho_so.get("thiet_bi"), warnings)
    sentences = _sentences(ho_so.get("khao_sat"), warnings)
    rules = load_rules(calc_dir)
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
        values, sources = _fill({c: s for c, s in rule["dien_o"].items() if c in cells}, devs) \
            if devs else ({}, {})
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
