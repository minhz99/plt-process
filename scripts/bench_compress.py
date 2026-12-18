"""So sánh tốc độ/dung lượng: Pillow vs lõi Rust (plt_imgcore).

python scripts/bench_compress.py [--images DIR] [--formats jpg,png,webp,avif]
       [--quality 80] [--max-width 0] [--max-height 0] [--repeat 3]
"""
import argparse
import io
import os
import random
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PIL import Image  # noqa: E402

from modules.compress import compress_api, rust_backend  # noqa: E402

EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tif', '.tiff', '.avif'}


def _photo(w, h, mode='RGB'):
    rnd = random.Random(1)
    base = Image.linear_gradient('L').resize((w, h))
    r = base
    g = base.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    b = base.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    img = Image.merge('RGB', (r, g, b))
    noise = Image.effect_noise((w, h), 12)
    img = Image.blend(img, Image.merge('RGB', (noise, noise, noise)), 0.15)
    for _ in range(40):
        x, y = rnd.randrange(w), rnd.randrange(h)
        img.paste((rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)),
                  (x, y, min(w, x + 60), min(h, y + 60)))
    if mode == 'RGBA':
        img = img.convert('RGBA')
        img.putalpha(base.transpose(Image.Transpose.FLIP_LEFT_RIGHT))
    return img


def _encode(img, fmt, **kw):
    b = io.BytesIO()
    img.save(b, format=fmt, **kw)
    return b.getvalue()


def synthetic():
    return [
        ('jpeg_2400x1600', _encode(_photo(2400, 1600), 'JPEG', quality=90)),
        ('png_rgba_1200x900', _encode(_photo(1200, 900, 'RGBA'), 'PNG')),
        ('webp_1600x1200', _encode(_photo(1600, 1200), 'WEBP', quality=90)),
        ('bmp_800x600', _encode(_photo(800, 600), 'BMP')),
    ]


def load_dir(d):
    out = []
    for n in sorted(os.listdir(d)):
        if os.path.splitext(n)[1].lower() in EXTS:
            with open(os.path.join(d, n), 'rb') as f:
                out.append((n, f.read()))
    return out


def median_ms(fn, repeat):
    ts, res = [], None
    for _ in range(repeat):
        t = time.perf_counter()
        res = fn()
        ts.append((time.perf_counter() - t) * 1000)
    return statistics.median(ts), res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--images')
    ap.add_argument('--formats', default='jpg,png,webp,avif')
    ap.add_argument('--quality', type=int, default=80)
    ap.add_argument('--max-width', type=int, default=0)
    ap.add_argument('--max-height', type=int, default=0)
    ap.add_argument('--repeat', type=int, default=3)
    ap.add_argument('--rust-formats', default='jpg,png,webp,avif',
                    help='ép PLT_COMPRESS_RUST_FORMATS khi đo (mặc định: cả 4 định dạng)')
    a = ap.parse_args()
    os.environ[rust_backend.ENV_FORMATS] = a.rust_formats
    repeat = max(1, a.repeat)

    print(f"rust_backend.status() = {rust_backend.status()}  | CPU = {os.cpu_count()}")
    has_rust = rust_backend.available()
    if not has_rust:
        print("Chưa có lõi Rust. Build: pip install maturin && pip install ./rust/plt_imgcore "
              "(xem docs/huong-dan-rust-compress.md). Chỉ chạy cột Pillow.")

    images = load_dir(a.images) if a.images else synthetic()
    fmts = [f.strip() for f in a.formats.split(',') if f.strip()]
    skipped = []
    rows = []
    for name, data in images:
        try:
            im = Image.open(io.BytesIO(data))
            size = f"{im.width}x{im.height}"
        except Exception:
            size = '?'
        for fmt in fmts:
            try:
                if fmt == 'avif' and not compress_api._avif_supported():
                    if fmt not in skipped:
                        skipped.append(fmt)
                    continue
                opts = compress_api.ConvertOptions(fmt=compress_api.normalize_format(fmt), quality=a.quality,
                                                   max_width=a.max_width, max_height=a.max_height,
                                                   keep_policy='any')
                p_ms, p_res = median_ms(lambda: compress_api._convert_image_pillow(data, name, opts), repeat)
                p_kb = p_res.output_size / 1024
                p_keep = p_res.kept_original
                r_ms = r_kb = None
                r_keep = None
                if has_rust:
                    r_ms, r_res = median_ms(lambda: compress_api._convert_image_rust(data, name, opts, min_px=0),
                                            repeat)
                    if r_res is None:
                        r_ms = None
                    else:
                        r_kb = r_res.output_size / 1024
                        r_keep = r_res.kept_original
                rows.append((name, size, fmt, p_ms, r_ms, p_kb, r_kb, p_keep, r_keep))
            except Exception as e:
                print(f"! {name} -> {fmt}: lỗi {e}")

    hdr = ("Ảnh", "KT gốc", "Định dạng", "Pillow ms", "Rust ms", "x nhanh", "Pillow KB", "Rust KB", "Δ%", "Giữ gốc P", "Giữ gốc R")
    table = []
    tp = tr = 0.0
    kp = kr = 0.0
    yn = lambda v: '-' if v is None else ('có' if v else 'không')
    for name, size, fmt, p_ms, r_ms, p_kb, r_kb, p_keep, r_keep in rows:
        if r_ms is None:
            table.append((name, size, fmt, f"{p_ms:.1f}", "fallback", "-", f"{p_kb:.1f}", "-", "-", yn(p_keep), "-"))
            continue
        tp += p_ms
        tr += r_ms
        kp += p_kb
        kr += r_kb
        table.append((name, size, fmt, f"{p_ms:.1f}", f"{r_ms:.1f}", f"{p_ms / r_ms:.2f}",
                      f"{p_kb:.1f}", f"{r_kb:.1f}", f"{(r_kb - p_kb) / p_kb * 100:+.1f}" if p_kb else "-",
                      yn(p_keep), yn(r_keep)))
    if tr > 0:
        table.append(("TỔNG", "", "", f"{tp:.1f}", f"{tr:.1f}", f"{tp / tr:.2f}", f"{kp:.1f}", f"{kr:.1f}",
                      f"{(kr - kp) / kp * 100:+.1f}" if kp else "-", "", ""))
    widths = [max(len(str(r[i])) for r in [hdr] + table) for i in range(len(hdr))]
    line = lambda r: " | ".join(str(c).ljust(widths[i]) for i, c in enumerate(r))
    print(line(hdr))
    print("-+-".join("-" * w for w in widths))
    for r in table:
        print(line(r))
    if skipped:
        print(f"Ghi chú: Pillow không hỗ trợ xuất {', '.join(skipped)} nên bỏ qua.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
