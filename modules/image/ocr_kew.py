"""
Nhận dạng giá trị đo từ ảnh BMP KEW6315 bằng phương pháp Template Matching pixel-by-pixel.

Mỗi overlay trong SCREENS có tọa độ pixel cố định. Module này đọc ngược quy trình
``apply_text_to_image``:
- Cắt vùng ROI theo (x_right, y_bot, w_clear) đã biết từ layout.
- Quét từ phải sang trái, so khớp từng strip pixel với ảnh mẫu chữ số (do lõi Rust plt_imgcore thực hiện).
- Ghép lại thành chuỗi số → parse float.

Ánh xạ màn hình → cột Excel hiện trường:
  SD140 (offset 0): P → p, PF → cos_phi, A1/A2/A3 → i_max, V1/V2/V3 → u_min/u_max
  SD141 (offset 1): V_unb → delta_u, A_unb → delta_i
  SD144 (offset 4): THDV1/2/3 → thd (max)
  SD145 (offset 5): THDA1/2/3 → tdd (max)
"""

from __future__ import annotations

import os
from typing import Any, Optional

import numpy as np
from PIL import Image

from modules.compress.rust_backend import ImgcoreMissingError, OCR_UNAVAILABLE_MSG, require  # noqa: F401
from modules.image.kew6315_layout import SCREENS
from modules.image.kew_screen_classifier import classify_kew_screen

try:
    import plt_imgcore as _core
except Exception:  # thiếu wheel / lỗi DLL -> OCR sẽ báo ImgcoreMissingError
    _core = None

# ── Đường dẫn mặc định đến thư mục ảnh mẫu chữ số ───────────────────────────
_DEFAULT_DIGITS_DIR = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "static", "digits-ocr")
)

# ── Constants ─────────────────────────────────────────────────────────────────
# Chiều cao ROI (khớp với h_clear trong apply_text_to_image)
_ROI_H = 15
# Tách dấu chấm thập phân trước khi quét
_DOT_INK = 150      # xám < ngưỡng này là mực
_DOT_MAX_W = 5      # dấu chấm rộng tối đa (cột)
_DOT_MIN_ROW = 10   # hàng mực đầu tiên của dấu chấm (ROI cao 15)
_DOT_PAD = 4        # số cột nền đệm bên trái phần thập phân
# ── Map ký tự → tên file (giống CHAR_MAP trong image_api.py) ─────────────────
_CHAR_MAP = {".": "dot", "-": "minus"}

# ── Ánh xạ screen_id → offset BMP từ img_start ───────────────────────────────
SCREEN_OFFSET: dict[str, int] = {
    "SD140": 0,
    "SD141": 1,
    "SD142": 2,
    "SD143": 3,
    "SD144": 4,
    "SD145": 5,
}

# ── Ánh xạ cột Excel → (screen_id, overlay_ids, aggregation) ─────────────────
# aggregation: "first" | "max" | "min"
FIELD_SCREEN_MAP: dict[str, tuple[str, list[str], str]] = {
    "p":       ("SD140", ["P"],                    "first"),
    "cos_phi": ("SD140", ["PF"],                   "first"),
    "i_max":   ("SD140", ["A1", "A2", "A3"],        "max"),
    "u_min":   ("SD140", ["V1", "V2", "V3"],        "min"),
    "u_max":   ("SD140", ["V1", "V2", "V3"],        "max"),
    "delta_u": ("SD141", ["V_unb"],                "first"),
    "delta_i": ("SD141", ["A_unb"],                "first"),
    "thd":     ("SD144", ["THDV1", "THDV2", "THDV3"], "max"),
    "tdd":     ("SD145", ["THDA1", "THDA2", "THDA3"], "max"),
}


# ── Cache ảnh mẫu ─────────────────────────────────────────────────────────────
_tpl_cache: dict[str, Optional[np.ndarray]] = {}


def _load_template(char: str, color: str, digits_dir: str) -> Optional[np.ndarray]:
    """
    Tải ảnh mẫu chữ số dưới dạng mảng grayscale numpy.

    Args:
        char: Ký tự cần tải ('0'-'9', '.', '-').
        color: Màu nền ('w' trắng hoặc 'g' xanh).
        digits_dir: Thư mục chứa ảnh mẫu chữ số.

    Returns:
        Mảng numpy float32 (H×W) hoặc None nếu không tìm thấy file.
    """
    s = _CHAR_MAP.get(char, char)
    key = f"{s}_{color}_{digits_dir}"
    if key in _tpl_cache:
        return _tpl_cache[key]

    # Thử màu chính, sau đó fallback màu còn lại
    for c in [color, ("g" if color == "w" else "w")]:
        path = os.path.join(digits_dir, f"{s}{c}.bmp")
        if os.path.exists(path):
            arr = np.array(Image.open(path).convert("L"), dtype=np.float32)
            _tpl_cache[key] = arr
            return arr

    _tpl_cache[key] = None
    return None


def _load_all_templates(color: str, digits_dir: str) -> dict[str, np.ndarray]:
    """
    Tải tất cả ảnh mẫu chữ số cho một màu nhất định.

    Args:
        color: Màu nền ('w' hoặc 'g').
        digits_dir: Thư mục chứa ảnh mẫu.

    Returns:
        Dict mapping ký tự → mảng numpy template.
    """
    chars = list("0123456789") + [".", "-"]
    result: dict[str, np.ndarray] = {}
    for ch in chars:
        arr = _load_template(ch, color, digits_dir)
        if arr is not None:
            result[ch] = arr
    return result


def _scan_digits_rtl(
    roi: np.ndarray,
    templates: dict[str, np.ndarray],
) -> Optional[str]:
    """
    Quét chữ số bằng lõi Rust ``plt_imgcore.scan_digits`` (>= 0.3.0). Thuật toán nằm ở
    ``rust/plt_imgcore/src/ocr.rs``, không có bản dự phòng: thiếu lõi -> ImgcoreMissingError.
    ROI/template là ảnh xám 8 bit nên ép uint8 không mất gì.
    """
    scan = require(_core, "scan_digits", OCR_UNAVAILABLE_MSG)
    tpls = [(ch, t.astype(np.uint8).tobytes(), t.shape[1], t.shape[0])
            for ch, t in templates.items()]
    return scan(roi.astype(np.uint8).tobytes(), roi.shape[1], roi.shape[0], tpls)


def _find_dot(roi: np.ndarray) -> Optional[tuple[int, int]]:
    """
    Tìm dấu chấm thập phân trên ROI: đoạn cột liền nhau có mực, hẹp và chỉ nằm ở đáy.

    Returns:
        (s, e) của đoạn phải nhất (e là đầu mút mở) hoặc None.
    """
    ink = roi < _DOT_INK
    cols = np.concatenate(([False], ink.any(axis=0), [False])).astype(np.int8)
    edges = np.flatnonzero(np.diff(cols))
    found = None
    for s, e in zip(edges[::2].tolist(), edges[1::2].tolist()):
        if e - s <= _DOT_MAX_W and int(np.argmax(ink[:, s:e].any(axis=1))) >= _DOT_MIN_ROW:
            found = (s, e)
    return found


def _scan_number(roi: np.ndarray, templates: dict[str, np.ndarray]) -> Optional[str]:
    """
    Quét một số: tách dấu chấm trước rồi quét từng phần bằng bộ mẫu không có '.'
    (mẫu '.' gần như toàn nền trắng, dễ nuốt mất chữ số 3/4 ở mép trái).
    """
    no_dot = {ch: t for ch, t in templates.items() if ch != "."}
    dot = _find_dot(roi)
    if dot is None:
        return _scan_digits_rtl(roi, no_dot)

    s, e = dot
    left, right = roi[:, :s], roi[:, e:]
    left_text = _scan_digits_rtl(left, no_dot) if left.shape[1] else None
    right_text = None
    if right.shape[1]:
        pad = np.full((roi.shape[0], _DOT_PAD), np.median(roi), dtype=roi.dtype)
        right_text = _scan_digits_rtl(np.hstack((pad, right)), no_dot)
    if left_text is not None and right_text is not None and not right_text.startswith("-"):
        return f"{left_text}.{right_text}"
    return _scan_digits_rtl(roi, templates)


def extract_overlay_text(
    img_arr: np.ndarray,
    overlay: dict[str, Any],
    digits_dir: str = _DEFAULT_DIGITS_DIR,
) -> Optional[str]:
    """Trả chuỗi OCR thô (khớp ^-?\\d+(?:\\.\\d+)?$) của ô overlay, hoặc None."""
    # ocr_dx/ocr_w: vùng đọc riêng cho OCR (nếu có), không đổi vùng xóa/vẽ
    x_right = overlay.get("x", 0) + overlay.get("ocr_dx", 0)
    y_bot = overlay.get("y", 0)
    w_clear = overlay.get("ocr_w", overlay.get("w_clear", 50))
    bg_color = overlay.get("bg", "w")

    # Tính toán tọa độ ROI
    x_left = max(0, x_right - w_clear + 1)
    y_top = max(0, y_bot - _ROI_H + 1)

    # Giới hạn tọa độ trong ảnh
    h_img, w_img = img_arr.shape
    y_top = min(y_top, h_img - 1)
    y_bot = min(y_bot, h_img - 1)
    x_left = min(x_left, w_img - 1)
    x_right = min(x_right, w_img - 1)

    roi = img_arr[y_top: y_bot + 1, x_left: x_right + 1]
    if roi.size == 0:
        return None

    templates = _load_all_templates(bg_color, digits_dir)
    if not templates:
        return None

    return _scan_number(roi, templates)


def extract_overlay_value(
    img_arr: np.ndarray,
    overlay: dict[str, Any],
    digits_dir: str = _DEFAULT_DIGITS_DIR,
) -> Optional[float]:
    """
    Trích xuất giá trị số từ một vùng overlay cụ thể trên mảng ảnh đã được xử lý.

    Args:
        img_arr: Mảng numpy float32 (Grayscale) của ảnh màn hình.
        overlay: Dict cấu hình overlay (x, y, w_clear, bg).
        digits_dir: Thư mục chứa các chữ số mẫu.

    Returns:
        Optional[float]: Giá trị số nhận dạng được hoặc None.
    """
    text = extract_overlay_text(img_arr, overlay, digits_dir)
    if text is None:
        return None

    try:
        return float(text)
    except ValueError:
        return None


def read_screen_values(
    bmp_path: str,
    screen_id: str,
    digits_dir: str = _DEFAULT_DIGITS_DIR,
) -> dict[str, Optional[float]]:
    """
    Đọc tất cả các giá trị overlay từ một ảnh BMP của màn hình cụ thể.

    Args:
        bmp_path: Đường dẫn đến file ảnh BMP.
        screen_id: ID màn hình ('SD140', 'SD141', ...).
        digits_dir: Thư mục chứa ảnh mẫu chữ số.

    Returns:
        Dict mapping overlay_id → float (hoặc None nếu không đọc được).
    """
    if screen_id not in SCREENS:
        return {}

    screen = SCREENS[screen_id]
    overlays = screen.get("overlays", [])

    try:
        # Load và chuyển sang numpy array grayscale ngay từ đầu
        img = Image.open(bmp_path).convert("L")
        img_arr = np.array(img, dtype=np.float32)
    except Exception:
        return {ov.get("id", ""): None for ov in overlays}

    result: dict[str, Optional[float]] = {}
    for overlay in overlays:
        ov_id = overlay.get("id", "")
        if not ov_id:
            continue
        val = extract_overlay_value(img_arr, overlay, digits_dir)
        result[ov_id] = val

    return result


def _aggregate(values: list[Optional[float]], mode: str) -> Optional[float]:
    """
    Tổng hợp danh sách giá trị theo chế độ: 'first', 'max', 'min'.

    Args:
        values: Danh sách giá trị (có thể chứa None).
        mode: Phương thức tổng hợp.

    Returns:
        Giá trị tổng hợp hoặc None nếu tất cả đều None.
    """
    valid = [v for v in values if v is not None]
    if not valid:
        return None
    if mode == "first":
        return valid[0]
    if mode == "max":
        return max(valid)
    if mode == "min":
        return min(valid)
    return valid[0]


def _classify_bmp(path: str) -> Optional[str]:
    """Màn hình (SD14x) của một ảnh, hoặc None nếu không nhận diện/không mở được."""
    try:
        with Image.open(path) as im:
            return classify_kew_screen(im)[0]
    except Exception:
        return None


def _pick_screen_positions(sids: list[Optional[str]]) -> dict[str, Optional[int]]:
    """
    Chọn vị trí ảnh cho từng màn hình từ kết quả phân loại theo vị trí.

    Nhiều ảnh cùng màn: ưu tiên ảnh thuộc chuỗi liên tiếp (số màn tăng đúng 1) dài nhất,
    hòa thì ảnh đứng trước. Không có ảnh: dùng vị trí mặc định nếu ảnh ở đó không nhận
    diện được, ngược lại None.
    """
    nums = [None if s is None else SCREEN_OFFSET[s] for s in sids]
    chain_len: list[int] = []
    start = 0
    for i in range(1, len(nums) + 1):
        if (i < len(nums) and nums[i] is not None and nums[i - 1] is not None
                and nums[i] == nums[i - 1] + 1):
            continue
        chain_len.extend([i - start] * (i - start))
        start = i

    picked: dict[str, Optional[int]] = {}
    for screen_id, default_pos in SCREEN_OFFSET.items():
        cands = [i for i, s in enumerate(sids) if s == screen_id]
        if cands:
            picked[screen_id] = max(cands, key=lambda i: chain_len[i])
        elif default_pos < len(sids) and sids[default_pos] is None:
            picked[screen_id] = default_pos
        else:
            picked[screen_id] = None
    return picked


def read_device_ocr(
    bmp_indices: list[int | None],
    bmp_map: dict[int, str],
    digits_dir: str = _DEFAULT_DIGITS_DIR,
) -> tuple[dict[str, Optional[float]], list[str]]:
    """
    Nhận dạng thông số kỹ thuật từ bộ ảnh BMP đã được lọc.

    Màn hình của mỗi ảnh được nhận diện theo nội dung ảnh; vị trí trong danh sách chỉ
    dùng khi không nhận diện được.

    Args:
        bmp_indices: Danh sách các chỉ số ảnh thực tế (đã loại bỏ omit).
                     Phần tử thứ n chỉ là vị trí mặc định của SD14n
                     (0 là SD140, 1 là SD141, ...).
        bmp_map: Dict mapping chỉ số ảnh → đường dẫn file BMP.
        digits_dir: Thư mục chứa ảnh mẫu chữ số.

    Returns:
        tuple: (dict kết quả, list cảnh báo).
    """
    warnings: list[str] = []
    # Cache giá trị đọc từng màn hình: screen_id → {overlay_id: value}
    screen_cache: dict[str, dict[str, Optional[float]]] = {}

    # Phân loại mỗi ảnh đúng một lần
    sids: list[Optional[str]] = []
    for idx in bmp_indices:
        path = bmp_map.get(idx) if idx is not None else None
        sids.append(_classify_bmp(path) if path is not None and os.path.exists(path) else None)
    positions = _pick_screen_positions(sids)

    # Chỉ đọc các màn hình thực sự cần dùng, theo thứ tự cố định
    needed = {info[0] for info in FIELD_SCREEN_MAP.values()}
    needed_screens = [sid for sid in SCREEN_OFFSET if sid in needed]

    moved: list[str] = []
    missing: list[str] = []

    for screen_id in needed_screens:
        pos = positions[screen_id]
        bmp_idx = None if pos is None else bmp_indices[pos]
        if bmp_idx is None:
            screen_cache[screen_id] = {}
            missing.append(screen_id)
            continue

        if pos != SCREEN_OFFSET[screen_id]:
            moved.append(f"{screen_id} ← PS-SD{bmp_idx:03d}.BMP")

        bmp_path = bmp_map.get(bmp_idx)
        if bmp_path is None:
            warnings.append(
                f"Không tìm thấy ảnh PS-SD{bmp_idx:03d}.BMP cho màn hình {screen_id}."
            )
            screen_cache[screen_id] = {}
            continue

        if not os.path.exists(bmp_path):
            warnings.append(
                f"File ảnh PS-SD{bmp_idx:03d}.BMP không tồn tại tại: {bmp_path}"
            )
            screen_cache[screen_id] = {}
            continue

        screen_cache[screen_id] = read_screen_values(bmp_path, screen_id, digits_dir)

    if moved:
        warnings.append(
            "Thứ tự ảnh khác chuẩn SD140→SD145, đã chọn ảnh theo màn nhận diện được: "
            f"{', '.join(moved)}."
        )
    dup = [f"PS-SD{bmp_indices[i]:03d}.BMP" for i, s in enumerate(sids) if s == "SD140"]
    if len(dup) > 1:
        used = f"PS-SD{bmp_indices[positions['SD140']]:03d}.BMP"
        warnings.append(f"Có {len(dup)} ảnh màn SD140 ({', '.join(dup)}), dùng {used}.")
    for screen_id in missing:
        warnings.append(f"Thiếu ảnh màn {screen_id}, để trống các giá trị của màn này.")

    # Tổng hợp kết quả theo FIELD_SCREEN_MAP
    result: dict[str, Optional[float]] = {}
    for field_name, (screen_id, overlay_ids, agg_mode) in FIELD_SCREEN_MAP.items():
        sv = screen_cache.get(screen_id, {})
        raw_vals = [sv.get(ov_id) for ov_id in overlay_ids]
        # Nếu là tdd và có bất kỳ pha nào không đọc được (None), không điền (set val = None)
        if field_name == "tdd" and any(v is None for v in raw_vals):
            val = None
        else:
            val = _aggregate(raw_vals, agg_mode)
        result[field_name] = val
        if val is None:
            warnings.append(
                f"OCR: không đọc được giá trị '{field_name}'."
            )

    return result, warnings
