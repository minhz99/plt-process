# -*- coding: utf-8 -*-
"""
Bước duyệt nội dung trước khi xuất Word.

Chuyển các khối nội dung (p, b, h, note, ph, table) thành văn bản thuần để người
dùng sửa và ngược lại, gom các mục của bản nháp, áp bản sửa (`edits`) lúc sinh
Word và kiểm tra con số lạ trong văn bản mới.

Cú pháp văn bản: các khối cách nhau dòng trống; '- ' là gạch đầu dòng, '## ' là
tiêu đề phụ, '[...]' trên một dòng là khung nhắc, '[[BẢNG k: tên]]' là bảng.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from modules.ktnl.vnnum import norm_text

MAX_EDITS = 500
MAX_TEXT = 20_000
MAX_KEY = 200

_HEADING = re.compile(r"^#{1,6}\s+")
_TABLE = re.compile(r"^\[\[BẢNG (\d+)(?::.*)?\]\]$")
_PLACEHOLDER = re.compile(r"^\[(.+)\]$")
_BULLET = re.compile(r"^(?:[-+*•–]\s+|[-+*](?=[^\s\d\-+*]))")
_SOLUTION_NO = re.compile(r"giải pháp số \d+")
# ký tự không được phép trong XML của file Word
_XML_BAD = re.compile("[\x00-\x08\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")


def blocks_to_text(blocks: list[dict]) -> str:
    """Văn bản thuần của danh sách khối nội dung."""
    parts: list[str] = []
    n_tables = 0
    for blk in blocks:
        t = blk["t"]
        if t == "b":
            text = "\n".join(f"- {norm_text(x)}" for x in blk["items"] if norm_text(x))
        elif t == "table":
            n_tables += 1
            text = f"[[BẢNG {n_tables}: {norm_text(blk.get('caption', ''))}]]"
        elif t == "h":
            text = f"## {norm_text(blk['text'])}"
        elif t == "ph":
            text = f"[{norm_text(blk['text'])}]"
        else:
            text = (blk.get("text") or "").strip()
        if text:
            parts.append(text)
    return "\n\n".join(parts)


def text_to_blocks(text: str, tables: list[dict] = ()) -> tuple[list[dict], list[str]]:
    """
    Đọc văn bản thuần thành khối nội dung.

    Args:
        text: Văn bản theo cú pháp của blocks_to_text.
        tables: Các khối bảng gốc, để khôi phục theo số k của token '[[BẢNG k]]'.

    Returns:
        (các khối, cảnh báo)
    """
    blocks: list[dict] = []
    warnings: list[str] = []
    para: list[str] = []
    items: list[str] = []
    used: set[int] = set()

    def flush():
        if para:
            blocks.append({"t": "p", "text": " ".join(para)})
            para.clear()
        if items:
            blocks.append({"t": "b", "items": list(items)})
            items.clear()

    for raw in _XML_BAD.sub("", str(text or "")).splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        heading = _HEADING.match(line)
        table = _TABLE.match(line)
        placeholder = _PLACEHOLDER.match(line)
        bullet = _BULLET.match(line)
        if heading:
            flush()
            blocks.append({"t": "h", "text": line[heading.end():].strip()})
        elif table:
            flush()
            k = int(table.group(1))
            if 1 <= k <= len(tables) and k not in used:
                used.add(k)
                blocks.append(tables[k - 1])
            else:
                warnings.append(f"Bỏ dòng '{line[:80]}': không có bảng tương ứng hoặc bảng đã "
                                "được dùng.")
        elif placeholder:
            flush()
            blocks.append({"t": "ph", "text": placeholder.group(1).strip()})
        elif bullet:
            if para:
                flush()
            items.append(line[bullet.end():].strip())
        else:
            if items:
                flush()
            para.append(line)
    flush()
    return blocks, warnings


def parse_edits(raw: str | None) -> dict[str, dict]:
    """
    Đọc trường `edits` (JSON {id: {text?, approved?, sig?}}).

    Raises:
        ValueError: Sai định dạng, sai kiểu hoặc vượt giới hạn.
    """
    if raw is None or not str(raw).strip():
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Nội dung đã sửa không phải JSON hợp lệ.") from exc
    if not isinstance(data, dict):
        raise ValueError("Nội dung đã sửa phải là một đối tượng JSON.")
    if len(data) > MAX_EDITS:
        raise ValueError(f"Nội dung đã sửa có quá {MAX_EDITS} mục.")
    out: dict[str, dict] = {}
    for key, value in data.items():
        if len(key) > MAX_KEY:
            raise ValueError("Mã mục trong nội dung đã sửa quá dài.")
        if not isinstance(value, dict):
            raise ValueError(f"Mục '{key}' trong nội dung đã sửa phải là một đối tượng.")
        item: dict = {}
        text = value.get("text")
        if text is not None:
            if not isinstance(text, str):
                raise ValueError(f"Nội dung của mục '{key}' phải là chuỗi.")
            if len(text) > MAX_TEXT:
                raise ValueError(f"Nội dung của mục '{key}' dài quá {MAX_TEXT} ký tự.")
            item["text"] = text
        for name, kind, label in (("approved", bool, "true hoặc false"), ("sig", str, "chuỗi")):
            if name in value:
                if not isinstance(value[name], kind):
                    raise ValueError(f"Trường '{name}' của mục '{key}' phải là {label}.")
                item[name] = value[name]
        out[key] = item
    return out


_LIST_NO = re.compile(r"(?m)^\s*\d+[.)]\s+")
_NUMBER = re.compile(r"(?<![A-Za-zÀ-ỹ0-9_])[0-9]+(?:[.,][0-9]+)*")


def _values(token: str) -> tuple[float, ...]:
    """Giá trị của một cụm chữ số; cụm không theo kiểu nào thì tách thành từng số nguyên."""
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", token):
        return (round(float(token.replace(".", "").replace(",", ".")), 6),)
    if re.fullmatch(r"\d+(,\d+)?", token):
        return (round(float(token.replace(",", ".")), 6),)
    if re.fullmatch(r"\d+\.\d+", token):
        return (round(float(token), 6),)
    if re.fullmatch(r"\d{1,3}(,\d{3}){2,}", token):
        return (float(token.replace(",", "")),)
    return tuple(float(x) for x in re.split(r"[.,]", token))


def _numbers(text: str):
    """Các (chuỗi số, giá trị) trong một đoạn chữ."""
    for m in _NUMBER.finditer(_LIST_NO.sub("", text or "")):
        yield m.group(0), _values(m.group(0))


def new_numbers(text: str, sources: list[str]) -> list[str]:
    """Các số có trong `text` mà không có trong bất kỳ nguồn nào, so theo giá trị."""
    allowed = {v for src in sources for _t, values in _numbers(src) for v in values}
    out: list[str] = []
    seen: set = set()
    for token, values in _numbers(text):
        if values not in seen and any(v not in allowed for v in values):
            out.append(token)
        seen.add(values)
    return out


def signature(text: str, facts: list[str]) -> str:
    """Dấu nhận biết nội dung gốc của một mục; không đổi khi đánh số lại giải pháp."""
    base = "\n".join([_SOLUTION_NO.sub("giải pháp số", text), *facts])
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:12]


@dataclass
class Section:
    """Một mục văn bản của bản nháp."""
    id: str
    group: str
    title: str
    text: str
    facts: list[str]
    source: str
    sig: str = ""


class Review:
    """Gom các mục văn bản trong một lần sinh báo cáo và áp bản sửa của người dùng."""

    def __init__(self, edits: dict | None = None):
        self.edits = edits or {}
        self.sections: list[Section] = []
        self.warnings: list[str] = []
        self._ids: set[str] = set()
        self._used: set[str] = set()

    def add(self, sid: str, *, group: str, title: str, text: str, facts: list[str],
            source: str) -> dict:
        """
        Ghi nhận một mục.

        Returns:
            dict: Bản sửa áp dụng được ({text?, approved?, sig?}), {} nếu không có.
        """
        unique, n = sid, 1
        while unique in self._ids:
            n += 1
            unique = f"{sid}-{n}"
        self._ids.add(unique)
        sig = signature(text, facts)
        self.sections.append(Section(unique, group, title, text, list(facts), source, sig))
        edit = self.edits.get(unique)
        if edit is None:
            return {}
        self._used.add(unique)
        if "sig" in edit and edit["sig"] != sig:
            self.warnings.append(f"Bỏ qua bản sửa của '{group} - {title}': nội dung gốc đã thay "
                                 "đổi, hãy tải lại bản nháp.")
            return {}
        out = dict(edit)
        new = out.get("text")
        if new is None or new.replace("\r\n", "\n") == text:
            out.pop("text", None)
        return out

    def finish(self) -> None:
        """Cảnh báo các bản sửa không ứng với mục nào của báo cáo."""
        for sid in self.edits:
            if sid not in self._used:
                self.warnings.append(f"Bỏ qua bản sửa của mục '{sid}': mục này không có trong "
                                     "báo cáo.")
