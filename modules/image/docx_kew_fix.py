"""Sửa toàn bộ ảnh KEW 6315 trong file .docx (hàm thuần + CLI)."""
import argparse
import io
import json
import datetime as _dt
import os
import re
import sys
import zipfile
import zlib
from collections.abc import Mapping
from dataclasses import dataclass, field

from PIL import Image

from modules.image.image_api import clear_time_area, fix_ct_reversal_in_sd140_pil
from modules.image.kew_screen_classifier import KEW_SIZE, classify_kew_screen
from modules.image.kew_time import (
    load_time_digit_templates, read_kew_time, write_kew_time, apply_time_edit,
)

TIME_MODES = ("keep", "clear", "shift", "set")
MAX_SHIFT_DAYS = 3650
_SET_RULES = {  # tên trường: (độ dài tối đa, độ dài tối thiểu, giá trị min, max)
    'dd': (2, 1, 1, 31), 'mo': (2, 1, 1, 12), 'yyyy': (4, 4, 2000, 2099),
    'hh': (2, 1, 0, 23), 'mi': (2, 1, 0, 59), 'ss': (2, 1, 0, 59),
}
_SET_LABELS = {'dd': 'ngày', 'mo': 'tháng', 'yyyy': 'năm', 'hh': 'giờ', 'mi': 'phút', 'ss': 'giây'}
_SHIFT_LABELS = {'days': 'ngày', 'hours': 'giờ', 'minutes': 'phút'}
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
    time_changed: int = 0
    time_unreadable: int = 0
    time_invalid: int = 0
    by_screen: dict = field(default_factory=dict)

    def to_dict(self):
        return {
            "images_total": self.images_total,
            "images_kew": self.images_kew,
            "ct_fixed": self.ct_fixed,
            "time_cleared": self.time_cleared,
            "images_error": self.images_error,
            "time_changed": self.time_changed,
            "time_unreadable": self.time_unreadable,
            "time_invalid": self.time_invalid,
            "by_screen": dict(self.by_screen),
        }


def parse_time_options(time_mode, values):
    """Đọc tham số dời/đặt giờ từ form hoặc CLI -> (timedelta | None, dict | None).

    Lỗi -> ValueError (thông báo tiếng Việt).
    """
    if time_mode not in TIME_MODES:
        raise ValueError(f"time_mode không hợp lệ: {time_mode}")
    if time_mode in ("keep", "clear"):
        return None, None

    def raw(key):
        v = values.get(key, "")
        return "" if v is None else str(v).strip()

    if time_mode == "shift":
        nums = {}
        for unit in ("days", "hours", "minutes"):
            v = raw(f"shift_{unit}")
            if v == "":
                nums[unit] = 0
            elif re.fullmatch(r"[+-]?\d{1,7}", v):
                nums[unit] = int(v)
            else:
                raise ValueError(f"Độ lệch {_SHIFT_LABELS[unit]} không hợp lệ: phải là số nguyên")
        delta = _dt.timedelta(days=nums["days"], hours=nums["hours"], minutes=nums["minutes"])
        if delta == _dt.timedelta(0):
            raise ValueError("Chưa nhập độ lệch thời gian")
        if abs(delta) > _dt.timedelta(days=MAX_SHIFT_DAYS):
            raise ValueError(f"Độ lệch tối đa {MAX_SHIFT_DAYS} ngày")
        return delta, None

    fields = {}
    for name, (maxlen, minlen, lo, hi) in _SET_RULES.items():
        v = raw(f"set_{name}")
        if v == "":
            continue
        if not (v.isascii() and v.isdigit()) or not (minlen <= len(v) <= maxlen):
            raise ValueError(f"Giá trị {_SET_LABELS[name]} không hợp lệ")
        n = int(v)
        if not (lo <= n <= hi):
            raise ValueError(f"Giá trị {_SET_LABELS[name]} phải trong khoảng {lo}-{hi}")
        fields[name] = n
    if not fields:
        raise ValueError("Chưa nhập trường thời gian cần đặt")
    return None, fields


def fix_docx_kew_images(src, *, fix_ct=True, time_mode="keep", static_dir=None,
                        time_shift=None, time_set=None):
    if time_mode not in TIME_MODES:
        raise ValueError(f"time_mode không hợp lệ: {time_mode}")
    if time_mode == "shift" and (time_shift is None or time_shift == _dt.timedelta(0)):
        raise ValueError("Chưa nhập độ lệch thời gian")
    if time_mode == "set" and not time_set:
        raise ValueError("Chưa nhập trường thời gian cần đặt")
    static_dir = static_dir or _DEFAULT_STATIC
    digits_dir = os.path.join(static_dir, 'digits')
    digits_ocr_dir = os.path.join(static_dir, 'digits-ocr')
    icons_dir = os.path.join(static_dir, 'time-icons')
    screens_dir = os.path.join(static_dir, 'kew-screens')
    time_digits_dir = os.path.join(static_dir, 'time-digits')
    if time_mode in ("shift", "set"):
        load_time_digit_templates(time_digits_dir)  # thiếu tài nguyên -> FileNotFoundError
    edit = (time_shift, time_set)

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
                                          digits_dir, digits_ocr_dir, icons_dir, screens_dir,
                                          time_digits_dir, edit)
                zout.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    return out_buf.getvalue(), stats


def _process_media(data, stats, fix_ct, time_mode, digits_dir, digits_ocr_dir, icons_dir, screens_dir,
                   time_digits_dir=None, edit=(None, None)):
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
        unreadable = invalid = 0
        if fix_ct and sid == "SD140":
            ct_ok = bool(fix_ct_reversal_in_sd140_pil(rgb, digits_dir, digits_ocr_dir))
        if time_mode == "clear":
            clear_time_area(rgb, icons_dir)
            time_ok = True
        elif time_mode in ("shift", "set"):
            time_shift, time_set = edit
            old = read_kew_time(rgb, time_digits_dir)
            if old is None:
                unreadable = 1
            else:
                if time_mode == "shift":
                    new = apply_time_edit(old, shift=time_shift)
                else:
                    new = apply_time_edit(old, set_fields=time_set)
                if new is None:
                    invalid = 1
                elif new != old:
                    write_kew_time(rgb, new, time_digits_dir)
                    if read_kew_time(rgb, time_digits_dir) != new:
                        raise RuntimeError("khứ hồi giờ sai")
                    time_ok = True
        if not (ct_ok or time_ok):
            stats.time_unreadable += unreadable
            stats.time_invalid += invalid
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
    if time_mode == "clear":
        stats.time_cleared += time_ok
    else:
        stats.time_changed += time_ok
    stats.time_unreadable += unreadable
    stats.time_invalid += invalid
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m modules.image.docx_kew_fix")
    ap.add_argument("input")
    ap.add_argument("-o", "--output")
    ap.add_argument("--no-ct", action="store_true")
    ap.add_argument("--time", choices=TIME_MODES, default="keep")
    ap.add_argument("--shift-days", default="", help="dời ngày; số âm viết dạng --shift-days=-1")
    ap.add_argument("--shift-hours", default="", help="dời giờ; số âm viết dạng --shift-hours=-2")
    ap.add_argument("--shift-minutes", default="", help="dời phút; số âm viết dạng --shift-minutes=-15")
    for name in ("dd", "mo", "yyyy", "hh", "mi", "ss"):
        ap.add_argument(f"--set-{name}", default="", help=f"đặt cố định {_SET_LABELS[name]} (để trống = giữ)")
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
    values = {
        "shift_days": args.shift_days, "shift_hours": args.shift_hours,
        "shift_minutes": args.shift_minutes,
        "set_dd": args.set_dd, "set_mo": args.set_mo, "set_yyyy": args.set_yyyy,
        "set_hh": args.set_hh, "set_mi": args.set_mi, "set_ss": args.set_ss,
    }
    try:
        time_shift, time_set = parse_time_options(args.time, values)
        out, stats = fix_docx_kew_images(src, fix_ct=not args.no_ct, time_mode=args.time,
                                         time_shift=time_shift, time_set=time_set)
    except (ValueError, FileNotFoundError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 1
    with open(dst, 'wb') as fh:
        fh.write(out)
    print(json.dumps(stats.to_dict(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
