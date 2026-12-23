"""Quy trình KEW một lần nạp: nhận dạng ZIP/RAR, xử lý hồ sơ, tạo báo cáo và đóng gói.

Hai loại hồ sơ đầu vào:

* ``raw``: Excel hiện trường + thư mục ``Sxxxx`` + ảnh BMP → sắp xếp và OCR.
* ``arranged``: thư mục thiết bị đã đặt tên (kể cả bọc trong thư mục mẹ, kể cả ZIP
  trọn bộ xuất ra từ đây). Có Excel thì giữ số liệu trong Excel và chỉ đọc ảnh cho
  phần còn trống; không có Excel thì tạo Excel và OCR.

Sau lần chạy đầu, bảng thiết bị sửa trên giao diện được dựng lại bằng :func:`rebuild`.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import traceback
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

from modules.compress.rust_backend import ImgcoreMissingError
from modules.kew import device_table
from modules.kew import organize_field_zip as organize

REPORT_DIR = "BAO_CAO"
REPORT_KEYS = ("chapter4", "chapter5", "excel_mba", "table6")

_LABELS = {
    "bundle": "ZIP trọn bộ",
    "project": "Hồ sơ KEW đã xử lý",
    "chapter4": "Chương 4",
    "chapter5": "Chương 5",
    "excel_mba": "Excel MBA",
    "table6": "Bảng 6.3",
}
_REPORT_FILENAMES = {
    "chapter4": "Chương 4 {}.docx",
    "chapter5": "Chương 5 {}.docx",
    "excel_mba": "NX MBA {}.xlsm",
    "table6": "Bảng 6.3 {}.docx",
}
_LABEL_RAW = "ZIP thô: đã sắp xếp và đọc số liệu từ ảnh"
_LABEL_ARRANGED_NEW = "Hồ sơ đã sắp xếp: đã tạo Excel và đọc số liệu từ ảnh"
_LABEL_ARRANGED_EXCEL = "Hồ sơ đã sắp xếp: giữ số liệu trong Excel"
_NO_TYPE_NOTICE = (
    "Chưa chọn loại thiết bị nên tất cả vào Chương 5 như thiết bị thường. Chọn loại và "
    "nhập Pđm trong bảng thiết bị, rồi bấm «Cập nhật báo cáo»."
)
_DROPPED_WARNING_PREFIXES = (
    "Đã dùng metadata Excel",
    "Đã đọc metadata Excel",
    "Chế độ đã sắp xếp sẵn:",
)
_MBA_TEMPLATE = Path(__file__).resolve().parents[2] / "static" / "excel-template" / "MBA.xlsm"
_PROJECT_SUFFIX_RE = re.compile(r"(_tron_bo|_processed)(\s*\(\d+\))?$", re.IGNORECASE)
_PROJECT_NAME_MAX = 80
# Tên file dài nhất là «Chương 4 <tên>.docx» phải dưới 255 byte trên Linux
_PROJECT_NAME_MAX_BYTES = 200
_EXCEL_EXTS = (".xlsx", ".xlsm")
# Dấu hiệu tên file là bản sao: «... - Copy», «... bản sao», «... (2)»
_COPY_NAME_RE = re.compile(r"copy|bản sao|\(\d+\)")
_JUNK_NAMES = {".ds_store", "thumbs.db"}

ProgressFn = Optional[Callable[[int, str], None]]


class PipelineError(Exception):
    """Lỗi làm dừng toàn bộ quy trình, thông báo hiển thị được cho người dùng."""

    def __init__(self, errors: str | Sequence[str], warnings: Sequence[str] = ()):
        self.errors = [errors] if isinstance(errors, str) else list(errors)
        self.errors = [shorten_paths(e) for e in self.errors]
        self.warnings = _clean_warnings(warnings)
        super().__init__("; ".join(self.errors))


@dataclass
class ZipInput:
    kind: str
    excel: Path | None = None
    device_dirs: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ProjectState:
    """Hồ sơ của lần chạy, giữ lại để sửa bảng thiết bị rồi dựng lại báo cáo."""

    project: Path
    project_name: str
    reports: list[str]
    info: dict
    base_warnings: list[str]
    ids: dict[str, str]  # id -> tên thư mục hiện tại
    revision: int = 0
    version_dir: Path | None = None


@dataclass
class PipelineResult:
    input: dict
    files: list[dict]
    paths: dict[str, Path]
    warnings: list[str]
    state: ProjectState | None = None


# ── Tiện ích ────────────────────────────────────────────────────────────────

def log_exception(e: BaseException) -> None:
    """Ghi log không kèm nội dung lỗi (tránh lộ tên thiết bị/tên file của khách)."""
    print(f"[KEW] {type(e).__name__}")
    traceback.print_tb(e.__traceback__)


def shorten_paths(text: object) -> str:
    """Bỏ phần đường dẫn tạm của máy chủ khỏi chuỗi hiển thị cho người dùng."""
    s = str(text)
    tmp = tempfile.gettempdir()
    flags = re.IGNORECASE if os.name == "nt" else 0
    for base in {tmp, os.path.realpath(tmp)}:
        # str(OSError) trên Windows nhân đôi dấu «\\»: khớp theo từng đoạn đường dẫn
        parts = re.split(r"[\\/]+", base.rstrip("\\/"))
        prefix = r"[\\/]+".join(re.escape(p) for p in parts)
        s = re.sub(
            prefix + r"[\\/]+[^\\/]+[\\/]+(?:v\d+[\\/]+)?(?:(?:in|staging)[\\/]+)?",
            "", s, flags=flags
        )
    return s


def _clean_warnings(warnings: Sequence[str]) -> list[str]:
    out: list[str] = []
    for w in warnings:
        w = shorten_paths(w)
        if w.startswith(_DROPPED_WARNING_PREFIXES) or w in out:
            continue
        out.append(w)
    return out


def default_project_name(zip_filename: str) -> str:
    """Tên dự án mặc định lấy từ tên ZIP (bỏ đuôi ``_tron_bo``/``_processed``)."""
    name = re.split(r"[\\/]", str(zip_filename or ""))[-1].strip()
    name = re.sub(r"\.(zip|rar)$", "", name, flags=re.IGNORECASE).strip()
    while True:
        shorter = _PROJECT_SUFFIX_RE.sub("", name).strip()
        if shorter == name:
            return name
        name = shorter


def safe_project_name(raw: object, zip_filename: str) -> str:
    """Làm sạch tên dự án để dùng làm tên thư mục/tên file."""
    fallback = default_project_name(zip_filename)
    for candidate in (str(raw or "").strip(), fallback):
        candidate = re.sub(r"\.(zip|rar|docx|xlsx|xlsm)$", "", candidate, flags=re.IGNORECASE)
        try:
            name = organize.sanitize_device_folder(candidate)
        except ValueError:
            continue
        name = name[:_PROJECT_NAME_MAX]
        while len(name.encode("utf-8", "replace")) > _PROJECT_NAME_MAX_BYTES:
            name = name[:-1]
        name = name.encode("utf-8", "replace").decode("utf-8").rstrip(" .")
        if name:
            return name
    return "KEW"


# ── Nhận dạng ZIP ───────────────────────────────────────────────────────────

def _is_data_file(name: str) -> bool:
    return bool(organize._DEVICE_MARKER_RE.match(name) or organize._BMP_RE.match(name))


def _files_in(folder: Path) -> list[str]:
    return [p.name for p in folder.iterdir() if p.is_file()]


def _child_dirs(folder: Path) -> list[Path]:
    return sorted(
        p for p in folder.iterdir()
        if p.is_dir() and not p.name.startswith(".") and p.name != "__MACOSX"
    )


def _has_data(folder: Path) -> bool:
    return any(_is_data_file(f) for f in _files_in(folder))


def _tree_has(folder: Path, pattern: re.Pattern) -> bool:
    return any(pattern.match(f) for _, _, files in os.walk(folder) for f in files)


def clean_extracted(root: Path) -> list[str]:
    """Xóa rác hệ điều hành, file khóa Office và thư mục báo cáo ``BAO_CAO`` cũ.

    Returns:
        Cảnh báo về file Excel lạ (không phải Excel MBA đã xuất) bị bỏ cùng ``BAO_CAO``.
    """
    warnings: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        for d in list(dirnames):
            if d == "__MACOSX":
                shutil.rmtree(os.path.join(dirpath, d), ignore_errors=True)
                dirnames.remove(d)
        for fn in filenames:
            if fn.startswith(("._", "~$")) or fn.lower() in _JUNK_NAMES:
                os.remove(os.path.join(dirpath, fn))
    for dirpath, dirnames, _ in os.walk(root):
        for d in list(dirnames):
            if d.upper() != REPORT_DIR:
                continue
            full = Path(dirpath) / d
            # Thiết bị trùng tên BAO_CAO có dữ liệu đo thì giữ lại
            if _tree_has(full, organize._DEVICE_MARKER_RE) or _tree_has(full, organize._BMP_RE):
                continue
            for p in sorted(full.rglob("*")):
                if (p.is_file() and p.suffix.lower().startswith(".xls")
                        and not p.name.upper().startswith("NX MBA ")):
                    warnings.append(
                        f"«{p.relative_to(root).as_posix()}»: file Excel trong thư mục "
                        f"{REPORT_DIR} bị bỏ qua (thư mục báo cáo cũ)."
                    )
            shutil.rmtree(full, ignore_errors=True)
            dirnames.remove(d)
    return warnings


def _excel_rows(excel: Path) -> list[tuple[object, object]]:
    """Các cặp (name, file) trong Excel; rỗng nếu không đọc được."""
    try:
        import pandas as pd

        df = pd.read_excel(excel, header=0, engine="openpyxl")
        cols = {organize._norm_key(str(c)): c for c in df.columns}
        if "file" not in cols:
            return []
        names = df[cols["name"]] if "name" in cols else [None] * len(df)
        return list(zip(names, df[cols["file"]]))
    except Exception:
        return []


def _same_name(device_name: object, folder_name: str) -> bool:
    try:
        clean = organize.sanitize_device_folder(device_name)
    except ValueError:
        return False
    return clean.casefold() == unicodedata.normalize("NFC", folder_name).casefold()


def _points_to_s_folder(excel: Path, s_map: dict[str, str]) -> bool:
    """Cột ``file`` của Excel có trỏ tới thư mục record ``Sxxxx`` trong ZIP không."""
    for name, code in _excel_rows(excel):
        try:
            key = organize.file_code_to_s_name(code)
        except (ValueError, OverflowError):
            continue
        if key not in s_map:
            continue
        folder = Path(s_map[key])
        # Thiết bị tên trùng «S0447» đã sắp xếp: không phải dấu hiệu ZIP thô
        if _same_name(name, folder.name) and any(
            organize._BMP_RE.match(f) for f in _files_in(folder)
        ):
            continue
        return True
    return False


def _looks_like_copy(excel: Path) -> bool:
    name = unicodedata.normalize("NFC", excel.stem).casefold()
    return bool(_COPY_NAME_RE.search(name))


def _read_metadata(excel: Path) -> dict[str, dict]:
    from modules.report import gen_word

    try:
        return gen_word.read_device_metadata_from_excel(excel)
    except Exception:
        return {}


def _find_device_dirs(
    root: Path, metadata: dict[str, dict]
) -> tuple[list[tuple[Path, bool]], list[str]]:
    """Thư mục thiết bị (từ trên xuống) kèm cờ khớp tên trong Excel, và cảnh báo."""
    from modules.report import gen_word

    def _matches(d: Path) -> bool:
        return bool(gen_word._lookup_device_metadata(metadata, d.name))

    def _holds_matches(d: Path) -> bool:
        return any(
            (_has_data(c) and _matches(c)) or _holds_matches(c) for c in _child_dirs(d)
        )

    found: list[tuple[Path, bool]] = []
    warnings: list[str] = []

    def _walk(folder: Path) -> None:
        loose = organize.loose_bmp_warning(folder, root)
        if loose:
            warnings.append(loose)
        children = _child_dirs(folder)
        sibling_inps = any(organize.tree_has_inps(c) for c in children)
        for d in children:
            matched = _matches(d)
            s_dir = bool(organize._S_DIR_RE.match(d.name))
            has_inps = any(organize._DEVICE_MARKER_RE.match(f) for f in _files_in(d))
            if has_inps and (matched or not s_dir):
                found.append((d, matched))
            elif (matched and _tree_has(d, organize._BMP_RE)
                  and not _holds_matches(d) and not organize.tree_has_inps(d)):
                found.append((d, matched))  # «Máy bơm/lan1», «lan2»: ảnh chia lần chụp
            elif organize.is_container_dir(d) or _holds_matches(d):
                _walk(d)
            elif (not matched and sibling_inps and organize.is_image_dir_name(d.name)
                  and not organize.tree_has_inps(d)):
                warnings.append(f"«{d.name}»: thư mục ảnh nằm ngoài thư mục thiết bị, đã bỏ qua.")
            elif matched or (_has_data(d) and not s_dir):
                found.append((d, matched))
            elif not s_dir and _tree_has(d, organize._BMP_RE):
                found.append((d, matched))
            else:
                _walk(d)

    _walk(root)
    return found, warnings


def _raw_input(root: Path, excels: list[Path]) -> ZipInput:
    """ZIP thô; nhiều Excel thì nêu file sẽ được bước sắp xếp dùng."""
    warnings: list[str] = []
    if len(excels) > 1:
        used = Path(organize.find_first_excel(str(root))).relative_to(root).as_posix()
        warnings.append(f"Có nhiều file Excel: dùng «{used}».")
    return ZipInput("raw", warnings=warnings)


def _leaves_records_behind(found: list[tuple[Path, bool]], s_map: dict[str, str]) -> bool:
    """Còn record ``Sxxxx`` có INPS ngoài hồ sơ, mà thư mục khớp tên không có INPS nào."""
    if any(matched and _tree_has(d, organize._DEVICE_MARKER_RE) for d, matched in found):
        return False
    dirs = [d for d, _ in found]
    return any(
        _tree_has(s, organize._DEVICE_MARKER_RE)
        and not any(d == s or d in s.parents for d in dirs)
        for s in map(Path, s_map.values())
    )


def _is_plan_table(excel: Path) -> bool:
    """Excel có đủ cột ``file``, ``img``, ``imgend`` và ≥1 dòng điền cả ba."""
    try:
        import pandas as pd

        df = pd.read_excel(excel, header=0, engine="openpyxl")
        cols = {organize._norm_key(str(c)): c for c in df.columns}
        if not {"file", "img", "imgend"} <= set(cols):
            return False
        return bool(df[[cols["file"], cols["img"], cols["imgend"]]].notna().all(axis=1).any())
    except Exception:
        return False


def _is_arranged_without_excel(root: Path, excels: list[Path]) -> bool:
    """Excel không khớp nhưng thư mục đã sắp xếp đủ rõ để bỏ Excel và đọc từ ảnh."""
    devices, _ = organize.scan_prearranged_devices(str(root))
    if not devices:
        return False
    if any(organize.tree_has_inps(d.folder_path) for d in devices):
        return True
    return not any(_is_plan_table(x) for x in excels)


def detect_input(root: Path) -> ZipInput:
    """Nhận dạng loại ZIP đã giải nén.

    Raises:
        PipelineError: Excel ``.xls`` cũ, hoặc tên thư mục không khớp cột ``name``.
    """
    files = sorted(p for p in root.rglob("*") if p.is_file())
    excels = [p for p in files if p.suffix.lower() in _EXCEL_EXTS]
    if not excels:
        if any(p.suffix.lower() == ".xls" for p in files):
            raise PipelineError(
                "Excel định dạng .xls cũ chưa được hỗ trợ. Mở file, lưu lại thành .xlsx rồi nạp lại."
            )
        return ZipInput("arranged")

    s_map, _ = organize.scan_s_folders(str(root))
    if any(_points_to_s_folder(x, s_map) for x in excels):
        return _raw_input(root, excels)

    readable: list[dict[str, dict]] = []
    candidates: list[tuple[tuple, Path, list[tuple[Path, bool]]]] = []
    for excel in excels:
        metadata = _read_metadata(excel)
        if not metadata:
            continue
        readable.append(metadata)
        found, scan_warnings = _find_device_dirs(root, metadata)
        if not any(
            matched and (_has_data(d) or _tree_has(d, organize._BMP_RE)) for d, matched in found
        ):
            continue
        rank = (
            -sum(m for _, m in found),
            len(excel.relative_to(root).parts),
            _looks_like_copy(excel),
            len(excel.name),
            str(excel),
        )
        candidates.append((rank, excel, found, scan_warnings))

    if candidates:
        _, excel, best, scan_warnings = min(candidates, key=lambda c: c[0])
        # Cột ``file`` sai trong ZIP thô: không được coi là đã xử lý rồi bỏ mất INPS
        if _leaves_records_behind(best, s_map):
            return _raw_input(root, excels)
        dirs = [d for d, _ in best]
        warnings = list(scan_warnings)
        others = [x for x in excels if x != excel]
        if others:
            warnings.append(
                f"Có nhiều file Excel: dùng «{excel.name}», bỏ qua "
                + ", ".join(f"«{x.name}»" for x in others) + "."
            )
        return ZipInput("arranged", excel, dirs, warnings)

    if not s_map and _is_arranged_without_excel(root, excels):
        names = ", ".join(f"«{x.name}»" for x in excels)
        for p in files:
            if p.suffix.lower().startswith(".xls"):
                p.unlink()
        return ZipInput("arranged", warnings=[
            f"Không dùng file Excel {names}: không khớp tên thư mục thiết bị nào. "
            "Đã đọc số liệu từ ảnh."
        ])

    if not s_map and readable:
        inps_dirs = sorted({p.parent for p in files if organize._DEVICE_MARKER_RE.match(p.name)})
        if inps_dirs:
            excel_names = sorted({e["name"] for m in readable for e in m.values()})
            raise PipelineError(
                "Không có thư mục thiết bị nào trùng tên với cột name trong Excel. "
                "Tên trong Excel: " + ", ".join(excel_names[:5])
                + ". Thư mục trong ZIP: " + ", ".join(d.name for d in inps_dirs[:5]) + "."
            )
    return _raw_input(root, excels)


# ── Hồ sơ đã xử lý ──────────────────────────────────────────────────────────

def _unique_folder(base: str, used: set[str]) -> str:
    """Tên thư mục chưa dùng, so không phân biệt hoa thường (Windows gộp trùng)."""
    name, i = base, 2
    while unicodedata.normalize("NFC", name).casefold() in used:
        name, i = f"{base}_{i}", i + 1
    used.add(unicodedata.normalize("NFC", name).casefold())
    return name


def _build_from_excel(root: Path, found: ZipInput, dest: Path) -> list[str]:
    """Chép Excel (nguyên byte) và các thư mục thiết bị vào ``dest``; không sửa số liệu."""
    from modules.report import gen_word

    warnings: list[str] = []
    dest.mkdir(parents=True)
    shutil.copy2(found.excel, dest / found.excel.name)
    used: set[str] = set()
    metadata = _read_metadata(found.excel)
    matched_entries: set[int] = set()
    excel_patterns = shutil.ignore_patterns("*.[xX][lL][sS]*")

    def _ignore_excel(folder: str, names: list[str]) -> set[str]:
        ignored = excel_patterns(folder, names)
        for n in sorted(ignored):
            p = Path(folder) / n
            if p != found.excel:
                warnings.append(
                    f"«{p.relative_to(root).as_posix()}»: file Excel trong thư mục thiết bị "
                    "không được đưa vào hồ sơ."
                )
        return ignored

    for src in found.device_dirs:
        name = _unique_folder(src.name, used)
        shutil.copytree(src, dest / name, ignore=_ignore_excel)
        entry = gen_word._lookup_device_metadata(metadata, src.name)
        if entry:
            matched_entries.add(id(entry))

    rows = {id(e): e["name"] for e in metadata.values()}
    for key, device_name in rows.items():
        if key not in matched_entries:
            warnings.append(f"«{device_name}»: có trong Excel nhưng không có thư mục thiết bị.")

    skipped: list[str] = []

    def _collect(folder: Path) -> None:
        for p in sorted(folder.iterdir()):
            if p in found.device_dirs or p == found.excel:
                continue
            if p.is_dir() and any(p in d.parents for d in found.device_dirs):
                _collect(p)
            else:
                skipped.append(p.name)

    _collect(root)
    if skipped:
        warnings.append(
            "Không đưa vào hồ sơ: " + ", ".join(f"«{n}»" for n in skipped) + "."
        )
    return warnings


def _fill_from_images(project: Path, excel: Path, progress: Callable[[float, str], None],
                      warnings: list[str]) -> int:
    """Bổ sung dòng thiếu và số liệu còn trống từ ảnh/INPS. Không có gì thì không lưu.

    Returns:
        Số thiết bị đã đọc được số liệu từ ảnh.
    """
    from modules.image.image_api import fix_ct_reversal_in_sd140_image
    from modules.image.ocr_kew import read_device_ocr
    from modules.kew.analyse_kew import find_file, parse_inps

    try:
        rows = device_table.load(project)
        wb, ws, header = device_table.open_for_write(excel)
        device_table.freeze_formulas(wb, excel)  # trước khi đọc ô hay thêm dòng
    except Exception as e:
        log_exception(e)
        warnings.append(f"Không đọc được Excel «{excel.name}» để bổ sung số liệu.")
        return 0
    if "name" not in header:
        return 0
    changed = False
    read_count = 0

    for i, row in enumerate(rows):
        folder = project / row.folder
        bmps: dict[int, str] = {}
        for dirpath, _, filenames in os.walk(folder):
            for fn in filenames:
                m = organize._BMP_RE.match(fn)
                if m:
                    bmps[int(m.group(1))] = os.path.join(dirpath, fn)
        order = organize._circular_img_order(bmps)

        excel_row = row.excel_row
        if excel_row is None:
            start = {"name": organize._strip_s_prefix(row.folder)}
            if order:
                start["img"], start["imgend"] = order[0], order[-1]
                missing = [n for n in organize._iter_img_range(order[0], order[-1]) if n not in bmps]
                if missing:
                    start["imgomit"] = ", ".join(str(n) for n in missing)
            if "stt" in header:
                start["stt"] = device_table.next_stt(ws, header)
            excel_row = device_table.append_row(ws, header, start)
            changed = True
            warnings.append(
                f"«{row.folder}»: thư mục thiết bị chưa có dòng trong Excel, đã thêm dòng vào Excel."
            )

        def _empty(key: str) -> bool:
            col = header.get(key)
            if col is None:
                return True
            value = ws.cell(row=excel_row, column=col).value
            return value is None or not str(value).strip()

        def _write(key: str, value: object) -> None:
            nonlocal changed
            ws.cell(row=excel_row, column=device_table._column(ws, header, key)).value = value
            changed = True

        inps = find_file(str(folder), "INPS")
        df = None
        need_ocr = all(_empty(k) for k in organize.FIELD_XLSX_OCR)
        need_char = _empty("current_char")
        if inps and (need_ocr or need_char):
            try:
                _, df = parse_inps(inps)
            except Exception as e:
                log_exception(e)

        if need_ocr:
            progress(100 * i / len(rows), f"Đọc số liệu từ ảnh cho «{row.folder}»...")
            if not order:
                warnings.append(f"«{row.folder}»: số liệu đo đang trống và không có ảnh để đọc.")
            else:
                if df is not None and df.attrs.get("ct_reversed"):
                    col = header.get("img")
                    start_img = organize._to_int_img(
                        ws.cell(row=excel_row, column=col).value) if col else None
                    first = start_img if start_img in bmps else order[0]
                    try:
                        if fix_ct_reversal_in_sd140_image(bmps[first]):
                            warnings.append(
                                f"«{row.folder}»: Đã tự động xóa dấu trừ (-) do đấu ngược CT "
                                f"trên ảnh PS-SD{first:03d}.BMP."
                            )
                    except ImgcoreMissingError:
                        raise
                    except Exception as e:
                        log_exception(e)
                values, ocr_warnings = read_device_ocr(bmp_indices=order, bmp_map=bmps)
                warnings.extend(f"[{row.folder}] {w}" for w in ocr_warnings)
                got = False
                for key in organize.FIELD_XLSX_OCR:
                    if values.get(key) is not None:
                        _write(key, round(values[key], 4))
                        got = True
                read_count += got

        if need_char and df is not None:
            try:
                estimated = organize._estimate_current_char_from_df(df)
            except Exception as e:
                log_exception(e)
                estimated = None
            if estimated:
                _write("current_char", estimated)

    if changed:
        wb.save(excel)
    return read_count


def _drop_nested_excels(project: Path, warnings: list[str]) -> None:
    """Excel nằm trong thư mục thiết bị không thuộc hồ sơ."""
    for d in _child_dirs(project):
        for p in sorted(d.rglob("*")):
            if p.is_file() and p.suffix.lower().startswith(".xls"):
                warnings.append(
                    f"«{p.relative_to(project).as_posix()}»: file Excel trong thư mục thiết bị "
                    "không được đưa vào hồ sơ."
                )
                p.unlink()


def _type_notice(project: Path) -> str:
    try:
        rows = device_table.load(project)
    except Exception as e:
        log_exception(e)
        return ""
    return _NO_TYPE_NOTICE if rows and not any(r.values["type"] for r in rows) else ""


def fill_overview_images(project_dir: Path, warnings: list[str]) -> None:
    """Vẽ ``a.png`` từ INPS cho thư mục thiết bị chưa có ảnh tổng quan."""
    from modules.kew.analyse_kew import find_file
    from modules.report.gen_word import find_overview_png
    from modules.report.overview_chart import OverviewChartError, render_overview_chart

    for d in _child_dirs(project_dir):
        try:
            if find_overview_png(d) is not None:
                continue
            inps = find_file(str(d), "INPS")
            if inps is None:
                reason = "không có file INPS"
            else:
                render_overview_chart(inps, d / "a.png")
                continue
        except OverviewChartError as e:
            reason = str(e)
        except Exception as e:  # một thiết bị lỗi không được làm hỏng cả hồ sơ
            log_exception(e)
            reason = type(e).__name__
        warnings.append(
            f"«{d.name}»: chưa tạo được a.png từ INPS ({reason}); báo cáo sẽ dùng ảnh mẫu."
        )


# ── Báo cáo ─────────────────────────────────────────────────────────────────

def _skip_reason(key: str, devices: list[dict] | None) -> str | None:
    """Lý do bình thường khiến một báo cáo không áp dụng; None nếu cần tạo."""
    if devices is None:
        return None
    from modules.report.gen_excel_mba import is_mba_device
    from modules.report.gen_word import _resolve_word_section_kind

    def _is_type4(d: dict) -> bool:
        k = d.get("kind")
        spec = {"kind": k} if k is not None else {}
        return _resolve_word_section_kind(spec, name=d["name"], default_kind=None) == "device4"

    if key == "chapter4" and not any(_is_type4(d) for d in devices):
        return "Không có thiết bị type 4."
    if key == "chapter5" and devices and all(_is_type4(d) for d in devices):
        return "Tất cả thiết bị đều thuộc Chương 4."
    if key == "excel_mba" and not any(is_mba_device(d) for d in devices):
        return "Không có thiết bị type = MBA."
    return None


def _build_report(key: str, zip_bytes: bytes, devices: list[dict] | None,
                  staging: Path, out: Path) -> list[str]:
    from modules.report import gen_excel_mba, gen_word

    if key == "excel_mba":
        if devices is None:
            devices = gen_excel_mba.collect_report_devices(staging)
        gen_excel_mba.generate_mba_excel_from_devices(devices, str(out), str(_MBA_TEMPLATE))
        warnings: list[str] = []
    else:
        builder = {
            "chapter4": gen_word.build_chapter4_from_zip,
            "chapter5": gen_word.build_chapter5_from_zip,
            "table6": gen_word.generate_table6_from_zip,
        }[key]
        _, warnings = builder(zip_bytes, str(out))
    if not out.is_file():
        raise RuntimeError("Không tạo được file.")
    return warnings


def _file_entry(key: str, filename: str, status: str, path: Path | None = None,
                reason: str = "") -> dict:
    return {
        "key": key,
        "label": _LABELS[key],
        "filename": filename,
        "status": status,
        "size": path.stat().st_size if path else 0,
        "reason": reason,
    }


def _extract(archive_path: Path, dest: Path) -> Path:
    """Giải nén ZIP/RAR; trả đường dẫn file nén thực sự đã dùng (RAR được đổi sang ZIP)."""
    from modules import archive
    from modules.report.gen_word import safe_extract_zip

    try:
        zip_path = Path(archive.ensure_zip(archive_path))
    except archive.ArchiveError as e:
        raise PipelineError(str(e)) from e
    bad = "File ZIP không hợp lệ hoặc bị hỏng."
    try:
        with zipfile.ZipFile(zip_path) as zf:
            if any(i.flag_bits & 0x1 for i in zf.infolist()):
                raise PipelineError("File ZIP có mật khẩu, hãy nén lại không đặt mật khẩu.")
        safe_extract_zip(zip_path, dest)
    except PipelineError:
        raise
    except Exception as e:
        log_exception(e)
        raise PipelineError(bad) from e
    return zip_path


def _produce(out_dir: Path, staging: Path, project: Path, project_name: str,
             reports: Sequence[str], progress: Callable[[float, str], None],
             image_warnings: list[str], report_warnings: list[str],
             start: float) -> tuple[list[dict], dict[str, Path]]:
    """Ảnh tổng quan, ZIP hồ sơ, các báo cáo và ZIP trọn bộ; tiến độ từ ``start`` đến 100."""
    def _at(pct: float) -> float:
        return start + (pct - 70) * (100 - start) / 30

    progress(_at(70), "Tạo ảnh đồ thị dòng điện...")
    fill_overview_images(project, image_warnings)

    out_dir.mkdir(parents=True, exist_ok=True)
    project_zip = out_dir / f"{project_name}_processed.zip"
    organize.zip_directory(str(project), str(project_zip))
    zip_bytes = project_zip.read_bytes()

    selected = [k for k in REPORT_KEYS if k in reports]
    devices: list[dict] | None = None
    if selected:
        from modules.report.gen_excel_mba import collect_report_devices

        try:
            # Bỏ thư mục rỗng: ZIP hồ sơ không chứa chúng
            devices = [
                d for d in collect_report_devices(staging)
                if any(p.is_file() for p in d["folder"].rglob("*"))
            ]
        except Exception as e:  # từng báo cáo sẽ tự nêu lỗi
            log_exception(e)

    files: list[dict] = []
    paths: dict[str, Path] = {}
    for i, key in enumerate(selected):
        progress(_at(75 + 20 * i / len(selected)), f"Đang tạo {_LABELS[key]}...")
        filename = _REPORT_FILENAMES[key].format(project_name)
        out_path = out_dir / filename
        try:
            reason = _skip_reason(key, devices)
            if reason:
                files.append(_file_entry(key, filename, "skipped", reason=reason))
                continue
            report_warnings.extend(_build_report(key, zip_bytes, devices, staging, out_path))
        except Exception as e:  # một báo cáo lỗi không làm mất hồ sơ và báo cáo khác
            log_exception(e)
            if isinstance(e, (FileNotFoundError, ValueError, RuntimeError, ImgcoreMissingError)):
                reason = str(e)
            else:
                reason = f"Lỗi {type(e).__name__}: {e}"
            try:
                out_path.unlink(missing_ok=True)
            except OSError as unlink_error:  # file dở dang không được đưa vào ZIP trọn bộ
                log_exception(unlink_error)
            files.append(_file_entry(key, filename, "failed", reason=shorten_paths(reason)))
            continue
        paths[key] = out_path
        files.append(_file_entry(key, filename, "ok", out_path))

    progress(_at(95), "Đóng gói ZIP trọn bộ...")
    bundle = out_dir / f"{project_name}_tron_bo.zip"
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for dirpath, _, filenames in os.walk(project):
            for fn in filenames:
                full = os.path.join(dirpath, fn)
                zf.write(full, arcname=os.path.relpath(full, staging))
        for key in selected:
            if key in paths:
                zf.write(paths[key], arcname=f"{REPORT_DIR}/{paths[key].name}")

    head = [
        _file_entry("bundle", bundle.name, "ok", bundle),
        _file_entry("project", project_zip.name, "ok", project_zip),
    ]
    paths = {"bundle": bundle, "project": project_zip, **paths}
    progress(100, "Hoàn tất")
    return head + files, paths


def run_pipeline(zip_path: Path, work_dir: Path, project_name: str,
                 reports: Sequence[str] = REPORT_KEYS, progress: ProgressFn = None,
                 on_input: Optional[Callable[[dict], None]] = None) -> PipelineResult:
    """Xử lý một ZIP thành hồ sơ KEW, các báo cáo và ZIP trọn bộ.

    Args:
        zip_path: File ZIP/RAR đã tải lên (bị xóa sau khi giải nén).
        work_dir: Thư mục làm việc riêng của lần chạy.
        project_name: Tên dự án đã làm sạch (:func:`safe_project_name`).
        reports: Các khóa trong :data:`REPORT_KEYS` cần tạo.
        progress: Hàm ``(phần_trăm, mô_tả)``.
        on_input: Được gọi khi nhận dạng xong (và lại khi biết số thiết bị).

    Raises:
        PipelineError: Lỗi làm dừng toàn bộ (ZIP hỏng, sai cấu trúc...).
        ImgcoreMissingError: Thiếu lõi Rust khi OCR.
    """
    zip_path, work_dir = Path(zip_path), Path(work_dir)
    current = 0

    def _progress(pct: float, step: str) -> None:
        nonlocal current
        current = max(current, int(pct))
        if progress:
            progress(current, step)

    def _notify(info: dict) -> None:
        if on_input:
            on_input(dict(info))

    _progress(0, "Giải nén tệp ZIP...")
    extract = work_dir / "in"
    extract.mkdir(parents=True, exist_ok=True)
    used_archive = _extract(zip_path, extract)
    try:
        used_archive.unlink(missing_ok=True)
    except OSError as e:  # Windows: file đang bị phần mềm khác giữ
        log_exception(e)
    removed = clean_extracted(extract)
    _progress(3, "Nhận dạng loại hồ sơ...")
    try:
        found = detect_input(extract)
    except PipelineError as e:
        raise PipelineError(e.errors, [*removed, *e.warnings]) from e
    if found.kind == "raw":
        label = _LABEL_RAW
    else:
        label = _LABEL_ARRANGED_EXCEL if found.excel else _LABEL_ARRANGED_NEW
    info = {
        "kind": found.kind,
        "label": label,
        "devices": len(found.device_dirs),
        "notice": "",
    }
    _notify(info)
    _progress(5, "Đã nhận dạng hồ sơ")

    warnings = [*removed, *found.warnings]
    staging = work_dir / "staging"
    project = staging / f"KEW_{project_name}"
    if found.excel:
        warnings.extend(_build_from_excel(extract, found, project))
        read_count = _fill_from_images(
            project, project / found.excel.name,
            lambda pct, step: _progress(5 + pct * 0.65, step), warnings,
        )
        if read_count:
            info["label"] += f", đọc ảnh cho {read_count} thiết bị còn trống"
    else:
        def _organize_progress(pct: int, step: str) -> None:
            _progress(5 + pct * 0.65, "Đã sắp xếp xong hồ sơ" if pct >= 100 else step)

        out, organize_warnings, fatal = organize.process_extracted_field_dir(
            str(extract), str(work_dir), original_filename=project_name,
            progress_callback=_organize_progress, make_zip=False,
        )
        warnings.extend(organize_warnings)
        if fatal:
            raise PipelineError(fatal, warnings)
        project = Path(out)
        _drop_nested_excels(project, warnings)
    duplicates = _duplicate_warnings(project)
    info["devices"] = len(_child_dirs(project))
    info["notice"] = _type_notice(project)
    _notify(info)

    report_warnings: list[str] = []
    selected = [k for k in REPORT_KEYS if k in reports]
    files, paths = _produce(
        work_dir / "out", staging, project, project_name, selected, _progress,
        warnings, report_warnings, 70,
    )
    shutil.rmtree(extract, ignore_errors=True)

    try:
        ids = {f"d{i}": r.folder for i, r in enumerate(device_table.load(project), start=1)}
        state = ProjectState(project, project_name, selected, dict(info),
                             _clean_warnings(warnings), ids)
    except Exception as e:  # không đọc được bảng thì vẫn trả file, chỉ không sửa được
        log_exception(e)
        state = None
    return PipelineResult(
        info, files, paths, _clean_warnings([*warnings, *duplicates, *report_warnings]), state,
    )


def _duplicate_warnings(project: Path) -> list[str]:
    """Tính theo Excel hiện tại của hồ sơ, không giữ trong ``base_warnings``."""
    try:
        return device_table.duplicate_warnings(project)
    except Exception as e:  # không đọc được Excel thì đã có cảnh báo/lỗi khác
        log_exception(e)
        return []


# ── Sửa bảng thiết bị và dựng lại ───────────────────────────────────────────

def device_payload(state: ProjectState) -> dict:
    """Dữ liệu cho bảng thiết bị (không có đường dẫn máy chủ)."""
    ids = {folder: key for key, folder in state.ids.items()}
    return {
        "revision": state.revision,
        "devices": [{"id": ids[r.folder], **r.values} for r in device_table.load(state.project)],
        "type_groups": device_table.TYPE_GROUPS,
        "current_chars": list(device_table.CURRENT_CHARS),
    }


def _rows_by_id(state: ProjectState) -> dict:
    rows = {r.folder: r for r in device_table.load(state.project)}
    return {key: rows[folder] for key, folder in state.ids.items()}


def check_devices(state: ProjectState, submitted: object) -> list[dict]:
    """Kiểm bảng gửi lên.

    Raises:
        device_table.FieldError: Có ô không hợp lệ.
    """
    reserved = device_table.orphan_names(state.project)
    reserved += [p.name for p in state.project.iterdir() if p.is_file()]
    return device_table.validate(_rows_by_id(state), submitted, reserved)


def rebuild(state: ProjectState, work_dir: Path, submitted: object,
            reports: Sequence[str] | None = None,
            progress: ProgressFn = None) -> PipelineResult:
    """Dựng hồ sơ và báo cáo mới theo bảng thiết bị; không đọc lại ảnh.

    Bản mới nằm trong ``work_dir/v<revision+1>``; lỗi thì xóa bản đó, ``state`` cũ giữ
    nguyên. Người gọi xóa bản cũ sau khi đã nhận kết quả.
    """
    current = 0

    def _progress(pct: float, step: str) -> None:
        nonlocal current
        current = max(current, int(pct))
        if progress:
            progress(current, step)

    ordered = check_devices(state, submitted)
    rows = _rows_by_id(state)
    revision = state.revision + 1
    version = Path(work_dir) / f"v{revision}"
    shutil.rmtree(version, ignore_errors=True)
    try:
        _progress(0, "Đang cập nhật hồ sơ...")
        staging = version / "staging"
        project = staging / f"KEW_{state.project_name}"
        project.mkdir(parents=True)
        ids: dict[str, str] = {}
        for values in ordered:
            old = rows[values["id"]].folder
            new = device_table._folder_for(values["name"], old)
            # Chép thẳng sang tên mới: hoán vị tên A↔B và đổi hoa thường đều đúng
            shutil.copytree(state.project / old, project / new)
            ids[values["id"]] = new
        for p in state.project.iterdir():
            if p.is_file():
                shutil.copy2(p, project / p.name)
        excel = device_table.project_excel(project)
        device_table.apply(excel, [(rows[v["id"]], v) for v in ordered])
        written = [(r.folder, r.values["name"]) for r in device_table.load(project)]
        if written != [(ids[v["id"]], v["name"]) for v in ordered]:
            raise PipelineError("Không ghi được bảng thiết bị vào Excel đúng như yêu cầu.")

        selected = [k for k in REPORT_KEYS
                    if k in (state.reports if reports is None else reports)]
        image_warnings: list[str] = []
        report_warnings: list[str] = []
        files, paths = _produce(
            version / "out", staging, project, state.project_name, selected, _progress,
            image_warnings, report_warnings, 10,
        )
        info = {**state.info, "notice": _type_notice(project)}
    except BaseException:
        shutil.rmtree(version, ignore_errors=True)
        raise
    warnings = _clean_warnings([
        *state.base_warnings, *_duplicate_warnings(project), *image_warnings, *report_warnings,
    ])
    new_state = ProjectState(project, state.project_name, selected, info,
                             state.base_warnings, ids, revision, version)
    return PipelineResult(info, files, paths, warnings, new_state)
