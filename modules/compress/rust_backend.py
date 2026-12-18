"""Bọc lõi Rust `plt_imgcore` (tùy chọn). Không có thì app dùng Pillow."""
import logging
import os
from dataclasses import dataclass

logger = logging.getLogger(__name__)

ENV_FLAG = "PLT_COMPRESS_RUST"
ENV_MIN_PIXELS = "PLT_COMPRESS_RUST_MIN_PIXELS"
DEFAULT_MIN_PIXELS = 4096
ENV_FORMATS = "PLT_COMPRESS_RUST_FORMATS"
VALID_RUST_FORMATS = {"jpg", "png", "webp", "avif"}
DEFAULT_RUST_FORMATS = {"png"}
RUST_SOURCE_FORMATS = {"JPEG", "PNG", "WEBP", "BMP", "TIFF"}
RUST_MODES = {"1", "L", "LA", "P", "RGB", "RGBA"}

try:
    import plt_imgcore as _core
    IMPORT_ERROR = None
except Exception as e:  # ImportError, OSError (DLL trên Windows)...
    _core, IMPORT_ERROR = None, e


@dataclass(frozen=True)
class RustEncoded:
    data: bytes
    width: int
    height: int
    resized: bool
    had_exif: bool


def available():
    return _core is not None


def enabled():
    if not available():
        return False
    v = os.environ.get(ENV_FLAG)
    if v is not None and v.strip().lower() in ("0", "false", "no", "off"):
        return False
    return True


def min_pixels():
    raw = os.environ.get(ENV_MIN_PIXELS)
    if raw is None:
        return DEFAULT_MIN_PIXELS
    try:
        return max(0, int(raw.strip()))
    except (ValueError, TypeError):
        return DEFAULT_MIN_PIXELS


def rust_formats():
    """Tập định dạng ĐÍCH được phép đi Rust (đọc env mỗi lần gọi)."""
    raw = os.environ.get(ENV_FORMATS)
    if raw is None:
        return set(DEFAULT_RUST_FORMATS)
    out = set()
    for part in raw.split(","):
        p = part.strip().lower()
        if p == "jpeg":
            p = "jpg"
        if p in VALID_RUST_FORMATS:
            out.add(p)
    return out or set(DEFAULT_RUST_FORMATS)


def has_avif():
    if not available():
        return False
    try:
        return bool(_core.has_avif())
    except Exception:
        return False


def _version():
    if not available():
        return None
    try:
        return _core.version()
    except Exception:
        return None


def status():
    return {
        "available": available(),
        "enabled": enabled(),
        "version": _version(),
        "avif": has_avif(),
        "min_pixels": min_pixels(),
        "rust_formats": sorted(rust_formats()),
        "import_error": str(IMPORT_ERROR) if IMPORT_ERROR is not None else None,
    }


def skip_reason(*, img_format, mode, n_frames, has_icc, strip_metadata, fmt, width, height, min_px):
    """Lý do không dùng Rust (None = đủ điều kiện)."""
    if not strip_metadata:
        return "strip_metadata=False"
    if img_format not in RUST_SOURCE_FORMATS:
        return f"định dạng nguồn {img_format}"
    if mode not in RUST_MODES:
        return f"mode {mode}"
    if n_frames > 1:
        return "nhiều khung hình"
    if has_icc:
        return "icc_profile"
    if fmt not in rust_formats():
        return f"đích {fmt} không nằm trong {ENV_FORMATS}"
    if fmt == "avif" and not has_avif():
        return "lõi Rust không có AVIF"
    if width * height < min_px:
        return f"ảnh nhỏ hơn {min_px} px"
    return None


def encode(data, fmt, quality, max_width, max_height, auto_orient):
    out, w, h, resized, had_exif = _core.convert(
        data, fmt, int(quality), int(max_width), int(max_height), bool(auto_orient))
    return RustEncoded(data=bytes(out), width=int(w), height=int(h),
                       resized=bool(resized), had_exif=bool(had_exif))


if _core is not None:
    logger.info("plt_imgcore (Rust) khả dụng: %s", status())
else:
    logger.info("plt_imgcore (Rust) không khả dụng, dùng Pillow: %s", IMPORT_ERROR)
