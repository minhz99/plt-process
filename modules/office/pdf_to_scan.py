"""Chuyển PDF thành bản "scan": render từng trang thành ảnh rồi ghép lại thành PDF chỉ chứa ảnh.

Bản đầu ra không còn lớp chữ, font, metadata, link, form, annotation hay outline.
Dùng như thư viện (`scan_pdf_bytes`, `scan_pdf_file`) hoặc CLI:
    python -m modules.office.pdf_to_scan <tệp|thư mục> [-o đích] [--dpi 150] [--quality 80] [--png] [--gray]
"""
import argparse
import io
import math
import os
import sys
import tempfile
import threading
import zlib
from pathlib import Path

PDF_EXTENSIONS = {'.pdf'}
DEFAULT_DPI = 150
MIN_DPI = 72
MAX_DPI = 300
DEFAULT_QUALITY = 80
MIN_QUALITY = 1
MAX_QUALITY = 95
MAX_PAGE_PIXELS = 40_000_000     # trần số điểm ảnh/trang, chống tràn RAM (A0 @300dpi ~ 139M)
SCAN_SUFFIX = '_scan'            # a.pdf -> a_scan.pdf
_PDFIUM_LOCK = threading.Lock()  # PDFium không thread-safe (Waitress chạy đa luồng)


class PdfToScanError(RuntimeError):
    """Lỗi chung khi chuyển PDF sang scan."""


class PdfPasswordError(PdfToScanError):
    """PDF có mật khẩu mở."""


class PdfInvalidError(PdfToScanError):
    """Không phải PDF / hỏng / 0 trang / kích thước trang không hợp lệ."""


def validate_options(dpi, quality) -> None:
    if isinstance(dpi, bool) or not isinstance(dpi, int) or not (MIN_DPI <= dpi <= MAX_DPI):
        raise ValueError(f'DPI phải trong khoảng {MIN_DPI}-{MAX_DPI} (số nguyên), nhận được: {dpi!r}')
    if isinstance(quality, bool) or not isinstance(quality, int) or not (MIN_QUALITY <= quality <= MAX_QUALITY):
        raise ValueError(f'Chất lượng phải trong khoảng {MIN_QUALITY}-{MAX_QUALITY} (số nguyên), nhận được: {quality!r}')


def _is_password_error(e: Exception) -> bool:
    return getattr(e, 'err_code', None) == 4 or 'password' in str(e).lower()


def _write_image_pdf(pages) -> bytes:
    """Ghi PDF tối giản. pages: list of (w_pt, h_pt, w_px, h_px, colorspace, filter, stream_bytes)."""
    n = len(pages)
    out = io.BytesIO()
    offsets = {}
    out.write(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')

    def put(num: int, body: bytes):
        offsets[num] = out.tell()
        out.write(b'%d 0 obj\n' % num + body + b'\nendobj\n')

    kids = ' '.join(f'{3 + 3 * k} 0 R' for k in range(n))
    put(1, b'<< /Type /Catalog /Pages 2 0 R >>')
    put(2, f'<< /Type /Pages /Kids [{kids}] /Count {n} >>'.encode('ascii'))
    for k, (w_pt, h_pt, w_px, h_px, cs, flt, stream) in enumerate(pages):
        pg, cnt, img = 3 + 3 * k, 4 + 3 * k, 5 + 3 * k
        W, H = f'{w_pt:.4f}', f'{h_pt:.4f}'
        put(pg, (f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W} {H}] '
                 f'/Resources << /XObject << /Im0 {img} 0 R >> >> /Contents {cnt} 0 R >>').encode('ascii'))
        content = f'q {W} 0 0 {H} 0 0 cm /Im0 Do Q'.encode('ascii')
        put(cnt, f'<< /Length {len(content)} >>\nstream\n'.encode('ascii') + content + b'\nendstream')
        put(img, (f'<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} /ColorSpace {cs} '
                  f'/BitsPerComponent 8 /Filter {flt} /Length {len(stream)} >>\nstream\n').encode('ascii')
                 + stream + b'\nendstream')

    total = 2 + 3 * n
    xref_pos = out.tell()
    out.write(f'xref\n0 {total + 1}\n'.encode('ascii'))
    out.write(b'0000000000 65535 f \n')
    for num in range(1, total + 1):
        out.write(f'{offsets[num]:010d} 00000 n \n'.encode('ascii'))
    out.write(f'trailer\n<< /Size {total + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n'.encode('ascii'))
    return out.getvalue()


def _fit_scale(w_pt: float, h_pt: float, dpi: int, max_pixels: int = None) -> float:
    """Trả scale để ceil(w_pt*scale) * ceil(h_pt*scale) <= max_pixels (khớp cách pypdfium2 tính kích thước ảnh)."""
    if max_pixels is None:
        max_pixels = MAX_PAGE_PIXELS

    def px(s):
        return math.ceil(w_pt * s) * math.ceil(h_pt * s)

    scale = dpi / 72
    if px(scale) <= max_pixels:
        return scale
    s0 = math.sqrt(max_pixels / (w_pt * h_pt))
    tw = max(1, math.floor(w_pt * s0))
    th = max(1, math.floor(h_pt * s0))
    scale = min(tw / w_pt, th / h_pt)
    for _ in range(100):
        if px(scale) <= max_pixels:
            return scale
        scale *= (1 - 1e-6)
    raise PdfToScanError('Không thể thu nhỏ trang về giới hạn điểm ảnh cho phép')


def scan_pdf_bytes(data: bytes, *, dpi=DEFAULT_DPI, quality=DEFAULT_QUALITY,
                   gray=False, png=False, name='PDF') -> bytes:
    validate_options(dpi, quality)
    if not data:
        raise PdfInvalidError(f'Tệp PDF rỗng: {name}')
    if b'%PDF-' not in data[:1024]:
        raise PdfInvalidError(f'Tệp không phải PDF: {name}')
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise PdfToScanError('Chưa cài pypdfium2 (pip install pypdfium2)')

    pages = []
    with _PDFIUM_LOCK:
        try:
            pdf = pdfium.PdfDocument(data)
        except Exception as e:
            if _is_password_error(e):
                raise PdfPasswordError(
                    f'Tệp PDF được bảo vệ bằng mật khẩu, không thể chuyển sang bản scan: {name}') from e
            raise PdfInvalidError(f'Tệp PDF bị hỏng hoặc không đọc được: {e}') from e
        try:
            if len(pdf) == 0:
                raise PdfInvalidError('PDF không có trang nào')
            try:
                pdf.init_forms()
            except Exception:
                pass
            for i in range(len(pdf)):
                page = pdf[i]
                try:
                    w_pt, h_pt = page.get_size()
                    if not (w_pt > 0 and h_pt > 0):
                        raise PdfInvalidError(f'Trang {i + 1} có kích thước không hợp lệ')
                    scale = _fit_scale(w_pt, h_pt, dpi)
                    try:
                        img = page.render(scale=scale, draw_annots=True).to_pil()
                        img = img.convert('L') if gray else img.convert('RGB')
                        if img.width * img.height > MAX_PAGE_PIXELS:
                            # Lưới an toàn: phiên bản pypdfium2 khác có thể tính kích thước khác
                            from PIL import Image
                            f = math.sqrt(MAX_PAGE_PIXELS / (img.width * img.height))
                            img = img.resize((max(1, math.floor(img.width * f)),
                                              max(1, math.floor(img.height * f))), Image.LANCZOS)
                            if img.width * img.height > MAX_PAGE_PIXELS:
                                raise PdfToScanError(
                                    f'Trang {i + 1} vượt quá giới hạn điểm ảnh cho phép')
                        if png:
                            flt, stream = '/FlateDecode', zlib.compress(img.tobytes(), 6)
                        else:
                            buf = io.BytesIO()
                            img.save(buf, 'JPEG', quality=quality, optimize=True)
                            flt, stream = '/DCTDecode', buf.getvalue()
                        cs = '/DeviceGray' if gray else '/DeviceRGB'
                        pages.append((w_pt, h_pt, img.width, img.height, cs, flt, stream))
                        del img
                    except PdfToScanError:
                        raise
                    except Exception as e:
                        raise PdfToScanError(f'Lỗi render trang {i + 1}: {e}') from e
                finally:
                    page.close()
        finally:
            pdf.close()
    return _write_image_pdf(pages)


def _default_dst_name(src: Path) -> str:
    return f'{src.stem}{SCAN_SUFFIX}.pdf'


def scan_pdf_file(src, dst=None, *, dpi=DEFAULT_DPI, quality=DEFAULT_QUALITY,
                  gray=False, png=False) -> str:
    src = Path(src)
    if not src.is_file():
        raise FileNotFoundError(f'Không tìm thấy tệp: {src}')
    if src.suffix.lower() not in PDF_EXTENSIONS:
        raise ValueError(f'Chỉ hỗ trợ tệp PDF (.pdf): {src.name}')
    if dst is None:
        dst_path = src.parent / _default_dst_name(src)
    else:
        dst_path = Path(dst)
        if dst_path.is_dir():
            dst_path = dst_path / _default_dst_name(src)
    if dst_path.resolve() == src.resolve():
        raise ValueError('Tệp đích trùng với tệp nguồn')
    if dst_path.is_dir():
        raise ValueError(f'Đích là thư mục: {dst_path}')
    validate_options(dpi, quality)

    result = scan_pdf_bytes(src.read_bytes(), dpi=dpi, quality=quality, gray=gray, png=png, name=src.name)

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, dir=str(dst_path.parent), suffix='.tmp') as tf:
            tmp_name = tf.name
            tf.write(result)
        os.replace(tmp_name, dst_path)
        tmp_name = None
    finally:
        if tmp_name and os.path.exists(tmp_name):
            try:
                os.remove(tmp_name)
            except OSError:
                pass
    return str(dst_path.resolve())


def collect_pdf_files(folder):
    """Không đệ quy. Trả (giữ, bỏ): bỏ các tệp có stem kết thúc bằng _scan."""
    files = sorted((p for p in Path(folder).iterdir()
                    if p.is_file() and p.suffix.lower() in PDF_EXTENSIONS), key=lambda p: p.name)
    keep = [p for p in files if not p.stem.lower().endswith(SCAN_SUFFIX)]
    skipped = [p for p in files if p.stem.lower().endswith(SCAN_SUFFIX)]
    return keep, skipped


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Chuyển PDF thành bản scan (chỉ chứa ảnh).')
    ap.add_argument('input', help='Tệp PDF hoặc thư mục chứa PDF')
    ap.add_argument('-o', '--output', help='Tệp/thư mục đích')
    ap.add_argument('--dpi', type=int, default=DEFAULT_DPI)
    ap.add_argument('--quality', type=int, default=DEFAULT_QUALITY)
    ap.add_argument('--png', action='store_true', help='Nén không mất dữ liệu, file nặng hơn')
    ap.add_argument('--gray', action='store_true', help='Ảnh xám')
    args = ap.parse_args(argv)

    try:
        validate_options(args.dpi, args.quality)
    except ValueError as e:
        print(f'Lỗi: {e}', file=sys.stderr)
        return 2

    inp = Path(args.input)
    if not inp.exists():
        print(f'Lỗi: Không tìm thấy đường dẫn: {inp}', file=sys.stderr)
        return 2

    opts = dict(dpi=args.dpi, quality=args.quality, gray=args.gray, png=args.png)
    if inp.is_file():
        try:
            print(scan_pdf_file(inp, args.output, **opts))
            return 0
        except (ValueError, FileNotFoundError, PdfToScanError) as e:
            print(f'Lỗi: {e}', file=sys.stderr)
            return 1

    keep, skipped = collect_pdf_files(inp)
    for p in skipped:
        print(f'Cảnh báo: bỏ qua {p.name} (đã là bản scan)', file=sys.stderr)
    if not keep:
        print(f'Không có tệp PDF nào trong thư mục: {inp}', file=sys.stderr)
        return 2
    outdir = None
    if args.output:
        outdir = Path(args.output)
        outdir.mkdir(parents=True, exist_ok=True)
    ok = 0
    for p in keep:
        try:
            dst = (outdir / _default_dst_name(p)) if outdir else None
            print(scan_pdf_file(p, dst, **opts))
            ok += 1
        except (ValueError, FileNotFoundError, PdfToScanError) as e:
            print(f'Lỗi ({p.name}): {e}', file=sys.stderr)
    print(f'Đã chuyển {ok}/{len(keep)} tệp')
    return 0 if ok == len(keep) else 1


if __name__ == '__main__':
    sys.exit(main())
