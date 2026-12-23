"""Mô-đun hỗ trợ tổ chức hồ sơ đo KEW6315 từ file ZIP.

Mô-đun này thực hiện các công việc:
1. Đọc file Excel hiện trường (.xlsx) để lấy kế hoạch.
2. Đổi tên các thư mục Sxxxx thành tên thiết bị tương ứng.
3. Di chuyển các file ảnh PS-SDxxx.BMP vào đúng thư mục thiết bị.
4. Chạy OCR tự động đọc các thông số đo từ ảnh và ghi vào Excel.
5. Nén lại thư mục kết quả thành Project_Output.zip.
"""
from __future__ import annotations

import os
import re
import shutil
import unicodedata
import zipfile
from dataclasses import dataclass
from typing import Any, Iterable, Optional, Sequence

import pandas as pd

from modules.kew.current_trend import (
    LU_MIN_TRANSITIONS,
    count_level_transitions,
    trim_transients,
)

_SKIP_DIR_NAMES = {"__MACOSX"}

# ── Cột bắt buộc người dùng phải điền vào Excel hiện trường ──────────────────
# Cột tối thiểu cho phía báo cáo (Word/Chương 4/5/Bảng 6/Excel MBA)
REPORT_XLSX_REQUIRED: tuple[str, ...] = ("name", "type")

FIELD_XLSX_REQUIRED: tuple[str, ...] = (
    "stt",           # Số thứ tự (thứ tự trong báo cáo Word)
    "name",          # Tên thiết bị (hiển thị trong báo cáo)
    "file",          # Mã thư mục KEW (Sxxxx)
    "img",           # Chỉ số ảnh đầu dải (PS-SDxxx)
    "imgend",        # Chỉ số ảnh cuối dải
    "type",          # Loại section: MBA / device (thiết bị)
    "pdm",           # Công suất định mức (kVA) — dùng tính % tải MBA
)

# Cột bắt buộc cho bước organize (sắp xếp thư mục/ảnh): bước này không dùng STT.
PLAN_XLSX_REQUIRED: tuple[str, ...] = tuple(h for h in FIELD_XLSX_REQUIRED if h != "stt")

# ── Cột tự chọn (không bắt buộc có trong Excel) ──────────────────────────────
FIELD_XLSX_OPTIONAL: tuple[str, ...] = (
    "imgomit",          # Chỉ số ảnh bỏ qua trong dải (tuỳ chọn)
    "imglu",            # Chỉ số ảnh load/unload → đổi tên load-unload-xxx.BMP
    "current_char",     # Đặc tính dòng điện: Ổn định / Dao động nhẹ / ...
    "nominal_voltage",  # Điện áp danh định (110V, 220V, 380V, 400V...)
)

# ── Cột do OCR tự động điền sau khi nhận dạng ảnh BMP ────────────────────────
FIELD_XLSX_OCR: tuple[str, ...] = (
    "p",             # Công suất tác dụng trung bình (kW)
    "cos_phi",       # Hệ số công suất trung bình (cosφ)
    "i_max",         # Dòng điện lớn nhất đo được (A)
    "u_min",         # Điện áp đo thấp nhất (V)
    "u_max",         # Điện áp đo cao nhất (V)
    "delta_u",       # Mất cân bằng điện áp lớn nhất (%)
    "delta_i",       # Mất cân bằng dòng điện lớn nhất (%)
    "thd",           # THD điện áp lớn nhất (%)
    "tdd",           # TDD dòng điện lớn nhất (%)
)

# ── Toàn bộ schema đầy đủ — dùng cho Word report ─────────────────────────────
FIELD_XLSX_HEADERS: tuple[str, ...] = FIELD_XLSX_REQUIRED + FIELD_XLSX_OPTIONAL + FIELD_XLSX_OCR

_IMG_MIN = 0
_IMG_MAX = 999
_IMG_MOD = 1000

_BMP_RE = re.compile(r"^PS-SD(\d{3})\.BMP$", re.IGNORECASE)
_S_DIR_RE = re.compile(r"^S(\d{4})$", re.IGNORECASE)
# Thư mục thiết bị dạng "S2520-Máy nén khí số 1" và file đánh dấu dữ liệu đo
_S_NAMED_DIR_RE = re.compile(r"^\s*[Ss]\s*\d{3,4}\s*[-_–—]\s*\S", re.UNICODE)
_DEVICE_MARKER_RE = re.compile(r"^INPS.*\.KEW$", re.IGNORECASE)
_PREARRANGED_MAX_DEPTH = 5

_WIN_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_S_PREFIX_RE = re.compile(
    r"^\s*[Ss]\s*\d+\s*[-_–—\s]+\s*",
    re.UNICODE,
)


def _strip_s_prefix(name: str) -> str:
    """Loại bỏ tiền tố dạng Sxxxx - hoặc Sxxx- khỏi tên thiết bị."""
    if not name:
        return ""
    name_nfc = unicodedata.normalize("NFC", str(name)).strip()
    stripped = _S_PREFIX_RE.sub("", name_nfc).strip()
    return stripped if stripped else name_nfc



def _norm_key(s: str) -> str:
    """Chuẩn hóa chuỗi để so khớp tên cột.

    Chuyển đổi chuỗi sang dạng NFKC, viết thường và loại bỏ khoảng trắng thừa.

    Args:
        s (str): Chuỗi cần chuẩn hóa.

    Returns:
        str: Chuỗi đã được chuẩn hóa.
    """
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    t = unicodedata.normalize("NFKC", str(s)).strip().lower()
    t = re.sub(r"\s+", " ", t)
    return t


def _is_skipped_path(path: str) -> bool:
    """Kiểm tra xem đường dẫn có nên bị bỏ qua hay không.

    Bỏ qua các thư mục hệ thống như __MACOSX và các file ẩn bắt đầu bằng ._.

    Args:
        path (str): Đường dẫn cần kiểm tra.

    Returns:
        bool: True nếu nên bỏ qua, ngược lại False.
    """
    parts = path.split(os.sep)
    return any(p in _SKIP_DIR_NAMES or p.startswith("._") for p in parts)


def find_first_excel(root: str) -> Optional[str]:
    """Tìm file Excel đầu tiên trong thư mục gốc.

    Quét đệ quy thư mục gốc để tìm file có đuôi .xlsx hoặc .xlsm.

    Args:
        root (str): Thư mục để tìm kiếm.

    Returns:
        Optional[str]: Đường dẫn đến file Excel tìm được hoặc None nếu không thấy.
    """
    candidates: list[str] = []
    for dirpath, _, filenames in os.walk(root):
        if _is_skipped_path(dirpath):
            continue
        for fn in filenames:
            low = fn.lower()
            if low.endswith((".xlsx", ".xlsm")):
                candidates.append(os.path.join(dirpath, fn))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0]


def scan_s_folders(root: str) -> tuple[dict[str, str], list[str]]:
    """Quét tất cả các thư mục có định dạng Sxxxx.

    Tìm kiếm các thư mục có tên khớp với định dạng Sxxxx (ví dụ: S0001) trong thư mục gốc.

    Args:
        root (str): Thư mục gốc cần quét.

    Returns:
        tuple[dict[str, str], list[str]]: Một tuple gồm:
            - Dict mapping mã thư mục (Sxxxx) sang đường dẫn tuyệt đối.
            - Danh sách các thông báo lỗi nếu phát hiện trùng lặp.
    """
    mapping: dict[str, str] = {}
    errors: list[str] = []
    for dirpath, dirnames, _ in os.walk(root):
        if _is_skipped_path(dirpath):
            continue
        for d in dirnames:
            m = _S_DIR_RE.match(d)
            if not m:
                continue
            key = f"S{m.group(1)}"
            full = os.path.join(dirpath, d)
            if key in mapping and os.path.normpath(mapping[key]) != os.path.normpath(full):
                errors.append(f"Trùng thư mục {key}: {mapping[key]} và {full}")
            else:
                mapping[key] = full
    return mapping, errors


def scan_bmp_files(root: str) -> tuple[dict[int, str], list[str]]:
    """Quét tất cả các file ảnh BMP có định dạng PS-SDxxx.BMP.

    Trích xuất số thứ tự ảnh từ tên file và lưu vào map.

    Args:
        root (str): Thư mục gốc cần quét.

    Returns:
        tuple[dict[int, str], list[str]]: Một tuple gồm:
            - Dict mapping số thứ tự ảnh (int) sang đường dẫn tuyệt đối.
            - Danh sách các thông báo lỗi nếu phát hiện trùng lặp số ảnh.
    """
    by_num: dict[int, str] = {}
    dup: list[str] = []
    for dirpath, _, filenames in os.walk(root):
        if _is_skipped_path(dirpath):
            continue
        for fn in filenames:
            m = _BMP_RE.match(fn)
            if not m:
                continue
            n = int(m.group(1))
            full = os.path.join(dirpath, fn)
            if n in by_num and os.path.normpath(by_num[n]) != os.path.normpath(full):
                dup.append(f"Trùng PS-SD{n:03d}: {by_num[n]} và {full}")
            else:
                by_num[n] = full
    return by_num, dup


def _valid_img_index(n: int) -> bool:
    return _IMG_MIN <= n <= _IMG_MAX


def _format_img_index(n: int) -> str:
    return f"{n:03d}"


def _format_img_range(start: int, end: int) -> str:
    return f"{_format_img_index(start)}–{_format_img_index(end)}"


def _iter_img_range(start: int, end: int):
    """Duyệt dải ảnh PS-SDxxx theo vòng 000-999."""
    if not _valid_img_index(start) or not _valid_img_index(end):
        raise ValueError(f"Dải ảnh ngoài giới hạn 000–999: {start}–{end}.")
    cur = start
    while True:
        yield cur
        if cur == end:
            break
        cur = (cur + 1) % _IMG_MOD


def _circular_img_order(indices: Iterable[int]) -> list[int]:
    """Sắp chỉ số ảnh theo thứ tự vòng 000-999 (khớp gen_word._sort_bmp_entries)."""
    uniq = sorted(set(indices))
    if len(uniq) <= 1:
        return uniq
    if len(uniq) >= _IMG_MOD:
        return uniq
    best_gap = -1
    best_i = 0
    for i, cur in enumerate(uniq):
        nxt = uniq[(i + 1) % len(uniq)]
        gap = (nxt - cur) % _IMG_MOD
        if gap > best_gap:
            best_gap = gap
            best_i = i
    start = (best_i + 1) % len(uniq)
    return uniq[start:] + uniq[:start]


def _img_in_range(n: int, start: int, end: int) -> bool:
    if start <= end:
        return start <= n <= end
    return n >= start or n <= end


def file_code_to_s_name(raw: Any) -> Optional[str]:
    """Chuẩn hóa mã file từ Excel thành chuỗi chuẩn 'Sxxxx'.

    Ví dụ: '447' hoặc 'S0447' hoặc 447 hoặc 447.0 đều chuyển thành 'S0447'.
           '1519' hoặc 1519.0 hoặc 'S1519' đều chuyển thành 'S1519'.

    Args:
        raw (Any): Giá trị thô từ ô Excel.

    Returns:
        Optional[str]: Chuỗi 'Sxxxx' hoặc None nếu không hợp lệ.
    """
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if isinstance(raw, float):
            if not raw.is_integer():
                return None
            num = int(raw)
        else:
            num = int(raw)
        return f"S{num:04d}"

    s = str(raw).strip()
    if not s:
        return None
    m = re.match(r"^S\s*(\d+)(?:\.0+)?$", s, re.I)
    if m:
        return f"S{int(m.group(1)):04d}"
    m_num = re.match(r"^(\d+)(?:\.0+)?$", s)
    if m_num:
        return f"S{int(m_num.group(1)):04d}"
    s_clean = re.sub(r"\.0+$", "", s)
    digits = re.sub(r"\D", "", s_clean)
    if not digits:
        return None
    return f"S{int(digits):04d}"


def _to_int_img(v: Any) -> Optional[int]:
    """Chuyển đổi chỉ số ảnh sang kiểu số nguyên.

    Hỗ trợ chuyển đổi từ chuỗi, số thực có giá trị nguyên.

    Args:
        v (Any): Giá trị cần chuyển đổi.

    Returns:
        Optional[int]: Giá trị số nguyên hoặc None nếu không hợp lệ.
    """
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(v, float) and v.is_integer():
            return int(v)
        if isinstance(v, int):
            return int(v)
        return None
    s = str(v).strip()
    if not s:
        return None
    m = re.match(r"^(\d+)(?:\.0+)?$", s)
    if m:
        return int(m.group(1))
    s_clean = re.sub(r"\.0+$", "", s)
    digits = re.sub(r"\D", "", s_clean)
    if not digits:
        return None
    return int(digits)


def _parse_img_omit(raw: Any) -> tuple[frozenset[int], list[str]]:
    """Phân tích danh sách chỉ số ảnh cần bỏ qua từ cột imgomit.

    Hỗ trợ các định dạng: "944", "944,945", "944+945", "PS-SD944", "PS-SD944.BMP".

    Args:
        raw (Any): Giá trị thô từ ô Excel.

    Returns:
        tuple[frozenset[int], list[str]]: Một tuple gồm:
            - Set chứa các chỉ số ảnh cần bỏ qua (frozenset).
            - Danh sách các cảnh báo nếu có phần tử không hợp lệ.
    """
    warnings: list[str] = []
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return frozenset(), warnings
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if isinstance(raw, float):
            if not raw.is_integer():
                warnings.append("imgomit: ô chứa số thập phân — chỉ dùng chỉ số ảnh nguyên, bỏ qua giá trị này.")
                return frozenset(), warnings
            n = int(raw)
        else:
            n = int(raw)
        if not _valid_img_index(n):
            warnings.append(f"imgomit: chỉ hỗ trợ chỉ số ảnh 000–999, bỏ qua {n}.")
            return frozenset(), warnings
        return frozenset({n}), warnings
    s = str(raw).strip()
    if not s:
        return frozenset(), warnings
    out: set[int] = set()
    for tok in re.split(r"[,;+/\s|]+", s):
        tok = tok.strip()
        if not tok:
            continue
        tm = re.search(r"PS-SD(\d+)(?:\.BMP)?", tok, re.IGNORECASE)
        if tm:
            n = int(tm.group(1))
            if _valid_img_index(n):
                out.add(n)
            else:
                warnings.append(f"imgomit: chỉ hỗ trợ chỉ số ảnh 000–999, bỏ qua {tok}.")
            continue
        dm = re.fullmatch(r"(\d+)", re.sub(r"\s+", "", tok))
        if dm:
            n = int(dm.group(1))
            if _valid_img_index(n):
                out.add(n)
            else:
                warnings.append(f"imgomit: chỉ hỗ trợ chỉ số ảnh 000–999, bỏ qua {tok}.")
            continue
        warnings.append(f"imgomit: không hiểu mục «{tok}» — bỏ qua token.")
    return frozenset(out), warnings


def bmp_basename_for_index(n: int) -> str:
    """Tạo tên file BMP từ chỉ số ảnh.

    Ví dụ: 1 -> "PS-SD001.BMP".

    Args:
        n (int): Chỉ số ảnh.

    Returns:
        str: Tên file BMP tương ứng.
    """
    if not _valid_img_index(n):
        raise ValueError(f"Chỉ số ảnh ngoài giới hạn 000–999: {n}.")
    return f"PS-SD{n:03d}.BMP"


def sanitize_device_folder(name: Any) -> str:
    """Làm sạch tên thiết bị để dùng làm tên thư mục.

    Xóa các ký tự cấm trong tên file của Windows/Linux, chuẩn hóa về dạng NFC.

    Args:
        name (Any): Tên thiết bị thô.

    Returns:
        str: Tên thư mục đã được làm sạch.

    Raises:
        ValueError: Nếu tên thiết bị trống hoặc không hợp lệ sau chuẩn hóa.
    """
    if name is None or (isinstance(name, float) and pd.isna(name)):
        raise ValueError("Tên thiết bị trống.")
    s = unicodedata.normalize("NFKC", str(name)).strip()
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.rstrip(" .")
    if not s or s in {".", ".."}:
        raise ValueError("Tên thiết bị không hợp lệ sau khi chuẩn hóa.")
    base = s.split(".")[0].upper()
    if base in _WIN_RESERVED:
        s = f"_{s}"
    if len(s) > 180:
        s = s[:180].rstrip(" .")
    # Dùng NFC để tên thư mục trùng khóa với Excel / macOS (HFS+ hay lưu NFD).
    return unicodedata.normalize("NFC", s)


def _unique_name(base: str, used: set[str]) -> str:
    """Đảm bảo tên thư mục là duy nhất trong tập hợp đã dùng.

    Nếu tên đã tồn tại, tự động thêm hậu tố _2, _3...

    Args:
        base (str): Tên thư mục cơ sở.
        used (set[str]): Tập hợp các tên đã sử dụng.

    Returns:
        str: Tên thư mục duy nhất.
    """
    if base not in used:
        used.add(base)
        return base
    i = 2
    while True:
        cand = f"{base}_{i}"
        if cand not in used:
            used.add(cand)
            return cand
        i += 1


def resolve_field_excel_column_map(
    df: pd.DataFrame, *, required: Optional[Sequence[str]] = None
) -> dict[str, Any]:
    """Map tên cột logic sang tên cột gốc trong DataFrame.

    Kiểm tra các cột bắt buộc. Các cột tùy chọn hoặc OCR nếu thiếu sẽ được map với None.

    Args:
        df (pd.DataFrame): DataFrame đọc từ file Excel.
        required: Tập cột bắt buộc; None → FIELD_XLSX_REQUIRED.

    Returns:
        dict[str, Any]: Dict mapping tên cột logic sang tên cột gốc trong file Excel.

    Raises:
        ValueError: Nếu thiếu cột bắt buộc hoặc có 2 cột trùng tên sau chuẩn hóa.
    """
    seen: dict[str, Any] = {}
    for c in df.columns:
        k = _norm_key(str(c))
        if not k:
            continue
        if k in seen and seen[k] != c:
            raise ValueError(
                f"Hai cột trùng tên sau khi chuẩn hóa ({k!r}): {seen[k]!r} và {c!r}."
            )
        if k not in seen:
            seen[k] = c

    # Cột không nhận biết: chỉ cảnh báo, không lỗi (ví dụ cột ghi chú riêng của user)
    all_known = set(FIELD_XLSX_HEADERS)
    # (không raise — bỏ qua cột không biết)

    # Kiểm tra các cột BẮT BUỘC
    req = tuple(FIELD_XLSX_REQUIRED if required is None else required)
    missing_required = [h for h in req if h not in seen]
    if missing_required:
        raise ValueError(
            "File Excel hiện trường thiếu các cột bắt buộc: "
            + ", ".join(missing_required)
            + ". Cột bắt buộc: "
            + ", ".join(req)
            + f". Các cột hiện có: {list(df.columns)}"
        )

    # Trả về map đầy đủ: cột vắng mặt (OCR) → None
    result: dict[str, Any] = {}
    for h in FIELD_XLSX_HEADERS:
        result[h] = seen.get(h)  # None nếu không có
    return result


@dataclass
class RowPlan:
    device_raw: str
    folder_name: str
    s_key: str
    img_start: int
    img_end: int
    img_omit: frozenset[int]
    img_lu: Optional[int]  # Chỉ số ảnh load/unload (None nếu không có)
    excel_row: int         # Chỉ số hàng 1-based trong Excel (bao gồm header)


def read_plans_from_excel(excel_path: str) -> tuple[list[RowPlan], list[str]]:
    """Đọc kế hoạch tổ chức hồ sơ từ file Excel hiện trường.

    Phân tích các dòng trong file Excel để tạo danh sách kế hoạch xử lý.

    Args:
        excel_path (str): Đường dẫn đến file Excel.

    Returns:
        tuple[list[RowPlan], list[str]]: Một tuple gồm:
            - Danh sách các đối tượng RowPlan chứa thông tin kế hoạch.
            - Danh sách các cảnh báo phát sinh trong quá trình đọc.

    Raises:
        ValueError: Nếu file Excel rỗng, thiếu các cột trong ``PLAN_XLSX_REQUIRED``
            hoặc không có dòng hợp lệ nào. Thiếu cột ``stt`` chỉ sinh cảnh báo.
    """
    warnings: list[str] = []
    try:
        df = pd.read_excel(excel_path, header=0, engine="openpyxl")
    except Exception as e:
        raise ValueError(f"Không đọc được Excel: {e}") from e
    if df.empty:
        raise ValueError("File Excel không có dữ liệu.")
    colmap = resolve_field_excel_column_map(df, required=PLAN_XLSX_REQUIRED)
    if colmap.get("stt") is None:
        first = list(df.columns)[0] if len(df.columns) else ""
        warnings.append(
            f"Excel «{os.path.basename(excel_path)}» không có cột 'stt' "
            f"(ô tiêu đề đang là: {first!r}) — vẫn sắp xếp bình thường; "
            "STT được suy theo thứ tự dòng."
        )
    used_names: set[str] = set()
    plans: list[RowPlan] = []
    used_s: set[str] = set()

    for idx, row in df.iterrows():
        try:
            dev_raw = row[colmap["name"]]
            s_name = file_code_to_s_name(row[colmap["file"]])
            i0 = _to_int_img(row[colmap["img"]])
            i1 = _to_int_img(row[colmap["imgend"]])
        except Exception as e:
            warnings.append(f"Dòng {int(idx) + 2}: bỏ qua ({e})")
            continue
        # Bỏ qua hoàn toàn các dòng trống (không có tên thiết bị và không có file/ảnh) mà không cảnh báo
        is_empty_dev = (dev_raw is None) or (isinstance(dev_raw, float) and pd.isna(dev_raw)) or not str(dev_raw).strip()
        if is_empty_dev and s_name is None and i0 is None and i1 is None:
            continue

        if s_name is None or i0 is None or i1 is None:
            warnings.append(f"Dòng {int(idx) + 2}: thiếu file/img/imgend — bỏ qua.")
            continue
        if not _valid_img_index(i0):
            raise ValueError(
                f"Dòng {int(idx) + 2}: IMG ({i0}) ngoài giới hạn 000–999."
            )
        if not _valid_img_index(i1):
            raise ValueError(
                f"Dòng {int(idx) + 2}: IMG end ({i1}) ngoài giới hạn 000–999."
            )
        # Cho phép các thiết bị trỏ cùng 1 file ghi (Sxxxx)
        # if s_name in used_s:
        #     raise ValueError(f"Dòng {int(idx) + 2}: mã thư mục {s_name} bị lặp trong Excel.")
        # used_s.add(s_name)
        omit_col = colmap.get("imgomit")
        omit_all, w_omit = _parse_img_omit(row[omit_col]) if omit_col else (frozenset(), [])
        warnings.extend(w_omit)
        omit_eff = frozenset(n for n in omit_all if _img_in_range(n, i0, i1))
        outs = sorted(n for n in omit_all if not _img_in_range(n, i0, i1))
        if outs:
            warnings.append(
                f"Dòng {int(idx) + 2}: imgomit có chỉ số ngoài dải {_format_img_range(i0, i1)}: "
                f"{', '.join(_format_img_index(x) for x in outs)} (bỏ qua các mục ngoài dải)."
            )
        # Cột imglu: tuỳ chọn — ảnh load/unload dạng sóng (ảnh thứ 7)
        lu_col = colmap.get("imglu")
        img_lu = _to_int_img(row[lu_col]) if lu_col else None
        if img_lu is not None and not _valid_img_index(img_lu):
            warnings.append(
                f"Dòng {int(idx) + 2}: imglu ({img_lu}) ngoài giới hạn 000–999 — bỏ qua."
            )
            img_lu = None
        try:
            folder = sanitize_device_folder(dev_raw)
        except ValueError as e:
            raise ValueError(f"Dòng {int(idx) + 2}: {e}") from e
        folder = _unique_name(folder, used_names)
        plans.append(
            RowPlan(
                device_raw=str(dev_raw).strip(),
                folder_name=folder,
                s_key=s_name,
                img_start=i0,
                img_end=i1,
                img_omit=omit_eff,
                img_lu=img_lu,
                excel_row=int(idx) + 2,  # idx 0-based của data, row 1-indexed (header=row 1)
            )
        )
    if not plans:
        raise ValueError("Không có dòng hợp lệ nào trong Excel (sau khi lọc).")
    return plans, warnings

def _ranges_overlap(a0: int, a1: int, b0: int, b1: int) -> bool:
    """Kiểm tra xem hai dải ảnh có bị chồng lấn hay không.

    Args:
        a0 (int): Điểm bắt đầu dải A.
        a1 (int): Điểm kết thúc dải A.
        b0 (int): Điểm bắt đầu dải B.
        b1 (int): Điểm kết thúc dải B.

    Returns:
        bool: True nếu có chồng lấn, ngược lại False.
    """
    return bool(set(_iter_img_range(a0, a1)).intersection(_iter_img_range(b0, b1)))


def validate_plans_against_fs(
    plans: list[RowPlan],
    s_map: dict[str, str],
    bmp_map: dict[int, str],
) -> list[str]:
    """Kiểm tra tính hợp lệ của kế hoạch so với file hệ thống.

    Kiểm tra xem các thư mục Sxxxx và file ảnh BMP có tồn tại hay không,
    và kiểm tra trùng lặp dải ảnh giữa các thiết bị.

    Args:
        plans (list[RowPlan]): Danh sách kế hoạch.
        s_map (dict[str, str]): Map thư mục Sxxxx hiện có.
        bmp_map (dict[int, str]): Map file ảnh BMP hiện có.

    Returns:
        list[str]: Danh sách các thông báo lỗi (nếu có).
    """
    errors: list[str] = []
    for p in plans:
        if p.s_key not in s_map:
            errors.append(f"Thiết bị «{p.device_raw}»: không có thư mục {p.s_key} trong ZIP.")
        kept = [n for n in _iter_img_range(p.img_start, p.img_end) if n not in p.img_omit]
        if not kept:
            errors.append(
                f"Thiết bị «{p.device_raw}»: imgomit loại hết dải ảnh "
                f"{_format_img_range(p.img_start, p.img_end)}."
            )
        for n in kept:
            if n not in bmp_map:
                errors.append(
                    f"Thiết bị «{p.device_raw}»: thiếu ảnh {bmp_basename_for_index(n)}."
                )
    for i, pa in enumerate(plans):
        for pb in plans[i + 1 :]:
            if _ranges_overlap(pa.img_start, pa.img_end, pb.img_start, pb.img_end):
                errors.append(
                    f"Trùng dải ảnh: «{pa.device_raw}» "
                    f"({_format_img_range(pa.img_start, pa.img_end)}) "
                    f"và «{pb.device_raw}» ({_format_img_range(pb.img_start, pb.img_end)})."
                )
    return errors


def build_project_output(
    extract_root: str,
    output_parent: str,
    plans: list[RowPlan],
    s_map: dict[str, str],
    bmp_map: dict[int, str],
    warnings: Optional[list[str]] = None,
    output_folder_name: str = "Project_Output",
) -> str:
    """Tạo thư mục đầu ra và copy file theo kế hoạch.

    Args:
        extract_root (str): Thư mục giải nén ZIP gốc.
        output_parent (str): Thư mục chứa thư mục kết quả.
        plans (list[RowPlan]): Danh sách kế hoạch.
        s_map (dict[str, str]): Map thư mục Sxxxx.
        bmp_map (dict[int, str]): Map file ảnh BMP.
        warnings (Optional[list[str]]): Danh sách để lưu cảnh báo.
        output_folder_name (str): Tên thư mục đầu ra.

    Returns:
        str: Đường dẫn đến thư mục đã tạo.
    """
    if warnings is None:
        warnings = []
    out_root = os.path.join(output_parent, output_folder_name)
    os.makedirs(out_root, exist_ok=True)
    for p in plans:
        src_dir = s_map[p.s_key]
        dest_dir = os.path.join(out_root, p.folder_name)
        if os.path.exists(dest_dir):
            shutil.rmtree(dest_dir)
        shutil.copytree(src_dir, dest_dir)

        # Loại bỏ các ảnh không thuộc dải ảnh được giao cho thiết bị này khỏi thư mục đã sao chép
        allowed_img_indices = set(n for n in _iter_img_range(p.img_start, p.img_end) if n not in p.img_omit)
        if p.img_lu is not None:
            allowed_img_indices.add(p.img_lu)

        for fn in os.listdir(dest_dir):
            m_bmp = _BMP_RE.match(fn)
            if m_bmp:
                idx = int(m_bmp.group(1))
                if idx not in allowed_img_indices:
                    try:
                        os.remove(os.path.join(dest_dir, fn))
                    except OSError:
                        pass
                continue

            m_lu = re.match(r"^load-unload-(\d{3})\.bmp$", fn, re.IGNORECASE)
            if m_lu:
                idx = int(m_lu.group(1))
                if idx != p.img_lu:
                    try:
                        os.remove(os.path.join(dest_dir, fn))
                    except OSError:
                        pass
                continue

        for n in _iter_img_range(p.img_start, p.img_end):
            if n in p.img_omit:
                continue
            src_bmp = bmp_map[n]
            norm_src = os.path.normpath(src_bmp)
            base = bmp_basename_for_index(n)
            dest_bmp = os.path.join(dest_dir, base)

            if os.path.normpath(dest_bmp) == norm_src:
                continue

            if os.path.dirname(norm_src) == os.path.normpath(dest_dir):
                continue

            shutil.copy2(src_bmp, dest_bmp)
            try:
                os.remove(src_bmp)
            except OSError:
                pass

        # ── Ảnh load/unload (imglu) — tuỳ chọn, ảnh thứ 7 ──────────────
        if p.img_lu is not None:
            if p.img_lu not in bmp_map:
                warnings.append(
                    f"Thiết bị «{p.device_raw}»: không tìm thấy ảnh "
                    f"{bmp_basename_for_index(p.img_lu)} cho imglu — bỏ qua."
                )
            else:
                lu_dest_name = f"load-unload-{p.img_lu:03d}.BMP"
                lu_dest = os.path.join(dest_dir, lu_dest_name)
                
                already_copied = os.path.join(dest_dir, bmp_basename_for_index(p.img_lu))
                if os.path.exists(already_copied):
                    lu_src = already_copied
                    shutil.copy2(lu_src, lu_dest)
                    # Xóa bản gốc vì ta chỉ cần ảnh load-unload
                    try:
                        os.remove(lu_src)
                    except OSError:
                        pass
                else:
                    lu_src = bmp_map[p.img_lu]
                    shutil.copy2(lu_src, lu_dest)
                    # Xoá nguồn nếu nằm ngoài thư mục đích
                    if os.path.dirname(os.path.normpath(lu_src)) != os.path.normpath(dest_dir):
                        try:
                            os.remove(lu_src)
                        except OSError:
                            pass

    return out_root


def zip_directory(folder: str, zip_path: str) -> None:
    """Nén một thư mục thành file ZIP.

    Args:
        folder (str): Thư mục cần nén.
        zip_path (str): Đường dẫn file ZIP đầu ra.
    """
    parent = os.path.dirname(folder)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(folder):
            for fn in files:
                fp = os.path.join(root, fn)
                arc = os.path.relpath(fp, parent)
                zf.write(fp, arcname=arc)


def run_ocr_and_update_excel(
    excel_path: str,
    plans: list[RowPlan],
    bmp_map: dict[int, str],
    overwrite_existing: bool = False,
    progress_callback = None,
    start_pct: int = 20,
    end_pct: int = 95,
) -> list[str]:
    """Chạy OCR nhận dạng thông số từ ảnh và cập nhật vào file Excel.

    Args:
        excel_path (str): Đường dẫn đến file Excel cần cập nhật.
        plans (list[RowPlan]): Danh sách kế hoạch.
        bmp_map (dict[int, str]): Map file ảnh BMP.
        overwrite_existing (bool): Có ghi đè các ô đã có dữ liệu hay không.
        progress_callback: Hàm cập nhật tiến độ (%).
        start_pct: Phần trăm tiến độ bắt đầu.
        end_pct: Phần trăm tiến độ kết thúc.

    Returns:
        list[str]: Danh sách các cảnh báo nhận dạng được.
    """
    try:
        from openpyxl import load_workbook
    except ImportError:
        return ["Thiếu thư viện openpyxl — bỏ qua bước OCR điền Excel."]

    try:
        from modules.image.ocr_kew import read_device_ocr
    except ImportError as e:
        return [f"Không tải được module OCR ({e}) — bỏ qua bước OCR."]

    warnings_out: list[str] = []

    # Mở workbook để ghi trực tiếp
    try:
        # import muộn: tránh vòng
        from modules.kew.device_table import active_worksheet, freeze_formulas

        wb = load_workbook(excel_path)
        freeze_formulas(wb, excel_path)
        ws = active_worksheet(wb) or wb.worksheets[0]
    except Exception as e:
        return [f"OCR: không mở được workbook để ghi ({e})."]

    header_row = 1

    # ── Quét header hiện có trong worksheet ──────────────────────────────────
    existing_col_map: dict[str, int] = {}  # cột chuẩn hóa → col_idx (1-indexed)
    max_col = 0
    for col_idx, cell in enumerate(ws[header_row], start=1):
        max_col = max(max_col, col_idx)
        if cell.value is not None:
            k = _norm_key(str(cell.value))
            if k:
                existing_col_map[k] = col_idx

    # ── Đảm bảo mỗi cột OCR tồn tại trong header; tạo mới nếu chưa có ───────
    col_indices: dict[str, int] = {}
    for field in FIELD_XLSX_OCR:
        if field in existing_col_map:
            col_indices[field] = existing_col_map[field]
        else:
            max_col += 1
            ws.cell(row=header_row, column=max_col, value=field)
            col_indices[field] = max_col
            print(f"OCR: tạo mới cột «{field}» tại cột số {max_col}.")

    for idx, plan in enumerate(plans):
        if progress_callback:
            pct = start_pct + int((idx / len(plans)) * (end_pct - start_pct))
            progress_callback(pct, f"OCR: Nhận dạng thông số đo cho «{plan.device_raw}» ({idx+1}/{len(plans)})...")

        # Lấy danh sách ảnh thực tế sau khi loại bỏ omit (loại bỏ hoàn toàn khỏi chuỗi để không bị lệch thứ tự)
        valid_indices = [
            i for i in _iter_img_range(plan.img_start, plan.img_end)
            if i not in plan.img_omit
        ]

        # Chạy OCR cho thiết bị này
        ocr_vals, ocr_warns = read_device_ocr(
            bmp_indices=valid_indices,
            bmp_map=bmp_map,
        )
        if ocr_warns:
            warnings_out.extend([f"[{plan.device_raw}] {w}" for w in ocr_warns])

        # Ghi từng giá trị vào Excel
        for field_name, value in ocr_vals.items():
            if value is None or field_name not in col_indices:
                continue
            
            col_idx = col_indices[field_name]
            cell = ws.cell(row=plan.excel_row, column=col_idx)

            # Không ghi đè nếu ô đã có giá trị (trừ khi overwrite_existing)
            if not overwrite_existing and cell.value is not None and str(cell.value).strip():
                continue

            cell.value = round(value, 4)

    try:
        wb.save(excel_path)
    except Exception as e:
        warnings_out.append(f"OCR: không lưu được Excel sau khi cập nhật ({e}).")

    return warnings_out


def _estimate_current_char_from_df(df: pd.DataFrame) -> str | None:
    """Tự động phân loại đặc tính dòng điện (current_char) từ chuỗi dữ liệu INPS.

    Phân tích chuỗi dòng điện đo được từ các cột AVG_A1[A], AVG_A2[A], AVG_A3[A]
    trong file INPS để ước lượng đặc tính dòng điện:
    1. ổn định
    2. tương đối ổn định
    3. ổn định nhưng có biến đổi
    4. dao động quanh ngưỡng
    5. dao động biên độ lớn
    6. biên độ nhỏ
    7. biến đổi nhẹ
    8. dao động nhẹ
    9. biến đổi liên tục
    10. biến đổi liên tục theo tải
    11. load/unload

    Đoạn khởi động/dừng ở hai đầu chuỗi được cắt trước khi thống kê
    (``trim_transients``); load/unload cần ít nhất ``LU_MIN_TRANSITIONS`` lần
    chuyển mức.
    """
    import numpy as np

    if df is None or df.empty:
        return None

    # Tìm các cột dòng điện trung bình
    current_cols = []
    for prefix in ("AVG_A1", "AVG_A2", "AVG_A3"):
        col = next((c for c in df.columns if c.upper().startswith(prefix) and "DEG" not in c.upper()), None)
        if col:
            current_cols.append(col)

    if not current_cols:
        current_cols = [
            c for c in df.columns 
            if "AVG_A" in c.upper() and not any(x in c.upper() for x in ("_MIN", "_MAX", "DEG"))
        ]

    if not current_cols:
        return None

    # Lấy chuỗi số thực
    df_currents = df[current_cols].apply(pd.to_numeric, errors='coerce').dropna(how='all')
    if df_currents.empty:
        return None

    # Tính dòng điện trung bình 3 pha tại mỗi thời điểm
    mean_currents = df_currents.mean(axis=1)
    mean_val = mean_currents.mean()
    
    if mean_val < 0.1:  # Thiết bị không chạy hoặc dòng cực nhỏ
        return "ổn định"

    mean_currents = pd.Series(trim_transients(mean_currents.to_numpy(dtype=float)))
    mean_val = float(mean_currents.mean())

    std_val = mean_currents.std()
    cv = std_val / mean_val if mean_val > 0 else 0.0

    p10 = mean_currents.quantile(0.10)
    p90 = mean_currents.quantile(0.90)
    
    mid_low = p10 + (p90 - p10) * 0.25
    mid_high = p10 + (p90 - p10) * 0.75
    in_middle = mean_currents[(mean_currents > mid_low) & (mean_currents < mid_high)].count()
    total = len(mean_currents)
    mid_ratio = in_middle / total if total > 0 else 0.0

    diffs = np.abs(np.diff(mean_currents.values))
    mean_diff = np.mean(diffs) if len(diffs) > 0 else 0.0
    step_ratio = mean_diff / std_val if std_val > 0 else 0.0

    # 0. Kiểm tra đỉnh cao đột biến có tính chu kỳ (max / median > 1.8)
    med_val = float(mean_currents.median()) if total > 0 else 0.0
    max_val = float(mean_currents.max()) if total > 0 else 0.0
    if med_val > 0 and (max_val / med_val) > 1.8:
        spike_ratio = float((mean_currents > (med_val * 1.4)).sum()) / float(total)
        if 0.01 <= spike_ratio <= 0.25:
            return "cao đột biến và có tính chu kỳ"

    # 1. Kiểm tra load/unload (chạy bimodal)
    if (
        mid_ratio < 0.15
        and p90 > 0
        and (p10 / p90) < 0.65
        and count_level_transitions(mean_currents.to_numpy()) >= LU_MIN_TRANSITIONS
    ):
        return "load/unload"

    # 2. Kiểm tra mức độ ổn định & các dạng trend
    if cv <= 0.02:
        return "ổn định"

    # Tải phân cấp / ổn định có chuyển mức: CV 0.03-0.18 nhưng tỉ lệ biên độ biến thiên rất nhỏ (tải giữ phẳng ở các giai đoạn)
    if 0.03 <= cv <= 0.18 and step_ratio < 0.25:
        return "ổn định nhưng có biến đổi"

    # Dao động liên tục quanh ngưỡng đặt: CV 0.04-0.20 và dữ liệu tập trung xung quanh ngưỡng trung bình với phản hồi liên tục
    if 0.04 <= cv <= 0.20 and mid_ratio >= 0.40 and step_ratio >= 0.25:
        return "dao động quanh ngưỡng"

    # Dao động biên độ lớn: CV > 0.25
    if cv > 0.25:
        return "dao động biên độ lớn"

    # Phân loại theo dải CV tiêu chuẩn
    if cv <= 0.05:
        return "tương đối ổn định"
    elif cv <= 0.08:
        return "biên độ nhỏ"
    elif cv <= 0.11:
        return "biến đổi nhẹ"
    elif cv <= 0.15:
        return "dao động nhẹ"
    else:
        if step_ratio < 0.40:
            return "biến đổi liên tục theo tải"
        else:
            return "biến đổi liên tục"


def auto_fill_current_char(
    excel_path: str,
    plans: list[RowPlan],
    s_map: dict[str, str],
    overwrite_existing: bool = False,
    progress_callback = None,
    start_pct: int = 95,
    end_pct: int = 97,
) -> list[str]:
    """Tự động phân tích file INPS để điền/cập nhật cột current_char trong Excel.

    Args:
        excel_path (str): Đường dẫn đến file Excel cần cập nhật.
        plans (list[RowPlan]): Danh sách kế hoạch.
        s_map (dict[str, str]): Map thư mục Sxxxx.
        overwrite_existing (bool): Có ghi đè các ô đã có dữ liệu hay không.
        progress_callback: Hàm cập nhật tiến độ (%).
        start_pct: Phần trăm tiến độ bắt đầu.
        end_pct: Phần trăm tiến độ kết thúc.

    Returns:
        list[str]: Danh sách các cảnh báo nhận dạng được.
    """
    try:
        from openpyxl import load_workbook
    except ImportError:
        return ["Thiếu thư viện openpyxl — bỏ qua tự động điền current_char."]

    warnings_out: list[str] = []

    try:
        # import muộn: tránh vòng
        from modules.kew.device_table import active_worksheet, freeze_formulas

        wb = load_workbook(excel_path)
        freeze_formulas(wb, excel_path)
        ws = active_worksheet(wb) or wb.worksheets[0]
    except Exception as e:
        return [f"current_char: không mở được workbook để ghi ({e})."]

    header_row = 1
    existing_col_map: dict[str, int] = {}
    for col_idx, cell in enumerate(ws[header_row], start=1):
        if cell.value is not None:
            k = _norm_key(str(cell.value))
            if k:
                existing_col_map[k] = col_idx

    col_idx = existing_col_map.get("current_char")
    if not col_idx:
        max_col = 0
        for col_idx_temp, _ in enumerate(ws[header_row], start=1):
            max_col = col_idx_temp
        col_idx = max_col + 1
        ws.cell(row=header_row, column=col_idx, value="current_char")
        print(f"Tạo mới cột «current_char» tại cột số {col_idx}.")

    from modules.kew.analyse_kew import find_file, parse_inps

    for idx, plan in enumerate(plans):
        if progress_callback:
            pct = start_pct + int((idx / len(plans)) * (end_pct - start_pct))
            progress_callback(pct, f"Dòng điện: Ước lượng current_char cho «{plan.device_raw}» ({idx+1}/{len(plans)})...")

        # Kiểm tra xem ô đã có giá trị chưa
        cell = ws.cell(row=plan.excel_row, column=col_idx)
        if not overwrite_existing and cell.value is not None and str(cell.value).strip():
            continue

        folder_path = s_map.get(plan.s_key)
        if not folder_path or not os.path.isdir(folder_path):
            continue

        inps_path = find_file(folder_path, "INPS")
        if not inps_path or not os.path.isfile(inps_path):
            continue

        try:
            _, df = parse_inps(inps_path)
            estimated = _estimate_current_char_from_df(df)
            if estimated:
                cell.value = estimated
                print(f"[{plan.device_raw}] Tự động nhận diện current_char: {estimated}")
        except Exception as e:
            warnings_out.append(f"[{plan.device_raw}] Lỗi ước lượng current_char: {e}")

    try:
        wb.save(excel_path)
    except Exception as e:
        warnings_out.append(f"current_char: không lưu được Excel sau khi cập nhật ({e}).")

    return warnings_out


def process_field_zip_bytes(
    zip_bytes: bytes,
    work_dir: str,
    run_ocr: bool = True,
    ocr_overwrite: bool = False,
    original_filename: str = "KEW",
    progress_callback = None,
) -> tuple[str, list[str], list[str]]:
    """Xử lý toàn bộ quy trình tổ chức hồ sơ từ dữ liệu ZIP.

    Tự động phát hiện 2 chế độ:
    1. **Chế độ thông thường**: ZIP có file Excel kế hoạch + thư mục ``Sxxxx`` + ảnh BMP →
       đổi tên thư mục, di chuyển ảnh, chạy OCR và điền Excel.
    2. **Chế độ đã sắp xếp sẵn**: ZIP **không có Excel** + thư mục thiết bị đã đặt tên sẵn
       chứa ảnh BMP bên trong → tạo mới Excel, chạy OCR, điền đầy đủ các cột nhận dạng và
       dự đoán, giữ nguyên cấu trúc thư mục.

    Args:
        zip_bytes (bytes): Dữ liệu nhị phân của file ZIP đầu vào.
        work_dir (str): Thư mục làm việc tạm thời.
        run_ocr (bool): Có chạy OCR hay không.
        ocr_overwrite (bool): Có ghi đè dữ liệu OCR hay không.
        original_filename (str): Tên file ZIP gốc (không có đuôi).
        progress_callback: Hàm cập nhật tiến độ (%).

    Returns:
        tuple[str, list[str], list[str]]: Một tuple gồm:
            - Đường dẫn file ZIP kết quả.
            - Danh sách các cảnh báo.
            - Danh sách các lỗi nghiêm trọng (khiến quy trình dừng lại).
    """
    warnings: list[str] = []
    
    if progress_callback:
        progress_callback(5, "Giải nén tệp ZIP hiện trường...")

    extract = os.path.join(work_dir, "in")
    os.makedirs(extract, exist_ok=True)
    from modules.report.gen_word import safe_extract_zip

    safe_extract_zip(zip_bytes, extract)

    return process_extracted_field_dir(
        extract, work_dir, original_filename=original_filename,
        progress_callback=progress_callback,
    )


def process_extracted_field_dir(
    extract_root: str,
    work_dir: str,
    original_filename: str = "KEW",
    progress_callback=None,
    *,
    make_zip: bool = True,
) -> tuple[str, list[str], list[str]]:
    """Xử lý thư mục đã giải nén (phần sau giải nén của ``process_field_zip_bytes``).

    Args:
        extract_root (str): Thư mục đã giải nén ZIP.
        work_dir (str): Thư mục làm việc tạm thời.
        original_filename (str): Tên dùng cho thư mục/ZIP kết quả.
        progress_callback: Hàm cập nhật tiến độ (%).
        make_zip (bool): False thì không nén, trả về thư mục hồ sơ trong ``staging``.

    Returns:
        tuple[str, list[str], list[str]]: (ZIP hoặc thư mục kết quả, cảnh báo, lỗi nghiêm trọng).
    """
    warnings: list[str] = []
    extract = extract_root

    if progress_callback:
        progress_callback(10, "Tìm tệp Excel và phân tích thư mục...")

    excel_path = find_first_excel(extract)
    if not excel_path:
        # ── Thử chế độ "Không có Excel + file đã sắp xếp sẵn" ───────────────
        if progress_callback:
            progress_callback(12, "Không tìm thấy Excel — kiểm tra chế độ thư mục đã sắp xếp sẵn...")
        return process_prearranged_zip_bytes(
            extract_root=extract,
            work_dir=work_dir,
            original_filename=original_filename,
            progress_callback=progress_callback,
            warnings=warnings,
            make_zip=make_zip,
        )

    s_map, s_err = scan_s_folders(extract)
    warnings.extend(s_err)
    bmp_map, bmp_dup = scan_bmp_files(extract)
    warnings.extend(bmp_dup)

    if progress_callback:
        progress_callback(15, "Đọc danh sách kế hoạch từ Excel...")

    try:
        plans, w2 = read_plans_from_excel(excel_path)
        warnings.extend(w2)
    except ValueError as e:
        return "", warnings, [str(e)]

    fatal = validate_plans_against_fs(plans, s_map, bmp_map)
    if fatal:
        return "", warnings, fatal

    # ── Chạy OCR tự động điền Excel ──────────────────────────────────────────
    # CẢI TIẾN: Luôn luôn OCR và ghi đè theo yêu cầu của USER
    run_ocr_forced = True
    ocr_overwrite_forced = True
    if run_ocr_forced:
        if progress_callback:
            progress_callback(20, "OCR: Bắt đầu nhận dạng thông số đo từ ảnh...")
        ocr_warns = run_ocr_and_update_excel(
            excel_path=excel_path,
            plans=plans,
            bmp_map=bmp_map,
            overwrite_existing=ocr_overwrite_forced,
            progress_callback=progress_callback,
            start_pct=20,
            end_pct=95,
        )
        warnings.extend(ocr_warns)

    # ── Tự động điền current_char từ file INPS ──────────────────────────────
    if progress_callback:
        progress_callback(95, "Dòng điện: Bắt đầu ước lượng đặc tính dòng điện...")
    inps_warns = auto_fill_current_char(
        excel_path=excel_path,
        plans=plans,
        s_map=s_map,
        overwrite_existing=ocr_overwrite_forced,
        progress_callback=progress_callback,
        start_pct=95,
        end_pct=96,
    )
    warnings.extend(inps_warns)

    # ── Tự động kiểm tra và xóa dấu trừ trên ảnh đo khi bị ngược CT ────────
    if progress_callback:
        progress_callback(96, "Tự động kiểm tra và sửa ảnh màn hình bị ngược CT...")
    from modules.compress.rust_backend import ImgcoreMissingError
    from modules.image.image_api import fix_ct_reversal_in_sd140_image
    from modules.kew.analyse_kew import find_file, parse_inps
    for plan in plans:
        folder_path = s_map.get(plan.s_key)
        if not folder_path or not os.path.isdir(folder_path):
            continue
        inps_path = find_file(folder_path, "INPS")
        if inps_path and os.path.isfile(inps_path):
            try:
                _, df_inps = parse_inps(inps_path)
                if df_inps is not None and df_inps.attrs.get('ct_reversed'):
                    sd140_bmp_path = bmp_map.get(plan.img_start)
                    if sd140_bmp_path and os.path.isfile(sd140_bmp_path):
                        fixed = fix_ct_reversal_in_sd140_image(sd140_bmp_path)
                        if fixed:
                            warnings.append(
                                f"«{plan.device_raw}»: Đã tự động xóa dấu trừ (-) do đấu ngược CT trên ảnh PS-SD{plan.img_start:03d}.BMP."
                            )
            except ImgcoreMissingError:
                raise
            except Exception as e:
                print(f"[WARN] Lỗi kiểm tra/sửa ảnh ngược CT cho {plan.device_raw}: {e}")

    if progress_callback:
        progress_callback(97, "Sắp xếp thư mục và copy ảnh...")

    staging = os.path.join(work_dir, "staging")
    os.makedirs(staging, exist_ok=True)
    
    out_folder_name = f"KEW_{original_filename}"
    build_project_output(extract, staging, plans, s_map, bmp_map, warnings, output_folder_name=out_folder_name)

    if progress_callback:
        progress_callback(98, "Sao chép tệp Excel đã cập nhật...")

    # Copy Excel (đã cập nhật nếu run_ocr=True) vào thư mục kết quả
    excel_dst = os.path.join(staging, out_folder_name, os.path.basename(excel_path))
    if not os.path.exists(excel_dst):
        shutil.copy2(excel_path, excel_dst)

    proj = os.path.join(staging, out_folder_name)
    if make_zip:
        if progress_callback:
            progress_callback(99, "Đóng gói kết quả thành tệp ZIP...")
        out_zip = os.path.join(work_dir, f"{original_filename}_processed.zip")
        zip_directory(proj, out_zip)
    else:
        out_zip = proj

    if progress_callback:
        progress_callback(100, "Hoàn tất xử lý sơ bộ!")

    return out_zip, warnings, []


# ══════════════════════════════════════════════════════════════════════════════
# CHẾ ĐỘ "KHÔNG CÓ EXCEL + FILE ĐÃ SẮP XẾP SẴN"
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class PreArrangedDevice:
    """Thông tin một thiết bị trong chế độ thư mục đã sắp xếp sẵn."""
    folder_name: str       # Tên thư mục thiết bị (= tên thiết bị)
    folder_path: str       # Đường dẫn tuyệt đối đến thư mục
    bmp_indices: list[int] # Danh sách chỉ số ảnh BMP tìm được trong thư mục
    img_start: int         # Chỉ số ảnh đầu dải theo vòng (img)
    img_end: int           # Chỉ số ảnh cuối dải theo vòng (imgend)
    excel_row: int         # Chỉ số hàng trong Excel (1-based, bao gồm header)


# Tên thư mục chỉ để chứa ảnh (không phải tên thiết bị)
_IMAGE_DIR_RE = re.compile(
    r"^(anh|ảnh|hinh|hình|hinh anh|hình ảnh|images?|img|photos?|pics?|pictures?|bmp|dcim|screens?|\d+)$"
)


def is_image_dir_name(name: str) -> bool:
    return bool(_IMAGE_DIR_RE.match(unicodedata.normalize("NFC", name).strip().casefold()))


def device_child_dirs(path: str | Path) -> list[str]:
    """Tên thư mục con có thể là thiết bị (bỏ ``Sxxxx`` thuần và rác hệ điều hành)."""
    try:
        entries = sorted(os.listdir(path))
    except OSError:
        return []
    return [
        e for e in entries
        if os.path.isdir(os.path.join(path, e))
        and e not in _SKIP_DIR_NAMES
        and not e.startswith("._")
        and not _S_DIR_RE.match(e)  # Sxxxx là chế độ thông thường
    ]


def _direct_files(path: str | Path) -> list[str]:
    try:
        return [f for f in os.listdir(path) if os.path.isfile(os.path.join(path, f))]
    except OSError:
        return []


def tree_bmp_indices(path: str | Path) -> list[int]:
    found: list[int] = []
    for dirpath, _, filenames in os.walk(path):
        if _is_skipped_path(dirpath):
            continue
        for fn in filenames:
            m = _BMP_RE.match(fn)
            if m:
                found.append(int(m.group(1)))
    return found


def tree_has_inps(path: str | Path) -> bool:
    return any(
        _DEVICE_MARKER_RE.match(f) for _, _, files in os.walk(path) for f in files
    )


def loose_bmp_warning(path: str | Path, root: str | Path) -> str | None:
    """Cảnh báo ảnh BMP nằm trực tiếp trong thư mục bọc hoặc thư mục gốc."""
    count = sum(1 for f in _direct_files(path) if _BMP_RE.match(f))
    if not count:
        return None
    same = os.path.normpath(str(path)) == os.path.normpath(str(root))
    where = "thư mục gốc" if same else os.path.basename(os.path.normpath(str(path)))
    return f"«{where}»: có {count} ảnh BMP nằm ngoài thư mục thiết bị, đã bỏ qua."


def is_container_dir(path: str | Path, depth: int = 0) -> bool:
    """``path`` chỉ bọc các thư mục thiết bị khác, bản thân không phải thiết bị."""
    if depth > _PREARRANGED_MAX_DEPTH:
        return False
    files = _direct_files(path)
    if any(_DEVICE_MARKER_RE.match(f) for f in files):
        return False  # thiết bị: ảnh ở thư mục con vẫn thuộc nó

    has_inps = False
    stack = [os.path.join(path, c) for c in device_child_dirs(path)]
    while stack:
        d = stack.pop()
        if any(_DEVICE_MARKER_RE.match(f) for f in _direct_files(d)):
            has_inps = True
            if tree_bmp_indices(d):
                return True
        stack.extend(os.path.join(d, c) for c in device_child_dirs(d))
    if has_inps:
        return False

    bmp_children = [
        c for c in device_child_dirs(path) if tree_bmp_indices(os.path.join(path, c))
    ]
    if len(bmp_children) >= 2 or any(_S_NAMED_DIR_RE.match(c) for c in bmp_children):
        return True
    if len(bmp_children) != 1 or any(_BMP_RE.match(f) for f in files):
        return False
    only = bmp_children[0]
    if is_container_dir(os.path.join(path, only), depth + 1):
        return True
    # «anh/lan1»: thư mục ảnh chia lần chụp, không phải thư mục bọc
    own = os.path.basename(os.path.normpath(str(path)))
    return not (is_image_dir_name(only) or is_image_dir_name(own))


def scan_prearranged_devices(root: str) -> tuple[list[PreArrangedDevice], list[str]]:
    """Quét các thư mục thiết bị đã được đặt tên sẵn trong chế độ pre-arranged.

    Thiết bị là thư mục con (không phải ``Sxxxx`` thuần) có ít nhất một ảnh
    ``PS-SDxxx.BMP`` trong cây con. Thư mục bọc (xem :func:`is_container_dir`)
    được đi xuống, tối đa 5 cấp.

    Args:
        root (str): Thư mục gốc đã giải nén.

    Returns:
        tuple[list[PreArrangedDevice], list[str]]: Một tuple gồm:
            - Danh sách ``PreArrangedDevice`` theo thứ tự duyệt thư mục.
            - Danh sách cảnh báo (VD trùng tên thư mục thiết bị).
    """
    warnings: list[str] = []
    devices: list[PreArrangedDevice] = []
    used_names: set[str] = set()

    def _add_device(name: str, path: str, indices: list[int]) -> None:
        unique = name
        n = 2
        while unique.casefold() in used_names:
            unique = f"{name}_{n}"
            n += 1
        if unique != name:
            rel = os.path.relpath(path, root)
            warnings.append(
                f"Thư mục thiết bị trùng tên «{name}» ({rel}) — đổi thành «{unique}» trong kết quả."
            )
        used_names.add(unique.casefold())
        indices = _circular_img_order(indices)
        devices.append(PreArrangedDevice(
            folder_name=unique,
            folder_path=os.path.abspath(path),
            bmp_indices=indices,
            img_start=indices[0],
            img_end=indices[-1],
            excel_row=len(devices) + 2,  # Header ở row 1
        ))

    def _walk(dir_path: str, depth: int) -> None:
        if depth > _PREARRANGED_MAX_DEPTH:
            return
        loose = loose_bmp_warning(dir_path, root)
        if loose:
            warnings.append(loose)
        entries = device_child_dirs(dir_path)
        with_inps = {e for e in entries if tree_has_inps(os.path.join(dir_path, e))}
        for entry in entries:
            path = os.path.join(dir_path, entry)
            indices = tree_bmp_indices(path)
            if not indices:
                # có thể là thư mục phụ trợ; có INPS thì phải báo vì thiếu ảnh
                for dirpath, _, files in os.walk(path):
                    if any(_DEVICE_MARKER_RE.match(f) for f in files):
                        warnings.append(
                            f"«{os.path.basename(dirpath)}»: có file INPS nhưng không có ảnh BMP, "
                            "đã bỏ qua."
                        )
                continue
            if is_container_dir(path, depth + 1):
                _walk(path, depth + 1)
                continue
            if is_image_dir_name(entry) and entry not in with_inps and with_inps:
                warnings.append(
                    f"«{entry}»: thư mục ảnh nằm ngoài thư mục thiết bị, đã bỏ qua."
                )
                continue
            _add_device(entry, path, indices)

    _walk(root, 0)
    return devices, warnings


def create_excel_from_prearranged(
    devices: list[PreArrangedDevice],
    output_path: str,
) -> None:
    """Tạo file Excel mới với đầy đủ cột từ danh sách thiết bị đã sắp xếp sẵn.

    Điền sẵn các cột nhận dạng (``stt``, ``name``, ``img``, ``imgend``) từ thông
    tin quét thư mục. Các cột ``file``, ``type``, ``pdm`` được để trống cho user
    điền tay. Tất cả cột OCR và ``current_char`` cũng được tạo sẵn (trống) để
    bước OCR sau điền vào.

    Args:
        devices (list[PreArrangedDevice]): Danh sách thiết bị đã quét.
        output_path (str): Đường dẫn file Excel đầu ra (.xlsx).
    """
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    except ImportError:
        raise ImportError("Thiếu thư viện openpyxl để tạo file Excel.")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Field Data"

    # ── Header row ────────────────────────────────────────────────────────────
    # Thứ tự cột: required + optional + ocr (theo FIELD_XLSX_HEADERS)
    headers = list(FIELD_XLSX_HEADERS)
    header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    thin = Side(style="thin", color="AAAAAA")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
        ws.column_dimensions[cell.column_letter].width = max(10, len(h) + 4)

    # ── Đánh dấu màu cho các cột tùy chọn và OCR ─────────────────────────────
    optional_fill = PatternFill(start_color="374151", end_color="374151", fill_type="solid")
    ocr_fill = PatternFill(start_color="064E3B", end_color="064E3B", fill_type="solid")
    optional_set = set(FIELD_XLSX_OPTIONAL)
    ocr_set = set(FIELD_XLSX_OCR)
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx)
        if h in optional_set:
            cell.fill = optional_fill
        elif h in ocr_set or h == "current_char":
            cell.fill = ocr_fill

    # ── Data rows ─────────────────────────────────────────────────────────────
    header_map = {h: i + 1 for i, h in enumerate(headers)}
    data_font = Font(size=10)
    data_align = Alignment(vertical="center")

    for stt, dev in enumerate(devices, start=1):
        row = dev.excel_row
        # Điền các cột nhận dạng có sẵn
        ws.cell(row=row, column=header_map["stt"], value=stt)
        ws.cell(row=row, column=header_map["name"], value=_strip_s_prefix(dev.folder_name))
        ws.cell(row=row, column=header_map["img"], value=dev.img_start)
        ws.cell(row=row, column=header_map["imgend"], value=dev.img_end)
        # Điền imgomit nếu có ảnh bị thiếu trong dải (gap giữa img_start và img_end)
        if dev.bmp_indices:
            actual = set(dev.bmp_indices)
            try:
                missing = [n for n in _iter_img_range(dev.img_start, dev.img_end) if n not in actual]
            except ValueError:
                missing = []
            if missing:
                omit_str = ", ".join(str(n) for n in missing)
                ws.cell(row=row, column=header_map["imgomit"], value=omit_str)

        # Áp dụng style cho toàn bộ dòng
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=row, column=col_idx)
            cell.font = data_font
            cell.alignment = data_align
            cell.border = border

    ws.row_dimensions[1].height = 28
    wb.save(output_path)


def run_ocr_on_prearranged(
    excel_path: str,
    devices: list[PreArrangedDevice],
    progress_callback=None,
    start_pct: int = 20,
    end_pct: int = 95,
) -> list[str]:
    """Chạy OCR cho từng thiết bị trong chế độ pre-arranged và điền Excel.

    Khác với ``run_ocr_and_update_excel()``, hàm này lấy ảnh BMP trực tiếp từ
    thư mục của mỗi thiết bị (``device.folder_path``) thay vì từ bmp_map toàn cục.

    Args:
        excel_path (str): Đường dẫn đến file Excel cần cập nhật.
        devices (list[PreArrangedDevice]): Danh sách thiết bị.
        progress_callback: Hàm cập nhật tiến độ (%).
        start_pct: Phần trăm tiến độ bắt đầu.
        end_pct: Phần trăm tiến độ kết thúc.

    Returns:
        list[str]: Danh sách cảnh báo phát sinh.
    """
    try:
        from openpyxl import load_workbook
    except ImportError:
        return ["Thiếu thư viện openpyxl — bỏ qua bước OCR điền Excel."]

    try:
        from modules.image.ocr_kew import read_device_ocr
    except ImportError as e:
        return [f"Không tải được module OCR ({e}) — bỏ qua bước OCR."]

    warnings_out: list[str] = []

    try:
        wb = load_workbook(excel_path)
        ws = wb.active
    except Exception as e:
        return [f"OCR: không mở được workbook để ghi ({e})."]

    header_row = 1

    # Quét header để lấy col_indices
    existing_col_map: dict[str, int] = {}
    max_col = 0
    for col_idx, cell in enumerate(ws[header_row], start=1):
        max_col = max(max_col, col_idx)
        if cell.value is not None:
            k = _norm_key(str(cell.value))
            if k:
                existing_col_map[k] = col_idx

    # Đảm bảo các cột OCR tồn tại
    col_indices: dict[str, int] = {}
    for field in FIELD_XLSX_OCR:
        if field in existing_col_map:
            col_indices[field] = existing_col_map[field]
        else:
            max_col += 1
            ws.cell(row=header_row, column=max_col, value=field)
            col_indices[field] = max_col
            print(f"OCR (pre-arranged): tạo mới cột «{field}» tại cột số {max_col}.")

    for idx, dev in enumerate(devices):
        if progress_callback:
            pct = start_pct + int((idx / len(devices)) * (end_pct - start_pct))
            progress_callback(pct, f"OCR: Nhận dạng thông số đo cho «{dev.folder_name}» ({idx+1}/{len(devices)})...")

        # Xây dựng bmp_map cục bộ cho thư mục này
        local_bmp_map: dict[int, str] = {}
        for dirpath, _, filenames in os.walk(dev.folder_path):
            if _is_skipped_path(dirpath):
                continue
            for fn in filenames:
                m = _BMP_RE.match(fn)
                if m:
                    local_bmp_map[int(m.group(1))] = os.path.join(dirpath, fn)

        if not local_bmp_map:
            warnings_out.append(f"[{dev.folder_name}] Không tìm thấy ảnh BMP — bỏ qua OCR.")
            continue

        ocr_vals, ocr_warns = read_device_ocr(
            bmp_indices=dev.bmp_indices,
            bmp_map=local_bmp_map,
        )
        if ocr_warns:
            warnings_out.extend([f"[{dev.folder_name}] {w}" for w in ocr_warns])

        for field_name, value in ocr_vals.items():
            if value is None or field_name not in col_indices:
                continue
            col_idx = col_indices[field_name]
            cell = ws.cell(row=dev.excel_row, column=col_idx)
            if cell.value is not None and str(cell.value).strip():
                continue
            cell.value = round(value, 4)

    try:
        wb.save(excel_path)
    except Exception as e:
        warnings_out.append(f"OCR: không lưu được Excel sau khi cập nhật ({e}).")

    return warnings_out


def auto_fill_current_char_prearranged(
    excel_path: str,
    devices: list[PreArrangedDevice],
    progress_callback=None,
    start_pct: int = 95,
    end_pct: int = 97,
) -> list[str]:
    """Tự động điền cột ``current_char`` từ file INPS cho chế độ pre-arranged.

    Args:
        excel_path (str): Đường dẫn đến file Excel cần cập nhật.
        devices (list[PreArrangedDevice]): Danh sách thiết bị.
        progress_callback: Hàm cập nhật tiến độ (%).
        start_pct: Phần trăm tiến độ bắt đầu.
        end_pct: Phần trăm tiến độ kết thúc.

    Returns:
        list[str]: Danh sách cảnh báo.
    """
    try:
        from openpyxl import load_workbook
    except ImportError:
        return ["Thiếu thư viện openpyxl — bỏ qua tự động điền current_char."]

    warnings_out: list[str] = []

    try:
        wb = load_workbook(excel_path)
        ws = wb.active
    except Exception as e:
        return [f"current_char: không mở được workbook để ghi ({e})."]

    header_row = 1
    existing_col_map: dict[str, int] = {}
    for col_idx, cell in enumerate(ws[header_row], start=1):
        if cell.value is not None:
            k = _norm_key(str(cell.value))
            if k:
                existing_col_map[k] = col_idx

    col_idx_cc = existing_col_map.get("current_char")
    if not col_idx_cc:
        max_col = max(existing_col_map.values(), default=0)
        col_idx_cc = max_col + 1
        ws.cell(row=header_row, column=col_idx_cc, value="current_char")
        print(f"Tạo mới cột «current_char» tại cột số {col_idx_cc}.")

    from modules.kew.analyse_kew import find_file, parse_inps

    for idx, dev in enumerate(devices):
        if progress_callback:
            pct = start_pct + int((idx / len(devices)) * (end_pct - start_pct))
            progress_callback(pct, f"Dòng điện: Ước lượng current_char cho «{dev.folder_name}» ({idx+1}/{len(devices)})...")

        cell = ws.cell(row=dev.excel_row, column=col_idx_cc)
        if cell.value is not None and str(cell.value).strip():
            continue

        inps_path = find_file(dev.folder_path, "INPS")
        if not inps_path or not os.path.isfile(inps_path):
            continue

        try:
            _, df = parse_inps(inps_path)
            estimated = _estimate_current_char_from_df(df)
            if estimated:
                cell.value = estimated
                print(f"[{dev.folder_name}] Tự động nhận diện current_char: {estimated}")
        except Exception as e:
            warnings_out.append(f"[{dev.folder_name}] Lỗi ước lượng current_char: {e}")

    try:
        wb.save(excel_path)
    except Exception as e:
        warnings_out.append(f"current_char: không lưu được Excel sau khi cập nhật ({e}).")

    return warnings_out


def process_prearranged_zip_bytes(
    extract_root: str,
    work_dir: str,
    original_filename: str = "KEW",
    progress_callback=None,
    warnings: Optional[list[str]] = None,
    make_zip: bool = True,
) -> tuple[str, list[str], list[str]]:
    """Xử lý ZIP không có Excel, thư mục thiết bị và ảnh đã sắp xếp sẵn.

    Quy trình:
    1. Quét thư mục thiết bị và ảnh BMP bên trong.
    2. Tạo file Excel mới với đầy đủ cột (tên thiết bị, dải ảnh, imgomit v.v.).
    3. Chạy OCR và điền các cột dự đoán (p, cos_phi, i_max, ...).
    4. Tự động ước lượng ``current_char`` từ file INPS.
    5. Nén lại toàn bộ (giữ nguyên cấu trúc thư mục + thêm Excel mới).

    Args:
        extract_root (str): Thư mục đã giải nén ZIP gốc.
        work_dir (str): Thư mục làm việc tạm thời.
        original_filename (str): Tên file ZIP gốc (không có đuôi).
        progress_callback: Hàm cập nhật tiến độ (%).
        warnings (Optional[list[str]]): Danh sách cảnh báo đầu vào (sẽ được nối thêm).

    Returns:
        tuple[str, list[str], list[str]]: Một tuple gồm:
            - Đường dẫn file ZIP kết quả.
            - Danh sách cảnh báo (đã gộp).
            - Danh sách lỗi nghiêm trọng.
    """
    if warnings is None:
        warnings = []

    if progress_callback:
        progress_callback(15, "Quét thư mục thiết bị đã sắp xếp sẵn...")

    devices, scan_warns = scan_prearranged_devices(extract_root)
    warnings.extend(scan_warns)

    if not devices:
        return "", warnings, [
            "Không tìm thấy file Excel và không phát hiện thư mục thiết bị nào "
            "có ảnh BMP. Vui lòng kiểm tra lại cấu trúc ZIP:\n"
            "  • Chế độ thông thường: ZIP cần có file .xlsx kế hoạch + thư mục Sxxxx + ảnh BMP.\n"
            "  • Chế độ đã sắp xếp sẵn: ZIP cần có thư mục thiết bị (tên bất kỳ, không phải Sxxxx) "
            "chứa ảnh PS-SDxxx.BMP bên trong."
        ]

    if progress_callback:
        progress_callback(18, f"Tìm thấy {len(devices)} thư mục thiết bị — tạo file Excel mới...")

    # Tạo Excel mới trong extract_root
    excel_name = f"{original_filename}_field.xlsx"
    excel_path = os.path.join(extract_root, excel_name)
    try:
        create_excel_from_prearranged(devices, excel_path)
    except Exception as e:
        return "", warnings, [f"Không tạo được file Excel: {e}"]

    warnings.append(
        f"Chế độ đã sắp xếp sẵn: Đã tạo file Excel «{excel_name}» "
        f"với {len(devices)} dòng thiết bị. Cột «file», «type», «pdm» để trống — "
        f"vui lòng điền thủ công trước khi tạo báo cáo Word."
    )

    # ── Chạy OCR ──────────────────────────────────────────────────────────────
    if progress_callback:
        progress_callback(20, "OCR: Bắt đầu nhận dạng thông số đo từ ảnh...")

    ocr_warns = run_ocr_on_prearranged(
        excel_path=excel_path,
        devices=devices,
        progress_callback=progress_callback,
        start_pct=20,
        end_pct=95,
    )
    warnings.extend(ocr_warns)

    # ── Tự động điền current_char ─────────────────────────────────────────────
    if progress_callback:
        progress_callback(95, "Dòng điện: Bắt đầu ước lượng đặc tính dòng điện...")

    cc_warns = auto_fill_current_char_prearranged(
        excel_path=excel_path,
        devices=devices,
        progress_callback=progress_callback,
        start_pct=95,
        end_pct=97,
    )
    warnings.extend(cc_warns)

    # ── Tự động kiểm tra và sửa ảnh ngược CT ─────────────────────────────────
    if progress_callback:
        progress_callback(97, "Tự động kiểm tra và sửa ảnh màn hình bị ngược CT...")

    try:
        from modules.compress.rust_backend import ImgcoreMissingError
        from modules.image.image_api import fix_ct_reversal_in_sd140_image
        from modules.kew.analyse_kew import find_file, parse_inps
        for dev in devices:
            inps_path = find_file(dev.folder_path, "INPS")
            if inps_path and os.path.isfile(inps_path):
                try:
                    _, df_inps = parse_inps(inps_path)
                    if df_inps is not None and df_inps.attrs.get('ct_reversed'):
                        # Ảnh đầu tiên trong thư mục
                        local_bmp = {}
                        for dirpath, _, filenames in os.walk(dev.folder_path):
                            for fn in filenames:
                                m = _BMP_RE.match(fn)
                                if m:
                                    local_bmp[int(m.group(1))] = os.path.join(dirpath, fn)
                        first_bmp = local_bmp.get(dev.img_start)
                        if first_bmp and os.path.isfile(first_bmp):
                            fixed = fix_ct_reversal_in_sd140_image(first_bmp)
                            if fixed:
                                warnings.append(
                                    f"«{dev.folder_name}»: Đã tự động xóa dấu trừ (-) "
                                    f"do đấu ngược CT trên ảnh PS-SD{dev.img_start:03d}.BMP."
                                )
                except ImgcoreMissingError:
                    raise
                except Exception as e:
                    print(f"[WARN] Lỗi kiểm tra/sửa ảnh ngược CT cho {dev.folder_name}: {e}")
    except ImportError:
        pass  # Module không có — bỏ qua

    # ── Nén kết quả ───────────────────────────────────────────────────────────
    if make_zip and progress_callback:
        progress_callback(98, "Đóng gói kết quả thành tệp ZIP...")

    out_folder_name = f"KEW_{original_filename}"
    staging = os.path.join(work_dir, "staging")
    out_root = os.path.join(staging, out_folder_name)
    os.makedirs(out_root, exist_ok=True)

    # Copy toàn bộ thư mục thiết bị vào out_root
    for dev in devices:
        dest_dir = os.path.join(out_root, dev.folder_name)
        if os.path.exists(dest_dir):
            shutil.rmtree(dest_dir)
        shutil.copytree(dev.folder_path, dest_dir)

    # Copy file Excel đã điền vào out_root
    shutil.copy2(excel_path, os.path.join(out_root, excel_name))

    if make_zip:
        out_zip = os.path.join(work_dir, f"{original_filename}_processed.zip")
        zip_directory(out_root, out_zip)
    else:
        out_zip = out_root

    if progress_callback:
        progress_callback(100, "Hoàn tất xử lý sơ bộ (chế độ đã sắp xếp sẵn)!")

    return out_zip, warnings, []
