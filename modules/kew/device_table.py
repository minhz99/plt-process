"""Bảng thiết bị của hồ sơ KEW: đọc từ Excel, kiểm dữ liệu người dùng sửa và ghi lại."""
from __future__ import annotations

import math
import re
import unicodedata
from copy import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from openpyxl import load_workbook
from openpyxl.formula.translate import Translator
from openpyxl.utils import get_column_letter

from modules.kew import organize_field_zip as organize
from modules.report import gen_word

NUMBER_FIELDS = ("pdm", "nominal_voltage", *organize.FIELD_XLSX_OCR)
FIELDS = ("name", "type", "current_char", *NUMBER_FIELDS)

_TYPE_NAMES = (
    ("device", "Thiết bị thường"),
    ("MBA", "Máy biến áp"),
    ("vfd", "Qua biến tần"),
    ("vsd", "Máy nén khí VSD"),
    ("compressor", "Máy nén khí"),
    ("servo", "Servo"),
    ("lighting", "Chiếu sáng"),
    ("building", "Tòa nhà, 1 pha"),
    ("chiller", "Chiller, HVAC"),
    ("ups", "UPS, trung tâm dữ liệu"),
    ("solar", "Điện mặt trời"),
    ("welding", "Máy hàn, lò"),
    ("nontai", "Non tải"),
)
TYPE_GROUPS: list[dict] = [
    {"label": "Chương 5", "options": [{"value": v, "label": t} for v, t in _TYPE_NAMES]},
    {"label": "Chương 4", "options": [
        {"value": "4" if v == "device" else f"4{v}", "label": f"Ch.4 · {t}"}
        for v, t in _TYPE_NAMES if v != "MBA"
    ]},
]
_TYPE_VALUES = frozenset(o["value"] for g in TYPE_GROUPS for o in g["options"])

CURRENT_CHARS: tuple[str, ...] = (
    "ổn định", "tương đối ổn định", "biên độ nhỏ",
    "biến đổi nhẹ", "dao động nhẹ", "ổn định nhưng có biến đổi", "dao động quanh ngưỡng",
    "biến đổi liên tục", "biến đổi liên tục theo tải", "dao động biên độ lớn",
    "load/unload",
    "biến đổi mượt mà theo tần số",
    "biến đổi theo bậc tải", "biến đổi theo ca sản xuất",
    "biến đổi tuần hoàn theo chu kỳ công nghệ",
    "cao đột biến và có tính chu kỳ", "dòng đỉnh nhọn khi khởi động",
)

_NOMINAL_ALIASES = (
    "nominal_voltage", "u_norm", "unorm", "udm", "u_dm", "uđm", "u_đm", "vref", "u_ref",
    "dien ap danh dinh", "điện áp danh định", "dien ap dinh muc", "điện áp định mức",
)
# Cột tool đọc: ô công thức ở đây được thay bằng giá trị trước khi lưu
_TOOL_COLUMNS = frozenset((*organize.FIELD_XLSX_HEADERS, *_NOMINAL_ALIASES))
_NUMBER_RE = re.compile(r"^[+-]?\d+([.,]\d+)?$", re.ASCII)
_THOUSANDS_RE = re.compile(r"^[+-]?(\d+)[.,](\d{3})$", re.ASCII)
_NON_NEGATIVE = ("pdm", "i_max", "u_min", "u_max", "delta_u", "delta_i", "thd", "tdd")
_MAX_ABS = 1e9
_NAME_MAX = 120
_NAME_MAX_BYTES = 240
_SHEET_BAD = set("[]:*?/\\")


@dataclass
class Row:
    folder: str
    excel_row: int | None
    values: dict[str, Any]


class FieldError(Exception):
    """Dữ liệu người dùng gửi có ô sai; ``errors`` là ``[{"id","field","message"}]``."""

    def __init__(self, errors: list[dict]):
        self.errors = errors
        super().__init__(f"Có {len(errors)} ô cần sửa.")


# ── Đọc ─────────────────────────────────────────────────────────────────────

def project_excel(project: Path) -> Path:
    """File Excel của hồ sơ: xlsx/xlsm ở gốc hồ sơ."""
    for p in sorted(Path(project).iterdir()):
        if p.is_file() and p.suffix.lower() in (".xlsx", ".xlsm") and not p.name.startswith("~$"):
            return p
    raise FileNotFoundError("Không tìm thấy file Excel trong file đo.")


def device_folders(project: Path) -> list[str]:
    return sorted(
        (p.name for p in Path(project).iterdir()
         if p.is_dir() and not p.name.startswith(".") and p.name != "__MACOSX"),
        key=lambda n: (n.lower(), n),
    )


def _blank(v: object) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _header_map(ws) -> dict[str, int]:
    out: dict[str, int] = {}
    for (row, col), cell in ws._cells.items():
        if row != 1 or _blank(cell.value):
            continue
        key = organize._norm_key(str(cell.value))
        if key and (key not in out or col < out[key]):
            out[key] = col
    return out


def _data_rows(ws) -> list[int]:
    """Dòng có dữ liệu (không dựa vào ``max_row``: có thể là cả triệu dòng)."""
    return sorted({r for (r, _), c in ws._cells.items() if r > 1 and not _blank(c.value)})


def _value(ws, row: int, col: int | None) -> object:
    if col is None:
        return None
    cell = ws._cells.get((row, col))
    return None if cell is None or _blank(cell.value) else cell.value


def _parse_cell_number(field: str, raw: object) -> object:
    """Số trong ô; chữ không đọc được thì trả nguyên chuỗi."""
    if _blank(raw):
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return raw if math.isfinite(raw) else None
    text = str(raw).strip()
    if not _NUMBER_RE.match(text):
        return text
    if field in ("pdm", "nominal_voltage"):
        m = _THOUSANDS_RE.match(text)
        if m and int(m.group(1)) != 0:
            return text
    return float(text.replace(",", "."))


def _type_value(raw: object) -> str | None:
    if _blank(raw):
        return None
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    text = unicodedata.normalize("NFC", str(raw)).strip()
    low = text.lower()
    canon = (gen_word._KIND_LABEL_MAP.get(re.sub(r"[\s\-_]+", "", low))
             or gen_word._KIND_LABEL_MAP.get(low))
    if canon is None:
        return text
    return {"mba": "MBA", "device4": "4"}.get(canon, canon)


def _display_name(raw: object) -> str:
    return gen_word._strip_s_prefix(gen_word._nfc(raw))


def _nominal_column(ws, header: dict[str, int], row: int) -> int | None:
    cols = [header[a] for a in _NOMINAL_ALIASES if a in header]
    cols.sort()
    return next((c for c in cols if _value(ws, row, c) is not None), cols[0] if cols else None)


class _Sheet:
    """Sheet đầu (sheet mà báo cáo đọc) cùng dòng tiêu đề."""

    def __init__(self, excel: Path):
        self.wb = load_workbook(excel, data_only=True)
        self.ws = self.wb.worksheets[0]
        self.header = _header_map(self.ws)

    def named_rows(self) -> list[tuple[int, str]]:
        col = self.header.get("name")
        out = []
        for r in _data_rows(self.ws):
            raw = _value(self.ws, r, col)
            name = "" if raw is None else _display_name(raw)
            if name:
                out.append((r, name))
        return out


def _match_rows(folders: list[str], named: list[tuple[int, str]]) -> dict[str, int]:
    """Ghép thư mục với dòng Excel theo đúng cách tra của báo cáo."""
    metadata: dict[str, dict] = {}
    for row, name in named:
        for key in gen_word._metadata_keys_for_excel_name(name):
            entry = metadata.get(key)
            if entry is None or gen_word._norm(entry["name"]) != gen_word._norm(name):
                entry = metadata[key] = {"name": name, "rows": []}
            if row not in entry["rows"]:
                entry["rows"].append(row)
    groups: dict[tuple[int, ...], list[str]] = {}
    for folder in folders:
        hit = gen_word._lookup_device_metadata(metadata, folder)
        if hit:
            groups.setdefault(tuple(hit["rows"]), []).append(folder)
    used: set[int] = set()
    out: dict[str, int] = {}
    for rows, members in groups.items():
        # Thừa dòng trùng tên: lấy các dòng cuối, vì báo cáo dùng dòng cuối
        free = [r for r in rows if r not in used][-len(members):]
        for folder, row in zip(members, free):
            used.add(row)
            out[folder] = row
    return out


def _name_keys(name: str) -> set[str]:
    return set(gen_word._metadata_keys_for_excel_name(name))


def duplicate_warnings(project: Path) -> list[str]:
    """Cảnh báo dòng Excel thừa trùng tên (hoặc cùng khóa) với dòng của một thiết bị."""
    sheet = _Sheet(project_excel(project))
    named = sheet.named_rows()
    used = set(_match_rows(device_folders(project), named).values())
    extra: dict[str, int] = {}
    for row, name in named:
        if row in used:
            continue
        keys = _name_keys(name)
        owner = next((n for r, n in named if r in used and keys & _name_keys(n)), None)
        if owner is not None:
            extra[owner] = extra.get(owner, 0) + 1
    return [
        f"«{name}»: Excel thừa {count} dòng trùng tên. Bảng thiết bị và Chương 4, 5 "
        f"dùng dòng cuối, nhưng Bảng 6.3 vẫn in các dòng còn lại. Nên xóa dòng thừa "
        f"trong Excel rồi nạp lại."
        for name, count in extra.items()
    ]


def _order_key(has_stt: bool, stt: object, row: int | None, folder: str) -> tuple:
    if not has_stt:
        return (row if row is not None else 10**9, 0, folder.lower())
    n = gen_word._excel_stt(stt)
    return (0 if n is not None else 1, n or 0, folder.lower())


def load(project: Path) -> list[Row]:
    """Thiết bị của hồ sơ theo thứ tự hiển thị (stt, rồi tên thư mục)."""
    folders = device_folders(project)
    sheet = _Sheet(project_excel(project))
    ws, header = sheet.ws, sheet.header
    named = sheet.named_rows()
    matched = _match_rows(folders, named)
    row_names = dict(named)

    taken = {gen_word._norm(n) for n in row_names.values()}
    seen: set[str] = set()
    display: dict[int, str] = {}
    for folder in folders:
        row = matched.get(folder)
        if row is None:
            continue
        name = row_names[row]
        if gen_word._norm(name) in seen:
            i = 2
            while gen_word._norm(f"{name}_{i}") in taken | seen:
                i += 1
            name = f"{name}_{i}"
        seen.add(gen_word._norm(name))
        display[row] = name

    rows: list[tuple[tuple, Row]] = []
    for folder in folders:
        r = matched.get(folder)
        values: dict[str, Any] = dict.fromkeys(FIELDS)
        if r is None:
            values["name"] = _display_name(folder)
        else:
            values["name"] = display[r]
            values["type"] = _type_value(_value(ws, r, header.get("type")))
            cc = _value(ws, r, header.get("current_char"))
            values["current_char"] = None if cc is None else str(cc).strip()
            for field in NUMBER_FIELDS:
                col = (_nominal_column(ws, header, r) if field == "nominal_voltage"
                       else header.get(field))
                values[field] = _parse_cell_number(field, _value(ws, r, col))
        stt = None if r is None else _value(ws, r, header.get("stt"))
        rows.append((_order_key("stt" in header, stt, r, folder), Row(folder, r, values)))
    return [row for _, row in sorted(rows, key=lambda x: x[0])]


def orphan_names(project: Path) -> list[str]:
    """Tên ở các dòng Excel không có thư mục thiết bị."""
    sheet = _Sheet(project_excel(project))
    named = sheet.named_rows()
    used = set(_match_rows(device_folders(project), named).values())
    return [name for row, name in named if row not in used]


# ── Kiểm dữ liệu ────────────────────────────────────────────────────────────

def _fmt(value: float) -> str:
    return f"{value:.15g}".replace(".", ",")


def _check_number(field: str, value: object) -> tuple[float | int | None, str]:
    """(giá trị, thông báo lỗi). Cùng quy tắc và câu chữ với ``kew_devices.js``."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, ""
    bad = "Không phải là số, ví dụ đúng: 12,5."
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None, bad
    if isinstance(value, str):
        text = value.strip()
        if not _NUMBER_RE.match(text):
            return None, bad
        number = float(text.replace(",", "."))
        m = _THOUSANDS_RE.match(text)
        if field in ("pdm", "nominal_voltage") and m and int(m.group(1)) != 0:
            whole = text.lstrip("+-").replace(".", "").replace(",", "")
            return None, (f"Không rõ là {int(whole)} hay {_fmt(int(whole) / 1000)}, "
                          "hãy bỏ dấu ngăn nghìn.")
    else:
        number = value
    if (isinstance(number, float) and not math.isfinite(number)) or abs(number) >= _MAX_ABS:
        return None, "Số quá lớn hoặc không hợp lệ."
    if field == "cos_phi" and not 0 <= number <= 1:
        return None, "cosφ phải từ 0 đến 1."
    if field == "nominal_voltage" and number <= 0:
        return None, "Phải lớn hơn 0."
    if field in _NON_NEGATIVE and number < 0:
        return None, "Không được âm."
    if isinstance(number, float) and number.is_integer():
        number = int(number)
    return number, ""


def _folder_for(name: str, fallback: str) -> str:
    try:
        return organize.sanitize_device_folder(name)
    except ValueError:
        return fallback


def _check_name(name: str) -> str:
    if not name:
        return "Chưa nhập tên thiết bị."
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        return "Tên không được chứa ký tự điều khiển."
    if name.startswith("."):
        return "Tên không được bắt đầu bằng dấu chấm."
    try:
        folder = organize.sanitize_device_folder(name)
    except ValueError:
        return "Tên thiết bị không hợp lệ."
    if len(name) > _NAME_MAX or len(folder.encode("utf-8", "replace")) > _NAME_MAX_BYTES:
        return "Tên quá dài (tối đa 120 ký tự)."
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return "Tên thiết bị có ký tự không hợp lệ."
    if folder.upper() in ("__MACOSX", "BAO_CAO"):
        return "Tên này dành riêng cho hệ thống."
    return ""


def validate(rows: dict[str, Row], submitted: object,
             reserved_names: Sequence[str]) -> list[dict]:
    """Kiểm bảng gửi lên và trả giá trị đầy đủ (``id`` + :data:`FIELDS`) theo thứ tự mới.

    Ô không đổi so với giá trị đang có thì luôn hợp lệ.

    Raises:
        FieldError: Có ô sai, hoặc danh sách thiết bị không khớp.
    """
    def _general(message: str):
        return FieldError([{"id": None, "field": "", "message": message}])

    if not isinstance(submitted, list) or not all(isinstance(x, dict) for x in submitted):
        raise _general("Dữ liệu bảng thiết bị không hợp lệ.")
    ids = [x.get("id") for x in submitted]
    if (not all(isinstance(i, str) for i in ids) or len(ids) != len(set(ids))
            or set(ids) != set(rows)):
        raise _general("Danh sách thiết bị không khớp, hãy tải lại trang.")

    errors: list[dict] = []
    out: list[dict] = []
    changed: list[set[str]] = []

    for item in submitted:
        key = item["id"]
        row = rows[key]
        values = dict(row.values)
        diff: set[str] = set()

        def _err(field: str, message: str, key: str = key) -> None:
            errors.append({"id": key, "field": field, "message": message})

        for field, new in item.items():
            if field == "id":
                continue
            if field not in FIELDS:
                _err(field, "Trường không được hỗ trợ.")
                continue
            old = row.values[field]
            if isinstance(new, str):
                new = unicodedata.normalize("NFC", new).strip()
            if new == "":
                new = None
            if type(new) is type(old) and new == old:
                continue
            if field in NUMBER_FIELDS:
                if (not isinstance(new, bool) and isinstance(new, (int, float))
                        and isinstance(old, (int, float)) and new == old):
                    continue
                number, message = _check_number(field, new)
                if message:
                    _err(field, message)
                    continue
                if isinstance(old, (int, float)) and number == old:
                    continue
                new = number
            elif new is not None and not isinstance(new, str):
                _err(field, "Giá trị không hợp lệ.")
                continue
            elif field == "name":
                new = new or ""
                while (bare := gen_word._strip_s_prefix(new)) != new:
                    new = bare  # «S1 S2 Bơm»: nạp lại cũng không còn tiền tố
                if new == old:
                    continue
                message = _check_name(new)
                if message:
                    _err(field, message)
            elif field == "type" and new is not None:
                canon = _type_value(new)
                if canon == old:
                    continue
                if canon not in _TYPE_VALUES:
                    _err(field, "Loại thiết bị không có trong danh sách.")
                    continue
                new = canon
            elif field == "current_char" and new is not None and new not in CURRENT_CHARS:
                _err(field, "Đặc tính dòng điện không có trong danh sách.")
                continue
            values[field] = new
            diff.add(field)

        if (values["type"] == "MBA" and diff & {"name", "type"}
                and _SHEET_BAD & set(values["name"] or "")):
            _err("name", "Tên MBA không được chứa [ ] : * ? / \\ (tên sheet Excel).")
        u_min, u_max = values["u_min"], values["u_max"]
        if (diff & {"u_min", "u_max"} and isinstance(u_min, (int, float))
                and isinstance(u_max, (int, float)) and u_min > u_max):
            _err("u_min", "Umin không được lớn hơn Umax.")
        out.append({"id": key, **values})
        changed.append(diff)

    reserved: set[str] = set()
    for name in reserved_names:
        reserved.update(gen_word._metadata_keys_for_excel_name(name))
    keys = [set(gen_word._metadata_keys_for_excel_name(v["name"] or "")) for v in out]
    folders = [_folder_for(v["name"] or "", rows[v["id"]].folder).casefold() for v in out]
    duplicated: set[int] = set()
    for i in range(len(out)):
        for j in range(i + 1, len(out)):
            renamed = "name" in changed[i] or "name" in changed[j]
            if folders[i] == folders[j] or (renamed and keys[i] & keys[j]):
                duplicated.update((i, j))
        if "name" in changed[i] and keys[i] & reserved:
            errors.append({"id": out[i]["id"], "field": "name",
                           "message": "Tên trùng với một dòng Excel không có thư mục "
                                      "hoặc một file trong file đo."})
    for i in sorted(duplicated):
        errors.append({"id": out[i]["id"], "field": "name",
                       "message": "Tên thiết bị bị trùng."})
    if errors:
        raise FieldError(errors)
    return out


# ── Ghi ─────────────────────────────────────────────────────────────────────

def _set(cell, value: object) -> None:
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"  # chuỗi người dùng nhập «=…» không thành công thức


def _copy_format(ws, source: int, target: int, last_col: int) -> None:
    for col in range(1, last_col + 1):
        src = ws._cells.get((source, col))
        if src is not None and src.has_style:
            ws.cell(row=target, column=col)._style = copy(src._style)


def _last_col(ws) -> int:
    return max((c for (_, c), cell in ws._cells.items() if not _blank(cell.value)), default=0)


def _column(ws, header: dict[str, int], field: str) -> int:
    if field not in header:
        col = _last_col(ws) + 1
        ws.cell(row=1, column=col, value=field)
        if col > 1:
            prev = ws.cell(row=1, column=col - 1)
            if prev.has_style:
                ws.cell(row=1, column=col)._style = copy(prev._style)
        header[field] = col
    return header[field]


def append_row(ws, header: dict[str, int], values: dict[str, Any]) -> int:
    """Thêm một dòng dưới dòng dữ liệu cuối, chép định dạng dòng trên."""
    rows = _data_rows(ws)
    row = (rows[-1] if rows else 1) + 1
    if rows:
        _copy_format(ws, rows[-1], row, _last_col(ws))
    for field, value in values.items():
        if field in header and value is not None:
            _set(ws.cell(row=row, column=header[field]), value)
    return row


def next_stt(ws, header: dict[str, int]) -> int:
    col = header.get("stt")
    values = [_value(ws, r, col) for r in _data_rows(ws)] if col else []
    # Công thức chưa có kết quả không phải số thứ tự («=A2+1» không phải 21)
    found = [gen_word._excel_stt(v) for v in values
             if not (isinstance(v, str) and v.startswith("="))]
    return max((n for n in found if n is not None), default=0) + 1


def open_for_write(excel: Path):
    """(workbook, sheet đầu, {tiêu đề chuẩn hóa: cột})."""
    wb = load_workbook(excel, keep_vba=Path(excel).suffix.lower() == ".xlsm")
    ws = wb.worksheets[0]
    return wb, ws, _header_map(ws)


def _freeze_cell(cell, values_ws) -> None:
    """Thay ô công thức bằng kết quả đã tính; chưa có kết quả thì giữ công thức."""
    if cell is None or cell.data_type != "f":
        return
    cached = _value(values_ws, cell.row, cell.column)
    if cached is None:
        return
    cell.value = cached
    if isinstance(cached, str) and cell.data_type == "f":
        cell.data_type = "s"


def active_worksheet(wb):
    """Sheet đang chọn nếu là worksheet thật; chartsheet hoặc không có thì None."""
    active = wb.active
    return next((ws for ws in wb.worksheets if ws is active), None)


def freeze_formulas(wb, excel: Path) -> None:
    """openpyxl làm mất kết quả công thức khi lưu: giữ lại giá trị ở các cột tool đọc.

    Gọi ngay sau khi mở workbook để ghi, trước khi đọc hay sửa ô. Áp dụng cho sheet
    đầu (báo cáo đọc) và sheet đang chọn. Chỉ đổi trong bộ nhớ, không lưu.
    """
    sheets = [wb.worksheets[0]]
    active = active_worksheet(wb)
    if active is not None and active is not sheets[0]:
        sheets.append(active)
    values_wb = None
    for ws in sheets:
        cols = {c for k, c in _header_map(ws).items() if k in _TOOL_COLUMNS}
        formulas = [cell for (r, c), cell in ws._cells.items()
                    if r > 1 and c in cols and cell.data_type == "f"]
        if not formulas:
            continue
        values_wb = values_wb or load_workbook(excel, data_only=True)
        for cell in formulas:
            _freeze_cell(cell, values_wb[ws.title])


def _move_rows(ws, sources: list[int], targets: list[int]) -> None:
    """Đặt nội dung và định dạng dòng ``sources[i]`` vào dòng ``targets[i]``."""
    moved = {t for s, t in zip(sources, targets) if s != t}
    for merged in list(ws.merged_cells.ranges):
        if any(merged.min_row <= r <= merged.max_row for r in moved):
            ws.unmerge_cells(str(merged))
    last = max((c for _, c in ws._cells), default=0)
    snapshot = {}
    for s in sources:
        cells = []
        for col in range(1, last + 1):
            c = ws._cells.get((s, col))
            cells.append(None if c is None else (
                c.value, c.data_type, copy(c._style), c.comment, c.hyperlink))
        dim = ws.row_dimensions[s]
        snapshot[s] = (cells, dim.height, dim.hidden)
    for s, t in zip(sources, targets):
        if s == t:
            continue
        cells, height, hidden = snapshot[s]
        for col, data in enumerate(cells, start=1):
            if data is None:
                ws._cells.pop((t, col), None)
                continue
            value, data_type, style, comment, link = data
            cell = ws.cell(row=t, column=col)
            if data_type == "f" and isinstance(value, str):
                letter = get_column_letter(col)
                value = Translator(value, origin=f"{letter}{s}").translate_formula(f"{letter}{t}")
            cell._value = value
            cell.data_type = data_type
            cell._style = style
            cell.comment = copy(comment) if comment else None
            if link is not None:
                link = copy(link)
                link.ref = cell.coordinate
            cell._hyperlink = link
        ws.row_dimensions[t].height = height
        ws.row_dimensions[t].hidden = hidden


def apply(excel: Path, ordered: list[tuple[Row, dict]]) -> None:
    """Ghi bảng đã kiểm vào Excel; không có gì đổi thì không lưu.

    Args:
        excel: File Excel của bản hồ sơ cần ghi.
        ordered: ``(dòng đang có, giá trị mới)`` theo thứ tự mới.
    """
    sheet = _Sheet(excel)
    values_ws, header = sheet.ws, dict(sheet.header)
    has_stt = "stt" in header

    def _stt(row: Row) -> object:
        return None if row.excel_row is None else _value(values_ws, row.excel_row, header.get("stt"))

    new_ids = [id(r) for r, _ in ordered]
    current = sorted(
        (r for r, _ in ordered),
        key=lambda r: _order_key(has_stt, _stt(r), r.excel_row, r.folder),
    )
    natural = sorted(ordered, key=lambda x: _order_key(
        has_stt, _stt(x[0]), x[0].excel_row, _folder_for(x[1]["name"], x[0].folder)))
    reorder = [id(r) for r in current] != new_ids or [id(r) for r, _ in natural] != new_ids

    writes: list[tuple[int, str, object]] = []  # (vị trí trong ordered, trường, giá trị)
    for i, (row, values) in enumerate(ordered):
        r = row.excel_row
        for field in FIELDS:
            differs = values[field] != row.values[field]
            if field == "name" and r is not None:
                raw = _value(values_ws, r, header.get("name"))
                differs = differs or _display_name(raw) != values["name"]
            if differs or (r is None and values[field] is not None):
                writes.append((i, field, values[field]))
    if not writes and not reorder:
        return

    wb, ws, header = open_for_write(excel)
    freeze_formulas(wb, excel)
    targets: list[int] = []
    for row, values in ordered:
        if row.excel_row is None:
            start = {"name": values["name"]}
            if "stt" in header:
                start["stt"] = next_stt(ws, header)
            targets.append(append_row(ws, header, start))
        else:
            targets.append(row.excel_row)

    for i, field, value in writes:
        r = targets[i]
        if field == "nominal_voltage":
            for alias in _NOMINAL_ALIASES:
                if alias in header and (r, header[alias]) in ws._cells:
                    ws.cell(row=r, column=header[alias]).value = None
            col = _nominal_column(ws, header, r)
            if col is None:
                if value is None:
                    continue
                col = _column(ws, header, field)
        elif field not in header and value is None:
            continue
        else:
            col = _column(ws, header, field)
        cell = ws.cell(row=r, column=col)
        _set(cell, value)

    if reorder:
        name_col = header.get("name")
        orphans = [r for r in _data_rows(ws)
                   if r not in targets and _value(ws, r, name_col) is not None]
        # Dòng thừa trùng khóa phải đứng trước dòng thiết bị: báo cáo lấy dòng cuối
        device_keys: set[str] = set()
        for _, values in ordered:
            device_keys |= _name_keys(values["name"])
        shadowed = [r for r in orphans
                    if device_keys & _name_keys(_display_name(_value(ws, r, name_col)))]
        sources = shadowed + targets + [r for r in orphans if r not in shadowed]
        positions = sorted(sources)
        for s, t in zip(sources, positions):
            if s != t:
                for col in range(1, _last_col(ws) + 1):
                    _freeze_cell(ws._cells.get((s, col)), values_ws)
        _move_rows(ws, sources, positions)
        if "stt" in header:
            # Đánh số dòng thiết bị trước (1..n), rồi tới các dòng không có thư mục
            placed = dict(zip(sources, positions))
            numbered = sources[len(shadowed):] + shadowed
            for n, s in enumerate(numbered, start=1):
                ws.cell(row=placed[s], column=header["stt"]).value = n
    wb.save(excel)
