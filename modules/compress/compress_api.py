import os
import io
import uuid
import json
import zipfile
import shutil
import base64
import logging
import mimetypes
from dataclasses import dataclass
from pathlib import Path

from flask import Blueprint, request, jsonify, send_file, current_app
from PIL import Image, ImageOps

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIF_SUPPORT = True
except ImportError:
    HEIF_SUPPORT = False

compress_bp = Blueprint('compress_bp', __name__)
logger = logging.getLogger(__name__)

ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.avif', '.tiff', '.tif', '.bmp', '.heic', '.heif'}
ALLOWED_EXTENSIONS = ALLOWED_IMAGE_EXTENSIONS | {'.zip'}

OUTPUT_FORMATS = {
    'jpg': {'id': 'jpg', 'label': 'JPG', 'ext': 'jpg', 'mime': 'image/jpeg', 'pil': 'JPEG', 'alpha': False, 'lossy': True},
    'png': {'id': 'png', 'label': 'PNG', 'ext': 'png', 'mime': 'image/png', 'pil': 'PNG', 'alpha': True, 'lossy': False},
    'webp': {'id': 'webp', 'label': 'WebP', 'ext': 'webp', 'mime': 'image/webp', 'pil': 'WEBP', 'alpha': True, 'lossy': True},
    'avif': {'id': 'avif', 'label': 'AVIF', 'ext': 'avif', 'mime': 'image/avif', 'pil': 'AVIF', 'alpha': True, 'lossy': True},
}
SOURCE_FORMAT_MAP = {'JPEG': 'jpg', 'MPO': 'jpg', 'PNG': 'png', 'WEBP': 'webp', 'AVIF': 'avif'}
MAX_ITEMS = 100
ZIP_MAX_TOTAL_BYTES = 300 * 1024 * 1024

_JUNK_NAMES = {'.DS_Store', 'Thumbs.db'}


def _avif_supported():
    try:
        Image.init()
        return 'AVIF' in Image.SAVE
    except Exception:
        return False


def supported_formats():
    avif_ok = _avif_supported()
    out = []
    for fid, f in OUTPUT_FORMATS.items():
        if fid == 'avif' and not avif_ok:
            continue
        out.append({k: f[k] for k in ('id', 'label', 'ext', 'mime', 'alpha', 'lossy')})
    return out


def normalize_format(value, default='jpg'):
    if value is None or str(value).strip() == '':
        return default
    v = str(value).strip().lower().lstrip('.')
    if v == 'jpeg':
        v = 'jpg'
    if v not in OUTPUT_FORMATS:
        raise ValueError(f"Định dạng đầu ra không hỗ trợ: {value}")
    if v == 'avif' and not _avif_supported():
        raise ValueError("Máy chủ không hỗ trợ xuất AVIF")
    return v


@dataclass
class ConvertOptions:
    fmt: str = 'jpg'
    quality: int = 80
    max_width: int = 0
    max_height: int = 0
    strip_metadata: bool = True
    auto_orient: bool = True
    keep_policy: str = 'same_format'  # 'same_format' | 'any'


def parse_options(form, legacy=False):
    try:
        quality = int(form.get('quality', 80))
        max_width = int(form.get('max_width', 0))
        max_height = int(form.get('max_height', 0))
    except (ValueError, TypeError):
        raise ValueError("Các tham số quality, max_width, max_height phải là số nguyên")
    quality = max(1, min(100, quality))
    max_width = max(0, max_width)
    max_height = max(0, max_height)
    strip_metadata = str(form.get('strip_metadata', 'true')).lower() == 'true'
    auto_orient = str(form.get('auto_orient', 'true')).lower() == 'true'
    raw_fmt = form.get('format')
    fmt = normalize_format(raw_fmt)
    has_format = raw_fmt is not None and str(raw_fmt).strip() != ''
    keep_policy = 'any' if (legacy and not has_format) else 'same_format'
    return ConvertOptions(fmt=fmt, quality=quality, max_width=max_width, max_height=max_height,
                          strip_metadata=strip_metadata, auto_orient=auto_orient, keep_policy=keep_policy)


@dataclass
class ConvertResult:
    data: bytes
    filename: str
    mimetype: str
    fmt: str
    kept_original: bool
    original_size: int
    output_size: int
    width: int
    height: int


def convert_image(data, filename, opts):
    ext = os.path.splitext(filename)[1].lower()
    if ext in {'.heic', '.heif'} and not HEIF_SUPPORT:
        raise ValueError("Không hỗ trợ HEIC/HEIF do thiếu thư viện pillow-heif")

    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        raise ValueError("Không đọc được ảnh (tệp hỏng hoặc không phải ảnh)")

    src_fmt = SOURCE_FORMAT_MAP.get(img.format)
    had_exif = bool(img.info.get('exif'))
    icc = img.info.get('icc_profile')

    if opts.auto_orient:
        try:
            img = ImageOps.exif_transpose(img)
        except Exception as e:
            logger.warning("Lỗi khi xoay ảnh %s: %s", filename, e)

    size_before = img.size
    if opts.max_width > 0 or opts.max_height > 0:
        w, h = img.size
        target_w = opts.max_width if opts.max_width > 0 else w
        target_h = opts.max_height if opts.max_height > 0 else h
        if w > target_w or h > target_h:
            img.thumbnail((target_w, target_h), Image.Resampling.LANCZOS)
    resized = img.size != size_before

    exif_bytes = img.info.get('exif')
    has_alpha = img.mode in ('RGBA', 'LA', 'PA', 'RGBa', 'La') or 'transparency' in img.info
    fmt = opts.fmt
    if fmt == 'jpg':
        if has_alpha:
            rgba = img.convert('RGBA')
            bg = Image.new('RGB', rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.getchannel('A'))
            img = bg
        elif img.mode != 'RGB':
            img = img.convert('RGB')
    else:
        if has_alpha:
            if img.mode != 'RGBA':
                img = img.convert('RGBA')
        elif img.mode != 'RGB':
            img = img.convert('RGB')

    save_kwargs = {'format': OUTPUT_FORMATS[fmt]['pil']}
    if fmt == 'jpg':
        save_kwargs.update(quality=opts.quality, optimize=True)
        if opts.quality >= 95:
            save_kwargs['subsampling'] = 0
    elif fmt == 'png':
        save_kwargs['optimize'] = True
    elif fmt == 'webp':
        save_kwargs.update(quality=opts.quality, method=4)
    elif fmt == 'avif':
        save_kwargs.update(quality=opts.quality, speed=6)
    if not opts.strip_metadata:
        if isinstance(exif_bytes, bytes) and exif_bytes:
            save_kwargs['exif'] = exif_bytes
        if icc:
            save_kwargs['icc_profile'] = icc

    out = io.BytesIO()
    img.save(out, **save_kwargs)
    out_bytes = out.getvalue()
    original_size = len(data)
    output_size = len(out_bytes)

    base = os.path.basename(filename.replace('\\', '/'))
    stem = os.path.splitext(base)[0] or 'image'

    keep = (output_size >= original_size
            and (opts.keep_policy == 'any' or src_fmt == fmt)
            and not resized
            and not (opts.strip_metadata and had_exif))
    if keep:
        if src_fmt:
            mime = OUTPUT_FORMATS[src_fmt]['mime']
        else:
            mime = mimetypes.guess_type(base)[0] or 'application/octet-stream'
        return ConvertResult(data=data, filename=base, mimetype=mime, fmt=src_fmt or ext.lstrip('.'),
                             kept_original=True, original_size=original_size, output_size=original_size,
                             width=img.size[0], height=img.size[1])
    return ConvertResult(data=out_bytes, filename=f"{stem}.{OUTPUT_FORMATS[fmt]['ext']}",
                         mimetype=OUTPUT_FORMATS[fmt]['mime'], fmt=fmt, kept_original=False,
                         original_size=original_size, output_size=output_size,
                         width=img.size[0], height=img.size[1])


def _safe_name(name, default='image'):
    parts = [p for p in str(name or '').replace('\\', '/').split('/') if p not in ('', '.', '..')]
    parts = [p.replace(':', '_') for p in parts]
    return '/'.join(parts) or default


def _iter_zip_images(content, max_items=None, max_total_bytes=None):
    items, errors, truncated = [], [], False
    total = 0
    with zipfile.ZipFile(io.BytesIO(content), 'r') as z_in:
        for zip_info in z_in.infolist():
            if zip_info.is_dir():
                continue
            entry_name = zip_info.filename.replace('\\', '/')
            base = os.path.basename(entry_name)
            if entry_name.startswith('__MACOSX/') or base.startswith('._') or base in _JUNK_NAMES:
                continue
            if os.path.splitext(entry_name)[1].lower() not in ALLOWED_IMAGE_EXTENSIONS:
                continue
            if max_items is not None and len(items) >= max_items:
                truncated = True
                errors.append(f"Chỉ lấy tối đa {max_items} ảnh, các ảnh còn lại đã bị bỏ qua")
                break
            if max_total_bytes is not None and total + zip_info.file_size > max_total_bytes:
                truncated = True
                errors.append("Tổng dung lượng giải nén vượt giới hạn, các ảnh còn lại đã bị bỏ qua")
                break
            total += zip_info.file_size
            items.append({'name': _safe_name(entry_name), 'data': z_in.read(zip_info)})
    return items, errors, truncated


@compress_bp.route('/formats', methods=['GET'])
def formats():
    return jsonify({
        "formats": supported_formats(),
        "default": "jpg",
        "heif": HEIF_SUPPORT,
        "inputs": sorted(ALLOWED_IMAGE_EXTENSIONS),
        "max_items": MAX_ITEMS,
    })


@compress_bp.route('/convert', methods=['POST'])
def convert():
    f = request.files.get('file')
    if f is None or not f.filename:
        return jsonify({"error": "Không tìm thấy tệp ảnh trong yêu cầu"}), 400
    filename = f.filename
    ext = os.path.splitext(filename)[1].lower()
    if ext == '.zip':
        return jsonify({"error": "Tệp ZIP hãy gửi tới /api/compress/extract-zip"}), 400
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return jsonify({"error": "Định dạng tệp không được hỗ trợ"}), 400
    try:
        opts = parse_options(request.form)
        result = convert_image(f.read(), filename, opts)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception:
        logger.exception("Lỗi khi chuyển đổi ảnh %s", filename)
        return jsonify({"error": "Lỗi máy chủ khi xử lý ảnh, vui lòng thử lại"}), 500

    saved = result.original_size - result.output_size
    percent = round(saved / result.original_size * 100, 1) if result.original_size else 0
    info = {
        'name': result.filename,
        'original_name': os.path.basename(filename.replace('\\', '/')),
        'format': result.fmt,
        'mime': result.mimetype,
        'kept_original': result.kept_original,
        'original_size': result.original_size,
        'output_size': result.output_size,
        'saved_size': saved,
        'saved_percent': percent,
        'width': result.width,
        'height': result.height,
    }
    response = send_file(io.BytesIO(result.data), mimetype=result.mimetype,
                         as_attachment=True, download_name=result.filename)
    response.headers['X-Convert-Result'] = json.dumps(info)
    response.headers['Access-Control-Expose-Headers'] = 'X-Convert-Result, Content-Disposition'
    return response


@compress_bp.route('/extract-zip', methods=['POST'])
def extract_zip():
    f = request.files.get('file')
    if f is None or not f.filename:
        return jsonify({"error": "Không tìm thấy tệp ZIP trong yêu cầu"}), 400
    if os.path.splitext(f.filename)[1].lower() != '.zip':
        return jsonify({"error": "Tệp phải có đuôi .zip"}), 400
    try:
        items, errors, truncated = _iter_zip_images(f.read(), MAX_ITEMS, ZIP_MAX_TOTAL_BYTES)
    except zipfile.BadZipFile:
        return jsonify({"error": "Tệp ZIP hỏng hoặc không hợp lệ"}), 400
    if not items:
        errors = errors or []
        return jsonify({"error": "Không tìm thấy hình ảnh hợp lệ bên trong file ZIP", "errors": errors}), 400
    out = []
    for it in items:
        mime = mimetypes.guess_type(it['name'])[0] or 'application/octet-stream'
        out.append({
            'name': it['name'],
            'size': len(it['data']),
            'mime': mime,
            'data': base64.b64encode(it['data']).decode('ascii'),
        })
    return jsonify({"items": out, "errors": errors, "truncated": truncated})


@compress_bp.route('/bundle', methods=['POST'])
def bundle():
    files = [f for f in request.files.getlist('files') if f.filename]
    buf = io.BytesIO()
    count = 0
    used = set()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_STORED) as zf:
        for f in files:
            name = _safe_name(f.filename)
            if os.path.splitext(name)[1].lower() not in ALLOWED_IMAGE_EXTENSIONS:
                continue
            zf.writestr(_resolve_unique_arcname(name, used), f.read())
            count += 1
    if count == 0:
        return jsonify({"error": "Không có ảnh hợp lệ để đóng gói"}), 400
    buf.seek(0)
    return send_file(buf, mimetype='application/zip', as_attachment=True,
                     download_name='images-converted.zip')


@compress_bp.route('/process', methods=['POST'])
def process():
    if 'files' not in request.files:
        return jsonify({"error": "Không tìm thấy tệp nào trong yêu cầu"}), 400

    files = request.files.getlist('files')
    if not files or all(f.filename == '' for f in files):
        return jsonify({"error": "Danh sách tệp trống"}), 400

    try:
        opts = parse_options(request.form, legacy=True)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    session_id = str(uuid.uuid4())
    temp_dir = os.path.join(current_app.root_path, 'temp', f'compress_{session_id}')
    os.makedirs(temp_dir, exist_ok=True)

    stats = {
        'total': 0,
        'success': 0,
        'failed': 0,
        'kept_original': 0,
        'original_size': 0,
        'compressed_size': 0,
        'saved_size': 0,
        'saved_percent': 0.0,
        'errors': []
    }

    try:
        items_to_process = []

        for file in files:
            if not file.filename:
                continue

            filename = file.filename
            ext = os.path.splitext(filename)[1].lower()

            if ext not in ALLOWED_EXTENSIONS:
                stats['failed'] += 1
                stats['errors'].append(f"{filename}: Định dạng không được hỗ trợ")
                continue

            file_content = file.read()

            if ext == '.zip':
                try:
                    zip_items, _errs, _trunc = _iter_zip_images(file_content)
                    for zi in zip_items:
                        entry_name = zi['name']
                        items_to_process.append({
                            'arcname': entry_name,
                            'display_name': f"{filename}/{entry_name}" if len(files) > 1 else entry_name,
                            'file_content': zi['data'],
                            'filename': entry_name
                        })
                    if not zip_items:
                        stats['failed'] += 1
                        stats['errors'].append(f"{filename}: Không tìm thấy hình ảnh hợp lệ bên trong file ZIP")
                except Exception as e:
                    stats['failed'] += 1
                    stats['errors'].append(f"{filename}: Lỗi khi đọc file ZIP ({str(e)})")
            else:
                items_to_process.append({
                    'arcname': filename,
                    'display_name': filename,
                    'file_content': file_content,
                    'filename': filename
                })

        stats['total'] = len(items_to_process) + stats['failed']

        if not items_to_process and stats['failed'] > 0:
            return jsonify({
                "error": "Không có hình ảnh hợp lệ nào để xử lý",
                "stats": stats
            }), 400

        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            used_arcnames = set()

            for item in items_to_process:
                arcname = item['arcname']
                display_name = item['display_name']
                file_content = item['file_content']

                try:
                    result = convert_image(file_content, item['filename'], opts)
                except ValueError as e:
                    stats['failed'] += 1
                    stats['errors'].append(f"{display_name}: {str(e)}")
                    continue
                except Exception as e:
                    current_app.logger.error(f"Lỗi khi xử lý ảnh {display_name}: {str(e)}")
                    stats['failed'] += 1
                    stats['errors'].append(f"{display_name}: {str(e)}")
                    continue

                stats['original_size'] += result.original_size
                if result.kept_original:
                    target_arcname = arcname
                    stats['kept_original'] += 1
                else:
                    target_arcname = f"{os.path.splitext(arcname)[0]}.{OUTPUT_FORMATS[result.fmt]['ext']}"
                target_arcname = _resolve_unique_arcname(target_arcname, used_arcnames)
                zip_file.writestr(target_arcname, result.data)
                stats['compressed_size'] += result.output_size
                stats['success'] += 1

        stats['saved_size'] = max(0, stats['original_size'] - stats['compressed_size'])
        if stats['original_size'] > 0:
            stats['saved_percent'] = round((stats['saved_size'] / stats['original_size']) * 100, 1)

        zip_buffer.seek(0)

        response = send_file(
            zip_buffer,
            mimetype='application/zip',
            as_attachment=True,
            download_name='compressed.zip'
        )
        response.headers['X-Compress-Stats'] = json.dumps(stats)
        response.headers['Access-Control-Expose-Headers'] = 'X-Compress-Stats'
        return response

    finally:
        try:
            if os.path.exists(temp_dir):
                shutil.rmtree(temp_dir)
        except Exception as e:
            current_app.logger.error(f"Lỗi khi xóa thư mục tạm {temp_dir}: {str(e)}")


def _resolve_unique_arcname(arcname, used_set):
    """Đảm bảo tên file trong ZIP không bị trùng lặp."""
    if arcname not in used_set:
        used_set.add(arcname)
        return arcname
    
    dir_name, base_name = os.path.split(arcname)
    name, ext = os.path.splitext(base_name)
    counter = 1
    while True:
        candidate = os.path.join(dir_name, f"{name}_{counter}{ext}").replace('\\', '/')
        if candidate not in used_set:
            used_set.add(candidate)
            return candidate
        counter += 1

