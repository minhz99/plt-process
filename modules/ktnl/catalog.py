# -*- coding: utf-8 -*-
"""
Danh mục giải pháp tiết kiệm năng lượng.

Danh mục được dựng từ thư viện Excel giải pháp của phòng kỹ thuật và lưu ở
`static/ktnl-template/gp_catalog.json`. File JSON là nguồn chính, đã được chuẩn
hoá: tên giải pháp tổng quát, thứ tự trình bày nằm ở khoá `order`, còn tên cũ
(tên theo công trình mẫu, tên sheet, tên file) được giữ trong `aliases` để file
Excel của dự án đặt tên cũ vẫn ghép đúng mục.
Module này nạp danh mục, cho phép tìm kiếm và ghép tên giải pháp trong file
Excel của dự án với mục tương ứng trong danh mục.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache

from modules.ktnl import localize, narrative

CATALOG_PATH = os.path.join("static", "ktnl-template", "gp_catalog.json")

# Điểm ghép tối thiểu để tự chèn nội dung mô tả của thư viện vào báo cáo.
NARRATIVE_MIN_SCORE = 0.55

# Vị trí thực hiện mặc định theo nhóm giải pháp.
DEFAULT_LOCATION = {
    "khi-nen": "Hệ thống khí nén",
    "bom": "Hệ thống bơm",
    "quat": "Hệ thống quạt",
    "nhiet": "Hệ thống nhiệt",
    "lanh": "Hệ thống lạnh và điều hòa",
    "chieu-sang": "Hệ thống chiếu sáng",
    "dien": "Hệ thống điện",
    "nlmt": "Toàn Công ty",
    "khac": "Toàn Công ty",
}

# Từ khoá đặc trưng giúp ghép tên giải pháp với nhóm khi tên viết khác nhau.
CATEGORY_KEYWORDS = {
    "khi-nen": ("khi nen", "may nen khi", "mnk", "ro ri khi", "air compressor",
                "khong ton that khi"),
    "bom": ("bom", "pump"),
    "quat": ("quat", "fan", "blower", "may thoi khi"),
    "nhiet": ("lo hoi", "hoi nuoc", "nhiet thai", "khoi thai", "bao on", "gia nhiet",
              "nuoc ngung", "bom nhiet", "bay hoi bi ro", "thay the bay hoi"),
    "lanh": ("chiller", "dieu hoa", "kho lanh", "giai nhiet", "dan ngung", "tich lanh"),
    "chieu-sang": ("chieu sang", "den", "led", "huynh quang", "anh sang"),
    "dien": ("song hai", "sóng hài", "cosphi", "cos phi", "tu bu", "bu cong suat",
             "tram dien", "bms", "khu hai", "luu tru dien", "may bien ap",
             "giam sat dien nang"),
    "nlmt": ("mat troi", "solar", "nlmt", "dien mt"),
    "khac": ("xe nang dau", "xe nang dien"),
}

# Từ không mang nghĩa phân biệt khi so khớp tên giải pháp.
STOPWORDS = {
    "giai", "phap", "cac", "cho", "va", "voi", "tai", "cua", "he", "thong", "lap",
    "dat", "su", "dung", "thuc", "hien", "tang", "cuong", "giam", "nang", "cao",
    "tiet", "kiem", "nang", "luong", "dien", "mot", "so", "bo", "may", "thiet", "bi",
}


def _score(nt: set[str], et: set[str], guessed: str | None, cat: str | None) -> float:
    """Điểm ghép giữa tập từ khoá của tên cần ghép và tập từ khoá của một mục."""
    inter = len(nt & et)
    if not inter:
        return 0.0
    score = inter / len(nt | et)                # hệ số Jaccard
    score += 0.25 * inter / len(nt)             # thưởng khi phủ hết từ khoá của tên
    if guessed and cat == guessed:
        score += 0.12
    return score


def no_accent(s: str) -> str:
    """Bỏ dấu tiếng Việt và đưa về chữ thường để so khớp."""
    s = unicodedata.normalize("NFD", (s or "").strip().lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s.replace("đ", "d"))


def tokens(s: str) -> set[str]:
    """Tách chuỗi thành tập từ khoá để so khớp."""
    words = re.findall(r"[a-z0-9]+", no_accent(s))
    return {w for w in words if len(w) > 1 and w not in STOPWORDS}


@dataclass
class Match:
    """Kết quả ghép một tên giải pháp với danh mục."""
    entry: dict | None = None
    score: float = 0.0
    alternatives: list[dict] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Ghép đủ tin cậy để dùng tự động."""
        return self.entry is not None and self.score >= 0.34

    @property
    def narr_ok(self) -> bool:
        """Đủ khớp để tự điền nội dung mô tả; ngưỡng cao hơn vì chèn sai nội dung tệ hơn bỏ trống."""
        return self.entry is not None and self.score >= NARRATIVE_MIN_SCORE

    @property
    def category(self) -> str | None:
        """Nhóm của mục đã ghép."""
        return self.entry.get("category") if self.entry else None


@lru_cache(maxsize=4)
def load_catalog(path: str = CATALOG_PATH) -> dict:
    """
    Nạp danh mục giải pháp từ file JSON.

    Trả về danh mục rỗng nếu chưa có file, để module vẫn chạy bình thường.
    """
    if not os.path.isfile(path):
        return {"version": 0, "categories": [], "solutions": []}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    _merge_narratives(data, path)
    order = data.get("order")
    if isinstance(order, list):
        rank = {sid: i for i, sid in enumerate(order)}
        data["solutions"].sort(key=lambda e: rank.get(e.get("id"), len(rank)))   # sort ổn định
    titles = narrative.load(narrative.path_beside(path)).get("items", {})
    for i, e in enumerate(data.get("solutions", [])):
        e["_order"] = i
        e["_tokens"] = tokens(e.get("name", "")) | tokens(e.get("file", ""))
        # tên cũ của mục (aliases) vẫn ghép được khi file Excel của dự án đặt tên cũ
        e["_atokens"] = [t for t in (tokens(a) for a in e.get("aliases", [])) if t]
        e["_stokens"] = e["_tokens"].union(*e["_atokens"])
        rec = titles.get(e.get("narrative") or "")
        # tên giải pháp trong file mô tả thường sát cách gọi của báo cáo hơn tên sheet Excel
        e["_ttokens"] = tokens(rec.get("title", "")) if rec and not e.get("narrative_only") else set()
        # tên trong thư viện đặt theo công trình mẫu (mã, số hiệu thiết bị, tên xưởng):
        # hiển thị và đưa vào báo cáo tên trung tính, giữ tên gốc để tra cứu
        e["source_name"] = e.get("name", "")
        e["name"] = localize.generic_name(e["source_name"])
    return data


def _merge_narratives(data: dict, path: str) -> None:
    """
    Gắn nội dung mô tả vào danh mục.

    Mục có file mô tả nhận khoá `narrative`. Các giải pháp chỉ có file mô tả mà
    không có Excel mẫu được thêm vào danh mục với cờ `narrative_only`.
    """
    nd = narrative.load(narrative.path_beside(path))
    items = nd.get("items", {})
    by_cat = nd.get("by_catalog", {})
    sols = data.setdefault("solutions", [])
    for e in sols:
        e["narrative"] = by_cat.get(e.get("id"))
    cats = {c["id"]: c for c in data.get("categories", [])}
    for key, rec in items.items():
        if rec.get("catalog_id"):
            continue
        cid = rec.get("category") or "khac"
        sols.append({
            "id": key, "name": rec.get("name") or rec.get("title") or key,
            "category": cid, "category_name": rec.get("category_name", ""),
            "file": rec.get("source", ""), "n_params": 0, "n_inputs": 0,
            "groups": [], "capex": [], "lifetime": None,
            "aliases": list(rec.get("aliases", [])),
            "narrative": key, "narrative_only": True,
        })
        if cid not in cats:
            cats[cid] = {"id": cid, "name": rec.get("category_name") or cid, "count": 0}
            data.setdefault("categories", []).append(cats[cid])
    for c in cats.values():
        c["count"] = sum(1 for e in sols if e.get("category") == c["id"])


def categories(path: str = CATALOG_PATH) -> list[dict]:
    """Danh sách nhóm giải pháp kèm số lượng."""
    return load_catalog(path).get("categories", [])


def search(query: str = "", category: str = "", limit: int = 200,
           path: str = CATALOG_PATH) -> list[dict]:
    """
    Tìm giải pháp trong danh mục theo từ khoá và nhóm.

    Args:
        query: Từ khoá tìm kiếm, không phân biệt dấu và hoa thường.
        category: Mã nhóm, để trống thì lấy mọi nhóm.

    Returns:
        list[dict]: Các mục khớp, mục giống nhất đứng trước.
    """
    data = load_catalog(path)
    q = no_accent(query)
    qt = tokens(query)
    out = []
    for e in data.get("solutions", []):
        if category and e.get("category") != category:
            continue
        if not q:
            out.append((0.0, e))
            continue
        hay = no_accent(e.get("source_name", "") + " " + e.get("file", "")
                        + " " + " ".join(e.get("aliases", [])))
        score = 0.0
        if q in hay:
            score += 1.0
        if qt:
            score += len(qt & e["_stokens"]) / len(qt)
        if score > 0:
            out.append((score, e))
    out.sort(key=lambda kv: (-kv[0], kv[1]["_order"]))
    return [public(e) for _s, e in out[:limit]]


def public(entry: dict) -> dict:
    """Bản sao của một mục, bỏ các trường nội bộ."""
    return {k: v for k, v in entry.items() if not k.startswith("_")}


def guess_category(name: str) -> str | None:
    """Đoán nhóm giải pháp từ tên, dựa trên từ khoá đặc trưng."""
    low = no_accent(name)
    for cat, keys in CATEGORY_KEYWORDS.items():
        if any(no_accent(k) in low for k in keys):
            return cat
    return None


def match(name: str, path: str = CATALOG_PATH, top: int = 3) -> Match:
    """
    Ghép một tên giải pháp với mục gần nhất trong danh mục.

    Điểm ghép dựa trên tỷ lệ từ khoá trùng nhau, có cộng thêm khi nhóm đoán
    được từ tên trùng với nhóm của mục.

    Args:
        name: Tên giải pháp như ghi trong file Excel của dự án.
        top: Số mục gần đúng trả về kèm theo.
    """
    data = load_catalog(path)
    nt = tokens(name)
    if not nt or not data.get("solutions"):
        return Match()
    guessed = guess_category(name)
    best_of: dict[str, tuple[float, dict]] = {}
    for e in data["solutions"]:
        et = e["_tokens"]
        if not et and not e.get("_atokens"):
            continue
        cat = e.get("category")
        score = _score(nt, et, guessed, cat) if et else 0.0
        for at in e.get("_atokens", ()):
            score = max(score, _score(nt, at, guessed, cat))
        tt = e.get("_ttokens")
        if tt:
            # so với tên trong file mô tả, thường sát cách gọi của báo cáo hơn
            score = max(score, len(nt & tt) / len(nt | tt))
        if score > 0:
            best_of[e["id"]] = (score, e)
    if not best_of:
        return Match()
    scored = sorted(best_of.values(), key=lambda kv: -kv[0])
    best_score, best = scored[0]
    return Match(entry=public(best), score=round(best_score, 3),
                 alternatives=[public(e) for _s, e in scored[1:top]])


def location_for(entry: dict | None, name: str = "") -> str:
    """
    Gợi ý vị trí thực hiện cho một giải pháp.

    Ưu tiên nhóm đoán từ chính tên giải pháp, vì tên phản ánh đúng hệ thống
    được can thiệp; mục khớp trong danh mục chỉ dùng khi tên không rõ nhóm.
    """
    cat = guess_category(name) or (entry or {}).get("category")
    return DEFAULT_LOCATION.get(cat or "", "Toàn Công ty")


def input_checklist(entry: dict | None) -> list[str]:
    """Danh sách thông số kiểm toán viên cần nhập cho một giải pháp."""
    if not entry:
        return []
    out = []
    for g in entry.get("groups", []):
        for p in g.get("params", []):
            if p.get("input"):
                label = p.get("label", "")
                unit = p.get("unit", "")
                out.append(f"{label} ({unit})" if unit else label)
    return out
