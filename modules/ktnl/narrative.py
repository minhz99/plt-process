# -*- coding: utf-8 -*-
"""
Nội dung mô tả giải pháp (Hiện trạng, Đề xuất) lấy từ thư viện.

Dữ liệu được trích sẵn từ các file mô tả của phòng kỹ thuật bằng
`tools/build_narratives.py` và lưu ở `static/ktnl-template/gp_narrative.json`.
Module này nạp dữ liệu, tra theo mã giải pháp trong danh mục và ghi các khối
nội dung vào tài liệu Word.

Nội dung thư viện được viết cho một công trình cụ thể; `localize.py` thay tên
giải pháp, tên công ty và bỏ chi tiết của công trình mẫu trước khi ghi. Có thể
tô nền vàng để kiểm toán viên rà soát.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache

from modules.ktnl.docx_kit import C, DocBuilder, TableSpec

NARRATIVE_FILE = "gp_narrative.json"
NARRATIVE_PATH = os.path.join("static", "ktnl-template", NARRATIVE_FILE)

_NUM_LIKE = re.compile(r"^[\d\.\,\s%/\-–+()]+$")


def path_beside(catalog_path: str) -> str:
    """Đường dẫn file mô tả nằm cạnh file danh mục."""
    return os.path.join(os.path.dirname(catalog_path) or ".", NARRATIVE_FILE)


@lru_cache(maxsize=4)
def _load_cached(path: str, mtime: float) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load(path: str = NARRATIVE_PATH) -> dict:
    """
    Nạp dữ liệu mô tả giải pháp.

    Trả về cấu trúc rỗng nếu chưa dựng file, để module vẫn chạy bình thường.
    """
    if not os.path.isfile(path):
        return {"version": 0, "items": {}, "by_catalog": {}}
    return _load_cached(path, os.path.getmtime(path))


def key_for(entry_id: str | None, path: str = NARRATIVE_PATH) -> str | None:
    """Khoá nội dung mô tả của một mục danh mục, hoặc None nếu chưa có."""
    if not entry_id:
        return None
    data = load(path)
    if entry_id in data.get("by_catalog", {}):
        return data["by_catalog"][entry_id]
    return entry_id if entry_id in data.get("items", {}) else None


def get(key: str | None, path: str = NARRATIVE_PATH) -> dict | None:
    """Nội dung mô tả theo khoá."""
    if not key:
        return None
    return load(path).get("items", {}).get(key)


def words(blocks: list[dict]) -> int:
    """Số từ của một danh sách khối, để hiển thị độ dài nội dung."""
    n = 0
    for b in blocks:
        if b["t"] == "b":
            n += sum(len(x.split()) for x in b["items"])
        elif b["t"] == "table":
            n += sum(len(c.split()) for r in b["rows"] for c in r)
        else:
            n += len((b.get("text") or "").split())
    return n


def summary(key: str | None, path: str = NARRATIVE_PATH) -> dict | None:
    """Tóm tắt một nội dung mô tả để hiển thị trên giao diện."""
    rec = get(key, path)
    if rec is None:
        return None
    return {
        "key": key,
        "title": _generic(rec.get("title") or rec.get("name") or ""),
        "source": rec.get("source", ""),
        "words_hien_trang": words(rec["hien_trang"]),
        "words_de_xuat": words(rec["de_xuat"]),
        "flags": rec.get("flags", []),
    }


def _generic(name: str) -> str:
    """Tên giải pháp đã bỏ mã, số hiệu thiết bị của công trình mẫu."""
    from modules.ktnl.localize import generic_name   # tránh vòng import
    return generic_name(name)


def preview(key: str | None, limit: int = 900, path: str = NARRATIVE_PATH) -> dict | None:
    """Đoạn trích ngắn của hai mục, dùng cho khung xem trước."""
    rec = get(key, path)
    if rec is None:
        return None

    def flat(blocks: list[dict]) -> str:
        parts = []
        for b in blocks:
            if b["t"] == "b":
                parts.extend("- " + x for x in b["items"])
            elif b["t"] == "table":
                parts.append(f"[Bảng: {b['caption']}]")
            elif b["t"] == "ph":
                parts.append(f"[{b['text']}]")
            else:
                parts.append(b.get("text", ""))
        text = "\n".join(parts)
        return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"

    # xem trước đúng nội dung sẽ vào báo cáo: đã bỏ tên, mã thiết bị của công trình mẫu
    from modules.ktnl import localize
    title = rec.get("title") or rec.get("name") or ""
    ctx = localize.Context(name=_generic(title), title=title)
    return {"hien_trang": flat(localize.current_state(rec["hien_trang"], ctx)),
            "de_xuat": flat(localize.localize(rec["de_xuat"], ctx))}


# ══════════════════════ Ghi vào Word ══════════════════════

def _cell(text: str, *, head: bool = False, **extra) -> C:
    left = not head and not _NUM_LIKE.match(text or "") and len(text or "") > 14
    return C(t=text, align="left" if left else "center",
             cs=int(extra.get("cs", 1)), rs=int(extra.get("rs", 1)))


def _table_spec(block: dict) -> TableSpec:
    """Dựng đặc tả bảng Word từ một khối bảng tham khảo."""
    header = [[_cell(c["t"], head=True, cs=c.get("cs", 1), rs=c.get("rs", 1)) for c in row]
              for row in block["header"]]
    rows = [[_cell(c) for c in r] for r in block["rows"]]
    ncols = block["ncols"]
    weights = []
    for ci in range(ncols):
        longest = max([len(r[ci]) for r in block["rows"] if ci < len(r)] + [4])
        weights.append(min(3.0, max(1.0, longest / 14)))
    return TableSpec(caption=block["caption"], header=header, rows=rows,
                     ncols=ncols, widths=weights)


def write_blocks(b: DocBuilder, blocks: list[dict], *, highlight: bool = False) -> int:
    """
    Ghi danh sách khối nội dung vào tài liệu.

    Args:
        b: Bộ dựng tài liệu.
        blocks: Các khối: p (đoạn), b (gạch đầu dòng), h (tiêu đề phụ), note
            (ghi chú), ph (khung nhắc), table (bảng tham khảo).
        highlight: Tô nền vàng chữ lấy từ thư viện để rà soát.

    Returns:
        int: Số khối đã ghi.
    """
    n = 0
    for blk in blocks:
        t = blk["t"]
        if t == "p":
            b.para(blk["text"], highlight=highlight)
        elif t == "b":
            b.bullets(blk["items"], highlight=highlight)
        elif t == "h":
            b.para(blk["text"], bold=True, highlight=highlight)
        elif t == "note":
            b.para(blk["text"], italic=True, highlight=highlight)
        elif t == "ph":
            b.placeholder(blk["text"])
        elif t == "table":
            b.table(_table_spec(blk))
        else:
            continue
        n += 1
    return n


def merged(rec: dict) -> list[dict]:
    """Hiện trạng và đề xuất nối liền, cho giải pháp trình bày gộp một mục."""
    return list(rec["hien_trang"]) + list(rec["de_xuat"])


__all__ = ["load", "get", "key_for", "summary", "preview", "write_blocks", "merged",
           "words", "path_beside", "NARRATIVE_PATH"]
