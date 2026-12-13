"""Sửa toàn bộ ảnh KEW 6315 trong file .docx (hàm thuần + CLI)."""
import argparse
import io
import json
import os
import sys
import zipfile
import zlib
from dataclasses import dataclass, field

from PIL import Image

from modules.image.image_api import clear_time_area, fix_ct_reversal_in_sd140_pil
from modules.image.kew_screen_classifier import KEW_SIZE, classify_kew_screen

TIME_MODES = ("keep", "clear")
_DEFAULT_STATIC = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'static')
)


@dataclass
class DocxFixStats:
    images_total: int = 0
    images_kew: int = 0
    ct_fixed: int = 0
    time_cleared: int = 0
    images_error: int = 0
    by_screen: dict = field(default_factory=dict)

    def to_dict(self):
        return {
            "images_total": self.images_total,
            "images_kew": self.images_kew,
            "ct_fixed": self.ct_fixed,
            "time_cleared": self.time_cleared,
            "images_error": self.images_error,
            "by_screen": dict(self.by_screen),
        }


def fix_docx_kew_images(src, *, fix_ct=True, time_mode="keep", static_dir=None):
    if time_mode not in TIME_MODES:
        raise ValueError(f"time_mode không hợp lệ: {time_mode}")
    static_dir = static_dir or _DEFAULT_STATIC
    digits_dir = os.path.join(static_dir, 'digits')
    digits_ocr_dir = os.path.join(static_dir, 'digits-ocr')
    icons_dir = os.path.join(static_dir, 'time-icons')
    screens_dir = os.path.join(static_dir, 'kew-screens')

    if isinstance(src, (bytes, bytearray)):
        src = io.BytesIO(src)
    bad = ValueError("File không phải .docx hợp lệ")
    try:
        zin = zipfile.ZipFile(src)
    except (zipfile.BadZipFile, OSError):
        raise bad from None

    stats = DocxFixStats()
    out_buf = io.BytesIO()
    with zin:
        if 'word/document.xml' not in zin.namelist():
            raise bad
        with zipfile.ZipFile(out_buf, 'w', zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                if info.is_dir():
                    data = b''
                else:
                    try:
                        data = zin.read(info)
                    except (zipfile.BadZipFile, zlib.error, RuntimeError,
                            NotImplementedError, EOFError):
                        raise ValueError(
                            f"File .docx bị hỏng (entry {info.filename})") from None
                if not info.is_dir() and info.filename.startswith('word/media/'):
                    data = _process_media(data, stats, fix_ct, time_mode,
                                          digits_dir, digits_ocr_dir, icons_dir, screens_dir)
                zout.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    return out_buf.getvalue(), stats


def _process_media(data, stats, fix_ct, time_mode, digits_dir, digits_ocr_dir, icons_dir, screens_dir):
    try:
        im = Image.open(io.BytesIO(data))  # chỉ đọc header
    except Exception:
        return data  # không phải ảnh: không đếm
    stats.images_total += 1
    fmt = im.format
    if fmt not in ("PNG", "BMP") or im.size != KEW_SIZE:
        return data  # không load(), không classify
    try:
        im.load()
        sid, _ = classify_kew_screen(im, screens_dir)
        if sid is None:
            return data
        stats.images_kew += 1
        stats.by_screen[sid] = stats.by_screen.get(sid, 0) + 1
        rgb = im.convert("RGB")
        ct_ok = time_ok = False
        if fix_ct and sid == "SD140":
            ct_ok = bool(fix_ct_reversal_in_sd140_pil(rgb, digits_dir, digits_ocr_dir))
        if time_mode == "clear":
            clear_time_area(rgb, icons_dir)
            time_ok = True
        if not (ct_ok or time_ok):
            return data
        buf = io.BytesIO()
        rgb.save(buf, format=fmt)
        out = buf.getvalue()
    except FileNotFoundError:
        raise  # thiếu tài nguyên server -> route 500
    except Exception:
        stats.images_error += 1
        return data  # giữ nguyên byte gốc ảnh lỗi
    stats.ct_fixed += ct_ok
    stats.time_cleared += time_ok
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m modules.image.docx_kew_fix")
    ap.add_argument("input")
    ap.add_argument("-o", "--output")
    ap.add_argument("--no-ct", action="store_true")
    ap.add_argument("--time", choices=TIME_MODES, default="keep")
    args = ap.parse_args(argv)

    src = os.path.abspath(args.input)
    if args.output:
        dst = os.path.abspath(args.output)
    else:
        stem = os.path.splitext(os.path.basename(src))[0]
        dst = os.path.join(os.path.dirname(src), f"{stem} - da sua.docx")
    if os.path.normcase(dst) == os.path.normcase(src):
        print("Lỗi: không được ghi đè file đầu vào", file=sys.stderr)
        return 2
    try:
        out, stats = fix_docx_kew_images(src, fix_ct=not args.no_ct, time_mode=args.time)
    except (ValueError, FileNotFoundError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 1
    with open(dst, 'wb') as fh:
        fh.write(out)
    print(json.dumps(stats.to_dict(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
