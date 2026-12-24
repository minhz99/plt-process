# -*- coding: utf-8 -*-
"""
Điền số liệu vào file tính giải pháp, tính bằng `xlsx_calc` và ghi lại, không cần Excel.

Nơi gọi (kể cả luồng viết báo cáo bằng AI) chỉ đưa số cho các ô nhập; mọi kết quả do
công thức của `gp_calc.xlsx` và các sheet do `gp_workbook` dựng tính ra.
"""
from __future__ import annotations

import functools
import json
import math
import os
import re
import shutil
import tempfile

import openpyxl
from openpyxl.utils import column_index_from_string

from modules.ktnl import catalog, gp_workbook
from modules.ktnl.loader_gp import GP1_ID, PLT_SHEET
from modules.ktnl.vnnum import norm_text
from modules.ktnl.xlsx_calc import Calc, XlError, write_cached

RESULT_COLS = {"dien_kwh": "D", "nhien_lieu": "E", "don_vi_nhien_lieu": "F", "toe": "G",
               "co2": "H", "dau_tu": "I", "tiet_kiem": "J", "hoan_von_thang": "K"}
ECO_LABELS = {"npv": "giá trị hiện tại thuần (npv)", "irr": "suất hoàn vốn nội tại (irr)"}
# nhóm nghìn không bắt đầu bằng 0: "0.125" là số kiểu Anh, phải từ chối chứ không đọc thành 125
_VN_NUMBER = re.compile(r"[+-]?([1-9]\d{0,2}(\.\d{3})+|\d+)(,\d+)?")
_COORD = re.compile(r"\$?([A-Z]{1,3})\$?([1-9]\d{0,6})")


def _split(coord: str) -> tuple[int, int]:
    m = _COORD.fullmatch(coord)
    return int(m.group(2)), column_index_from_string(m.group(1))


def _load_calc(calc_dir: str) -> dict:
    with open(os.path.join(calc_dir, "gp_calc.json"), encoding="utf-8") as f:
        return json.load(f)


@functools.lru_cache(maxsize=2)
def _template(path: str, mtime: float):
    """Workbook mẫu dùng chung cho lược đồ ô nhập (chỉ đọc)."""
    return openpyxl.load_workbook(path)


def _open_template(calc_dir: str):
    path = os.path.join(calc_dir, "gp_calc.xlsx")
    return _template(path, os.path.getmtime(path))


def _unit(ws, coord: str) -> str:
    """Đơn vị ở cột C cùng dòng; bảng phụ thì lấy trong ngoặc ở tiêu đề cột."""
    row, col = _split(coord)

    def text(r, c):
        cell = ws._cells.get((r, c))
        return norm_text(cell.value) if cell is not None and isinstance(cell.value, str) else ""

    for hdr in range(row - 1, 0, -1):
        if text(hdr, 1).upper() in ("TT", "STT"):
            head = text(hdr, col)
            if head.upper() not in ("GIÁ TRỊ", "SỐ LƯỢNG"):
                m = re.search(r"\((.+)\)", head)
                if m:
                    return m.group(1)
                if text(hdr, 3).upper() != "ĐƠN VỊ":
                    return ""
            break
    return text(row, 3)


def input_schema(sid: str, *, catalog_path: str = catalog.CATALOG_PATH,
                 calc_dir: str = gp_workbook.CALC_DIR) -> dict:
    """
    Danh sách ô nhập của một giải pháp.

    Raises:
        ValueError: mã giải pháp không có trong thư viện.
    """
    calc = _load_calc(calc_dir)
    template = _open_template(calc_dir)
    if sid == GP1_ID:
        name, group = gp_workbook.GP1_NAME, ""
    else:
        entry = next((e for e in catalog.load_catalog(catalog_path).get("solutions", [])
                      if e.get("id") == sid), None)
        if entry is None:
            raise ValueError(f"Giải pháp '{str(sid)[:80]}' không có trong thư viện.")
        name, group = entry["name"], entry.get("category_name") or ""
    spec = calc["solutions"].get(sid)
    if spec is not None and sid != GP1_ID:
        ws = template[spec["sheet"]]
        inputs = []
        for coord, (label, kind, example) in spec["inputs"].items():
            value = ws[coord].value
            if kind in ("mau", "giu") and isinstance(value, (int, float)):
                example = value
            inputs.append((kind, coord, label, example))
    else:
        ws = openpyxl.Workbook().active
        cells = gp_workbook._info_cells(template[gp_workbook.INFO_SHEET])
        if sid == GP1_ID:
            inputs = gp_workbook._gp1_sheet(ws, cells)
        else:
            inputs = gp_workbook._fill_solution(ws, gp_workbook._generic_sheet(ws, name, cells))
    return {"id": sid, "ten": name, "nhom_danh_muc": group,
            "o": [{"o": coord, "nhan": label, "don_vi": _unit(ws, coord), "loai": kind,
                   "vi_du": example} for kind, coord, label, example in inputs]}


def info_schema(*, calc_dir: str = gp_workbook.CALC_DIR) -> dict:
    """Danh sách ô nhập của sheet 'Thong tin chung'."""
    calc = _load_calc(calc_dir)
    ws = _open_template(calc_dir)[gp_workbook.INFO_SHEET]
    labels = gp_workbook._info_cells(ws)["labels"]
    return {"o": [{"o": coord, "nhan": labels.get(coord, label), "don_vi": _unit(ws, coord),
                   "loai": "nhap", "vi_du": example}
                  for coord, (label, example) in calc["info"].items()]}


def _number(value):
    """Số hữu hạn từ số hoặc chuỗi số kiểu Việt ('1.234,5'); không đọc được thì None."""
    if isinstance(value, str):
        s = value.strip().replace("−", "-")
        if not _VN_NUMBER.fullmatch(s):
            return None
        value = float(s.replace(".", "").replace(",", "."))
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return value if math.isfinite(value) else None
    except OverflowError:
        return None


def _bad(coord, value) -> dict:
    return {"o": str(coord)[:40], "ly_do": f"Giá trị '{str(value)[:40]}' không phải số hợp lệ."}


def _put(given: dict, errors: list, coord: str, value) -> None:
    """Nhận một giá trị cho ô; hai khoá cùng chỉ một ô mà khác số thì báo lỗi."""
    number = _number(value)
    if number is None:
        errors.append(_bad(coord, value))
    elif given.setdefault(coord, number) != number:
        errors.append({"o": coord, "ly_do": "Ô này được truyền hai giá trị khác nhau."})


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _check_selections(selections) -> dict:
    """{mã: (nhóm hoặc None, {ô: giá trị})} theo thứ tự chọn."""
    if not isinstance(selections, list):
        raise ValueError("Danh sách giải pháp (selections) phải là một mảng.")
    if len(selections) > gp_workbook.MAX_IDS:
        raise ValueError(f"Chỉ chọn được tối đa {gp_workbook.MAX_IDS} giải pháp.")
    out: dict = {}
    for item in selections:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise ValueError("Mỗi giải pháp phải là một đối tượng có 'id' là chuỗi.")
        sid, group, values = item["id"], item.get("nhom"), item.get("nhap")
        values = {} if values is None else values
        if sid in out:
            raise ValueError(f"Giải pháp '{sid[:80]}' bị chọn hai lần.")
        if group is not None and (type(group) is not int or group not in (1, 2, 3)):
            raise ValueError("Nhóm giải pháp (nhom) phải là 1, 2 hoặc 3.")
        if not isinstance(values, dict):
            raise ValueError("Trường 'nhap' phải là một đối tượng {ô: giá trị}.")
        out[sid] = (group, values)
    return out


def _read_layout(wb) -> tuple[list, dict]:
    """Đọc sheet _PLT: (ô thông tin chung, {mã: sheet, hàng tổng hợp, ô nhập})."""
    ws = wb[PLT_SHEET]
    info, sols = [], {}
    for r in range(3, ws.max_row + 1):
        kind, sid, _, static, label, example = (ws.cell(r, c).value for c in range(1, 7))
        sheet, _, coord = str(static).rpartition("!")
        if kind == "info":
            info.append((sheet, coord, label, example))
            continue
        sol = sols.setdefault(sid, {"inputs": {}})
        if kind == "sheet":
            sol["sheet"] = sheet
        elif kind == "tt":
            sol["row"], sol["name"] = _split(coord)[0], label
        else:
            sol["inputs"][coord] = (kind, label, example)
    return info, sols


def _fill_info(wb, rows: list, info: dict) -> tuple[dict, list]:
    """Ghi số vào 'Thong tin chung'; trả ({khoá ô còn trống: mục thiếu}, lỗi)."""
    names: dict = {}
    for _, coord, label, _ex in rows:
        names.setdefault(norm_text(label).casefold(), set()).add(coord)
    coords = {coord for _, coord, _l, _e in rows}
    errors, given = [], {}
    for key, value in info.items():
        coord = str(key).replace("$", "").strip().upper()
        if coord not in coords:
            found = names.get(norm_text(key).casefold(), set())
            if len(found) != 1:
                errors.append({"o": str(key)[:40],
                               "ly_do": "Không có ô thông tin chung này."})
                continue
            coord = next(iter(found))
        if _blank(value):
            continue
        _put(given, errors, coord, value)
    ws = wb[gp_workbook.INFO_SHEET]
    missing = {}
    for sheet, coord, label, _ex in rows:
        if coord in given:
            ws[coord].value = given[coord]
        else:
            missing[(sheet, *_split(coord))] = {"o": coord, "nhan": label,
                                                "don_vi": _unit(ws, coord)}
    return missing, errors


def _fill_solution(wb, sid: str, sol: dict, values: dict) -> dict:
    """Ghi ô nhập của một giải pháp; trả thiếu, còn ví dụ, lỗi."""
    ws = wb[sol["sheet"]]
    inputs = sol["inputs"]
    given, errors = {}, []
    for key, value in values.items():
        coord = str(key).replace("$", "").strip().upper()
        if coord not in inputs:
            errors.append({"o": str(key)[:40],
                           "ly_do": "Không phải ô nhập của giải pháp này."})
        elif not _blank(value):
            _put(given, errors, coord, value)
    missing, sample, empty = [], [], {}
    for coord, (kind, label, example) in inputs.items():
        if coord in given:
            ws[coord].value = given[coord]
            continue
        item = {"o": coord, "nhan": label, "don_vi": _unit(ws, coord)}
        required = kind == "nhap" or not _blank(example)
        if _blank(ws[coord].value) and required:
            missing.append(item)
            empty[(sol["sheet"], *_split(coord))] = item
        elif kind == "mau" and not _blank(ws[coord].value):
            sample.append(item)
    return {"id": sid, "thieu": missing, "con_vi_du": sample, "loi": errors, "empty": empty}


def _closure(calc: Calc, start: tuple) -> set:
    """Ô `start` cùng mọi ô nó phụ thuộc (trực tiếp hoặc gián tiếp)."""
    seen, todo = {start}, [start]
    while todo:
        for key in calc.refs(*todo.pop()):
            if key not in seen:
                seen.add(key)
                todo.append(key)
    return seen


def _eco_cells(ws) -> dict:
    """{'npv'|'irr': (hàng, cột D)} theo nhãn ở cột B của bảng phân tích kinh tế."""
    out = {}
    for (r, c), cell in ws._cells.items():
        if c == 2 and isinstance(cell.value, str):
            label = norm_text(cell.value).casefold()
            for key, want in ECO_LABELS.items():
                if label.startswith(want):
                    out[key] = (r, 4)
    return out


def compute(selections, info=None, out_path: str | None = None, company: str = "", *,
            catalog_path: str = catalog.CATALOG_PATH,
            calc_dir: str = gp_workbook.CALC_DIR) -> dict:
    """
    Điền số, tính mọi công thức và trả kết quả từng giải pháp (GP nội vi luôn đứng đầu).

    Args:
        selections: [{"id", "nhom": 1|2|3, "nhap": {ô: giá trị}}].
        info: {ô hoặc nhãn thông tin chung: số}.
        out_path: Nếu có thì ghi file Excel đã điền, kèm giá trị tính sẵn.

    Ô nhập thiếu để trống, kết quả phụ thuộc ô trống trả None và "du" = False; ô loại
    'mau' không truyền thì giữ số ví dụ, được liệt kê trong "con_vi_du" và "du" = False.

    Raises:
        ValueError: dữ liệu vào sai kiểu hoặc mã giải pháp không có trong thư viện.
    """
    chosen = _check_selections(selections)
    info = {} if info is None else info
    if not isinstance(info, dict):
        raise ValueError("Thông tin chung (info) phải là một đối tượng {ô: giá trị}.")
    workdir = tempfile.mkdtemp(prefix="ktnl_calc_")
    try:
        path = gp_workbook.build_workbook(list(chosen), os.path.join(workdir, "gp.xlsx"),
                                          company=company, catalog_path=catalog_path,
                                          calc_dir=calc_dir)
        wb = openpyxl.load_workbook(path)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    info_rows, sols = _read_layout(wb)
    info_missing, info_errors = _fill_info(wb, info_rows, info)
    summary = wb[gp_workbook.SUM_SHEET]
    order = [GP1_ID, *(sid for sid in chosen if sid != GP1_ID)]
    filled = []
    for sid in order:
        group, values = chosen.get(sid, (None, {}))
        sol = sols[sid]
        default = 1 if sid == GP1_ID else 2
        summary.cell(sol["row"], 1).value = group or default
        filled.append((_fill_solution(wb, sid, sol, values), sol, group or default))

    calc = Calc(wb)
    results, needed_info = [], {}
    for state, sol, group in filled:
        empty = state.pop("empty")
        blanks = set(info_missing) | set(empty)
        cells = {key: (gp_workbook.SUM_SHEET, sol["row"], column_index_from_string(letter))
                 for key, letter in RESULT_COLS.items()}
        for key, pos in _eco_cells(wb[sol["sheet"]]).items():
            cells[key] = (sol["sheet"], *pos)
        out = dict.fromkeys([*RESULT_COLS, *ECO_LABELS])
        uses_info: set = set()
        for key, cell in cells.items():
            value = calc.get(*cell)
            if key == "don_vi_nhien_lieu":
                out[key] = value or None
                continue
            used = _closure(calc, cell) & blanks
            uses_info |= used & set(info_missing)
            if not used and isinstance(value, (int, float)) and not isinstance(value, bool):
                out[key] = value
        needed_info.update({k: info_missing[k] for k in uses_info})
        results.append({**state, "ten": sol["name"], "nhom": group, "ket_qua": out,
                        "du": not (state["thieu"] or state["con_vi_du"] or state["loi"]
                                   or uses_info)})

    if out_path:
        wb.calculation.fullCalcOnLoad = True
        fd, draft = tempfile.mkstemp(suffix=".xlsx", dir=os.path.dirname(os.path.abspath(out_path)))
        os.close(fd)
        try:
            wb.save(draft)
            write_cached(draft, calc.all_formulas())
            os.replace(draft, out_path)
        finally:
            if os.path.exists(draft):
                os.remove(draft)
    return {"giai_phap": results,
            "thong_tin_chung": {"thieu": [v for k, v in info_missing.items() if k in needed_info],
                                "loi": info_errors},
            "du": all(r["du"] for r in results) and not info_errors,
            "duong_dan": out_path}
