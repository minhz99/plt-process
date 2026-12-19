"""Bọc lõi Rust `plt_imgcore` (bắt buộc để xuất PNG, OCR chữ số KEW, nhận diện trang màu PDF). Không đọc biến môi trường."""
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

REQUIRED_API = ("convert_png", "encode_png")
RUST_SOURCE_FORMATS = {"JPEG", "PNG", "WEBP", "BMP", "TIFF"}
RUST_MODES = {"1", "L", "LA", "P", "RGB", "RGBA"}
PNG_UNAVAILABLE_MSG = "Máy chủ thiếu gói plt-imgcore để xuất PNG, chạy lại START.cmd"
OCR_UNAVAILABLE_MSG = "Máy chủ thiếu gói plt-imgcore 0.3.0 để nhận dạng chữ số KEW (OCR), chạy lại START.cmd"
PDF_COLOR_UNAVAILABLE_MSG = "Máy chủ thiếu gói plt-imgcore 0.3.0 để nhận diện trang màu PDF, chạy lại START.cmd"


class ImgcoreMissingError(RuntimeError):
    """Thiếu plt_imgcore hoặc lõi quá cũ cho chức năng bắt buộc dùng Rust."""


def require(core, name, msg):
    """Trả hàm `name` của lõi; None/thiếu thuộc tính -> ImgcoreMissingError(msg)."""
    fn = getattr(core, name, None)
    if fn is None:
        raise ImgcoreMissingError(msg)
    return fn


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
    return _core is not None and all(hasattr(_core, n) for n in REQUIRED_API)


def _version():
    if _core is None:
        return None
    try:
        return _core.version()
    except Exception:
        return None


def status():
    err = None
    if IMPORT_ERROR is not None:
        err = str(IMPORT_ERROR)
    elif _core is not None and not available():
        err = f"plt_imgcore {_version()} quá cũ, cần >= 0.2.0"
    return {"available": available(), "version": _version(), "import_error": err}


def skip_reason(*, img_format, mode, n_frames, has_icc, strip_metadata):
    """Lý do không dùng đường nhanh convert_png (None = đủ điều kiện)."""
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
    return None


def convert_png(data, max_width, max_height, auto_orient):
    out, w, h, resized, had_exif = _core.convert_png(
        data, int(max_width), int(max_height), bool(auto_orient))
    return RustEncoded(data=bytes(out), width=int(w), height=int(h),
                       resized=bool(resized), had_exif=bool(had_exif))


def encode_png(raw, width, height, channels, icc=None, exif=None):
    try:
        return bytes(_core.encode_png(raw, int(width), int(height), int(channels), icc, exif))
    except ValueError as e:
        raise RuntimeError(f"plt_imgcore.encode_png: {e}") from e


if available():
    logger.info("plt_imgcore (Rust) khả dụng: %s", status())
else:
    logger.warning("plt_imgcore (Rust) không khả dụng, xuất PNG / OCR chữ số KEW / nhận diện trang màu PDF sẽ báo lỗi: %s",
                   status()["import_error"])
