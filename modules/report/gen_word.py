"""Context docxtpl + sinh báo cáo Word cho luồng "Tạo báo cáo Word".

API chính:
* ``mba(doc, ...)``, ``device(doc, ...)`` — dựng context cho từng template.
* ``merge_rendered_docx`` / ``merge_mba_device_docx`` — ghép nhiều file đã render.
* ``mba_kwargs_from_inps`` / ``mba_kwargs_from_folder`` / ``device_kwargs_from_folder`` —
  tự chọn ảnh từ thư mục thiết bị (PS-SDxxx.BMP **bắt buộc**; ``a.png`` không bắt buộc,
  thiếu thì tự vẽ đồ thị dòng điện từ INPSxxxx.KEW). Với MBA,
  ``mba_kwargs_from_folder`` tự tìm ``INPSxxxx.KEW`` (cùng quy ước ``find_file`` như phân tích KEW
  và như luồng Excel MBA) rồi gọi ``mba_kwargs_from_inps``; thiếu INPSxxxx.KEW thì bảng dùng ``"—"``.
  **Nhận xét văn bản** (``remarks_mba`` / ``remarks_device``): tự sinh theo dữ liệu từ file INPSxxxx.KEW; có thể ghép thêm ghi chú
  cột Excel (P, PF, …); nếu ô Excel chứa đoạn bắt đầu bằng ``Nhận xét:`` thì dùng nguyên văn thủ công.
* ``build_field_word_report`` — quét một thư mục dự án (đã tổ chức) rồi xuất
  1 file Word duy nhất gồm nhiều MBA / device.
* ``build_word_report_from_zip`` — entry-point cho API: nhận ZIP đã tổ chức
  (output của "Xử lý file sơ bộ"), tự dò metadata trong Excel kèm (nếu có),
  trả về đường dẫn báo cáo Word (bao gồm cả MBA, Chương 4 và Chương 5).
* ``build_chapter4_from_zip`` / ``build_chapter5_from_zip`` — Tách riêng Chương 4
  (chỉ thiết bị type=4) và Chương 5 (MBA + thiết bị còn lại).
* ``generate_table6_from_zip`` — tạo Bảng 6.3 tổng hợp.
"""

from __future__ import annotations

import contextvars
import io
import os
import re
import unicodedata
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from typing import Any, Iterable, Iterator, Literal, Mapping, Sequence

from docx import Document
from docx.enum.text import WD_BREAK
from docx.shared import Mm
from docxcompose.composer import Composer
from docxtpl import DocxTemplate, InlineImage

from modules.report import remark_templates


__all__ = [
    "mba",
    "device",
    "merge_rendered_docx",
    "merge_mba_device_docx",
    "mba_kwargs_from_inps",
    "mba_kwargs_from_folder",
    "device_kwargs_from_folder",
    "build_field_word_report",
    "build_word_report_from_zip",
    "build_chapter4_from_zip",
    "build_chapter5_from_zip",
    "DEFAULT_MBA_TEMPLATE",
    "DEFAULT_DEVICE_TEMPLATE",
    "DEFAULT_DEVICE4_TEMPLATE",
    "DEFAULT_TABLE6_TEMPLATE",
    "generate_table6_docx",
    "generate_table6_from_zip",
    "safe_extract_zip",
]

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MBA_TEMPLATE = _REPO_ROOT / "static" / "word-template" / "mba.docx"
DEFAULT_DEVICE_TEMPLATE = _REPO_ROOT / "static" / "word-template" / "device.docx"
DEFAULT_DEVICE4_TEMPLATE = _REPO_ROOT / "static" / "word-template" / "device4.docx"
DEFAULT_TOTALMBA_TEMPLATE = _REPO_ROOT / "static" / "word-template" / "totalmba.docx"
DEFAULT_TABLE6_TEMPLATE = _REPO_ROOT / "static" / "word-template" / "table6.docx"

WIDTH_LARGE, WIDTH_SMALL, HEIGHT_MBA = Mm(109.6), Mm(53.8), Mm(40.5)
WIDTH_A, WIDTH_SUB, HEIGHT_A, HEIGHT_SUB = Mm(166.3), Mm(54.3), Mm(60.0), Mm(41.3)
HEIGHT_BMP_MBA, WIDTH_BMP_MBA = Mm(40.5), Mm(54.6)
HEIGHT_BMP_DEV, WIDTH_BMP_DEV = Mm(41.4), Mm(56.0)

SectionKind = Literal["mba", "device", "device4", "total_mba"]

_DEVICE_KIND_LABELS = frozenset(
    {"device", "thiết bị", "thiet bi", "tủ", "tu", "khac", "khác"}
)
# Các cột dữ liệu ghi chú mở rộng từ hiện trường.
_EXCEL_METRIC_REMARKS: tuple[tuple[str, str], ...] = (
    ("p", "P"),
    ("pf", "PF"),
    ("i1", "I1"),
    ("i2", "I2"),
    ("i3", "I3"),
    ("di", "ΔI"),
    ("thd", "THD"),
    ("tdd", "TDD"),
)
# Các cột đặc tính hiện trường dùng để sinh nhận xét (thay thế INPS).
_FIELD_PARAM_COLS: tuple[str, ...] = (
    "current_char", "u_min", "u_max", "i_max",
    "delta_u", "delta_i", "p", "cos_phi",
    "thd", "tdd", "pdm",
)

# Ký tự sánh an toàn trong XML / docxtpl (thoát trước khi nạp vào Word template).
# Các chuỗi nhận xét dùng hằng này để biểu diễn "nhỏ hơn" / "lớn hơn" mà không bị
# trình phân tích XML của python-docx / docxtpl hiểu nhầm là thẻ XML.
_LT = "<"
_GT = ">"
_AMP = "&"
_V_DEV_LIMIT_PCT = 5.0
_PF_LIMIT = 0.9
_THDV_LIMIT_PCT = 8.0
_TDD_LIMIT_PCT = 12.0
# Điện áp danh định cho cột đánh giá lệch % U12: δU trong khoảng ±5% (so với 400 V), không lấy từ Excel/metadata.
_MBA_NOMINAL_VOLTAGE_V = 400.0
# Biến động dòng (INPS min/max/avg) — cùng ý tưởng với analyse_kew.CONFIG defaults.
_I_SPREAD_STABLE_PCT = 15.0
_I_SPREAD_MODERATE_PCT = 50.0
# Ảnh theo dải Excel / organize_field_zip: PS-SD641.BMP …
_IMG_MOD = 1000
_BMP_RE = re.compile(r"^PS-SD(\d{3})\.BMP$", re.IGNORECASE)
_OVERVIEW_STEM_RE = re.compile(
    r"^a(?:\s*\(\d+\)|[-_]\d+|\s*-\s*copy(?:\s*\(\d+\))?)*$",
    re.IGNORECASE,
)
_OVERVIEW_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg"})

# ════════════════════════════════════════════════════════════════════
#                     Context builders (template)
# ════════════════════════════════════════════════════════════════════

def _inline(doc: DocxTemplate, path: str, height, width) -> InlineImage:
    """Tạo đối tượng InlineImage để chèn ảnh vào template Word.

    Args:
        doc: Đối tượng DocxTemplate đang xử lý.
        path: Đường dẫn vật lý đến file ảnh.
        height: Chiều cao ảnh (đơn vị Mm hoặc tương đương).
        width: Chiều rộng ảnh (đơn vị Mm hoặc tương đương).

    Returns:
        InlineImage: Đối tượng ảnh sẵn sàng để render vào template.
    """
    return InlineImage(doc, path, height=height, width=width)

def mba(
    doc: DocxTemplate,
    *,
    name: str,
    imga: str,
    img1: str,
    img2: str,
    img4: str,
    img6: str,
    cap_fig_mba: str,
    remarks_mba: str,
    cap_tab_mba: str,
    # Điện áp
    u12max: str,
    u12min: str,
    u12avg: str,
    u12eval: str,
    u23max: str,
    u23min: str,
    u23avg: str,
    u31max: str,
    u31min: str,
    u31avg: str,
    # Dòng điện
    i1max: str,
    i1min: str,
    i1avg: str,
    i2max: str,
    i2min: str,
    i2avg: str,
    i3max: str,
    i3min: str,
    i3avg: str,
    # Độ lệch pha điện áp / dòng & hệ số công suất
    dumax: str,
    dumin: str,
    duavg: str,
    dueval: str,
    dimax: str,
    dimin: str,
    diavg: str,
    pfmax: str,
    pfmin: str,
    pfavg: str,
    pfeval: str,
    # Công suất P, Q, S
    pmax: str,
    pmin: str,
    pavg: str,
    qmax: str,
    qmin: str,
    qavg: str,
    smax: str,
    smin: str,
    savg: str,
    # Sóng hài THD
    thd1max: str,
    thd1min: str,
    thd1avg: str,
    thdeval: str,
    thd2max: str,
    thd2min: str,
    thd2avg: str,
    thd3max: str,
    thd3min: str,
    thd3avg: str,
    # Sóng hài TDD
    tdd1max: str,
    tdd1min: str,
    tdd1avg: str,
    tddeval: str,
    tdd2max: str,
    tdd2min: str,
    tdd2avg: str,
    tdd3max: str,
    tdd3min: str,
    tdd3avg: str,
    # Danh sách thiết bị (tuỳ chọn)
    ds_mba: list[dict] | None = None,
    **kwargs,
) -> dict:
    """Xây dựng context dictionary đầy đủ cho template báo cáo Máy biến áp (MBA).

    Args:
        doc: Đối tượng DocxTemplate dùng để khởi tạo InlineImage.
        name: Tên hiển thị của máy biến áp.
        imga, img1, img2, img4, img6: Đường dẫn các file ảnh tương ứng (Overview, I, THD...).
        cap_fig_mba: Chú thích cho phần hình ảnh.
        remarks_mba: Nội dung nhận xét văn bản.
        cap_tab_mba: Chú thích cho bảng thông số.
        u12max, u12min, u12avg, u12eval: Các thông số điện áp dây pha 1-2.
        u23max, u23min, u23avg: Các thông số điện áp dây pha 2-3.
        u31max, u31min, u31avg: Các thông số điện áp dây pha 3-1.
        i1max...i3avg: Các thông số dòng điện 3 pha.
        dumax...dueval: Độ lệch pha điện áp và đánh giá.
        dimax...diavg: Độ lệch pha dòng điện.
        pfmax...pfeval: Hệ số công suất và đánh giá.
        pmax...savg: Công suất tác dụng (P), phản kháng (Q), biểu kiến (S).
        thd1max...thdeval: Sóng hài THD điện áp và đánh giá.
        tdd1max...tddeval: Sóng hài TDD dòng điện và đánh giá.
        ds_mba: Danh sách tóm tắt thiết bị cho bảng tổng hợp (nếu có).
        **kwargs: Các tham số mở rộng khác.

    Returns:
        dict: Tập hợp các cặp key-value để nạp vào template docxtpl.
    """
    return {
        "mba_name": name,
        "imga": _inline(doc, imga, HEIGHT_MBA, WIDTH_LARGE),
        "img1": _inline(doc, img1, HEIGHT_BMP_MBA, WIDTH_BMP_MBA),
        "img2": _inline(doc, img2, HEIGHT_BMP_MBA, WIDTH_BMP_MBA),
        "img4": _inline(doc, img4, HEIGHT_BMP_MBA, WIDTH_BMP_MBA),
        "img6": _inline(doc, img6, HEIGHT_BMP_MBA, WIDTH_BMP_MBA),
        "cap_fig_mba": cap_fig_mba,
        "remarks_mba": remarks_mba,
        "cap_tab_mba": cap_tab_mba,
        "u12max": u12max, "u12min": u12min, "u12avg": u12avg, "u12eval": u12eval,
        "u23max": u23max, "u23min": u23min, "u23avg": u23avg,
        "u31max": u31max, "u31min": u31min, "u31avg": u31avg,
        "i1max": i1max, "i1min": i1min, "i1avg": i1avg,
        "i2max": i2max, "i2min": i2min, "i2avg": i2avg,
        "i3max": i3max, "i3min": i3min, "i3avg": i3avg,
        "dumax": dumax, "dumin": dumin, "duavg": duavg, "dueval": dueval,
        "dimax": dimax, "dimin": dimin, "diavg": diavg,
        "pfmax": pfmax, "pfmin": pfmin, "pfavg": pfavg, "pfeval": pfeval,
        "pmax": pmax, "pmin": pmin, "pavg": pavg,
        "qmax": qmax, "qmin": qmin, "qavg": qavg,
        "smax": smax, "smin": smin, "savg": savg,
        "thd1max": thd1max, "thd1min": thd1min, "thd1avg": thd1avg, "thdeval": thdeval,
        "thd2max": thd2max, "thd2min": thd2min, "thd2avg": thd2avg,
        "thd3max": thd3max, "thd3min": thd3min, "thd3avg": thd3avg,
        "tdd1max": tdd1max, "tdd1min": tdd1min, "tdd1avg": tdd1avg, "tddeval": tddeval,
        "tdd2max": tdd2max, "tdd2min": tdd2min, "tdd2avg": tdd2avg,
        "tdd3max": tdd3max, "tdd3min": tdd3min, "tdd3avg": tdd3avg,
        "ds_mba": ds_mba or [],
        **kwargs,
    }

def device(
    doc: DocxTemplate,
    *,
    name: str,
    imga: str,
    img1: str,
    img2: str,
    img3: str,
    img4: str,
    img5: str,
    img6: str,
    cap_device: str,
    remarks_device: str,
) -> dict:
    """Xây dựng context dictionary cho template báo cáo thiết bị phụ tải (Chương 4/5).

    Args:
        doc: Đối tượng DocxTemplate dùng để khởi tạo InlineImage.
        name: Tên thiết bị đo kiểm.
        imga: Đường dẫn ảnh tổng quan (thường là a.png).
        img1, img2, img3, img4, img5, img6: Đường dẫn tới 6 ảnh thông số (BMP).
        cap_device: Chú thích bảng/hình ảnh.
        remarks_device: Nội dung nhận xét văn bản cho thiết bị.

    Returns:
        dict: Context dữ liệu để render template.
    """
    return {
        "device_name": name,
        "imga": _inline(doc, imga, HEIGHT_A, WIDTH_A),
        "img1": _inline(doc, img1, HEIGHT_BMP_DEV, WIDTH_BMP_DEV),
        "img2": _inline(doc, img2, HEIGHT_BMP_DEV, WIDTH_BMP_DEV),
        "img3": _inline(doc, img3, HEIGHT_BMP_DEV, WIDTH_BMP_DEV),
        "img4": _inline(doc, img4, HEIGHT_BMP_DEV, WIDTH_BMP_DEV),
        "img5": _inline(doc, img5, HEIGHT_BMP_DEV, WIDTH_BMP_DEV),
        "img6": _inline(doc, img6, HEIGHT_BMP_DEV, WIDTH_BMP_DEV),
        "cap1": cap_device,
        "remarks": remarks_device,
    }

def total_mba(doc: DocxTemplate, *, ds_mba: list[dict], **kwargs) -> dict:
    """Dựng context cho template bảng tổng hợp danh sách máy biến áp.

    Args:
        doc: Đối tượng DocxTemplate.
        ds_mba: Danh sách các dict chứa thông tin rút gọn (stt, tên, công suất, cosphi).
        **kwargs: Các tham số mở rộng.

    Returns:
        dict: Context chứa khóa 'ds_mba'.
    """
    return {"ds_mba": ds_mba}

def _format_name_mid(name: str) -> str:
    """Định dạng tên thiết bị khi đưa vào giữa câu văn.

    Quy tắc:
    - Nếu từ đầu tiên viết hoa toàn bộ (VD: MBA, MSB, T1...), giữ nguyên hoa.
    - Nếu tên mở đầu bằng ít nhất 2 chữ hoa liên tiếp mà ngay sau đó không phải
      chữ thường (VD: "MBA-1250kVA", "PCCC-Bơm", "MSB1"), coi là viết tắt và giữ nguyên.
    - Ngược lại, chuyển chữ cái đầu tiên sang chữ thường (VD: "Máy bơm" -> "máy bơm").

    Args:
        name: Tên gốc của thiết bị.

    Returns:
        str: Tên đã định dạng lại phù hợp ngữ cảnh giữa câu.
    """
    if not name:
        return ""
    w = name.split()
    first_upper = w[0].isupper() if w else False
    if first_upper:
        return name
    run = 0
    while run < len(name) and name[run].isupper():
        run += 1
    if run >= 2 and (run == len(name) or not name[run].islower()):
        return name
    return name[0].lower() + name[1:]

# ════════════════════════════════════════════════════════════════════
#                            Format helpers
# ════════════════════════════════════════════════════════════════════

def _f(v, d: int = 1) -> str:
    """Định dạng giá trị số sang chuỗi theo kiểu Việt Nam (dấu phẩy thập phân).

    Args:
        v: Giá trị cần định dạng (int, float, str hoặc None).
        d: Số chữ số thập phân sau dấu phẩy. Mặc định là 1.

    Returns:
        str: Chuỗi số đã định dạng (VD: "220,5"). Trả về "—" nếu v là None hoặc không hợp lệ.
    """
    if v is None:
        return "—"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "—"
    if x != x:  # NaN
        return "—"
    return f"{x:.{d}f}".replace(".", ",")

def _tri(d: Mapping, dec: int = 1) -> tuple[str, str, str]:
    """Chuyển đổi bộ ba thống kê (min, max, avg) sang chuỗi đã định dạng.

    Args:
        d: Mapping chứa các khóa 'min', 'max', 'avg'.
        dec: Số chữ số thập phân cho hàm định dạng _f. Mặc định là 1.

    Returns:
        tuple[str, str, str]: Bộ ba chuỗi (max, min, avg) đã định dạng dấu phẩy.
    """
    return _f(d.get("max"), dec), _f(d.get("min"), dec), _f(d.get("avg"), dec)

def _tri_tdd(d: Mapping, dec: int = 1) -> tuple[str, str, str]:
    """Chuyển đổi bộ ba thống kê TDD (min, max, avg) sang chuỗi đã định dạng.
    Nếu không có dữ liệu, trả về "100,0".
    """
    def _f_tdd(v):
        if v is None:
            return f"{100.0:.{dec}f}".replace(".", ",")
        try:
            x = float(v)
            if x != x:  # NaN
                return f"{100.0:.{dec}f}".replace(".", ",")
            return f"{x:.{dec}f}".replace(".", ",")
        except (TypeError, ValueError):
            return f"{100.0:.{dec}f}".replace(".", ",")

    return _f_tdd(d.get("max")), _f_tdd(d.get("min")), _f_tdd(d.get("avg"))

# ════════════════════════════════════════════════════════════════════
#                       INPS aggregation helpers
# ════════════════════════════════════════════════════════════════════

def _parse_inps(inps_path: str | Path) -> dict[str, dict]:
    """Đọc và tóm tắt dữ liệu từ file INPSxxxx.KEW.

    Sử dụng logic từ module phân tích KEW để trích xuất các giá trị cực trị (recorded_min/max)
    và giá trị trung bình (avg) cho từng kênh đo.

    Args:
        inps_path: Đường dẫn đến file .KEW.

    Returns:
        dict[str, dict]: Dictionary mapping tên cột với dict {avg, min, max}.
    """
    # Lazy import để gen_word có thể đứng độc lập khi không cần phân tích.
    from modules.kew.analyse_kew import analyse_inps, parse_inps  # type: ignore

    _, df = parse_inps(str(inps_path))
    if df is None:
        return {}
    raw = analyse_inps(df)
    out: dict[str, dict] = {}
    for col, d in raw.items():
        if not isinstance(d, Mapping):
            continue
        avg = d.get("avg")
        rec_min = d.get("recorded_min")
        rec_max = d.get("recorded_max")
        out[col] = {
            "avg": avg,
            "min": rec_min if rec_min is not None else d.get("min"),
            "max": rec_max if rec_max is not None else d.get("max"),
        }
    if raw.get('_ct_reversed'):
        out['_ct_reversed'] = True
        out['_ct_reversed_msg'] = raw.get('_ct_reversed_msg', '')
        out['_ct_reversed_details'] = raw.get('_ct_reversed_details', [])
    return out

def _pick(stats: Mapping[str, dict], *keys: str) -> dict:
    """
    Lấy thống kê từ một trong các khóa khớp đầu tiên (không phân biệt hoa thường).
    
    Args:
        stats: Dictionary các thống kê.
        *keys: Các khóa tiềm năng.
        
    Returns:
        dict: Dữ liệu thống kê hoặc dict rỗng.
    """
    upper = {k.upper(): v for k, v in stats.items()}
    for k in keys:
        v = upper.get(k.upper())
        if v:
            return v
    return {}

def _pick_total(stats: Mapping[str, dict], prefix: str, unit_substr: str) -> dict:
    """Tìm kiếm thống kê của cột tổng (không phân biệt pha) dựa trên tiền tố và đơn vị.

    Ví dụ: tìm AVG_PF[_] cho hệ số công suất tổng.

    Args:
        stats: Dictionary chứa toàn bộ thống kê kênh đo.
        prefix: Tiền tố tên cột (VD: 'PF', 'P', 'Q').
        unit_substr: Chuỗi đơn vị nằm trong tên cột (VD: '[W]', '[_]').

    Returns:
        dict: Thống kê tìm được hoặc dict rỗng nếu không khớp.
    """
    for col, d in stats.items():
        if not col.upper().startswith(f"AVG_{prefix.upper()}"):
            continue
        if unit_substr.upper() not in col.upper():
            continue
        if any(ch in col for ch in ("1", "2", "3")):
            continue
        return d
    return {}

def _scale(d: Mapping[str, float] | None, k: float) -> dict:
    """Nhân các giá trị thống kê (min, max, avg) với một hệ số tỉ lệ.

    Args:
        d: Mapping chứa các giá trị số.
        k: Hệ số nhân (VD: 1e-3 để đổi từ W sang kW).

    Returns:
        dict: Dictionary chứa các giá trị đã được nhân tỉ lệ. Trả về dict rỗng nếu d là None.
    """
    if not d:
        return {}
    return {
        "avg": d.get("avg") * k if d.get("avg") is not None else None,
        "min": d.get("min") * k if d.get("min") is not None else None,
        "max": d.get("max") * k if d.get("max") is not None else None,
    }

def _infer_nominal_voltage(
    u_min: float | None,
    u_max: float | None,
    default: float = _MBA_NOMINAL_VOLTAGE_V,
) -> float:
    """Tự động nhận diện điện áp danh định (110V, 220V, 380V, 400V) dựa trên điện áp đo được.

    Phân dải theo Umax (giá trị lớn nhất hợp lệ); chỉ có một giá trị thì dùng giá trị đó.

    Quy tắc phân loại dải điện áp:
    - Dải 110V (U < 160V): 110.0 V (thiết bị Nhật/Mỹ, mạch điều khiển, đo qua PT 100V/110V).
    - Dải 220V (160V <= U < 300V): 220.0 V (1 pha 220V, hoặc 3 pha 200V/220V máy CNC, máy may, máy mài...).
    - Dải 380V/400V (U >= 300V): 400.0 V (lưới 400V chuẩn MBA).
    - Nếu không đủ dữ liệu: trả về default (mặc định 400.0 V).
    """
    if u_min is None and u_max is None:
        return default

    vals = [v for v in (u_min, u_max) if v is not None and v > 0]
    if not vals:
        return default

    u_ref = max(vals)

    if u_ref < 160.0:
        return 110.0
    elif u_ref < 300.0:
        return 220.0
    else:
        return 400.0

def _eval_voltage(u_max, u_min, u_avg, vref: float | None = None) -> tuple:
    """Đánh giá chất lượng điện áp dựa trên độ lệch so với điện áp danh định (±5%).

    Args:
        u_max: Điện áp cực đại đo được.
        u_min: Điện áp cực tiểu đo được.
        u_avg: Điện áp trung bình đo được.
        vref: Điện áp danh định để so sánh (V). Nếu None hoặc <= 0, tự động suy luận từ u_min / u_max.

    Returns:
        tuple: (Kết quả "Đạt"/"Chưa đạt"/"Không đạt", độ lệch max, độ lệch min, độ lệch avg).
    """
    if vref is None or vref <= 0:
        vref = _infer_nominal_voltage(u_min, u_max, default=_MBA_NOMINAL_VOLTAGE_V)

    if u_max is None or u_min is None or vref <= 0:
        return "—", None, None, None
    dmax = (u_max - vref) / vref * 100
    dmin = (u_min - vref) / vref * 100

    dabs_max = max(abs(dmax), abs(dmin))
    dabs_min = min(abs(dmax), abs(dmin))

    if u_avg is not None:
        davg = (u_avg - vref) / vref * 100
        avg_ok = abs(davg) <= _V_DEV_LIMIT_PCT
    else:
        avg_ok = True

    max_ok = abs(dmax) <= _V_DEV_LIMIT_PCT
    min_ok = abs(dmin) <= _V_DEV_LIMIT_PCT

    if not avg_ok:
        res = "Không đạt"
    elif not max_ok or not min_ok:
        res = "Chưa đạt"
    else:
        res = "Đạt"

    return res, dabs_max, dabs_min, (dabs_max + dabs_min) / 2


def _eval_pf(pf_max, pf_min, pf_avg) -> str:
    """Đánh giá hệ số công suất (PF) so với ngưỡng 0.9."""
    if pf_avg is None and pf_max is None and pf_min is None:
        return "—"
    
    avg_ok = True if pf_avg is None else abs(pf_avg) >= _PF_LIMIT
    max_ok = True if pf_max is None else abs(pf_max) >= _PF_LIMIT
    min_ok = True if pf_min is None else abs(pf_min) >= _PF_LIMIT
    
    if not avg_ok:
        return "Không đạt"
    elif not max_ok or not min_ok:
        return "Chưa đạt"
    else:
        return "Đạt"

def _eval_thd(values_max: Iterable[float | None], values_avg: Iterable[float | None], limit: float) -> str:
    """Đánh giá tổng biến dạng sóng hài (THD/TDD) so với giới hạn cho phép."""
    max_vals = [v for v in values_max if v is not None]
    avg_vals = [v for v in values_avg if v is not None]
    
    if not max_vals and not avg_vals:
        return "—"
        
    avg_exceeds = any(v >= limit for v in avg_vals)
    max_exceeds = any(v >= limit for v in max_vals)
    
    if avg_exceeds:
        return "Không đạt"
    elif max_exceeds:
        return "Chưa đạt"
    else:
        return "Đạt"

def _eval_unbalance(unb_max: float | None, unb_avg: float | None, limit: float) -> str:
    """Đánh giá độ lệch pha (mất cân bằng) điện áp hoặc dòng điện.

    Args:
        unb_max: Giá trị mất cân bằng cực đại (%).
        unb_avg: Giá trị mất cân bằng trung bình (%).
        limit: Ngưỡng giới hạn cho phép (%).

    Returns:
        str: Kết quả đánh giá ("Đạt", "Chưa đạt", "Không đạt" hoặc "—").
    """
    if unb_avg is not None and unb_max is not None:
        if unb_avg >= limit:
            return "Không đạt"
        elif unb_max >= limit:
            return "Chưa đạt"
        return "Đạt"
    elif unb_max is not None:
        return "Đạt" if unb_max < limit else "Không đạt"
    return "—"

def _fmt_remark_pct(v: float | None, decimals: int = 2) -> str:
    if v is None or v != v:  # NaN
        return "—"
    return f"{v:.{decimals}f}".replace(".", ",")

def _fmt_remark_voltage(v: float | None, decimals: int = 1) -> str:
    if v is None or v != v:
        return "—"
    return f"{v:.{decimals}f}".replace(".", ",")


def _lcfirst(s: str) -> str:
    """Chuyển chữ cái đầu tiên của chuỗi sang chữ thường.

    Quy tắc "không viết hoa giữa câu":
    - Nếu từ đầu tiên viết hoa toàn bộ (VD: MBA, MSB, T1, THD, TDD…), giữ nguyên
      vì đây là tên viết tắt / tên riêng thiết bị.
    - Ngược lại, chuyển ký tự đầu sang chữ thường để tránh viết hoa giữa câu.

    Args:
        s: Chuỗi cần xử lý.

    Returns:
        str: Chuỗi đã chuyển chữ cái đầu sang thường (nếu cần).
    """
    if not s:
        return s
    # Kiểm tra từ đầu tiên: nếu là từ viết tắt hoàn toàn bằng chữ hoa (và chữ số)
    # thì giữ nguyên (VD: MBA, MSB, T1, THD, TDD, ΔU…).
    first_word = s.split()[0] if s.split() else ""
    # Từ viết tắt: chỉ gồm ký tự ASCII hoa, chữ số, hoặc ký hiệu đặc biệt (Δ, φ, ≈…)
    if first_word and first_word == first_word.upper() and any(c.isalpha() for c in first_word):
        return s
    # Chuyển ký tự đầu tiên sang chữ thường (hỗ trợ Unicode / tiếng Việt)
    return s[0].lower() + s[1:]


def _join_mid_sentence(phrases: list[str], sep: str = ", ") -> str:
    """Ghép nhiều cụm từ thành một câu, áp dụng quy tắc không viết hoa giữa câu.

    Phần tử đầu tiên giữ nguyên (đầu câu), các phần tử tiếp theo được chuyển ký
    tự đầu sang chữ thường qua ``_lcfirst`` (trừ tên viết tắt thiết bị).

    Args:
        phrases: Danh sách các cụm từ cần ghép.
        sep: Ký tự phân cách (mặc định ", ").

    Returns:
        str: Chuỗi đã ghép theo quy tắc không viết hoa giữa câu.
    """
    if not phrases:
        return ""
    result = [phrases[0]] + [_lcfirst(p) for p in phrases[1:]]
    return sep.join(result)


def _merge_auto_and_excel_notes(auto: str, excel_bits: str) -> str:
    """Ghép đoạn nhận xét sinh tự động với ghi chú bổ sung từ Excel hiện trường.

    Args:
        auto: Nội dung nhận xét tự động.
        excel_bits: Ghi chú thủ công trích xuất từ cột Excel.

    Returns:
        str: Chuỗi văn bản đã ghép, cách nhau bởi 2 dấu xuống dòng.
    """
    bits = (excel_bits or "").strip()
    if not bits:
        return auto
    return f"{auto}\n\n{bits}"

def _detect_equipment_category(name: str, kind: str | None = None) -> str:
    """Phân loại nhóm thiết bị để áp dụng logic sinh nhận xét đặc thù.

    CHỈ nhận diện nhóm thiết bị đặc biệt khi được điền thủ công vào mục type/kind.
    Nếu không điền gì hoặc điền nhãn chung (device/device4/none), vẫn là 'general_device'
    (hoàn toàn không tự động đoán từ tên thiết bị).
    """
    k_norm = _norm_kind(kind) if kind else None

    if not k_norm:
        return "general_device"

    if k_norm in ("nontai", "4nontai", "lightload", "4lightload", "motor_nontai", "4motor_nontai"):
        return "motor_nontai"
    if k_norm in ("building", "4building", "office", "4office", "commercial", "4commercial", "building_1phase", "1pha", "41pha", "one_phase"):
        return "building_commercial"
    if k_norm in ("vfd", "4vfd"):
        return "vfd_inverter"
    if k_norm in ("vsd", "4vsd"):
        return "vsd_compressor"
    if k_norm in ("servo", "4servo"):
        return "servo_sewing"
    if k_norm in ("lighting", "4lighting"):
        return "lighting"
    if k_norm in ("chiller", "4chiller", "hvac", "4hvac"):
        return "chiller_hvac"
    if k_norm in ("ups", "4ups", "datacenter", "4datacenter"):
        return "ups_datacenter"
    if k_norm in ("solar", "4solar", "pv", "4pv"):
        return "solar_inverter"
    if k_norm in ("welding", "4welding", "furnace", "4furnace"):
        return "welding_furnace"
    if k_norm in ("compressor", "4compressor", "comp", "4comp"):
        return "general_compressor"
    if k_norm == "mba":
        return "mba"

    return "general_device"


def _is_motor_device(name: str, cat: str) -> bool:
    """Kiểm tra thiết bị có phải là động cơ điện / phụ tải cuộn dây (bơm, quạt, máy nén, chuyền may, v.v.)."""
    motor_cats = {"vfd_inverter", "vsd_compressor", "servo_sewing", "chiller_hvac", "general_compressor", "motor_nontai"}
    if cat in motor_cats:
        return True
    name_l = name.lower()
    keywords = (
        "động cơ", "motor", "bơm", "pump", "quạt", "fan", "máy nén", "compressor",
        "xát", "nghiền", "vắt", "khuấy", "băng tải", "chuyền", "may", "chế biến",
        "quạt gió", "hút", "nâng", "cẩu", "cuộn", "dệt", "nhào", "trộn"
    )
    return any(k in name_l for k in keywords)



def _device_tdd_limit_from_name(name: str) -> float:
    """Trả về ngưỡng giới hạn TDD dòng điện tiêu chuẩn cho thiết bị thường (20.0%)."""
    return 20.0



# ──────────────────────────────────────────────────────────────────────────────
# Sinh nhận xét từ các trường Excel hiện trường
# ──────────────────────────────────────────────────────────────────────────────

# Đặc tính hai mức cho thiết bị không phải máy nén (không suy đoán chu kỳ Load/Unload).
_WAVE_TWO_LEVEL = "biến đổi theo chu kỳ đóng/ngắt tải giữa hai mức"
_COMPRESSOR_CATS = ("general_compressor", "vsd_compressor")

_CURRENT_CHAR_MAP: dict[str, str] = {
    # Đặc tính trend ổn định nhưng có biến đổi / dao động quanh ngưỡng
    "ổn định nhưng có sự biến đổi trong quá trình đo": "ổn định nhưng có sự biến đổi trong quá trình đo",
    "ổn định nhưng có biến đổi": "ổn định nhưng có sự biến đổi trong quá trình đo",
    "ổn định có biến đổi": "ổn định nhưng có sự biến đổi trong quá trình đo",
    "ổn định và có biến đổi": "ổn định nhưng có sự biến đổi trong quá trình đo",
    "ổn định có điều chỉnh": "ổn định nhưng có sự điều chỉnh trong quá trình đo",
    "ổn định nhưng dao động": "ổn định nhưng có sự biến đổi trong quá trình đo",
    "dao động liên tục quanh ngưỡng nhất định": "dao động liên tục quanh ngưỡng nhất định",
    "dao động liên tục quanh ngưỡng": "dao động liên tục quanh ngưỡng nhất định",
    "dao động quanh ngưỡng": "dao động liên tục quanh ngưỡng nhất định",
    "dao động quanh mức": "dao động liên tục quanh ngưỡng nhất định",
    "dao động quanh giá trị": "dao động liên tục quanh ngưỡng nhất định",
    "biến đổi quanh ngưỡng": "dao động liên tục quanh ngưỡng nhất định",
    "biến thiên quanh ngưỡng": "dao động liên tục quanh ngưỡng nhất định",
    # Đặc tính cao đột biến và có tính chu kỳ / tải xung nhọn
    "cao đột biến và có tính chu kỳ": "cao đột biến và có tính chu kỳ",
    "đột biến và có tính chu kỳ": "cao đột biến và có tính chu kỳ",
    "đột biến có tính chu kỳ": "cao đột biến và có tính chu kỳ",
    "đột biến theo chu kỳ": "cao đột biến và có tính chu kỳ",
    "đỉnh nhọn chu kỳ": "cao đột biến và có tính chu kỳ",
    "tải xung chu kỳ": "cao đột biến và có tính chu kỳ",
    "cao đột biến": "xuất hiện các đỉnh nhọn cao đột biến",

    # Các đặc tính công nghiệp & tòa nhà chuyên sâu
    "biến đổi theo bậc tải": "biến đổi theo bậc tải",
    "theo bậc tải": "biến đổi theo bậc tải",
    "bậc tải": "biến đổi theo bậc tải",
    "chuyển nấc tải": "biến đổi theo bậc tải",
    "dòng đỉnh nhọn khi khởi động": "dòng đỉnh nhọn khi khởi động",
    "đỉnh nhọn khi khởi động": "dòng đỉnh nhọn khi khởi động",
    "đỉnh dòng khởi động": "dòng đỉnh nhọn khi khởi động",
    "vọt dòng khởi động": "dòng đỉnh nhọn khi khởi động",
    "biến đổi mượt mà theo tần số": "biến đổi mượt mà theo tần số",
    "mượt mà theo tần số": "biến đổi mượt mà theo tần số",
    "tuyến tính theo biến tần": "biến đổi mượt mà theo tần số",
    "bám sát phụ tải": "biến đổi mượt mà theo tần số",
    "biến đổi theo ca sản xuất": "biến đổi theo ca sản xuất",
    "theo ca sản xuất": "biến đổi theo ca sản xuất",
    "theo ca làm việc": "biến đổi theo ca sản xuất",
    "theo kíp làm việc": "biến đổi theo ca sản xuất",
    "biến đổi tuần hoàn theo chu kỳ công nghệ": "biến đổi tuần hoàn theo chu kỳ công nghệ",
    "tuần hoàn theo chu kỳ công nghệ": "biến đổi tuần hoàn theo chu kỳ công nghệ",
    "chu kỳ công nghệ": "biến đổi tuần hoàn theo chu kỳ công nghệ",
    "theo chu kỳ máy": "biến đổi tuần hoàn theo chu kỳ công nghệ",

    # Các cụm từ tiêu chuẩn khác
    "biến đổi liên tục theo tải": "biến đổi liên tục theo tải",
    "biên độ nhỏ": "biến đổi liên tục với biên độ nhỏ",
    "biến đổi liên tục": "biến đổi liên tục",
    "đóng/ngắt tải": _WAVE_TWO_LEVEL,
    "load/unload": "biến đổi theo chu kỳ Load/Unload",
    "dao động nhẹ": "có sự dao động nhẹ",
    "biến đổi nhẹ": "biến đổi nhẹ",
    "tương đối ổn định": "tương đối ổn định",
    "ổn định": "ổn định",
}

class _RemarkVariety:
    """Sổ theo dõi biến thể mẫu câu đã dùng trong MỘT lần dựng báo cáo."""

    __slots__ = ("counts", "last", "picks")

    def __init__(self) -> None:
        self.counts: dict[tuple, dict[int, int]] = {}  # slot -> {chỉ số chuẩn: số lần dùng}
        self.last: dict[tuple, int] = {}  # slot -> chỉ số chuẩn của lần chọn gần nhất
        self.picks: list[tuple[tuple, int]] = []  # nhật ký (slot, chỉ số chuẩn), phục vụ test


_REMARK_VARIETY: contextvars.ContextVar[_RemarkVariety | None] = contextvars.ContextVar(
    "plt_remark_variety", default=None
)


@contextmanager
def remark_variety_scope() -> Iterator[_RemarkVariety]:
    """Bật chế độ đa dạng mẫu câu cho một báo cáo; luôn dọn khi thoát, kể cả khi lỗi."""
    state = _RemarkVariety()
    token = _REMARK_VARIETY.set(state)
    try:
        yield state
    finally:
        _REMARK_VARIETY.reset(token)


def _variety_pick(state: _RemarkVariety, slot: tuple, choices: list[str], base: int) -> int:
    """Chọn chỉ số ít dùng nhất của ô ``slot``, ưu tiên tất định bắt đầu từ lựa chọn hash ``base``."""
    n = len(choices)
    canon = [choices.index(c) for c in choices]  # chuỗi trùng gộp về lần xuất hiện đầu
    order = list(dict.fromkeys(canon[(base + k) % n] for k in range(n)))
    if len(order) > 1 and slot in state.last:
        order = [i for i in order if i != state.last[slot]]
    counts = state.counts.setdefault(slot, {})
    chosen = min(order, key=lambda i: counts.get(i, 0))  # min giữ phần tử đầu khi hoà
    counts[chosen] = counts.get(chosen, 0) + 1
    state.last[slot] = chosen
    state.picks.append((slot, chosen))
    return chosen


def _get_random_choice(
    choices: list[str], seed_text: str, suffix: str = "", extra_seed: object = "", *, variant: str = ""
) -> str:
    """Lấy phần tử ngẫu nhiên có hạt giống ổn định (deterministic), hỗ trợ hạt giống bổ sung để tránh trùng văn phong.

    Trong :func:`remark_variety_scope`, lựa chọn được xoay vòng theo ô ``(suffix, variant, len(choices))``.
    """
    if not choices:
        return ""
    import hashlib
    import random
    key = f"{seed_text}_{extra_seed}_{suffix}" if (suffix or extra_seed) else seed_text
    seed_int = int(hashlib.md5(key.encode('utf-8')).hexdigest(), 16)
    r = random.Random(seed_int)
    n = len(choices)
    base = r.choice(range(n))  # cùng chỉ số như r.choice(choices)
    state = _REMARK_VARIETY.get()
    if state is None:
        return choices[base]
    return choices[_variety_pick(state, (suffix, variant, n), choices, base)]


def _parse_float_field(v: object) -> float | None:
    """Trích xuất giá trị float từ một đối tượng dữ liệu (ô Excel, chuỗi...).

    Hỗ trợ xử lý định dạng dấu phẩy (kiểu Việt Nam) và kiểm tra NaN.

    Args:
        v: Giá trị đầu vào cần chuyển đổi.

    Returns:
        float: Giá trị số thực hoặc None nếu không thể chuyển đổi.
    """
    if v is None:
        return None
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (v != v):  # NaN check
            return None
        return float(v)
    s = str(v).strip().replace(",", ".")
    if not s or s.lower() in ("nan", "none", "null", "—", "-"):
        return None
    try:
        x = float(s)
        return None if x != x else x
    except (ValueError, TypeError):
        return None


def _parse_pf_field(v: object) -> float | None:
    """Đọc hệ số cos phi, hỗ trợ cả 0.987 và 987 (chia 1000)."""
    val = _parse_float_field(v)
    if val is None:
        return None
    # Nếu giá trị > 1.0 (VD 987, 850), chia cho 1000 để đưa về dải 0-1.
    if abs(val) > 1.0:
        return val / 1000.0
    return val

def _wave_phrase_from_char(current_char: str | None) -> str:
    """Chuyển giá trị cột current_char → cụm từ tiêu chuẩn."""
    if not current_char:
        return "biến đổi liên tục với biên độ nhỏ"
    key = unicodedata.normalize("NFKC", str(current_char).strip()).lower()
    for k, v in _CURRENT_CHAR_MAP.items():
        if k in key:
            return v
    return str(current_char).strip()

def _pf_phrase(cos_phi: float | None, kind: str = "device") -> str:
    """Trả về cụm từ mô tả hệ số công suất dựa trên giá trị cosφ.

    MBA: ngưỡng "cao" ≥ 0,9; thiết bị thường: ngưỡng "cao" ≥ 0,8.
    """
    if cos_phi is None or cos_phi != cos_phi:
        return "chưa xác định"
    p = abs(cos_phi)
    if kind == "mba":
        if p >= 0.9:
            return "cao"
        if p >= 0.7:
            return "trung bình"
        return "thấp"
    else:
        if p >= 0.995:
            return "rất tốt (trên 0,99)"
        if p >= 0.9:
            return "tốt (trên 0,9)"
        if p >= 0.8:
            return "cao (trên 0,8)"
        if p >= 0.5:
            return "trung bình (dưới 0,8)"
        return "thấp (dưới 0,8)"

# ──────────────────────────────────────────────────────────────────────────────
# Đánh giá chất lượng điện dùng chung cho nhận xét đầy đủ / ngắn / Bảng 6.3
# ──────────────────────────────────────────────────────────────────────────────

_DI_LIMIT_PCT = 10.0          # ΔI
_V_DEV_WARN_PCT = 10.0        # cảnh báo δU vượt ±10%
_LOAD_LIMIT_PCT = 100.0       # quá tải
_TDD_NONLINEAR_CATS = ("vsd_compressor", "vfd_inverter", "servo_sewing", "lighting",
                       "chiller_hvac", "welding_furnace")
_DI_TOLERANT_CATS = ("servo_sewing", "lighting", "building_commercial")
_PQ_ORDER = ("du_dev", "delta_u", "delta_i", "thd", "tdd", "overload")
_PQ_LABELS: dict[str, tuple[str, str]] = {   # (nhãn nhận xét ngắn, nhãn Bảng 6.3)
    "du_dev":   ("độ lệch điện áp δU vượt ngưỡng cho phép", "Độ lệch điện áp δU vượt ngưỡng cho phép"),
    "delta_u":  ("độ lệch pha điện áp cao",                 "Độ lệch pha điện áp cao"),
    "delta_i":  ("độ lệch pha dòng điện cao",               "Độ lệch pha dòng điện cao"),
    "thd":      ("sóng hài điện áp ở mức cao",              "Tổng biến dạng sóng hài điện áp cao"),
    "tdd":      ("sóng hài dòng điện ở mức cao",            "Tổng biến dạng sóng hài dòng điện cao"),
    "overload": ("vận hành quá tải",                        "Vận hành quá tải"),
}


@dataclass(frozen=True)
class _PQAssessment:
    cat: str
    is_mba: bool
    vref: float
    du_lo: float | None
    du_hi: float | None
    delta_u: float | None
    delta_i: float | None
    thd: float | None
    tdd: float | None
    p_kw: float | None
    cos_phi: float | None
    pdm: float | None
    tdd_lim: float
    load_pct: float | None
    load_basis: str | None          # "P" (thiết bị), "S" (MBA có cosφ), "P_as_S" (MBA thiếu cosφ)
    s_kva: float | None
    violations: tuple[str, ...]     # theo thứ tự _PQ_ORDER (dùng cho nhận xét ngắn / Bảng 6.3)
    full_violations: tuple[str, ...]  # tập con dùng cho nhận xét đầy đủ (bỏ quá tải; MBA bỏ THD/TDD)
    loi_dem: int
    quality: str                    # "tốt" | "tương đối tốt" | "chưa thực sự tốt"

    def bad(self, key: str) -> bool:
        return key in self.violations


def _cmp_op(v: float, lim: float) -> str:
    """Dấu so sánh dùng trong câu chữ: '<', '≤' (đúng bằng ngưỡng) hoặc '>'."""
    v = round(v, 2)  # khớp số chữ số hiển thị (2 chữ số cho %)
    if v < lim:
        return _LT
    if v == lim:
        return "≤"
    return _GT


def _join_vi(items: list[str]) -> str:
    """Nối danh sách kiểu tiếng Việt: 'A', 'A và B', 'A, B và C'."""
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " và " + items[-1]


def _assess_power_quality(
    *,
    name: str,
    kind: str | None,
    raw_kind: str | None = None,
    u_min: object = None,
    u_max: object = None,
    nominal_voltage: object = None,
    delta_u: object = None,
    delta_i: object = None,
    p_kw: object = None,
    cos_phi: object = None,
    thd_max: object = None,
    tdd_max: object = None,
    pdm: object = None,
) -> _PQAssessment:
    """Đánh giá chung: ngưỡng, so sánh, xử lý thiếu số liệu, cách tính tải.

    Thiếu số liệu thì không coi là vi phạm. cosφ không bao giờ là vi phạm
    (chỉ dùng quy đổi S của MBA).
    """
    f_umin, f_umax = _parse_float_field(u_min), _parse_float_field(u_max)
    f_du, f_di = _parse_float_field(delta_u), _parse_float_field(delta_i)
    f_thd, f_tdd = _parse_float_field(thd_max), _parse_float_field(tdd_max)
    f_p, f_pdm = _parse_float_field(p_kw), _parse_float_field(pdm)
    f_cos = _parse_pf_field(cos_phi)
    f_nom = _parse_float_field(nominal_voltage)
    # Làm tròn đúng số chữ số hiển thị (2 chữ số cho %) để chữ và kết luận khớp nhau
    f_du, f_di, f_thd, f_tdd = (
        None if x is None else round(x, 2) for x in (f_du, f_di, f_thd, f_tdd)
    )
    if f_p is not None:
        f_p = abs(f_p)
    if f_cos is not None:
        f_cos = abs(f_cos)

    cat = _detect_equipment_category(name, kind=raw_kind or kind)
    is_mba = (_norm_kind(kind) == "mba") or kind == "mba" or cat == "mba"

    if f_nom is not None and f_nom > 0:
        vref = float(f_nom)
    elif is_mba:
        vref = _MBA_NOMINAL_VOLTAGE_V
    else:
        vref = _infer_nominal_voltage(f_umin, f_umax, default=_MBA_NOMINAL_VOLTAGE_V)

    du_lo = du_hi = None
    if f_umin is not None and f_umax is not None and vref > 0:
        du_lo = round((f_umin - vref) / vref * 100.0, 2)
        du_hi = round((f_umax - vref) / vref * 100.0, 2)

    if is_mba:
        tdd_lim = _TDD_LIMIT_PCT
    elif f_p is not None and f_p > 50.0:
        tdd_lim = 12.0
    else:
        tdd_lim = 20.0

    load_pct = load_basis = s_kva = None
    if f_p is not None and f_pdm is not None and f_pdm > 0:
        if not is_mba:
            load_pct, load_basis = f_p / f_pdm * 100.0, "P"
        elif f_cos is not None and f_cos > 0.01:
            s_kva = f_p / f_cos
            load_pct, load_basis = s_kva / f_pdm * 100.0, "S"
        else:
            s_kva = f_p
            load_pct, load_basis = s_kva / f_pdm * 100.0, "P_as_S"

    bad: dict[str, bool] = {}
    pts = 0
    # δU
    if du_lo is not None and du_hi is not None and (du_lo < -_V_DEV_LIMIT_PCT or du_hi > _V_DEV_LIMIT_PCT):
        bad["du_dev"] = True
        pts += 2 if (du_lo < -10.0 or du_hi > 10.0) else 1
    # ΔU
    if f_du is not None and f_du > _V_DEV_LIMIT_PCT:
        bad["delta_u"] = True
        pts += 2
    # ΔI
    if f_di is not None and f_di > _DI_LIMIT_PCT:
        bad["delta_i"] = True
        di_high = 25.0 if cat in _DI_TOLERANT_CATS else 20.0
        pts += 2 if f_di > di_high else 1
    # Sóng hài (MBA: không tính điểm và không nêu ở nhận xét nào — Word, nhận xét ngắn, Bảng 6.3)
    if f_thd is not None and f_thd > _THDV_LIMIT_PCT:
        bad["thd"] = True
        if not is_mba:
            pts += 2 if f_thd > 12.0 else 1
    if f_tdd is not None and f_tdd > tdd_lim:
        bad["tdd"] = True
        if not is_mba:
            mult = 2.5 if cat in _TDD_NONLINEAR_CATS else 2.0
            pts += 2 if f_tdd > mult * tdd_lim else 1
    # Quá tải: chỉ nêu ở nhận xét ngắn/Bảng 6.3, không tính điểm, không vào nhận xét đầy đủ
    if load_pct is not None and load_pct > _LOAD_LIMIT_PCT:
        bad["overload"] = True

    violations = tuple(k for k in _PQ_ORDER if bad.get(k))
    full_violations = tuple(
        k for k in violations
        if k != "overload" and not (is_mba and k in ("thd", "tdd"))
    )
    if not full_violations:
        quality = "tốt"
    elif pts <= 4:
        quality = "tương đối tốt"
    else:
        quality = "chưa thực sự tốt"

    return _PQAssessment(
        cat=cat, is_mba=is_mba, vref=vref, du_lo=du_lo, du_hi=du_hi,
        delta_u=f_du, delta_i=f_di, thd=f_thd, tdd=f_tdd,
        p_kw=f_p, cos_phi=f_cos, pdm=f_pdm, tdd_lim=tdd_lim,
        load_pct=load_pct, load_basis=load_basis, s_kva=s_kva,
        violations=violations, full_violations=full_violations,
        loi_dem=pts, quality=quality,
    )


def _voltage_deviation_warning(
    name: str,
    u_min: float | None,
    u_max: float | None,
    vref: float | None,
) -> str | None:
    """Cảnh báo khi δU (so với vref) vượt ±10%; None nếu không đủ dữ liệu hoặc trong ngưỡng."""
    def _bad(x):
        return x is None or (isinstance(x, float) and x != x)
    if _bad(u_min) or _bad(u_max) or _bad(vref) or vref <= 0:
        return None
    lo = round((u_min - vref) / vref * 100.0, 2)
    hi = round((u_max - vref) / vref * 100.0, 2)
    if not (lo < -_V_DEV_WARN_PCT or hi > _V_DEV_WARN_PCT):
        return None
    lo_s = f"{lo:.2f}".replace(".", ",")
    hi_s = f"{hi:.2f}".replace(".", ",")
    return (f"«{name}»: độ lệch điện áp δU = {lo_s}% ÷ {hi_s}% vượt ±10%, "
            "kiểm tra lại điện áp danh định/số liệu đo.")


# Ngưỡng "vô lý" (nghi OCR đọc sai) — chỉ để cảnh báo trên giao diện, không đổi nhận xét.
_SANITY_THD_PCT = 50.0   # THD điện áp lưới hiếm khi > 20%
_SANITY_TDD_PCT = 200.0  # TDD có thể > 100% với tải phi tuyến nhẹ tải
_SANITY_DU_PCT = 20.0    # ΔU > 20% không thể có với nguồn đang cấp
_SANITY_DI_PCT = 100.0   # tải 1 pha thuần cho tối đa ~100%
_SANITY_PF_MIN = 0.05


def _implausible_value_warnings(
    name: str,
    *,
    thd: float | None,
    tdd: float | None,
    delta_u: float | None,
    delta_i: float | None,
    cos_phi: float | None,
) -> list[str]:
    """Cảnh báo các số liệu đo vô lý (âm, vượt ngưỡng, cosφ ngoài [0,05; 1])."""
    def _missing(x):
        return x is None or x != x

    def _num(x):
        return f"{x:.2f}".replace(".", ",")

    tail = "có thể OCR đọc sai — kiểm tra lại ảnh đo/số liệu Excel."
    out: list[str] = []
    for label, val, limit in (
        ("THDmax", thd, _SANITY_THD_PCT),
        ("TDDmax", tdd, _SANITY_TDD_PCT),
        ("độ lệch pha điện áp ΔU", delta_u, _SANITY_DU_PCT),
        ("độ lệch pha dòng điện ΔI", delta_i, _SANITY_DI_PCT),
    ):
        if _missing(val) or 0 <= val <= limit:
            continue
        note = "(giá trị âm)" if val < 0 else f"(ngưỡng hợp lý ≤ {limit:.0f}%)"
        out.append(f"«{name}»: {label} = {_num(val)}% bất thường {note}, {tail}")
    if not _missing(cos_phi) and (abs(cos_phi) > 1.0 or abs(cos_phi) < _SANITY_PF_MIN):
        out.append(f"«{name}»: hệ số công suất cosφ = {_num(cos_phi)} bất thường, {tail}")
    return out


def _compose_short_remark_for_table(
    *,
    name: str,
    kind: str = "device",
    cos_phi: object = None,
    u_min: object = None,
    u_max: object = None,
    delta_u: object = None,
    delta_i: object = None,
    p_kw: object = None,
    pdm_kva: object = None,
    thd_max: object = None,
    tdd_max: object = None,
    raw_kind: str | None = None,
    nominal_voltage: object = None,
) -> str:
    """Sinh nhận xét ngắn gọn, định tính (KHÔNG kèm số liệu chi tiết) dành riêng cho Bảng tổng hợp."""
    a = _assess_power_quality(
        name=name, kind=kind, raw_kind=raw_kind,
        u_min=u_min, u_max=u_max, nominal_voltage=nominal_voltage,
        delta_u=delta_u, delta_i=delta_i, p_kw=p_kw, cos_phi=cos_phi,
        thd_max=thd_max, tdd_max=tdd_max, pdm=pdm_kva,
    )
    # Đã loại bỏ hoàn toàn nhận xét về cos phi thấp theo yêu cầu
    keys = [k for k in a.violations if not (a.is_mba and k in ("thd", "tdd"))]
    if not keys:
        return "Đạt tiêu chuẩn, vận hành ổn định."
    names = [_PQ_LABELS[k][0] for k in keys]
    if a.quality == "tốt":
        # quality "tốt" ⇒ keys chỉ còn "overload"
        return "Chất lượng điện tốt; ghi nhận vận hành quá tải."
    if a.quality == "chưa thực sự tốt":
        return f"Chất lượng điện chưa đạt tối ưu: {'; '.join(names)}."
    return f"Chất lượng điện tương đối tốt; ghi nhận {_join_vi(names)}."


def _compose_remarks_from_excel_fields(
    *,
    name: str,
    kind: SectionKind,
    current_char: str | None,
    u_min: float | None,
    u_max: float | None,
    i_max: float | None = None,
    delta_u: float | None,
    delta_i: float | None,
    p_kw: float | None = None,
    cos_phi: float | None,
    thd_max: float | None,
    tdd_max: float | None,
    pdm_kva: float | None = None,
    nominal_voltage: float | None = None,
    raw_kind: str | None = None,
    extra_seed: object = "",
    is_repeat_category: bool = False,
) -> str:
    """Sinh nội dung nhận xét tự động dựa trên các thông số kỹ thuật đo được."""
    if p_kw is not None and p_kw < 0:
        p_kw = abs(p_kw)
    if cos_phi is not None and cos_phi < 0:
        cos_phi = abs(cos_phi)

    wave = _wave_phrase_from_char(current_char)
    name_mid = _format_name_mid(name)
    cat = _detect_equipment_category(name, kind=raw_kind or kind)
    if "load/unload" in wave.lower() and cat not in _COMPRESSOR_CATS:
        wave = _WAVE_TWO_LEVEL
    is_servo = (cat == "servo_sewing") or (_norm_kind(kind) in ("servo", "4servo"))

    a = _assess_power_quality(
        name=name, kind=kind, raw_kind=raw_kind,
        u_min=u_min, u_max=u_max, nominal_voltage=nominal_voltage,
        delta_u=delta_u, delta_i=delta_i, p_kw=p_kw, cos_phi=cos_phi,
        thd_max=thd_max, tdd_max=tdd_max, pdm=pdm_kva,
    )
    vref = a.vref
    du_lo, du_hi = a.du_lo, a.du_hi
    tdd_lim = a.tdd_lim
    quality = a.quality
    is_mba = a.is_mba

    # ── Định dạng helper ─────────────────────────────────────────────────
    def _pct(v: float | None, d: int = 2) -> str:
        return "—" if v is None else f"{v:.{d}f}".replace(".", ",")

    def _pick_tpl(choices: list[str], suffix: str = "", variant: str = "") -> str:
        return _get_random_choice(
            choices, seed_text=name, suffix=suffix, extra_seed=extra_seed, variant=variant
        )

    def _volt(v: float | None, d: int = 1) -> str:
        return "—" if v is None else f"{v:.{d}f}".replace(".", ",")

    # ── Câu Hệ số công suất ───────────────────────────────────────────────
    pf_txt = _pf_phrase(cos_phi, kind=kind)

    # ── Câu Độ lệch pha ΔU / ΔI (Mẫu 1) ─────────────────────────────────
    du_num, di_num = a.delta_u, a.delta_i
    du_pass = du_num is not None and not a.bad("delta_u")
    di_pass = di_num is not None and not a.bad("delta_i")
    du_s, di_s = _pct(du_num), _pct(di_num)
    du_op = _cmp_op(du_num, 5.0) if du_num is not None else _LT
    di_op = _cmp_op(di_num, _DI_LIMIT_PCT) if di_num is not None else _LT

    _unb_both_ok_vals = f"ΔU = {du_s}% {du_op} 5,0% {_AMP} ΔI = {di_s}% {di_op} 10,0%"
    _unb_both_ok_templates = remark_templates.get_unb_both_ok_templates(_unb_both_ok_vals)

    if du_num is None and di_num is None:
        unbalance_sent = ""
    elif du_num is None:
        unbalance_sent = (
            f"Độ lệch pha dòng điện ở mức {'thấp' if di_pass else 'cao'} "
            f"(ΔI = {di_s}% {di_op if di_pass else _GT} 10,0%)."
        )
    elif di_num is None:
        unbalance_sent = (
            f"Độ lệch pha điện áp ở mức {'thấp' if du_pass else 'cao'} "
            f"(ΔU = {du_s}% {du_op if du_pass else _GT} 5,0%)."
        )
    elif du_pass and di_pass:
        unbalance_sent = _pick_tpl(_unb_both_ok_templates, "unb_ok")
    elif du_pass and not di_pass:
        unbalance_sent = (
            f"Độ lệch pha điện áp ở mức thấp (ΔU = {du_s}% {du_op} 5,0%); "
            f"tuy nhiên, độ lệch pha dòng điện vượt mức cho phép (ΔI = {di_s}% {_GT} 10,0%)."
        )
    elif not du_pass and di_pass:
        unbalance_sent = (
            f"Độ lệch pha dòng điện ở mức thấp (ΔI = {di_s}% {di_op} 10,0%); "
            f"tuy nhiên, độ lệch pha điện áp vượt mức cho phép (ΔU = {du_s}% {_GT} 5,0%)."
        )
    else:
        unbalance_sent = (
            f"Độ lệch pha điện áp và dòng điện đều vượt mức cho phép "
            f"(ΔU = {du_s}% {_GT} 5,0% {_AMP} ΔI = {di_s}% {_GT} 10,0%)."
        )

    # ── Câu Sóng hài THD / TDD (Mẫu 2) — thiếu số liệu thì không nêu ─────
    lim_s = _pct(tdd_lim, 1)
    th_s = _pct(a.thd)
    td_s = _pct(a.tdd)

    thd_ok = a.thd is not None and not a.bad("thd")
    tdd_ok = a.tdd is not None and not a.bad("tdd")
    th_op = _cmp_op(a.thd, _THDV_LIMIT_PCT) if a.thd is not None else _LT
    td_op = _cmp_op(a.tdd, tdd_lim) if a.tdd is not None else _LT

    _harm_ok_vals = f"THDmax = {th_s}% {th_op} 8,0% {_AMP} TDDmax = {td_s}% {td_op} {lim_s}%"
    _harm_both_ok_templates = remark_templates.get_harm_both_ok_templates(_harm_ok_vals)

    if a.thd is None and a.tdd is None:
        harm_sent = ""
    elif a.thd is None:
        if tdd_ok:
            harm_sent = f"Tổng biến dạng sóng hài dòng điện ở mức cho phép (TDDmax = {td_s}% {td_op} {lim_s}%)."
        else:
            harm_sent = f"Tổng biến dạng sóng hài dòng điện vượt mức cho phép (TDDmax = {td_s}% {_GT} {lim_s}%)."
    elif a.tdd is None:
        if thd_ok:
            harm_sent = f"Tổng biến dạng sóng hài điện áp ở mức cho phép (THDmax = {th_s}% {th_op} 8,0%)."
        else:
            harm_sent = f"Tổng biến dạng sóng hài điện áp vượt mức cho phép (THDmax = {th_s}% {_GT} 8,0%)."
    elif thd_ok and tdd_ok:
        harm_sent = _pick_tpl(_harm_both_ok_templates, "harm_ok")
    elif thd_ok and not tdd_ok:
        harm_sent = (
            f"Tổng biến dạng sóng hài điện áp ở mức cho phép (THDmax = {th_s}% {th_op} 8,0%); "
            f"tuy nhiên, tổng biến dạng sóng hài dòng điện vượt mức cho phép "
            f"(TDDmax = {td_s}% {_GT} {lim_s}%)."
        )
    elif not thd_ok and tdd_ok:
        harm_sent = (
            f"Tổng biến dạng sóng hài dòng điện ở mức cho phép (TDDmax = {td_s}% {td_op} {lim_s}%); "
            f"tuy nhiên, tổng biến dạng sóng hài điện áp vượt mức cho phép "
            f"(THDmax = {th_s}% {_GT} 8,0%)."
        )
    else:
        harm_sent = (
            f"Tổng biến dạng sóng hài điện áp và tổng biến dạng sóng hài dòng điện "
            f"đều vượt mức cho phép (THDmax = {th_s}% {_GT} 8,0% {_AMP} TDDmax = {td_s}% {_GT} {lim_s}%)."
        )

    # ── Gộp câu nếu có nhiều thông số vượt mức ───────────────────────────
    params_info = []
    if du_num is not None:
        params_info.append({"name": "độ lệch pha điện áp", "val": f"ΔU = {du_s}%", "is_bad": not du_pass, "op": _GT if not du_pass else du_op, "lim": "5,0%"})
    if di_num is not None:
        params_info.append({"name": "độ lệch pha dòng điện", "val": f"ΔI = {di_s}%", "is_bad": not di_pass, "op": _GT if not di_pass else di_op, "lim": "10,0%"})
    if a.thd is not None:
        params_info.append({"name": "tổng biến dạng sóng hài điện áp", "val": f"THDmax = {th_s}%", "is_bad": not thd_ok, "op": _GT if not thd_ok else th_op, "lim": "8,0%"})
    if a.tdd is not None:
        params_info.append({"name": "tổng biến dạng sóng hài dòng điện", "val": f"TDDmax = {td_s}%", "is_bad": not tdd_ok, "op": _GT if not tdd_ok else td_op, "lim": f"{lim_s}%"})

    bad_params = [p for p in params_info if p["is_bad"]]
    good_params = [p for p in params_info if not p["is_bad"]]

    if len(bad_params) > 1:
        def _join_vals(items: list[dict]) -> str:
            return "; ".join(f"{item['val']} {item['op']} {item['lim']}" for item in items)

        if len(good_params) > 0:
            good_names = _join_vi([p["name"] for p in good_params])
            good_names = good_names[0].upper() + good_names[1:]
            good_vals = _join_vals(good_params)
            bad_names = _join_vi([p["name"] for p in bad_params])
            bad_vals = _join_vals(bad_params)

            combined_sent = f"{good_names} ở mức cho phép ({good_vals}); tuy nhiên, {bad_names} vượt mức cho phép ({bad_vals})."
        else:
            bad_names = _join_vi([p["name"] for p in bad_params])
            bad_names = bad_names[0].upper() + bad_names[1:]
            bad_vals = _join_vals(bad_params)
            combined_sent = f"{bad_names} đều vượt mức cho phép ({bad_vals})."

        unbalance_sent = combined_sent
        harm_sent = ""

    # ── Câu nguyên nhân theo nhóm phụ tải đặc thù (chỉ khi thực sự vượt ngưỡng) ──
    tdd_bad = a.bad("tdd")
    di_bad = a.bad("delta_i")
    cause_sent = ""

    if is_repeat_category:
        cause_sent = ""
    elif is_mba:
        if di_bad:
            _causes = remark_templates.get_cause_mba_unb_templates(di_s)
            cause_sent = _pick_tpl(_causes, "cause_mba_unb")
    elif cat == "vfd_inverter":
        if tdd_bad:
            _causes = remark_templates.get_cause_vfd_templates(td_s, lim_s)
            cause_sent = _pick_tpl(_causes, "cause_vfd")
        elif di_bad:
            cause_sent = f"Độ lệch pha dòng điện ở mức cao (ΔI = {di_s}% > 10,0%) có thể do sự phân bổ tải không đồng đều giữa các pha nguồn cấp."

    elif cat == "vsd_compressor":
        if tdd_bad:
            _causes = remark_templates.get_cause_vsd_templates(td_s, lim_s)
            cause_sent = _pick_tpl(_causes, "cause_vsd")

    elif cat == "servo_sewing":
        if di_bad and tdd_bad:
            _causes = remark_templates.get_cause_servo_both_templates(di_s, td_s, lim_s)
            cause_sent = _pick_tpl(_causes, "cause_servo_both")
        elif di_bad:
            _causes = remark_templates.get_cause_servo_unb_templates(di_s)
            cause_sent = _pick_tpl(_causes, "cause_servo_unb")
        elif tdd_bad:
            _causes = remark_templates.get_cause_servo_harm_templates(td_s, lim_s)
            cause_sent = _pick_tpl(_causes, "cause_servo_harm")

    elif cat == "lighting":
        if tdd_bad and di_bad:
            _causes = remark_templates.get_cause_lighting_both_templates(di_s, td_s, lim_s)
            cause_sent = _pick_tpl(_causes, "cause_lighting_both")
        elif tdd_bad:
            _causes = remark_templates.get_cause_lighting_harm_templates(td_s, lim_s)
            cause_sent = _pick_tpl(_causes, "cause_lighting_harm")
        elif di_bad:
            _causes = remark_templates.get_cause_lighting_unb_templates(di_s)
            cause_sent = _pick_tpl(_causes, "cause_lighting_unb")

    elif cat == "chiller_hvac":
        if tdd_bad:
            _causes = remark_templates.get_cause_chiller_templates(td_s, lim_s)
            cause_sent = _pick_tpl(_causes, "cause_chiller")
        elif di_bad:
            cause_sent = f"Độ lệch pha dòng điện ở mức cao (ΔI = {di_s}% > 10,0%) có thể do sự phân bổ tải không đồng đều giữa các cụm máy nén Chiller và quạt AHU."

    elif cat == "ups_datacenter":
        if tdd_bad:
            _causes = remark_templates.get_cause_ups_templates(td_s, lim_s)
            cause_sent = _pick_tpl(_causes, "cause_ups")
        elif di_bad:
            cause_sent = f"Độ lệch pha dòng điện ở mức cao (ΔI = {di_s}% > 10,0%) có thể xuất phát từ việc đấu nối phụ tải 1 pha của phòng máy chủ chưa thật sự cân đối."

    elif cat == "solar_inverter":
        if tdd_bad:
            _causes = remark_templates.get_cause_solar_templates(td_s, lim_s)
            cause_sent = _pick_tpl(_causes, "cause_solar")

    elif cat == "welding_furnace":
        if di_bad and tdd_bad:
            _causes = remark_templates.get_cause_welding_both_templates(di_s, td_s, lim_s)
            cause_sent = _pick_tpl(_causes, "cause_welding_both")
        elif di_bad:
            _causes = remark_templates.get_cause_welding_unb_templates(di_s)
            cause_sent = _pick_tpl(_causes, "cause_welding_unb")
        elif tdd_bad:
            _causes = remark_templates.get_cause_welding_harm_templates(td_s, lim_s)
            cause_sent = _pick_tpl(_causes, "cause_welding_harm")

    else:
        if tdd_bad:
            _causes = remark_templates.get_cause_gen_harm_templates()
            cause_sent = _pick_tpl(_causes, "cause_gen_harm")
        elif di_bad:
            cause_sent = "Nguyên nhân hình thành độ lệch pha cao có thể do sự phân bổ pha cũng như sự hoạt động không đồng đều của các thiết bị điện."

    # ── MBA: format mới ──────────────────────────────────────────────────────
    if kind == "mba":
        mba_parts: list[str] = []

        # Biểu đồ dòng điện
        _wave_mba_map = remark_templates.get_wave_mba_map(wave)
        _wave_key_mba = wave.strip().lower()
        if _wave_key_mba in _wave_mba_map:
            mba_wave_sent = _pick_tpl(
                _wave_mba_map[_wave_key_mba], "wave_mba", variant=_wave_mba_map[_wave_key_mba][0]
            )
        else:
            mba_wave_sent = f"Biểu đồ dòng điện tiêu thụ tại máy biến áp {wave} trong thời gian đo kiểm."
        mba_parts.append(mba_wave_sent)

        # Chất lượng điện + ΔU/ΔI + cosφ (chỉ nêu chỉ số có số liệu)
        du_level = ("thấp" if du_pass else "cao") if du_num is not None else None
        di_level = ("thấp" if di_pass else "cao") if di_num is not None else None

        if du_level is not None and di_level is not None:
            if du_level == di_level:
                unbalance_part = f"độ lệch pha điện áp và dòng điện đều ở mức {du_level}"
            else:
                unbalance_part = (
                    f"độ lệch pha điện áp ở mức {du_level}, độ lệch pha dòng điện ở mức {di_level}"
                )
        elif du_level is not None:
            unbalance_part = f"độ lệch pha điện áp ở mức {du_level}"
        elif di_level is not None:
            unbalance_part = f"độ lệch pha dòng điện ở mức {di_level}"
        else:
            unbalance_part = ""

        mba_openings = remark_templates.get_mba_openings(name_mid, quality)
        chosen_mba_opening = _pick_tpl(mba_openings, "opening_mba")

        abs_pf = abs(cos_phi) if cos_phi is not None else 0.0
        head_bits = [chosen_mba_opening]
        if unbalance_part:
            head_bits.append(unbalance_part)
        if abs_pf >= 0.9:
            _pf_mba_tpl = remark_templates.get_pf_mba_templates(pf_txt, abs_pf)
            head_bits.append(_pick_tpl(_pf_mba_tpl, "pf_mba"))
        quality_sent = ", ".join(head_bits) + "."
        mba_parts.append(quality_sent)

        if a.bad("du_dev"):
            _mba_vbad = remark_templates.get_mba_volt_bad_templates(_pct(du_lo), _pct(du_hi))
            mba_parts.append(_pick_tpl(_mba_vbad, "volt_mba_bad"))

        if cause_sent:
            mba_parts.append(cause_sent)

        _mba_closing = remark_templates.get_mba_closing_templates()
        mba_parts.append(_pick_tpl(_mba_closing, "closing_mba"))

        return " ".join(mba_parts)

    # ── Device ────────────────────────────────────────────────────────────
    umin_s, umax_s = _volt(u_min), _volt(u_max)
    dlo_s, dhi_s = _pct(du_lo), _pct(du_hi)
    if du_lo is not None and du_hi is not None:
        both_in = not a.bad("du_dev")
        _vdict_ok = remark_templates.get_volt_verdict_ok_templates()
        _vdict_bad = remark_templates.get_volt_verdict_bad_templates()
        verdict = _pick_tpl(
            _vdict_ok if both_in else _vdict_bad, "volt_verdict", variant="ok" if both_in else "bad"
        )
        _volt_tpl = remark_templates.get_volt_templates(umin_s, umax_s, dlo_s, dhi_s, verdict)
        volt_sent = _pick_tpl(_volt_tpl, "volt_sent")
    elif u_min is not None and u_max is not None:
        volt_sent = f"Điện áp dao động từ {umin_s} đến {umax_s} V."
    else:
        volt_sent = ""

    volt_cause_sent = ""
    if (du_lo is not None and du_hi is not None and a.bad("du_dev")
            and du_lo >= -_V_DEV_WARN_PCT and du_hi <= _V_DEV_WARN_PCT):
        _lo_bad, _hi_bad = du_lo < -_V_DEV_LIMIT_PCT, du_hi > _V_DEV_LIMIT_PCT
        if _lo_bad and _hi_bad:
            _vc, _vc_key = remark_templates.get_volt_cause_both_templates(), "both"
        elif _lo_bad:
            _vc, _vc_key = remark_templates.get_volt_cause_low_templates(), "low"
        else:
            _vc, _vc_key = remark_templates.get_volt_cause_high_templates(), "high"
        volt_cause_sent = _pick_tpl(_vc, "volt_cause", variant=_vc_key)

    openings = remark_templates.get_device_openings(name_mid, quality)
    chosen_opening = _pick_tpl(openings, "opening_dev")

    abs_pf = abs(cos_phi) if cos_phi is not None else 0.0
    pf_sent = ""
    # Chỉ sinh nhận xét hệ số công suất khi cosφ đạt chuẩn (>= 0.8), loại bỏ hoàn toàn nhận xét về cosφ thấp
    if cos_phi is not None and abs_pf >= 0.8:
        _pf_dev_tpl = remark_templates.get_pf_dev_templates(pf_txt, abs_pf)
        if _pf_dev_tpl:
            pf_sent = _pick_tpl(_pf_dev_tpl, "pf_dev")

    if is_repeat_category:
        wave_sent = f"Biểu đồ dòng điện tiêu thụ cấp cho {name_mid} {wave} trong thời gian đo kiểm."
    else:
        _wave_dev_candidates = remark_templates.get_wave_dev_by_category(cat, wave)
        if du_lo is not None and du_lo < -_V_DEV_LIMIT_PCT:
            _wave_dev_candidates = [s for s in _wave_dev_candidates if "sụt áp" not in s] or _wave_dev_candidates
        wave_sent = _pick_tpl(
            _wave_dev_candidates,
            f"wave_{cat}",
            variant=_wave_dev_candidates[0] if _wave_dev_candidates else "",
        )

    parts: list[str] = []
    parts.append(chosen_opening)
    parts.append(wave_sent)
    if pf_sent:
        parts.append(pf_sent)

    if volt_sent:
        parts.append(volt_sent)
    if volt_cause_sent:
        parts.append(volt_cause_sent)
    if unbalance_sent:
        parts.append(unbalance_sent)
    if harm_sent:
        parts.append(harm_sent)
    if cause_sent:
        parts.append(cause_sent)

    res_str = " ".join(parts)

    intros_to_check = [
        "Tại thời điểm khảo sát,",
        "Kết quả đo kiểm cho thấy",
        "Kết quả đo kiểm ghi nhận",
        "Dữ liệu đo kiểm cho thấy",
        "Theo số liệu đo kiểm,",
    ]
    for intro in intros_to_check:
        if res_str.count(intro) > 1:
            first_idx = res_str.find(intro)
            head = res_str[:first_idx + len(intro)]
            tail = res_str[first_idx + len(intro):]

            parts_split = tail.split(intro)
            cleaned_parts = [parts_split[0]]
            for p in parts_split[1:]:
                p_str = p.lstrip()
                if p_str and p_str[0].islower():
                    p_str = p_str[0].upper() + p_str[1:]
                cleaned_parts.append(p_str)
            res_str = head + "".join(cleaned_parts)

    return res_str




def _estimate_current_char_from_df(df, name: str = "", kind: str = "") -> str | None:
    """Tự động phân loại đặc tính dòng điện (current_char) từ chuỗi dữ liệu INPS & loại thiết bị.

    Phân tích chuỗi dòng điện đo được từ các cột AVG_A1[A], AVG_A2[A], AVG_A3[A]
    kết hợp với từ khóa tên/loại thiết bị để đưa ra đặc tính dòng điện chính xác nhất.

    Trước khi thống kê, đoạn khởi động/dừng ở hai đầu chuỗi được cắt bỏ
    (:func:`modules.kew.current_trend.trim_transients`). Chế độ hai mức chỉ được nhận khi
    có ít nhất ``LU_MIN_TRANSITIONS`` lần chuyển mức; máy nén trả ``load/unload``,
    thiết bị khác trả ``_WAVE_TWO_LEVEL``.
    """
    import pandas as pd
    import numpy as np
    import unicodedata
    from modules.kew.current_trend import (
        LU_MIN_TRANSITIONS,
        count_level_transitions,
        trim_transients,
    )

    nm = unicodedata.normalize("NFKC", str(name)).lower()
    k = (kind or "").lower()

    if df is None or df.empty:
        # Nếu không có dữ liệu INPS, dựa trên loại thiết bị thủ công (nếu có)
        if any(x in k for x in ("vsd", "vfd", "biến tần", "bien tan", "inverter")):
            return "biến đổi mượt mà theo tần số"
        if any(x in k for x in ("máy nén", "may nen", "compressor")):
            return "load/unload"
        if any(x in k for x in ("mba", "biến áp", "bien ap", "transformer")):
            return "tương đối ổn định"
        if any(x in k for x in ("cs", "lighting", "chiếu sáng", "chieu sang")):
            return "ổn định"
        return "tương đối ổn định"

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
    mean_val = float(mean_currents.mean())
    
    if mean_val < 0.1:  # Dòng cực nhỏ
        return "ổn định"

    mean_currents = pd.Series(trim_transients(mean_currents.to_numpy(dtype=float)))
    mean_val = float(mean_currents.mean())

    std_val = float(mean_currents.std())
    cv = std_val / mean_val if mean_val > 0 else 0.0

    p10 = float(mean_currents.quantile(0.10))
    p90 = float(mean_currents.quantile(0.90))
    p95 = float(mean_currents.quantile(0.95))
    max_val = float(mean_currents.max())

    # 1. Nhận diện Biến tần / VSD / VFD điều tốc (chỉ từ mục type)
    is_vfd_type = any(x in k for x in ("vsd", "vfd", "biến tần", "bien tan", "inverter", "điều tốc"))
    if is_vfd_type and cv >= 0.04:
        return "biến đổi mượt mà theo tần số"

    # 2. Nhận diện Load/Unload (Máy nén khí từ type hoặc từ chuỗi số liệu 2 mức rõ rệt)
    mid_low = p10 + (p90 - p10) * 0.35
    mid_high = p10 + (p90 - p10) * 0.65
    in_middle = mean_currents[(mean_currents > mid_low) & (mean_currents < mid_high)].count()
    total = len(mean_currents)
    mid_ratio = in_middle / total if total > 0 else 0.0

    is_compressor = any(x in k for x in ("máy nén", "may nen", "compressor", "load/unload"))
    if (
        (is_compressor or mid_ratio < 0.12)
        and p90 > 0
        and (p10 / p90) < 0.70
        and count_level_transitions(mean_currents.to_numpy()) >= LU_MIN_TRANSITIONS
    ):
        return "load/unload" if is_compressor else _WAVE_TWO_LEVEL

    # 3. Phụ tải có đỉnh nhọn / xung ngắt đột biến có tính chu kỳ
    if max_val > p95 * 1.35 and (max_val - mean_val) / mean_val > 0.40:
        return "cao đột biến và có tính chu kỳ"

    # 4. Phân loại theo hệ số biến thiên (CV) và đặc tính sóng
    diffs = np.abs(np.diff(mean_currents.values))
    mean_diff = float(np.mean(diffs)) if len(diffs) > 0 else 0.0
    step_ratio = mean_diff / std_val if std_val > 0 else 0.0

    if cv <= 0.02:
        return "ổn định"
    elif cv <= 0.05:
        return "tương đối ổn định"
    elif cv <= 0.08:
        return "biên độ nhỏ"
    elif cv <= 0.12:
        if step_ratio < 0.35:
            return "ổn định nhưng có sự biến đổi trong quá trình đo"
        return "biến đổi nhẹ"
    elif cv <= 0.18:
        if step_ratio < 0.35:
            return "biến đổi theo ca sản xuất"
        return "dao động nhẹ"
    else:
        # cv > 0.18: biến động lớn
        if step_ratio < 0.40:
            return "biến đổi liên tục theo tải"
        elif step_ratio > 0.75:
            return "dao động liên tục với biên độ lớn"
        else:
            return "biến đổi liên tục"

def _resolve_remarks_field(
    *,
    kind: SectionKind,
    folder: Path,
    name: str,
    user_remarks: str,
    nominal_voltage: float | None,
    excel_params: dict | None = None,
    raw_kind: str | None = None,
    is_repeat_category: bool = False,
    warnings: list[str] | None = None,
) -> str:
    """Quyết định nội dung nhận xét dựa trên dữ liệu Excel hiện trường hoặc tự động."""
    raw = (user_remarks or "").strip()

    params = excel_params or {}
    current_char = params.get("current_char")
    
    # Tự động nhận diện current_char từ file INPS (hoặc tên/loại thiết bị) nếu chưa có
    if not current_char:
        from modules.kew.analyse_kew import find_file
        inps_path = find_file(str(folder), "INPS")
        df = None
        if inps_path and os.path.isfile(inps_path):
            try:
                from modules.kew.analyse_kew import parse_inps
                _, df = parse_inps(inps_path)
            except Exception as e:
                print(f"[WARN] Lỗi đọc file INPS cho {name}: {e}")

        estimated = _estimate_current_char_from_df(df, name=name, kind=raw_kind or _norm_kind(kind))
        if estimated:
            current_char = estimated

    u_min = _parse_float_field(params.get("u_min"))
    u_max = _parse_float_field(params.get("u_max"))
    i_max = _parse_float_field(params.get("i_max"))
    delta_u = _parse_float_field(params.get("delta_u"))
    delta_i = _parse_float_field(params.get("delta_i"))
    p_kw = _parse_float_field(params.get("p"))
    cos_phi = _parse_pf_field(params.get("cos_phi"))
    thd_max = _parse_float_field(params.get("thd"))
    tdd_max_v = _parse_float_field(params.get("tdd"))
    pdm_kva = _parse_float_field(params.get("pdm"))

    # Trích xuất u_min, u_max từ file INPS nếu params chưa có
    if (u_min is None or u_max is None) and folder:
        from modules.kew.analyse_kew import find_file
        inps_p = find_file(str(folder), "INPS")
        if inps_p and os.path.isfile(inps_p):
            try:
                stats = _parse_inps(inps_p)
                u12 = _pick(stats, "AVG_VL1[V]", "AVG_V12[V]")
                if not u12:
                    v1 = _pick(stats, "AVG_V1[V]")
                    u12 = _scale(v1, 3**0.5)
                if u_min is None and u12.get("min") is not None:
                    u_min = u12.get("min")
                if u_max is None and u12.get("max") is not None:
                    u_max = u12.get("max")
            except Exception:
                pass

    if nominal_voltage is None and params:
        for k in (
            "nominal_voltage", "u_norm", "unorm", "udm", "u_dm",
            "uđm", "u_đm", "vref", "u_ref",
            "dien ap danh dinh", "điện áp danh định",
            "dien ap dinh muc", "điện áp định mức",
        ):
            raw_nom = params.get(k)
            parsed_nom = _parse_float_field(raw_nom)
            if parsed_nom is not None and parsed_nom > 0:
                nominal_voltage = parsed_nom
                break

    if nominal_voltage is None:
        if kind == "mba":
            nominal_voltage = _MBA_NOMINAL_VOLTAGE_V
        else:
            nominal_voltage = _infer_nominal_voltage(u_min, u_max, default=None)

    if warnings is not None:
        _w = _voltage_deviation_warning(name, u_min, u_max, nominal_voltage)
        if _w is not None:
            warnings.append(_w)
        warnings.extend(_implausible_value_warnings(
            name, thd=thd_max, tdd=tdd_max_v, delta_u=delta_u, delta_i=delta_i, cos_phi=cos_phi,
        ))

    has_data = any(v is not None for v in [
        current_char, u_min, u_max, delta_u, delta_i, cos_phi, thd_max, tdd_max_v
    ])
    if not has_data:
        return raw

    folder_seed = folder.name if folder else ""
    stt_seed = str(params.get("stt") or "")
    extra_seed = f"{folder_seed}_{stt_seed}".strip("_")

    auto = _compose_remarks_from_excel_fields(
        name=name,
        kind=kind,
        current_char=current_char,
        u_min=u_min,
        u_max=u_max,
        i_max=i_max,
        delta_u=delta_u,
        delta_i=delta_i,
        p_kw=p_kw,
        cos_phi=cos_phi,
        thd_max=thd_max,
        tdd_max=tdd_max_v,
        pdm_kva=pdm_kva,
        nominal_voltage=nominal_voltage,
        raw_kind=raw_kind,
        extra_seed=extra_seed,
        is_repeat_category=is_repeat_category,
    )
    return _merge_auto_and_excel_notes(auto, raw)



# ════════════════════════════════════════════════════════════════════
#                       Image discovery helpers
# ════════════════════════════════════════════════════════════════════

def _sort_bmp_entries(entries: list[tuple[int, Path]]) -> list[tuple[int, Path]]:
    """Sắp xếp ảnh theo dải vòng 000-999 nếu thư mục chứa đoạn qua mốc 999."""
    if len(entries) <= 1:
        return sorted(entries, key=lambda x: x[0])

    sorted_entries = sorted(entries, key=lambda x: x[0])
    if len({n for n, _ in sorted_entries}) >= _IMG_MOD:
        return sorted_entries

    max_gap = -1
    start_idx = 0
    count = len(sorted_entries)
    for i, (cur, _) in enumerate(sorted_entries):
        nxt = sorted_entries[(i + 1) % count][0]
        gap = (nxt - cur) % _IMG_MOD
        if gap > max_gap:
            max_gap = gap
            start_idx = (i + 1) % count
    return sorted_entries[start_idx:] + sorted_entries[:start_idx]


def list_bmp_in_folder(folder: str | Path) -> list[Path]:
    """Tìm kiếm và sắp xếp các file ảnh PS-SDxxx.BMP trong thư mục.

    Args:
        folder: Thư mục cần quét ảnh.

    Returns:
        list[Path]: Danh sách file BMP theo thứ tự dải ảnh, có hỗ trợ vòng 999→000.
    """
    p = Path(folder)
    if not p.is_dir():
        return []
    bmps: list[tuple[int, Path]] = []
    for f in p.iterdir():
        if not f.is_file():
            continue
        m = _BMP_RE.match(f.name)
        if m:
            bmps.append((int(m.group(1)), f))
    bmps = _sort_bmp_entries(bmps)
    # Fallback: mọi file .bmp nếu không theo định dạng đặt tên chuẩn
    if not bmps:
        extra: list[tuple[int, Path]] = []
        for i, f in enumerate(sorted(p.glob("*.BMP")) + sorted(p.glob("*.bmp"))):
            if not f.is_file():
                continue
            extra.append((i, f))
        bmps = extra
    return [pp for _, pp in bmps]

def _overview_candidate_key(p: Path) -> tuple[int, int, int, str]:
    ext = p.suffix.lower()
    ext_rank = 0 if ext == ".png" else (1 if ext in {".jpg", ".jpeg"} else 2)
    stem = p.stem.strip().lower()
    if stem == "a":
        name_rank = 0
        copy_num = 0
    else:
        name_rank = 1
        nums = re.findall(r"\d+", stem)
        copy_num = int(nums[0]) if nums else 999
    return (ext_rank, name_rank, copy_num, p.name.lower())

def find_overview_png(folder: str | Path) -> Path | None:
    """Tìm file ảnh tổng quan trong thư mục thiết bị.

    Hỗ trợ các biến thể tên thông dụng:
    - ``a.png`` (ưu tiên số 1)
    - ``a(2).png``, ``a (2).png``, ``a(1).png``, ``a (1).png``...
    - ``a_2.png``, ``a-2.png``, ``a - Copy.png``...
    - Các file ảnh định dạng ``.jpg``, ``.jpeg`` tương ứng.

    Args:
        folder: Thư mục cần tìm kiếm.

    Returns:
        Path | None: Đường dẫn file ảnh nếu tìm thấy, ngược lại là None.
    """
    p = Path(folder)
    if not p.is_dir():
        return None
    candidates: list[Path] = []
    for f in p.iterdir():
        if not f.is_file():
            continue
        if f.suffix.lower() in _OVERVIEW_EXTENSIONS and _OVERVIEW_STEM_RE.match(f.stem.strip()):
            candidates.append(f)
    if candidates:
        return min(candidates, key=_overview_candidate_key)
    return None

def _require_overview_png_and_bmps(
    folder: str | Path,
    *,
    name: str | None = None,
    warnings: list[str] | None = None,
) -> tuple[Path, list[Path]]:
    """Trả về ``(ảnh_tổng_quan, danh_sách_PS-SD_BMP)`` hoặc ném lỗi nếu thiếu.

    Ảnh tổng quan có sẵn được dùng nguyên. Nếu không có thì tự vẽ ``a.png`` từ
    INPSxxxx.KEW; không vẽ được thì dùng ảnh TEMPLATE và ghi cảnh báo vào ``warnings``.
    """
    p = Path(folder)
    overview = find_overview_png(p)
    bmps = list_bmp_in_folder(p)
    if not bmps:
        raise FileNotFoundError(f"Không tìm thấy PS-SDxxx.BMP trong {p!s}.")
    if overview is not None:
        return overview, bmps

    from modules.kew.analyse_kew import find_file  # type: ignore
    from modules.report.overview_chart import OverviewChartError, render_overview_chart

    try:
        inps_path = find_file(str(p), "INPS")
        if inps_path is None:
            reason = "không có file INPS"
        else:
            return render_overview_chart(inps_path, p / "a.png"), bmps
    except OverviewChartError as e:
        reason = str(e)
    except Exception as e:  # một thiết bị lỗi không được làm hỏng cả báo cáo
        reason = f"lỗi vẽ đồ thị {type(e).__name__}"

    fallback = _REPO_ROOT / "static" / "word-template" / "a.png"
    if not fallback.is_file():
        raise FileNotFoundError(
            f"Thiếu file a.png hoặc a(2).png (ảnh tổng quan) trong {p!s}. "
            "Vui lòng đặt a.png hoặc a(2).png trong thư mục thiết bị."
        )
    if warnings is not None:
        warnings.append(
            f"«{name or p.name}»: không tự vẽ được đồ thị dòng điện ({reason}), "
            "dùng ảnh TEMPLATE thay cho a.png."
        )
    return fallback, bmps

def _take(lst: list[Path], idx: int, fallback: Path | None) -> Path | None:
    return lst[idx] if 0 <= idx < len(lst) else fallback

def auto_pick_mba_images(
    folder: str | Path,
    *,
    name: str | None = None,
    warnings: list[str] | None = None,
) -> dict[str, str]:
    """Tự động chọn bộ ảnh phù hợp cho template báo cáo MBA.

    Ảnh:
    - 'a.png' hoặc 'a(2).png' (hoặc 'a (2).png') cho ảnh tổng quan (imga); không bắt buộc,
      thiếu thì tự vẽ từ INPSxxxx.KEW.
    - Các file 'PS-SDxxx.BMP' (bắt buộc) cho ảnh thông số (img1, img2, img4, img6).

    Args:
        folder: Thư mục chứa ảnh của máy biến áp.
        name: Tên thiết bị dùng trong cảnh báo (mặc định là tên thư mục).
        warnings: Danh sách nhận cảnh báo khi phải dùng ảnh TEMPLATE.

    Returns:
        dict: Mapping các khóa template ảnh với đường dẫn file thực tế.
    """
    overview, bmps = _require_overview_png_and_bmps(folder, name=name, warnings=warnings)
    fb = bmps[0]
    imga = str(overview)
    return {
        "imga": imga,
        "img1": str(_take(bmps, 0, fb)),
        "img2": str(_take(bmps, 1, fb)),
        "img4": str(_take(bmps, 2, fb)),
        "img6": str(_take(bmps, 3, fb)),
    }

def auto_pick_device_images(
    folder: str | Path,
    *,
    name: str | None = None,
    warnings: list[str] | None = None,
) -> dict[str, str]:
    """Chọn ảnh cho template device (``imga`` + ``img1``…``img6``).

    * ``imga``: file ảnh tổng quan (``a.png``, ``a(2).png``, ``a (2).png``...) trong thư mục;
      thiếu thì tự vẽ từ INPSxxxx.KEW (``name``/``warnings`` dùng cho cảnh báo TEMPLATE).
    * ``img1``…``img6``: ``PS-SDxxx.BMP`` theo thứ tự dải ảnh, hỗ trợ vòng 999→000.
    """
    overview, bmps = _require_overview_png_and_bmps(folder, name=name, warnings=warnings)
    fb = bmps[0]
    imga = str(overview)
    return {
        "imga": imga,
        **{f"img{i}": str(_take(bmps, i - 1, fb)) for i in range(1, 7)},
    }

# ════════════════════════════════════════════════════════════════════
#                  Kwargs builders từ thư mục thiết bị
# ════════════════════════════════════════════════════════════════════

def mba_kwargs_from_inps(
    inps_path: str | Path | None,
    *,
    name: str,
    imga: str,
    img1: str,
    img2: str,
    img4: str,
    img6: str,
    cap_fig_mba: str | None = None,
    remarks_mba: str = "",
    cap_tab_mba: str | None = None,
    excel_params: dict | None = None,
) -> dict:
    """Đọc dữ liệu từ file INPSxxxx.KEW và chuẩn bị bộ tham số (kwargs) để render template MBA.

    Args:
        inps_path: Đường dẫn tới file INPSxxxx.KEW. Nếu None, các giá trị sẽ là "—".
        name: Tên máy biến áp.
        imga, img1, img2, img4, img6: Đường dẫn tới các file ảnh đo kiểm.
        cap_fig_mba: Chú thích hình (tuỳ chọn).
        remarks_mba: Nhận xét văn bản bổ sung (tuỳ chọn).
        cap_tab_mba: Chú thích bảng thông số (tuỳ chọn).

    Returns:
        dict: Context dữ liệu đầy đủ cho template MBA.
    """
    if inps_path is None:
        stats: dict[str, dict] = {}
    else:
        stats = _parse_inps(inps_path)

    # ─── Điện áp dây U12, U23, U31 (ưu tiên AVG_VLi[V]) ────────────
    u12 = _pick(stats, "AVG_VL1[V]", "AVG_V12[V]")
    u23 = _pick(stats, "AVG_VL2[V]", "AVG_V23[V]")
    u31 = _pick(stats, "AVG_VL3[V]", "AVG_V31[V]")

    # Nếu thiết bị chỉ ghi điện áp pha → quy đổi sang dây bằng √3.
    if not u12:
        v1 = _pick(stats, "AVG_V1[V]")
        v2 = _pick(stats, "AVG_V2[V]")
        v3 = _pick(stats, "AVG_V3[V]")
        k = 3 ** 0.5
        u12, u23, u31 = _scale(v1, k), _scale(v2, k), _scale(v3, k)

    vref = _MBA_NOMINAL_VOLTAGE_V
    u12eval, _, _, _ = _eval_voltage(u12.get("max"), u12.get("min"), u12.get("avg"), vref)

    # ─── Dòng điện I1, I2, I3 ─────────────────────────────────────
    i1 = _pick(stats, "AVG_A1[A]")
    i2 = _pick(stats, "AVG_A2[A]")
    i3 = _pick(stats, "AVG_A3[A]")

    # ─── Độ lệch pha điện áp / dòng (%) ───────────────────────────
    uv_unb = _pick(stats, "AVG_UV[%]", "AVG_VUNB[%]")
    ua_unb = _pick(stats, "AVG_UA[%]", "AVG_AUNB[%]")
    dueval = _eval_unbalance(uv_unb.get("max"), uv_unb.get("avg"), _V_DEV_LIMIT_PCT)

    # ─── Hệ số công suất ─────────────────────────────────────────
    pf = _pick_total(stats, "PF", "[_]") or _pick(stats, "AVG_PF[_]")
    pfeval = _eval_pf(pf.get("max"), pf.get("min"), pf.get("avg"))

    # ─── P, Q, S (đổi sang kW/kvar/kVA) ──────────────────────────
    p_total = _pick_total(stats, "P", "[W]") or _pick(stats, "AVG_P[W]")
    q_total = _pick_total(stats, "Q", "[var]") or _pick(stats, "AVG_Q[var]")
    s_total = _pick_total(stats, "S", "[VA]") or _pick(stats, "AVG_S[VA]")
    p_k = _scale(p_total, 1e-3)
    q_k = _scale(q_total, 1e-3)
    s_k = _scale(s_total, 1e-3)

    # ─── THD V & TDD I theo pha ─────────────────────────────────
    thd1 = _pick(stats, "AVG_THDVR1[%]", "AVG_VTHD1[%]")
    thd2 = _pick(stats, "AVG_THDVR2[%]", "AVG_VTHD2[%]")
    thd3 = _pick(stats, "AVG_THDVR3[%]", "AVG_VTHD3[%]")
    tdd1 = _pick(stats, "AVG_THDAR1[%]", "AVG_ATHD1[%]")
    tdd2 = _pick(stats, "AVG_THDAR2[%]", "AVG_ATHD2[%]")
    tdd3 = _pick(stats, "AVG_THDAR3[%]", "AVG_ATHD3[%]")

    thdeval = _eval_thd(
        [thd1.get("max"), thd2.get("max"), thd3.get("max")],
        [thd1.get("avg"), thd2.get("avg"), thd3.get("avg")],
        _THDV_LIMIT_PCT
    )

    # Kiểm tra xem có TDD trong excel_params hay không.
    # Nếu excel_params có cung cấp nhưng tdd không có giá trị, hoặc cả hai không có dữ liệu:
    ep = excel_params or {}
    has_excel_tdd = False
    if "tdd" in ep:
        v_tdd = ep.get("tdd")
        if v_tdd is not None:
            try:
                import pandas as _pd
                if not (isinstance(v_tdd, float) and _pd.isna(v_tdd)):
                    has_excel_tdd = True
            except Exception:
                has_excel_tdd = True

    tdd_in_inps = any(tdd1.get(k) is not None for k in ("max", "min", "avg")) or \
                  any(tdd2.get(k) is not None for k in ("max", "min", "avg")) or \
                  any(tdd3.get(k) is not None for k in ("max", "min", "avg"))

    # Nếu (có excel_params nhưng không có tdd) HOẶC (không có tdd ở cả excel và inps):
    force_no_tdd = (excel_params is not None and not has_excel_tdd) or (not has_excel_tdd and not tdd_in_inps)

    if force_no_tdd:
        tdd1 = {}
        tdd2 = {}
        tdd3 = {}
        tddeval = "Không đạt"
    else:
        tddeval = _eval_thd(
            [tdd1.get("max"), tdd2.get("max"), tdd3.get("max")],
            [tdd1.get("avg"), tdd2.get("avg"), tdd3.get("avg")],
            _TDD_LIMIT_PCT
        )

    u12max, u12min, u12avg = _tri(u12, 1)
    u23max, u23min, u23avg = _tri(u23, 1)
    u31max, u31min, u31avg = _tri(u31, 1)
    i1max, i1min, i1avg = _tri(i1, 0)
    i2max, i2min, i2avg = _tri(i2, 0)
    i3max, i3min, i3avg = _tri(i3, 0)
    dumax, dumin, duavg = _tri(uv_unb, 3)
    dimax, dimin, diavg = _tri(ua_unb, 3)
    pfmax, pfmin, pfavg = _tri(pf, 3)
    pmax, pmin, pavg = _tri(p_k, 1)
    qmax, qmin, qavg = _tri(q_k, 1)
    smax, smin, savg = _tri(s_k, 1)
    thd1max, thd1min, thd1avg = _tri(thd1, 2)
    thd2max, thd2min, thd2avg = _tri(thd2, 2)
    thd3max, thd3min, thd3avg = _tri(thd3, 2)
    tdd1max, tdd1min, tdd1avg = _tri_tdd(tdd1, 2)
    tdd2max, tdd2min, tdd2avg = _tri_tdd(tdd2, 2)
    tdd3max, tdd3min, tdd3avg = _tri_tdd(tdd3, 2)

    nm = _format_name_mid(name)
    return {
        "name": name,
        "imga": imga, "img1": img1, "img2": img2, "img4": img4, "img6": img6,
        "cap_fig_mba": cap_fig_mba if cap_fig_mba is not None else f"Kết quả đo chất lượng điện {nm}",
        "remarks_mba": remarks_mba,
        "cap_tab_mba": cap_tab_mba if cap_tab_mba is not None else f"Thông số hoạt động của {nm}",
        "u12max": u12max, "u12min": u12min, "u12avg": u12avg, "u12eval": u12eval,
        "u23max": u23max, "u23min": u23min, "u23avg": u23avg,
        "u31max": u31max, "u31min": u31min, "u31avg": u31avg,
        "i1max": i1max, "i1min": i1min, "i1avg": i1avg,
        "i2max": i2max, "i2min": i2min, "i2avg": i2avg,
        "i3max": i3max, "i3min": i3min, "i3avg": i3avg,
        "dumax": dumax, "dumin": dumin, "duavg": duavg, "dueval": dueval,
        "dimax": dimax, "dimin": dimin, "diavg": diavg,
        "pfmax": pfmax, "pfmin": pfmin, "pfavg": pfavg, "pfeval": pfeval,
        "pmax": pmax, "pmin": pmin, "pavg": pavg,
        "qmax": qmax, "qmin": qmin, "qavg": qavg,
        "smax": smax, "smin": smin, "savg": savg,
        "thd1max": thd1max, "thd1min": thd1min, "thd1avg": thd1avg, "thdeval": thdeval,
        "thd2max": thd2max, "thd2min": thd2min, "thd2avg": thd2avg,
        "thd3max": thd3max, "thd3min": thd3min, "thd3avg": thd3avg,
        "tdd1max": tdd1max, "tdd1min": tdd1min, "tdd1avg": tdd1avg, "tddeval": tddeval,
        "tdd2max": tdd2max, "tdd2min": tdd2min, "tdd2avg": tdd2avg,
        "tdd3max": tdd3max, "tdd3min": tdd3min, "tdd3avg": tdd3avg,
    }

def mba_kwargs_from_folder(
    folder: str | Path,
    *,
    name: str,
    cap_fig_mba: str | None = None,
    remarks_mba: str = "",
    cap_tab_mba: str | None = None,
    excel_params: dict | None = None,
    raw_kind: str | None = None,
    is_repeat_category: bool = False,
    warnings: list[str] | None = None,
) -> dict:
    """Tự động chọn ảnh và dữ liệu từ thư mục để dựng tham số cho template MBA."""
    folder = Path(folder)
    from modules.kew.analyse_kew import find_file  # type: ignore

    inps_path = find_file(str(folder), "INPS")
    images = auto_pick_mba_images(folder, name=name, warnings=warnings)
    kw = mba_kwargs_from_inps(
        inps_path,
        name=name,
        cap_fig_mba=cap_fig_mba,
        remarks_mba="",
        cap_tab_mba=cap_tab_mba,
        excel_params=excel_params,
        **images,
    )
    kw["remarks_mba"] = _resolve_remarks_field(
        kind="mba",
        folder=folder,
        name=name,
        user_remarks=remarks_mba,
        nominal_voltage=None,
        excel_params=excel_params,
        raw_kind=raw_kind,
        is_repeat_category=is_repeat_category,
        warnings=warnings,
    )
    return kw

def device_kwargs_from_folder(
    folder: str | Path,
    *,
    name: str,
    cap_device: str | None = None,
    remarks_device: str = "",
    nominal_voltage: float | None = None,
    excel_params: dict | None = None,
    raw_kind: str | None = None,
    is_repeat_category: bool = False,
    warnings: list[str] | None = None,
) -> dict:
    """Tự động chọn ảnh và dữ liệu từ thư mục để dựng tham số cho template thiết bị đo kiểm."""
    images = auto_pick_device_images(folder, name=name, warnings=warnings)
    nm = _format_name_mid(name)
    return {
        "name": name,
        "cap_device": cap_device if cap_device is not None else f"Kết quả đo chất lượng điện {nm}",
        "remarks_device": _resolve_remarks_field(
            kind="device",
            folder=Path(folder),
            name=name,
            user_remarks=remarks_device,
            nominal_voltage=nominal_voltage,
            excel_params=excel_params,
            raw_kind=raw_kind,
            is_repeat_category=is_repeat_category,
            warnings=warnings,
        ),
        **images,
    }


# ════════════════════════════════════════════════════════════════════
#                         Render & merge
# ════════════════════════════════════════════════════════════════════

def merge_rendered_docx(
    docx_paths: Sequence[str | Path],
    output_path: str | Path,
) -> Path:
    """Ghép nối nhiều file Word thành một file duy nhất, bảo toàn định dạng và media.

    Args:
        docx_paths: Danh sách đường dẫn các file .docx cần ghép.
        output_path: Đường dẫn lưu file kết quả.

    Returns:
        Path: Đường dẫn file kết quả sau khi ghép.
    """
    paths = [Path(p) for p in docx_paths]
    if not paths:
        raise ValueError("merge_rendered_docx: cần ít nhất một đường dẫn .docx.")
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if len(paths) == 1:
        copy2(paths[0], out)
        return out
    composer = Composer(Document(str(paths[0])))
    for p in paths[1:]:
        composer.append(Document(str(p)))
    composer.save(str(out))
    return out

def merge_mba_device_docx(
    output_path: str | Path,
    *,
    mba_template: str | Path,
    device_template: str | Path,
    device4_template: str | Path | None = None,
    totalmba_template: str | Path | None = None,
    mba_sections: list[dict] | None = None,
    device_sections: list[dict] | None = None,
    sections: Sequence[tuple[SectionKind, dict]] | None = None,
) -> Path:
    """Render từng MBA / device rồi ghép thành ``output_path``.

    * ``sections``: danh sách ``("mba", kwargs)`` / ``("device", kwargs)`` theo
      đúng thứ tự cần xuất hiện trong file cuối.
    * Nếu ``sections=None``: lần lượt toàn bộ ``mba_sections`` rồi ``device_sections``.
    """
    mba_sections = mba_sections or []
    device_sections = device_sections or []
    mba_tpl, device_tpl = Path(mba_template), Path(device_template)
    device4_tpl = Path(device4_template) if device4_template else Path(DEFAULT_DEVICE4_TEMPLATE)
    totalmba_tpl = Path(totalmba_template) if totalmba_template else Path(DEFAULT_TOTALMBA_TEMPLATE)

    if sections is not None:
        work: list[tuple[SectionKind, dict]] = list(sections)
    else:
        work = [("mba", s) for s in mba_sections] + [("device", s) for s in device_sections]

    if not work:
        raise ValueError(
            "merge_mba_device_docx: cần sections hoặc mba_sections/device_sections không rỗng."
        )

    kind_render = {
        "mba": (mba_tpl, mba),
        "device": (device_tpl, device),
        "device4": (device4_tpl, device),
        "total_mba": (totalmba_tpl, total_mba),
    }

    with TemporaryDirectory() as td:
        tmp = Path(td)
        rendered: list[Path] = []
        for i, (kind, spec) in enumerate(work):
            try:
                tpl_path, render_fn = kind_render[kind]
            except KeyError as e:
                raise ValueError(
                    f"Loại section không hợp lệ: {kind!r} (chỉ 'mba', 'device', 'device4')."
                ) from e
            tpl = DocxTemplate(str(tpl_path))
            tpl.render(render_fn(tpl, **spec), autoescape=True)
            path = tmp / f"{kind}_{i}.docx"
            tpl.save(str(path))
            if i < len(work) - 1:
                doc_pb = Document(str(path))
                doc_pb.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
                doc_pb.save(str(path))
            rendered.append(path)
        return merge_rendered_docx(rendered, output_path)

# ════════════════════════════════════════════════════════════════════
#                Pipeline cho luồng "Xử lý file sơ bộ"
# ════════════════════════════════════════════════════════════════════

def _guess_kind(name: str) -> SectionKind:
    """Mặc định là device khi không có thông tin loại thiết bị thủ công."""
    return "device"

def _resolve_word_section_kind(
    spec: Mapping,
    *,
    name: str,
    default_kind: SectionKind | None,
) -> SectionKind:
    """Chọn ``mba`` / ``device`` / ``device4`` cho báo cáo Word.

    * Nếu mục có khóa ``kind``: ``mba`` khi cột type nhận diện MBA;
      ``device4`` khi type là ``"4"`` hoặc nhãn nhóm 4; ô trống / không nhận diện /
      ``device`` → ``device`` (không đoán theo tên).
    * Nếu không có khóa ``kind``: ``default_kind`` hoặc mặc định ``device`` (không đoán theo tên).
    """
    if "kind" in spec:
        raw = spec["kind"]
        if raw is not None and not (isinstance(raw, str) and not str(raw).strip()):
            nk = _norm_kind(raw)
            if nk == "mba":
                return "mba"
            if nk and (nk == "device4" or nk in _DEVICE4_KIND_LABELS or nk.startswith("4") or (isinstance(raw, str) and str(raw).strip().startswith("4"))):
                return "device4"
            return "device"
        return "device"
    if default_kind in ("mba", "device", "device4"):
        return default_kind
    return "device"


def build_field_word_report(
    project_root: str | Path,
    output_path: str | Path,
    *,
    mba_template: str | Path,
    device_template: str | Path,
    device4_template: str | Path | None = None,
    totalmba_template: str | Path | None = None,
    devices: Sequence[Mapping] | None = None,
    default_kind: SectionKind | None = None,
    chapter_filter: Literal["all", "chapter4", "chapter5"] = "all",
) -> tuple[Path, list[str]]:
    """Quét thư mục gốc và sinh file báo cáo Word tổng hợp (Chương 4, Chương 5 hoặc cả hai).

    Quy trình xử lý:
    1. Quét toàn bộ các thư mục con trong dự án và trích xuất dữ liệu đo kiểm.
    2. Phân loại thiết bị dựa trên metadata (MBA, Device, Device4).
    3. Lọc danh sách thiết bị dựa trên ``chapter_filter``.
    4. Tổng hợp bảng thông số ``ds_mba`` cho Chương 5.
    5. Render từng section bằng template tương ứng và ghép thành file cuối cùng.

    Args:
        project_root: Thư mục chứa các thư mục con của từng thiết bị (VD: KEW_[Tên file upload]).
        output_path: Đường dẫn lưu file .docx kết quả.
        mba_template: Template cho MBA.
        device_template: Template cho thiết bị thường.
        device4_template: Template cho thiết bị loại 4.
        totalmba_template: Template cho bảng danh sách MBA.
        devices: Danh sách metadata (tên, thư mục, tham số Excel) đã chuẩn bị sẵn.
        default_kind: Loại thiết bị mặc định nếu không xác định được.
        chapter_filter: Chế độ lọc chương ("all", "chapter4", "chapter5").

    Returns:
        tuple[Path, list[str]]: (Đường dẫn file Word, danh sách các cảnh báo trong quá trình sinh).
    """
    root = Path(project_root)
    if not root.is_dir():
        raise FileNotFoundError(f"Không tìm thấy thư mục dự án: {root}")

    if devices is None:
        devices = [
            {"name": _nfc(d.name), "folder": d}
            for d in sorted(root.iterdir())
            if d.is_dir() and not d.name.startswith(".") and d.name != "__MACOSX"
        ]
    if not devices:
        raise ValueError("Không có thiết bị nào để dựng báo cáo Word.")

    warnings: list[str] = []

    ds_mba: list[dict] = []
    mba_count = 0
    for spec in devices:
        name = _nfc(str(spec.get("name") or "").strip())
        if not name:
            continue
        kind = _resolve_word_section_kind(spec, name=name, default_kind=default_kind)
        # ds_mba chỉ xuất hiện trong chương 5 (chapter5 hoặc all)
        if kind == "mba" and chapter_filter != "chapter4":
            mba_count += 1
            ep = spec.get("excel_params") or {}

            def _fmt(v, dec=2):
                if v is None:
                    return "—"
                try:
                    import pandas as _pd
                    if isinstance(v, float) and _pd.isna(v):
                        return "—"
                except Exception:
                    pass
                try:
                    x = float(str(v).strip().replace(",", "."))
                    if x != x:
                        return "—"
                    return f"{x:.{dec}f}".replace(".", ",")
                except Exception:
                    return str(v).strip() if str(v).strip() else "—"

            cos_phi_val = _parse_pf_field(ep.get("cos_phi"))
            short_nx = _compose_short_remark_for_table(
                name=name,
                kind=kind,
                cos_phi=cos_phi_val,
                u_min=ep.get("u_min"),
                u_max=ep.get("u_max"),
                delta_u=ep.get("delta_u"),
                delta_i=ep.get("delta_i"),
                p_kw=ep.get("p"),
                pdm_kva=ep.get("pdm"),
                thd_max=ep.get("thd"),
                tdd_max=ep.get("tdd"),
            )

            ds_mba.append({
                "tt": mba_count,
                "ten": name,
                "pdm": _fmt(ep.get("pdm"), 0),
                "p": _fmt(ep.get("p"), 0),
                "pf": _fmt(cos_phi_val, 3),
                "nhan_xet": short_nx,
                "nx": short_nx,
                "remarks": short_nx,
            })

    sections: list[tuple[SectionKind, dict]] = []
    skipped_by_filter = 0
    seen_categories: set[str] = set()

    # Một sổ đa dạng mẫu câu riêng cho mỗi báo cáo: thiết bị liền nhau không lặp mẫu
    with remark_variety_scope():
        for spec in devices:
            name = _nfc(str(spec.get("name") or "").strip())
            folder_raw = spec.get("folder")
            if not name or not folder_raw:
                warnings.append(f"Bỏ qua mục thiếu name/folder: {spec!r}.")
                continue
            folder = Path(folder_raw)
            if not folder.is_absolute():
                folder = root / folder
            if not folder.is_dir():
                warnings.append(f"«{name}»: không tìm thấy thư mục {folder}.")
                continue

            kind = _resolve_word_section_kind(spec, name=name, default_kind=default_kind)

            # Lọc theo chapter_filter
            if chapter_filter == "chapter4" and kind != "device4":
                skipped_by_filter += 1
                continue
            if chapter_filter == "chapter5" and kind == "device4":
                skipped_by_filter += 1
                continue

            remarks = str(spec.get("remarks") or "")
            nom_raw = spec.get("nominal_voltage")
            nom_v: float | None = None
            if isinstance(nom_raw, (int, float)) and not isinstance(nom_raw, bool):
                if not (isinstance(nom_raw, float) and nom_raw != nom_raw):
                    nom_v = float(nom_raw)
            excel_params = spec.get("excel_params") or {}

            from modules.kew.analyse_kew import find_file
            inps_path_check = find_file(str(folder), "INPS")
            if inps_path_check and os.path.isfile(inps_path_check):
                st_check = _parse_inps(inps_path_check)
                if st_check.get("_ct_reversed"):
                    warnings.append(f"«{name}»: {st_check.get('_ct_reversed_msg')}")

            raw_k = str(spec.get("kind") or "")
            cat = _detect_equipment_category(name, kind=raw_k or default_kind)
            is_repeat = cat in seen_categories
            if cat in ("vfd_inverter", "vsd_compressor", "servo_sewing", "motor_nontai", "lighting", "chiller_hvac", "ups_datacenter", "building_1pha", "welding_furnace"):
                seen_categories.add(cat)

            try:
                if kind == "mba":
                    kwargs = mba_kwargs_from_folder(
                        folder, name=name, remarks_mba=remarks,
                        excel_params=excel_params, raw_kind=raw_k,
                        is_repeat_category=is_repeat,
                        warnings=warnings,
                    )
                    kwargs["ds_mba"] = ds_mba
                else:  # "device" or "device4"
                    kwargs = device_kwargs_from_folder(
                        folder,
                        name=name,
                        remarks_device=remarks,
                        nominal_voltage=nom_v,
                        excel_params=excel_params,
                        raw_kind=raw_k,
                        is_repeat_category=is_repeat,
                        warnings=warnings,
                    )
                sections.append((kind, kwargs))

            except FileNotFoundError as e:
                warnings.append(f"«{name}»: {e}.")
            except Exception as e:
                warnings.append(f"«{name}»: lỗi dựng section ({e}).")

    # Chỉ chèn bảng tổng hợp MBA trong chương 5 (hoặc all)
    if ds_mba and chapter_filter != "chapter4":
        insert_idx = len(sections)
        for i, (k, _) in enumerate(sections):
            if k in ("device", "device4"):
                insert_idx = i
                break
        sections.insert(insert_idx, ("total_mba", {"ds_mba": ds_mba}))

    if not sections:
        reasons = list(warnings)
        if skipped_by_filter > 0:
            if chapter_filter == "chapter4":
                reasons.append(
                    f"không có thiết bị nào có type=4 trong {len(devices)} thiết bị "
                    "(kiểm tra cột type trong Excel hiện trường)"
                )
            elif chapter_filter == "chapter5":
                reasons.append(
                    f"mọi thiết bị ({skipped_by_filter}) đều là type=4 — "
                    "không có MBA/thiết bị cho Chương 5"
                )
        if not reasons:
            reasons = ["không có thiết bị hợp lệ (thiếu tên/thư mục)"]
        raise RuntimeError("Không dựng được section nào: " + "; ".join(reasons))

    out = Path(output_path)
    merge_mba_device_docx(
        out,
        mba_template=mba_template,
        device_template=device_template,
        device4_template=device4_template,
        totalmba_template=totalmba_template,
        sections=sections,
    )
    return out, warnings

# ════════════════════════════════════════════════════════════════════
#   Đọc Excel metadata (Loại / U định mức / Nhận xét) cho tab Word
# ════════════════════════════════════════════════════════════════════

def _norm(s: object) -> str:
    if s is None:
        return ""
    t = unicodedata.normalize("NFKC", str(s)).strip().lower()
    return re.sub(r"\s+", " ", t)

def _nfc(s: object) -> str:
    """Chuẩn hoá tên hiển thị (tránh ký tự tổ hợp kiểu Mac / Excel lệch dạng)."""
    if s is None:
        return ""
    return unicodedata.normalize("NFC", str(s).strip())

_S_PREFIX_RE = re.compile(
    r"^\s*[Ss]\s*\d+\s*[-_–—\s]+\s*",
    re.UNICODE,
)

def _strip_s_prefix(name: str) -> str:
    """Loại bỏ tiền tố dạng ``Sxxxx - `` khỏi tên thiết bị dùng trong báo cáo Word.

    Ví dụ:
        ``S0001 - Máy nén khí``  →  ``Máy nén khí``
        ``S12 – MBA T1``         →  ``MBA T1``
        ``Máy bơm``              →  ``Máy bơm``  (không đổi)

    Chỉ áp dụng cho tên hiển thị trong báo cáo Word; tên thư mục vật lý giữ nguyên.

    Args:
        name (str): Tên thiết bị gốc (đã qua ``_nfc``).

    Returns:
        str: Tên sau khi loại bỏ tiền tố ``Sxxxx - `` (nếu có).
    """
    stripped = _S_PREFIX_RE.sub("", name).strip()
    # Không trả về chuỗi rỗng — giữ nguyên nếu xóa hết
    return stripped if stripped else name

_DEVICE4_KIND_LABELS = frozenset({
    "4", "device4", "dev4",
    "4vfd", "vfd4",
    "4vsd", "vsd4",
    "4servo", "servo4",
    "4lighting", "lighting4",
    "4cs", "cs4",
    "4compressor", "compressor4",
    "4nontai", "nontai4", "4lightload", "lightload4",
    "4chiller", "chiller4", "4hvac", "hvac4",
    "4ups", "ups4", "4datacenter", "datacenter4",
    "4solar", "solar4", "4pv", "pv4",
    "4welding", "welding4", "4furnace", "furnace4", "4han", "han4",
    "4building", "building4", "4office", "office4", "41pha", "1pha4",
})

_KIND_LABEL_MAP: dict[str, str] = {
    "mba": "mba",
    "5mba": "mba",
    "mba5": "mba",

    "device": "device",
    "thiết bị": "device",
    "thiet bi": "device",
    "thietbi": "device",
    "tủ": "device",
    "tu": "device",
    "khac": "device",
    "khác": "device",

    "4": "device4",
    "device4": "device4",
    "dev4": "device4",

    "vfd": "vfd",
    "4vfd": "4vfd",
    "vfd4": "4vfd",

    "vsd": "vsd",
    "4vsd": "4vsd",
    "vsd4": "4vsd",

    "servo": "servo",
    "4servo": "4servo",
    "servo4": "4servo",

    "lighting": "lighting",
    "cs": "lighting",
    "chiếu sáng": "lighting",
    "chieu sang": "lighting",
    "chieusang": "lighting",
    "4lighting": "4lighting",
    "lighting4": "4lighting",
    "4cs": "4lighting",
    "cs4": "4lighting",

    "chiller": "chiller",
    "4chiller": "4chiller",
    "chiller4": "4chiller",
    "hvac": "chiller",
    "4hvac": "4chiller",
    "hvac4": "4chiller",

    "ups": "ups",
    "4ups": "4ups",
    "ups4": "4ups",
    "datacenter": "ups",
    "4datacenter": "4ups",
    "datacenter4": "4ups",

    "solar": "solar",
    "4solar": "4solar",
    "solar4": "4solar",
    "pv": "solar",
    "4pv": "4solar",
    "pv4": "4solar",

    "welding": "welding",
    "4welding": "4welding",
    "welding4": "4welding",
    "furnace": "welding",
    "4furnace": "4welding",
    "furnace4": "4welding",
    "han": "welding",
    "4han": "4welding",
    "máy hàn": "welding",
    "may han": "welding",
    "4mayhan": "4welding",

    "compressor": "compressor",
    "4compressor": "4compressor",
    "compressor4": "4compressor",
    "comp": "compressor",
    "4comp": "4compressor",
    "máy nén": "compressor",
    "may nen": "compressor",
    "4maynen": "4compressor",

    "building": "building",
    "4building": "4building",
    "building4": "4building",
    "office": "building",
    "4office": "4building",
    "office4": "4building",
    "commercial": "building",
    "4commercial": "4building",
    "1pha": "building",
    "41pha": "4building",

    "nontai": "nontai",
    "non_tai": "nontai",
    "nontải": "nontai",
    "non tải": "nontai",
    "lightload": "nontai",
    "light_load": "nontai",
    "motor_nontai": "nontai",

    "4nontai": "4nontai",
    "4non_tai": "4nontai",
    "4nontải": "4nontai",
    "4non tải": "4nontai",
    "4lightload": "4nontai",
    "4_nontai": "4nontai",
    "nontai4": "4nontai",
}

def _norm_kind(value: object) -> str | None:
    raw = value
    if raw is None or (isinstance(raw, float) and raw != raw):
        return None
    s = unicodedata.normalize("NFC", str(raw)).lower().strip()
    if not s:
        return None
    clean_s = re.sub(r"[\s\-_]+", "", s)
    if clean_s in _KIND_LABEL_MAP:
        return _KIND_LABEL_MAP[clean_s]
    if s in _KIND_LABEL_MAP:
        return _KIND_LABEL_MAP[s]
    if clean_s.startswith("4") or clean_s.endswith("4"):
        return "device4"
    if clean_s == "mba":
        return "mba"
    if clean_s in _DEVICE_KIND_LABELS:
        return "device"
    return "device"


def _metadata_first_hit(metadata: dict[str, dict], folder_name: str) -> dict | None:
    for v in (
        folder_name,
        unicodedata.normalize("NFC", folder_name),
        unicodedata.normalize("NFD", folder_name),
    ):
        hit = metadata.get(_norm(v))
        if hit:
            return hit
    return None

def _metadata_keys_for_excel_name(name: str) -> list[str]:
    """Các khóa tra cứu metadata cho một dòng Excel (tên gốc + tên thư mục sau sanitize)."""
    keys: list[str] = [_norm(name)]
    try:
        from modules.kew.organize_field_zip import sanitize_device_folder

        san = sanitize_device_folder(name)
    except (ValueError, ImportError):
        san = ""
    if san:
        for v in (san, unicodedata.normalize("NFC", san), unicodedata.normalize("NFD", san)):
            nk = _norm(v)
            if nk not in keys:
                keys.append(nk)
    return keys

def _lookup_device_metadata(metadata: dict[str, dict], folder_name: str) -> dict:
    """Ghép dòng Excel với thư mục thiết bị (NFC/NFD, hậu tố ``_2``…)."""
    if not metadata:
        return {}
    hit = _metadata_first_hit(metadata, folder_name)
    if hit:
        return hit
    m = re.fullmatch(r"(.+)_([1-9]\d*)$", folder_name)
    if m:
        base = m.group(1)
        hit = _metadata_first_hit(metadata, base)
        if hit:
            return hit
    m2 = re.match(r"^\s*([Ss]\d{1,4})\s*[-–—]?\s*", folder_name)
    if m2:
        code = m2.group(1).upper()
        matches: list[dict] = []
        seen: set[int] = set()
        for ent in metadata.values():
            i = id(ent)
            if i in seen:
                continue
            seen.add(i)
            dn = str(ent.get("name") or "")
            if re.match(rf"^\s*{re.escape(code)}\s*[-–—]?\s*", dn, re.IGNORECASE):
                matches.append(ent)
        if len(matches) == 1:
            return matches[0]
    # Chế độ 2 (đã sắp xếp, không qua Excel): tên thư mục có dạng "S001 - Tên thiết bị"
    # nhưng trong Excel tên đã được strip thành "Tên thiết bị" → thử tra lại sau khi strip prefix.
    stripped_folder = _strip_s_prefix(_nfc(folder_name))
    if stripped_folder and stripped_folder != folder_name:
        hit = _metadata_first_hit(metadata, stripped_folder)
        if hit:
            return hit
        # Thử thêm hậu tố _N nếu có (ví dụ "S001 - Máy nén khí_2")
        ms = re.fullmatch(r"(.+)_([1-9]\d*)$", stripped_folder)
        if ms:
            hit = _metadata_first_hit(metadata, ms.group(1))
            if hit:
                return hit
    return {}

def _excel_stt(value: object) -> int | None:
    """Trích xuất và chuẩn hóa số thứ tự (STT) từ ô dữ liệu Excel.

    Args:
        value: Giá trị thô từ ô Excel.

    Returns:
        int | None: Số nguyên đại diện cho STT, hoặc None nếu không hợp lệ.
    """
    if value is None:
        return None
    if isinstance(value, float) and value != value:  # NaN
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, int):
            return int(value)
    s = str(value).strip()
    if not s:
        return None
    # Excel/pandas hay trả STT dạng chuỗi "3.0" → phải là 3, không phải 30.
    m = re.match(r"^(\d+)(?:\.0+)?$", s)
    if m:
        return int(m.group(1))
    s = re.sub(r"\.0+$", "", s)
    digits = re.sub(r"\D", "", s)
    if not digits:
        return None
    return int(digits)

def _cell_text(row: object, col: str | None) -> str:
    """Trích xuất chuỗi văn bản sạch từ một ô dữ liệu trong hàng (Series) của Pandas.

    Args:
        row: Hàng dữ liệu (Series).
        col: Tên cột cần lấy dữ liệu.

    Returns:
        str: Chuỗi văn bản đã loại bỏ khoảng trắng hoặc chuỗi rỗng nếu ô trống/NaN.
    """
    if col is None:
        return ""
    try:
        import pandas as pd

        v = row[col]
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return ""
    except Exception:
        return ""
    return str(v).strip()


class FieldExcelColumnError(ValueError):
    """Excel hiện trường thiếu cột bắt buộc cho báo cáo."""


def _resolve_report_excel_columns(df, excel_name: str) -> tuple[dict[str, Any], list[str]]:
    """Map cột Excel cho phía báo cáo; chỉ bắt buộc ``name``, ``type``.

    Returns:
        (column_map, cảnh báo). Thiếu ``stt`` → map["stt"] là None + cảnh báo.
    """
    from modules.kew.organize_field_zip import (
        REPORT_XLSX_REQUIRED,
        resolve_field_excel_column_map,
    )

    try:
        cm = resolve_field_excel_column_map(df, required=REPORT_XLSX_REQUIRED)
    except ValueError as e:
        raise FieldExcelColumnError(f"Excel hiện trường «{excel_name}»: {e}") from e
    warns: list[str] = []
    if cm.get("stt") is None:
        first = list(df.columns)[0] if len(df.columns) else ""
        warns.append(
            f"Excel «{excel_name}» không có cột 'stt' (ô tiêu đề đang là: {first!r}) "
            "— STT được suy theo thứ tự dòng."
        )
    return cm, warns


def read_device_metadata_from_excel(
    excel_path: str | Path,
    warnings: list[str] | None = None,
) -> dict[str, dict]:
    """Đọc dữ liệu metadata và tham số đo kiểm từ file Excel hiện trường.

    Args:
        excel_path: Đường dẫn đến file Excel (.xlsx).

    Returns:
        dict[str, dict]: Mapping từ tên thiết bị (đã chuẩn hóa) sang thông tin chi tiết
            (stt, loại, điện áp danh định, tham số đo lường...).
    """
    try:
        import pandas as pd
    except ImportError:
        return {}
    try:
        df = pd.read_excel(str(excel_path), header=0, engine="openpyxl")
    except Exception:
        return {}
    if df.empty:
        return {}

    cm, _w = _resolve_report_excel_columns(df, Path(excel_path).name)
    if warnings is not None:
        warnings.extend(_w)

    name_col = cm["name"]
    kind_col = cm["type"]

    out: dict[str, dict] = {}
    for row_pos, (_, row) in enumerate(df.iterrows(), start=1):
        raw_name = row[name_col]
        if raw_name is None or (isinstance(raw_name, float) and raw_name != raw_name):
            continue
        name = _strip_s_prefix(_nfc(raw_name))
        if not name:
            continue

        # ── Ghi chú phụ (không dùng làm số trong sinh nhận xét) ──
        # Chỉ ghi lại những trường không có ý nghĩa số học rõ ràng
        remarks = ""

        # ── Thông số đo lường hiện trường — dùng để sinh nhận xét (không dùng INPS) ──
        def _cell_val(col_key: str) -> object:
            col = cm.get(col_key)
            if col is None:
                return None
            try:
                import pandas as _pd
                v = row[col]
                if v is None or (isinstance(v, float) and _pd.isna(v)):
                    return None
                return v
            except Exception:
                return None

        def _cell_str(col_key: str) -> str | None:
            v = _cell_val(col_key)
            if v is None:
                return None
            s = str(v).strip()
            return s if s else None

        excel_params = {
            "current_char": _cell_str("current_char"),
            "u_min":        _cell_val("u_min"),
            "u_max":        _cell_val("u_max"),
            "i_max":        _cell_val("i_max"),
            "delta_u":      _cell_val("delta_u"),
            "delta_i":      _cell_val("delta_i"),
            "p":            _cell_val("p"),
            "cos_phi":      _cell_val("cos_phi"),
            "thd":          _cell_val("thd"),
            "tdd":          _cell_val("tdd"),
            "pdm":          _cell_val("pdm"),
        }

        # ── Nhận diện điện áp danh định (từ cột Excel hoặc tự động suy luận) ──
        nom_val = None
        for col_name in df.columns:
            norm_c = _norm(str(col_name))
            if norm_c in (
                "nominal_voltage", "u_norm", "unorm", "udm", "u_dm",
                "uđm", "u_đm", "vref", "u_ref",
                "dien ap danh dinh", "điện áp danh định",
                "dien ap dinh muc", "điện áp định mức",
            ):
                raw_nom = row[col_name]
                parsed_nom = _parse_float_field(raw_nom)
                if parsed_nom is not None and parsed_nom > 0:
                    nom_val = parsed_nom
                    break

        u_min_raw = _cell_val("u_min")
        u_max_raw = _cell_val("u_max")
        u_min_v = _parse_float_field(u_min_raw)
        u_max_v = _parse_float_field(u_max_raw)

        norm_k = _norm_kind(row[kind_col])
        if nom_val is None:
            if norm_k == "mba":
                nom_val = _MBA_NOMINAL_VOLTAGE_V
            else:
                nom_val = _infer_nominal_voltage(u_min_v, u_max_v, default=None)

        if nom_val is not None:
            excel_params["nominal_voltage"] = nom_val

        entry = {
            "name": name,
            "stt": _excel_stt(row[cm["stt"]]) if cm.get("stt") is not None else row_pos,
            "kind": norm_k,
            "nominal_voltage": nom_val,
            "remarks": remarks,
            "excel_params": excel_params,
        }
        for mk in _metadata_keys_for_excel_name(name):
            out[mk] = entry
    return out

def _find_first_excel(root: Path) -> Path | None:
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        parts = [pp.lower() for pp in p.parts]
        if any(pp == "__macosx" for pp in parts) or p.name.startswith("._"):
            continue
        if p.suffix.lower() in {".xlsx", ".xlsm", ".xls"}:
            return p
    return None

def _find_project_root(extract_root: Path) -> Path:
    """Tìm thư mục chứa các thư mục thiết bị.

    Dấu hiệu nhận biết thư mục thiết bị: bên trong nó có chứa file .BMP, .PNG, hoặc .KEW.
    Thư mục gốc của dự án (project root) sẽ là thư mục cha chứa các thư mục thiết bị này.
    Nếu không tìm thấy rõ ràng, có thể áp dụng heuristic: 
    Nếu thư mục hiện tại có 1 thư mục con duy nhất (có thể kèm file Excel), đi sâu vào thư mục đó.
    """
    device_dirs = []
    # Tìm tất cả các thư mục có vẻ là thư mục thiết bị
    for p in extract_root.rglob("*"):
        if p.is_dir() and not p.name.startswith(".") and p.name != "__MACOSX":
            files = [f for f in p.iterdir() if f.is_file() and not f.name.startswith(".") and f.name != "__MACOSX"]
            if any(f.suffix.lower() in {".bmp", ".png", ".kew", ".jpg", ".jpeg"} for f in files):
                device_dirs.append(p)
                
    if device_dirs:
        # Lấy thư mục cha chung của các thư mục thiết bị
        parents = {d.parent for d in device_dirs}
        if len(parents) == 1:
            return parents.pop()
        
        # Nếu có nhiều cha (cấu trúc phân tán), tìm ancestor chung
        common = device_dirs[0].parent
        for d in device_dirs[1:]:
            common_parts = []
            for p1, p2 in zip(common.parts, d.parent.parts):
                if p1 == p2:
                    common_parts.append(p1)
                else:
                    break
            common = Path(*common_parts)
        return common

    # Fallback heuristic: 
    # Nếu không tìm thấy file đặc trưng, nhưng có đúng 1 thư mục lớn, ta coi thư mục lớn đó là project_root.
    current = extract_root
    while True:
        subdirs = [d for d in current.iterdir() if d.is_dir() and not d.name.startswith(".") and d.name != "__MACOSX"]
        if len(subdirs) == 1:
            current = subdirs[0]
        else:
            return current


_ZIP_NAME_ENCODINGS = ("utf-8", "cp437", "cp1258", "cp1252")  # thứ tự ưu tiên khi hoà điểm
_VI_COMBINING = frozenset("\u0300\u0301\u0303\u0309\u0323\u0302\u0306\u031b")


def _vi_name_score(s: str) -> int:
    """Chấm điểm "giống tên tiếng Việt" của một chuỗi đã giải mã (càng cao càng hợp lý)."""
    score = 0
    for ch in unicodedata.normalize("NFC", s):
        if ch < "\x80":
            if ch < " " or ch == "\x7f":
                score -= 5
            continue
        base, *marks = unicodedata.normalize("NFD", ch)
        if ch in "đĐ" or (
            base.isascii() and base.isalpha() and marks and all(m in _VI_COMBINING for m in marks)
        ):
            score += 2
        elif ch.isalpha():
            score -= 3
        else:
            score -= 5
    return score


def safe_extract_zip(
    zip_source: bytes | bytearray | io.BytesIO | Path | str,
    extract_dir: Path | str,
) -> None:
    """
    Giải nén file ZIP an toàn và tương thích đa bảng mã (UTF-8, CP1258, CP1252, CP437):
    - Thử metadata_encoding='utf-8' trước để ưu tiên chuẩn tên file tiếng Việt UTF-8.
    - Nếu gặp lỗi giải mã UTF-8, tự động fallback sang CP437 mặc định và phục hồi tên
      từng entry: chọn giữa UTF-8 / CP437 / CP1258 / CP1252 theo điểm hợp lệ tiếng Việt
      (:func:`_vi_name_score`), hoà điểm thì theo thứ hạng điểm của cả ZIP.
    - Hỗ trợ ZIP hỗn hợp: một số entry có UTF-8 flag, một số là raw bytes bảng mã khác.
    """
    extract_path = Path(extract_dir)
    extract_path.mkdir(parents=True, exist_ok=True)

    if isinstance(zip_source, (bytes, bytearray)):
        bio = io.BytesIO(zip_source)
    elif isinstance(zip_source, io.BytesIO):
        bio = zip_source
        bio.seek(0)
    elif isinstance(zip_source, (str, Path)):
        with open(zip_source, "rb") as f:
            bio = io.BytesIO(f.read())
    elif hasattr(zip_source, "read"):
        bio = io.BytesIO(zip_source.read())
    else:
        raise TypeError(f"Nguồn ZIP không hợp lệ: {type(zip_source)}")

    def _candidates(member: zipfile.ZipInfo) -> dict[str, str] | None:
        """Các cách giải mã tên entry không có cờ UTF-8; None nếu phải giữ nguyên."""
        if member.flag_bits & 0x800:
            return None
        # Python đã decode bằng CP437 → encode ngược về raw bytes
        try:
            raw = member.filename.encode("cp437")
        except UnicodeEncodeError:
            # Tên không encode được sang CP437 → đã là Unicode thực, giữ nguyên
            return None
        out: dict[str, str] = {}
        for enc in _ZIP_NAME_ENCODINGS:
            try:
                out[enc] = unicodedata.normalize("NFC", raw.decode(enc))
            except UnicodeDecodeError:
                pass
        return out

    def _rank_encodings(members: list[zipfile.ZipInfo]) -> list[str]:
        """Xếp hạng bảng mã theo tổng điểm trên cả ZIP (khoá phụ khi hoà)."""
        totals = dict.fromkeys(_ZIP_NAME_ENCODINGS, 0)
        for member in members:
            cands = _candidates(member)
            if cands is None:
                continue
            for enc in _ZIP_NAME_ENCODINGS:
                totals[enc] += _vi_name_score(cands[enc]) if enc in cands else -1000
        return sorted(_ZIP_NAME_ENCODINGS, key=lambda e: -totals[e])

    def _decode_name(member: zipfile.ZipInfo, ranking: list[str]) -> str:
        """Giải mã tên entry: có cờ UTF-8 (bit 11) thì giữ nguyên, không thì chọn
        trong UTF-8 / CP437 / CP1258 / CP1252 theo điểm hợp lệ tiếng Việt."""
        cands = _candidates(member)
        if not cands:
            return member.filename
        best = min(cands, key=lambda e: (-_vi_name_score(cands[e]), ranking.index(e)))
        return cands[best]

    # 1. Thử mở và giải nén trực tiếp với UTF-8 (chuẩn cho zip mới)
    try:
        bio.seek(0)
        with zipfile.ZipFile(bio, "r", metadata_encoding="utf-8") as zf:
            zf.extractall(extract_path)
            return
    except (UnicodeDecodeError, UnicodeError, TypeError):
        pass

    # 2. Fallback: mở mặc định (CP437) rồi phục hồi tên tiếng Việt cho TỪNG entry
    #    (UTF-8 → CP1258 → CP1252). Không giải mã cả ZIP bằng một bảng mã duy nhất, vì với
    #    ZIP hỗn hợp CP1258 sẽ "giải mã thành công" nhưng làm méo tên UTF-8 (mojibake).
    bio.seek(0)
    with zipfile.ZipFile(bio, "r") as zf:
        ranking = _rank_encodings(zf.infolist())
        for member in zf.infolist():
            member.filename = _decode_name(member, ranking)
            zf.extract(member, extract_path)




def build_word_report_from_zip(
    zip_bytes: bytes,
    output_docx: str | Path,
    *,
    mba_template: str | Path | None = None,
    device_template: str | Path | None = None,
    device4_template: str | Path | None = None,
    totalmba_template: str | Path | None = None,
) -> tuple[Path, list[str]]:
    """
    Điểm nhập chính để tạo báo cáo Word từ một file ZIP chứa dữ liệu.
    
    Giải nén ZIP, tìm file Excel metadata, quét các thư mục thiết bị và 
    render báo cáo Word tổng hợp. 
    
    Quy tắc sắp xếp: MBAs luôn được đưa lên đầu danh sách (dựa trên metadata hoặc đoán tên), 
    sau đó mới đến các thiết bị đo kiểm khác. Thứ tự trong từng nhóm tuân theo 
    cột STT trong Excel.
    
    Args:
        zip_bytes: Dữ liệu nhị phân của file ZIP.
        output_docx: Đường dẫn file Word đầu ra.
        mba_template: Template cho MBA (tuỳ chọn).
        device_template: Template cho thiết bị thường (tuỳ chọn).
        device4_template: Template cho thiết bị chương 4 (tuỳ chọn).
        totalmba_template: Template cho bảng tổng hợp MBA (tuỳ chọn).

    Returns:
        tuple[Path, list[str]]: (Đường dẫn file báo cáo, danh sách các cảnh báo).
    """
    mba_template = Path(mba_template or DEFAULT_MBA_TEMPLATE)
    device_template = Path(device_template or DEFAULT_DEVICE_TEMPLATE)
    device4_template = Path(device4_template or DEFAULT_DEVICE4_TEMPLATE)
    if not mba_template.is_file():
        raise FileNotFoundError(f"Thiếu template Word MBA: {mba_template}")
    if not device_template.is_file():
        raise FileNotFoundError(f"Thiếu template Word device: {device_template}")
    if not device4_template.is_file():
        raise FileNotFoundError(f"Thiếu template Word device4: {device4_template}")

    with TemporaryDirectory(prefix="word_report_") as td:
        extract = Path(td) / "in"
        extract.mkdir()
        try:
            safe_extract_zip(zip_bytes, extract)
        except zipfile.BadZipFile as e:
            raise ValueError(f"File ZIP không hợp lệ: {e}") from e

        project_root = _find_project_root(extract)
        raw_dirs = [
            d for d in project_root.iterdir()
            if d.is_dir() and not d.name.startswith(".") and d.name != "__MACOSX"
        ]
        if not raw_dirs:
            raise ValueError(
                "ZIP không chứa thư mục thiết bị nào. Cấu trúc mong đợi: "
                "Project_Output/<Tên thiết bị>/ (a.png, PS-SDxxx.BMP)."
            )

        excel_path = _find_first_excel(extract)
        excel_warns: list[str] = []
        metadata = (
            read_device_metadata_from_excel(excel_path, warnings=excel_warns)
            if excel_path else {}
        )

        _stt_fallback = 10**9

        def _device_dir_sort_key(p: Path) -> tuple[int, int, str]:
            if not metadata:
                kind_no_meta = _resolve_word_section_kind({}, name=p.name, default_kind=None)
                return (0 if kind_no_meta == "mba" else 1, _stt_fallback, p.name.lower())
            m = _lookup_device_metadata(metadata, p.name)
            display = _strip_s_prefix(_nfc(m.get("name") or p.name))
            kind = _resolve_word_section_kind({"kind": m.get("kind")}, name=display, default_kind=None)
            st = m.get("stt")
            st_val = st if isinstance(st, int) else _stt_fallback
            return (0 if kind == "mba" else 1, st_val, p.name.lower())

        device_dirs = sorted(raw_dirs, key=_device_dir_sort_key)

        devices: list[dict] = []
        for d in device_dirs:
            meta = _lookup_device_metadata(metadata, d.name)
            display = _strip_s_prefix(_nfc(meta.get("name") or d.name))
            devices.append({
                "name": display,
                "folder": d,
                "kind": meta.get("kind"),
                "remarks": meta.get("remarks", ""),
                "nominal_voltage": meta.get("nominal_voltage"),
                "excel_params": meta.get("excel_params") or {},
            })

        out = Path(output_docx)
        out.parent.mkdir(parents=True, exist_ok=True)
        path, warnings = build_field_word_report(
            project_root,
            out,
            mba_template=mba_template,
            device_template=device_template,
            device4_template=device4_template,
            totalmba_template=totalmba_template,
            devices=devices,
        )
        if excel_path:
            warnings[0:0] = [f"Đã dùng metadata Excel: {excel_path.name}.", *excel_warns]
        return path, warnings


def _build_chapter_from_zip(
    zip_bytes: bytes,
    output_docx: str | Path,
    *,
    chapter_filter: Literal["all", "chapter4", "chapter5"],
    device_template: str | Path | None,
    mba_template: str | Path | None = None,
    device4_template: str | Path | None = None,
    totalmba_template: str | Path | None = None,
) -> tuple[Path, list[str]]:
    """Logic dùng chung để dựng báo cáo Word (Chương 4 hoặc Chương 5) từ dữ liệu ZIP.

    Args:
        zip_bytes: Dữ liệu nhị phân file ZIP.
        output_docx: Đường dẫn file Word đầu ra.
        chapter_filter: Lọc chương cần tạo (chapter4/chapter5/all).
        device_template: Đường dẫn template thiết bị.
        mba_template: Đường dẫn template MBA.
        device4_template: Đường dẫn template thiết bị loại 4.
        totalmba_template: Đường dẫn template bảng tổng hợp MBA.

    Returns:
        tuple[Path, list[str]]: (Đường dẫn file kết quả, danh sách cảnh báo).
    """
    _mba_tpl = Path(mba_template or DEFAULT_MBA_TEMPLATE)
    _dev_tpl = Path(device_template or DEFAULT_DEVICE_TEMPLATE)
    _dev4_tpl = Path(device4_template or DEFAULT_DEVICE4_TEMPLATE)

    if chapter_filter != "chapter4" and not _mba_tpl.is_file():
        raise FileNotFoundError(f"Thiếu template Word MBA: {_mba_tpl}")
    if chapter_filter != "chapter4" and not _dev_tpl.is_file():
        raise FileNotFoundError(f"Thiếu template Word device: {_dev_tpl}")
    if chapter_filter != "chapter5" and not _dev4_tpl.is_file():
        raise FileNotFoundError(f"Thiếu template Word device4: {_dev4_tpl}")

    with TemporaryDirectory(prefix="word_chap_") as td:
        extract = Path(td) / "in"
        extract.mkdir()
        try:
            safe_extract_zip(zip_bytes, extract)
        except zipfile.BadZipFile as e:
            raise ValueError(f"File ZIP không hợp lệ: {e}") from e

        project_root = _find_project_root(extract)
        raw_dirs = [
            d for d in project_root.iterdir()
            if d.is_dir() and not d.name.startswith(".") and d.name != "__MACOSX"
        ]
        if not raw_dirs:
            raise ValueError(
                "ZIP không chứa thư mục thiết bị nào. Cấu trúc mong đợi: "
                "Project_Output/<Tên thiết bị>/ (a.png, PS-SDxxx.BMP)."
            )

        excel_path = _find_first_excel(extract)
        excel_warns: list[str] = []
        metadata = (
            read_device_metadata_from_excel(excel_path, warnings=excel_warns)
            if excel_path else {}
        )

        _stt_fallback = 10**9

        def _device_dir_sort_key(p: Path) -> tuple[int, int, str]:
            if not metadata:
                kind_no_meta = _resolve_word_section_kind({}, name=p.name, default_kind=None)
                return (0 if kind_no_meta == "mba" else 1, _stt_fallback, p.name.lower())
            m = _lookup_device_metadata(metadata, p.name)
            display = _strip_s_prefix(_nfc(m.get("name") or p.name))
            kind = _resolve_word_section_kind({"kind": m.get("kind")}, name=display, default_kind=None)
            st = m.get("stt")
            st_val = st if isinstance(st, int) else _stt_fallback
            return (0 if kind == "mba" else 1, st_val, p.name.lower())

        device_dirs = sorted(raw_dirs, key=_device_dir_sort_key)

        devices: list[dict] = []
        for d in device_dirs:
            meta = _lookup_device_metadata(metadata, d.name)
            display = _strip_s_prefix(_nfc(meta.get("name") or d.name))
            devices.append({
                "name": display,
                "folder": d,
                "kind": meta.get("kind"),
                "remarks": meta.get("remarks", ""),
                "nominal_voltage": meta.get("nominal_voltage"),
                "excel_params": meta.get("excel_params") or {},
            })

        out = Path(output_docx)
        out.parent.mkdir(parents=True, exist_ok=True)
        path, warnings = build_field_word_report(
            project_root,
            out,
            mba_template=_mba_tpl,
            device_template=_dev_tpl,
            device4_template=_dev4_tpl,
            totalmba_template=totalmba_template,
            devices=devices,
            chapter_filter=chapter_filter,
        )
        if excel_path:
            warnings[0:0] = [f"Đã dùng metadata Excel: {excel_path.name}.", *excel_warns]
        return path, warnings


def build_chapter4_from_zip(
    zip_bytes: bytes,
    output_docx: str | Path,
    *,
    device4_template: str | Path | None = None,
) -> tuple[Path, list[str]]:
    """Tạo Chương 4 Word: chỉ các thiết bị có ``type=\"4\"`` (dùng ``device4.docx``).

    Args:
        zip_bytes: Dữ liệu ZIP đã tổ chức (output của bước \"Xử lý file sơ bộ\").
        output_docx: Đường dẫn file Word đầu ra.
        device4_template: Template cho thiết bị type-4 (tuỳ chọn, mặc định ``device4.docx``).

    Returns:
        tuple: (Đường dẫn file báo cáo, danh sách cảnh báo).
    """
    return _build_chapter_from_zip(
        zip_bytes,
        output_docx,
        chapter_filter="chapter4",
        device_template=DEFAULT_DEVICE_TEMPLATE,  # không dùng nhưng cần pass
        device4_template=device4_template,
    )


def build_chapter5_from_zip(
    zip_bytes: bytes,
    output_docx: str | Path,
    *,
    mba_template: str | Path | None = None,
    device_template: str | Path | None = None,
    totalmba_template: str | Path | None = None,
) -> tuple[Path, list[str]]:
    """Tạo Chương 5 Word: MBA + các thiết bị KHÔNG có ``type=\"4\"``.

    Giống logic cũ \"Tạo Chương 4+5\" nhưng loại bỏ các thiết bị type-4.

    Args:
        zip_bytes: Dữ liệu ZIP đã tổ chức.
        output_docx: Đường dẫn file Word đầu ra.
        mba_template, device_template, totalmba_template: Template tuỳ chọn.

    Returns:
        tuple: (Đường dẫn file báo cáo, danh sách cảnh báo).
    """
    return _build_chapter_from_zip(
        zip_bytes,
        output_docx,
        chapter_filter="chapter5",
        mba_template=mba_template,
        device_template=device_template,
        totalmba_template=totalmba_template,
    )


# ════════════════════════════════════════════════════════════════════
#   Bảng tổng hợp kết quả đo kiểm (Table 6 — table6.docx)
# ════════════════════════════════════════════════════════════════════

# Ngưỡng đánh giá cho bảng tổng hợp (theo quy tắc trong temp-ex.py)
_T6_COSPHI_LOW = 0.75
_T6_COSPHI_MID = 0.85
_T6_DELTA_I_HIGH = 10.0
_T6_TDD_HIGH = 12.0
_T6_EXCLUDED_VIOLATIONS = ("thd", "tdd")  # Bảng 6.3 không nêu sóng hài (yêu cầu chủ dự án)

_T6_HARMONIC_RE = re.compile(
    r"(?:,\s*|;\s*|\s+và\s+)?"
    r"(?:ghi nhận\s+)?(?:mức độ\s+)?(?:tổng\s+)?(?:độ\s+)?(?:biến dạng\s+)?"
    r"(?:sóng hài|THD\s*/\s*TDD|THD\w*|TDD\w*)"
    r"(?:(?!\s+và\s+(?!dòng điện|điện áp))[^;,.\n])*?"
    r"(?:(?<!không )(?:vượt|quá|cao)|lớn|chưa đạt|không đạt)"
    r"(?:(?!\s+và\s)[^;,.\n])*",
    re.IGNORECASE,
)


def _t6_auto_nhan_xet(
    delta_I: object,
    cos_phi: object,
    tdd: object,
    *,
    name: str = "",
    kind: object = None,
    p_kw: object = None,
    pdm: object = None,
    u_min: object = None,
    u_max: object = None,
    delta_u: object = None,
    thd: object = None,
    nominal_voltage: object = None,
) -> str:
    """Tự động sinh nhận xét cho bảng tổng hợp Table 6 (Bảng 6.3).

    Dùng chung hàm đánh giá `_assess_power_quality` với nhận xét Word và nhận xét ngắn.
    Thiếu số liệu thì không nêu; cosφ chỉ dùng để quy đổi S của MBA, không thành nhận xét.
    Bảng 6.3 không nêu cosφ thấp và sóng hài cao (THD/TDD) -> bỏ khỏi nhận xét.

    Returns:
        str: một câu trong `remark_templates.T6_STABLE_REMARKS`; hoặc danh sách chỉ tiêu
        vi phạm kèm một đuôi theo dõi trong `T6_ISSUE_SUFFIXES` khi có 1–2 chỉ tiêu;
        chỉ danh sách chỉ tiêu khi có từ 3 chỉ tiêu trở lên.
    """
    a = _assess_power_quality(
        name=name, kind=_norm_kind(kind) if kind is not None else None,
        raw_kind=str(kind) if kind is not None else None,
        u_min=u_min, u_max=u_max, nominal_voltage=nominal_voltage,
        delta_u=delta_u, delta_i=delta_I, p_kw=p_kw, cos_phi=cos_phi,
        thd_max=thd, tdd_max=tdd, pdm=pdm,
    )
    seed = name or ""
    keys = [k for k in a.violations if k not in _T6_EXCLUDED_VIOLATIONS]
    if not keys:
        return _get_random_choice(list(remark_templates.T6_STABLE_REMARKS), seed,
                                  suffix="t6_stable", variant="t6")
    # Chỉ phần tử đầu giữ hoa, các phần tử sau hạ chữ đầu (trừ tên viết tắt).
    issues = _join_mid_sentence([_PQ_LABELS[k][1] for k in keys])
    if len(keys) > remark_templates.T6_ISSUE_SUFFIX_MAX_LABELS:
        return issues          # ≥3 chỉ tiêu: chỉ liệt kê, không đuôi (tất định, không xoay vòng)
    return _get_random_choice(remark_templates.get_t6_issue_templates(issues), seed,
                              suffix="t6_issue", variant="t6")


def _t6_fmt(v: object, decimals: int = 2) -> str:
    """Định dạng giá trị số cho các ô trong bảng tổng hợp Table 6.

    Hỗ trợ xử lý NaN, None và định dạng dấu phẩy thập phân kiểu Việt Nam.

    Args:
        v: Giá trị cần định dạng.
        decimals: Số chữ số thập phân.

    Returns:
        str: Chuỗi đã định dạng (VD: "0,987") hoặc "—" nếu thiếu dữ liệu.
    """
    if v is None:
        return "—"
    try:
        import pandas as _pd
        if isinstance(v, float) and _pd.isna(v):
            return "—"
    except Exception:
        pass
    try:
        x = float(str(v).strip().replace(",", "."))
    except (ValueError, TypeError):
        return str(v).strip() if str(v).strip() else "—"
    if x != x:  # NaN
        return "—"
    return f"{x:.{decimals}f}".replace(".", ",")


def _t6_tdd_cell(v: object) -> str:
    """Ô TDD của Bảng 6.3: thiếu số liệu (None/NaN/chuỗi rỗng) -> "> 100%"; số thật -> _t6_fmt(v, 2)."""
    if v is None:
        return "> 100%"
    if isinstance(v, float) and v != v:
        return "> 100%"
    if isinstance(v, str) and not v.strip():
        return "> 100%"
    return _t6_fmt(v, 2)


def _clean_low_cosphi_remark(text: str) -> str:
    """Loại các cụm nói cosφ thấp và sóng hài cao (THD/TDD) khỏi nhận xét nhập tay của Bảng 6.3.

    Rỗng sau khi lọc -> "Thiết bị vận hành ổn định".
    """
    if not text:
        return text
    cleaned = re.sub(
        r"(?:,\s*|;\s*|\s+và\s+)?(?:ghi nhận\s+)?(?:hệ số\s+)?cos\s*[\u03c6phi]*\s*(?:ở mức\s+)?(?:còn\s+|quá\s+)?(?:thấp|chưa đạt|không đạt)[^;,\.\n]*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"(?:hệ số\s+)?cos\s*[\u03c6phi]*\s*(?:ở mức\s+)?(?:còn\s+|quá\s+)?(?:thấp|chưa đạt|không đạt)[^;,\.\n]*(?:[,\s]+và\s*|[;,]\s*)?",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = _T6_HARMONIC_RE.sub("", cleaned)
    cleaned = re.sub(r"[;,]\s*[;,]", "; ", cleaned)
    cleaned = re.sub(r"^[;,\.\s]+", "", cleaned)
    cleaned = re.sub(r"[;,\.\s]+$", "", cleaned)
    cleaned = re.sub(r"^\s*và\s+", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+và\s*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = cleaned.strip()
    if not cleaned:
        return "Thiết bị vận hành ổn định"
    return cleaned[0].upper() + cleaned[1:]


def generate_table6_docx(
    devices: list[dict],
    output_path: str | Path,
    *,
    template_path: str | Path | None = None,
) -> Path:
    """Sinh báo cáo Word cho Bảng 6.3 (Tổng hợp kết quả đo kiểm).

    Args:
        devices: Danh sách các dict thông số thiết bị (tên, I, delta_I, cosphi, P, tdd).
        output_path: Đường dẫn lưu file .docx kết quả.
        template_path: Đường dẫn template Table 6 (tuỳ chọn).

    Returns:
        Path: Đường dẫn đến file Word đã sinh.
    """
    tpl_path = Path(template_path or DEFAULT_TABLE6_TEMPLATE)
    if not tpl_path.is_file():
        raise FileNotFoundError(f"Thiếu template Table6: {tpl_path}")

    doc = DocxTemplate(str(tpl_path))

    danh_sach: list[dict] = []
    with remark_variety_scope():
        for idx, thiet_bi in enumerate(devices, start=1):
            nhan_xet = str(thiet_bi.get("nhan_xet") or "").strip()
            if not nhan_xet:
                nhan_xet = _t6_auto_nhan_xet(
                    thiet_bi.get("delta_I"),
                    thiet_bi.get("cos_phi"),
                    thiet_bi.get("tdd"),
                    name=_strip_s_prefix(_nfc(str(thiet_bi.get("ten") or "").strip())),
                    kind=thiet_bi.get("kind"),
                    p_kw=thiet_bi.get("P"),
                    pdm=thiet_bi.get("pdm"),
                    u_min=thiet_bi.get("u_min"),
                    u_max=thiet_bi.get("u_max"),
                    delta_u=thiet_bi.get("delta_u"),
                    thd=thiet_bi.get("thd"),
                    nominal_voltage=thiet_bi.get("nominal_voltage"),
                )
            else:
                nhan_xet = _clean_low_cosphi_remark(nhan_xet)
            danh_sach.append({
                "tt":       idx,
                "ten":      _strip_s_prefix(_nfc(str(thiet_bi.get("ten") or "").strip())),
                "I":        _t6_fmt(thiet_bi.get("I"), 0),
                "delta_I":  _t6_fmt(thiet_bi.get("delta_I"), 1),
                "cos_phi":  _t6_fmt(thiet_bi.get("cos_phi"), 3),
                "P":        _t6_fmt(thiet_bi.get("P"), 0),
                "tdd":      _t6_tdd_cell(thiet_bi.get("tdd")),
                "nhan_xet": nhan_xet,
            })

    doc.render({"ds_thiet_bi": danh_sach}, autoescape=True)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


def generate_table6_from_zip(
    zip_bytes: bytes,
    output_path: str | Path,
    *,
    template_path: str | Path | None = None,
) -> tuple[Path, list[str]]:
    """Tạo bảng tổng hợp Table 6 (Bảng 6.3) từ file ZIP dữ liệu.

    Args:
        zip_bytes: Nội dung nhị phân file ZIP.
        output_path: Đường dẫn file Word đầu ra.
        template_path: Template Table 6 (tuỳ chọn).

    Returns:
        tuple[Path, list[str]]: (Đường dẫn file Word kết quả, danh sách các cảnh báo).
    """
    warnings: list[str] = []

    with TemporaryDirectory(prefix="table6_") as td:
        extract = Path(td) / "in"
        extract.mkdir()
        try:
            safe_extract_zip(zip_bytes, extract)
        except zipfile.BadZipFile as e:
            raise ValueError(f"File ZIP không hợp lệ: {e}") from e

        excel_path = _find_first_excel(extract)
        devices: list[dict] = []

        if excel_path is None:
            # Chế độ 2: Đã sắp xếp sẵn (không có Excel) — Quét các thư mục thiết bị trong ZIP
            project_root = _find_project_root(extract)
            raw_dirs = [
                d for d in project_root.iterdir()
                if d.is_dir() and not d.name.startswith(".") and d.name != "__MACOSX"
            ]
            if raw_dirs:
                from modules.kew.analyse_kew import find_file

                def _dir_sort_key(p: Path) -> tuple[int, str]:
                    m = re.match(r"^\s*[Ss]\s*(\d+)", p.name)
                    stt = int(m.group(1)) if m else 10**9
                    return (stt, p.name.lower())

                sorted_dirs = sorted(raw_dirs, key=_dir_sort_key)
                for d in sorted_dirs:
                    clean_name = _strip_s_prefix(_nfc(d.name))
                    if not clean_name:
                        continue
                    inps_path = find_file(str(d), "INPS")
                    dev_data = {
                        "ten": clean_name,
                        "I": None,
                        "delta_I": None,
                        "cos_phi": None,
                        "P": None,
                        "tdd": None,
                    }
                    if inps_path and os.path.isfile(inps_path):
                        try:
                            stats = _parse_inps(inps_path)
                            if stats:
                                i1 = _pick(stats, "AVG_A1[A]")
                                i2 = _pick(stats, "AVG_A2[A]")
                                i3 = _pick(stats, "AVG_A3[A]")
                                i_candidates = [v for v in (i1.get("max"), i2.get("max"), i3.get("max")) if v is not None]
                                if i_candidates:
                                    dev_data["I"] = max(i_candidates)

                                ua_unb = _pick(stats, "AVG_UA[%]", "AVG_AUNB[%]")
                                if ua_unb.get("max") is not None:
                                    dev_data["delta_I"] = ua_unb.get("max")

                                pf = _pick_total(stats, "PF", "[_]") or _pick(stats, "AVG_PF[_]")
                                if pf.get("avg") is not None:
                                    dev_data["cos_phi"] = pf.get("avg")

                                p_tot = _pick_total(stats, "P", "[W]") or _pick(stats, "AVG_P[W]")
                                if p_tot.get("avg") is not None:
                                    dev_data["P"] = p_tot.get("avg") / 1000.0

                                tdd1 = _pick(stats, "AVG_THDAR1[%]", "AVG_ATHD1[%]")
                                tdd2 = _pick(stats, "AVG_THDAR2[%]", "AVG_ATHD2[%]")
                                tdd3 = _pick(stats, "AVG_THDAR3[%]", "AVG_ATHD3[%]")
                                tdd_candidates = [v for v in (tdd1.get("max"), tdd2.get("max"), tdd3.get("max")) if v is not None]
                                if tdd_candidates:
                                    dev_data["tdd"] = max(tdd_candidates)
                        except Exception as e:
                            warnings.append(f"[{d.name}] Lỗi đọc dữ liệu INPS: {e}")
                    devices.append(dev_data)
                warnings.append(
                    f"Chế độ không có Excel: Đã tự động tạo Bảng 6.3 cho {len(devices)} thiết bị từ các thư mục."
                )
            else:
                warnings.append(
                    "Không tìm thấy file Excel hoặc thư mục thiết bị hợp lệ trong ZIP — bảng tổng hợp sẽ được tạo rỗng."
                )
        else:
            try:
                import pandas as _pd
                df = _pd.read_excel(str(excel_path), header=0, engine="openpyxl")
                if df.empty:
                    warnings.append("File Excel không có dữ liệu.")
                else:
                    cm, _w = _resolve_report_excel_columns(df, excel_path.name)
                    rows: list[tuple[int, dict]] = []
                    for row_pos, (_, row) in enumerate(df.iterrows(), start=1):
                        raw_name = row[cm["name"]]
                        if raw_name is None or (
                            isinstance(raw_name, float) and _pd.isna(raw_name)
                        ):
                            continue
                        name = _strip_s_prefix(_nfc(str(raw_name).strip()))
                        if not name:
                            continue

                        def _cv(col_key: str) -> object:
                            col = cm.get(col_key)
                            if col is None:
                                return None
                            try:
                                v = row[col]
                                if v is None or (
                                    isinstance(v, float) and _pd.isna(v)
                                ):
                                    return None
                                return v
                            except Exception:
                                return None

                        stt_raw = (
                            _excel_stt(row[cm["stt"]])
                            if cm.get("stt") is not None else row_pos
                        )
                        stt_val = stt_raw if isinstance(stt_raw, int) else 10 ** 9
                        rows.append((stt_val, {
                            "ten":     name,
                            "I":       _cv("i_max"),
                            "delta_I": _cv("delta_i"),
                            "cos_phi": _cv("cos_phi"),
                            "P":       _cv("p"),
                            "tdd":     _cv("tdd"),
                            "kind":    _cv("type"),
                            "pdm":     _cv("pdm"),
                            "u_min":   _cv("u_min"),
                            "u_max":   _cv("u_max"),
                            "delta_u": _cv("delta_u"),
                            "thd":     _cv("thd"),
                            "nominal_voltage": _cv("nominal_voltage"),
                        }))

                    rows.sort(key=lambda x: x[0])
                    devices = [r[1] for r in rows]
                    warnings[0:0] = [f"Đã đọc metadata Excel: {excel_path.name}.", *_w]
            except FieldExcelColumnError:
                raise
            except ImportError:
                warnings.append("Thiếu pandas/openpyxl — không đọc được Excel.")
            except Exception as e:
                warnings.append(f"Lỗi đọc Excel: {e}")

        out = generate_table6_docx(
            devices,
            output_path,
            template_path=template_path,
        )
        return out, warnings
