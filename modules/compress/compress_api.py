import os
import io
import uuid
import json
import zipfile
import shutil
import struct
import logging
import tempfile
import mimetypes
from dataclasses import dataclass

from flask import Blueprint, request, jsonify, send_file, current_app, Response
from PIL import Image, ImageOps

from modules import archive
from modules.compress import rust_backend

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIF_SUPPORT = True
except ImportError:
    HEIF_SUPPORT = False

compress_bp = Blueprint('compress_bp', __name__)
logger = logging.getLogger(__name__)

ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.avif', '.tiff', '.tif', '.bmp', '.heic', '.heif'}
ALLOWED_EXTENSIONS = ALLOWED_IMAGE_EXTENSIONS | {'.zip', '.rar'}

OUTPUT_FORMATS = {
    'jpg': {'id': 'jpg', 'label': 'JPG', 'ext': 'jpg', 'mime': 'image/jpeg', 'pil': 'JPEG', 'alpha': False, 'lossy': True},
    'png': {'id': 'png', 'label': 'PNG', 'ext': 'png', 'mime': 'image/png', 'pil': 'PNG', 'alpha': True, 'lossy': False},
    'webp': {'id': 'webp', 'label': 'WebP', 'ext': 'webp', 'mime': 'image/webp', 'pil': 'WEBP', 'alpha': True, 'lossy': True},
    'avif': {'id': 'avif', 'label': 'AVIF', 'ext': 'avif', 'mime': 'image/avif', 'pil': 'AVIF', 'alpha': True, 'lossy': True},
}
SOURCE_FORMAT_MAP = {'JPEG': 'jpg', 'MPO': 'jpg', 'PNG': 'png', 'WEBP': 'webp', 'AVIF': 'avif'}
ZIP_MAX_ENTRY_BYTES = 256 * 1024 * 1024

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
        if fid == 'png' and not rust_backend.available():
            continue
        out.append({k: f[k] for k in ('id', 'label', 'ext', 'mime', 'alpha', 'lossy')})
    return out


def normalize_format(value, default='jpg'):
    if value is None or str(value).strip() == '':
        return default
    v = str(value).strip().lower().lstrip('.')
    if v in ('original', 'auto'):
        return 'original'
    if v == 'jpeg':
        v = 'jpg'
    if v not in OUTPUT_FORMATS:
        raise ValueError(f"Định dạng đầu ra không hỗ trợ: {value}")
    if v == 'png' and not rust_backend.available():
        raise ValueError(rust_backend.PNG_UNAVAILABLE_MSG)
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


def _resolve_output_fmt(opt_fmt, src_fmt):
    fmt = opt_fmt
    if fmt == 'original':
        if src_fmt and (src_fmt != 'avif' or _avif_supported()):
            fmt = src_fmt
        else:
            fmt = 'jpg'
    return fmt


def _build_result(data, filename, src_fmt, fmt, out_bytes, width, height, resized, had_exif, opts):
    ext = os.path.splitext(filename)[1].lower()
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
                             width=width, height=height)
    return ConvertResult(data=out_bytes, filename=f"{stem}.{OUTPUT_FORMATS[fmt]['ext']}",
                         mimetype=OUTPUT_FORMATS[fmt]['mime'], fmt=fmt, kept_original=False,
                         original_size=original_size, output_size=output_size,
                         width=width, height=height)


def _convert_image_pillow(data, filename, opts):
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        raise ValueError("Không đọc được ảnh (tệp hỏng hoặc không phải ảnh)")

    src_fmt = SOURCE_FORMAT_MAP.get(img.format)
    fmt = _resolve_output_fmt(opts.fmt, src_fmt)
    if fmt == 'png' and not rust_backend.available():
        raise ValueError(rust_backend.PNG_UNAVAILABLE_MSG)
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

    if fmt == 'png':
        keep_meta = not opts.strip_metadata
        out_bytes = rust_backend.encode_png(
            img.tobytes(), img.width, img.height, 4 if img.mode == 'RGBA' else 3,
            icc=icc if (keep_meta and icc) else None,
            exif=exif_bytes if (keep_meta and isinstance(exif_bytes, bytes) and exif_bytes) else None)
    else:
        save_kwargs = {'format': OUTPUT_FORMATS[fmt]['pil']}
        if fmt == 'jpg':
            save_kwargs.update(quality=opts.quality, optimize=True)
            if opts.quality >= 95:
                save_kwargs['subsampling'] = 0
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
    return _build_result(data, filename, src_fmt, fmt, out_bytes, img.size[0], img.size[1],
                         resized, had_exif, opts)


def _convert_image_rust(data, filename, opts):
    """Đường nhanh PNG: Rust tự decode+resize+encode. None nếu không đủ điều kiện."""
    try:
        img = Image.open(io.BytesIO(data))
    except Exception:
        return None
    src_fmt = SOURCE_FORMAT_MAP.get(img.format)
    fmt = _resolve_output_fmt(opts.fmt, src_fmt)
    if fmt != 'png' or not rust_backend.available():
        return None
    reason = rust_backend.skip_reason(
        img_format=img.format, mode=img.mode, n_frames=getattr(img, 'n_frames', 1),
        has_icc=bool(img.info.get('icc_profile')), strip_metadata=opts.strip_metadata)
    if reason is not None:
        logger.debug("Bỏ qua Rust cho %s: %s", filename, reason)
        return None
    enc = rust_backend.convert_png(data, opts.max_width, opts.max_height, opts.auto_orient)
    had_exif = enc.had_exif or bool(img.info.get('exif'))
    return _build_result(data, filename, src_fmt, fmt, enc.data, enc.width, enc.height,
                         enc.resized, had_exif, opts)


def convert_image(data, filename, opts):
    ext = os.path.splitext(filename)[1].lower()
    if ext in {'.heic', '.heif'} and not HEIF_SUPPORT:
        raise ValueError("Không hỗ trợ HEIC/HEIF do thiếu thư viện pillow-heif")

    try:
        res = _convert_image_rust(data, filename, opts)
        if res is not None:
            return res
    except BaseException as e:
        if isinstance(e, (KeyboardInterrupt, SystemExit, GeneratorExit)):
            raise
        logger.warning("Rust (đường nhanh) lỗi khi xử lý %s, giải mã lại bằng Pillow: %s", filename, e)
    return _convert_image_pillow(data, filename, opts)


def _safe_name(name, default='image'):
    parts = [p for p in str(name or '').replace('\\', '/').split('/') if p not in ('', '.', '..')]
    parts = [p.replace(':', '_') for p in parts]
    return '/'.join(parts) or default


def _is_image_name(name):
    return os.path.splitext(name)[1].lower() in ALLOWED_IMAGE_EXTENSIONS


def _zip_image_entries(zf):
    entries = []
    for zip_info in zf.infolist():
        if zip_info.is_dir():
            continue
        entry_name = zip_info.filename.replace('\\', '/')
        base = os.path.basename(entry_name)
        if entry_name.startswith('__MACOSX/') or base.startswith('._') or base in _JUNK_NAMES:
            continue
        if os.path.splitext(entry_name)[1].lower() not in ALLOWED_IMAGE_EXTENSIONS:
            continue
        entries.append((zip_info, _safe_name(entry_name)))
    return entries


def _read_zip_entry(zf, info, max_bytes=None):
    if max_bytes is None:
        max_bytes = ZIP_MAX_ENTRY_BYTES
    too_big = "Ảnh giải nén vượt quá giới hạn dung lượng cho phép"
    if info.file_size > max_bytes:
        raise ValueError(too_big)
    with zf.open(info) as src:
        data = src.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(too_big)
    return data


def _zip_error_message(e):
    if isinstance(e, ValueError):
        return str(e)
    logger.warning("Không đọc được entry ZIP: %s", e)
    return "Không đọc được tệp trong ZIP"


@compress_bp.route('/formats', methods=['GET'])
def formats():
    return jsonify({
        "formats": supported_formats(),
        "default": "jpg",
        "heif": HEIF_SUPPORT,
        "inputs": sorted(ALLOWED_IMAGE_EXTENSIONS),
    })


@compress_bp.route('/convert', methods=['POST'])
def convert():
    f = request.files.get('file')
    if f is None or not f.filename:
        return jsonify({"error": "Không tìm thấy tệp ảnh trong yêu cầu"}), 400
    filename = f.filename
    ext = os.path.splitext(filename)[1].lower()
    if ext in archive.ARCHIVE_EXTS:
        return jsonify({"error": "Tệp ZIP/RAR hãy gửi tới /api/compress/extract-zip"}), 400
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
    if not archive.has_archive_ext(f.filename):
        return jsonify({"error": "Tệp phải có đuôi .zip hoặc .rar"}), 400
    tmp = tempfile.TemporaryFile()
    zf = None
    try:
        shutil.copyfileobj(f.stream, tmp)
        tmp.seek(0)
        converted = archive.ensure_zip_file(tmp, accept=_is_image_name)
        if converted is not tmp:
            tmp.close()
            tmp = converted
        zf = zipfile.ZipFile(tmp)
        entries = _zip_image_entries(zf)
    except archive.ArchiveError as e:
        tmp.close()
        return jsonify({"error": str(e)}), 400
    except zipfile.BadZipFile:
        if zf is not None:
            zf.close()
        tmp.close()
        return jsonify({"error": "Tệp ZIP hỏng hoặc không hợp lệ"}), 400
    except Exception:
        if zf is not None:
            zf.close()
        tmp.close()
        raise
    if not entries:
        zf.close()
        tmp.close()
        return jsonify({"error": "Không tìm thấy hình ảnh hợp lệ bên trong file ZIP"}), 400

    def _frame(meta):
        raw = json.dumps(meta, ensure_ascii=False).encode('utf-8')
        return struct.pack('>I', len(raw)) + raw

    def gen():
        count, errors = 0, []
        try:
            for info, name in entries:
                try:
                    data = _read_zip_entry(zf, info)
                except Exception as e:
                    errors.append(f"{name}: {_zip_error_message(e)}")
                    continue
                mime = mimetypes.guess_type(name)[0] or 'application/octet-stream'
                yield _frame({'name': name, 'size': len(data), 'mime': mime})
                yield data
                count += 1
            yield _frame({'end': True, 'count': count, 'errors': errors})
        finally:
            zf.close()
            tmp.close()

    resp = Response(gen(), mimetype='application/octet-stream')
    resp.headers['X-Image-Count'] = str(len(entries))
    resp.headers['Access-Control-Expose-Headers'] = 'X-Image-Count'
    return resp


@compress_bp.route('/bundle', methods=['POST'])
def bundle():
    files = [f for f in request.files.getlist('files') if f.filename]
    buf = tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024)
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

            if ext in archive.ARCHIVE_EXTS:
                try:
                    file_content = archive.ensure_zip_bytes(file_content, accept=_is_image_name)
                    with zipfile.ZipFile(io.BytesIO(file_content), 'r') as zf_in:
                        entries = _zip_image_entries(zf_in)
                        for info, entry_name in entries:
                            display = f"{filename}/{entry_name}"
                            try:
                                content = _read_zip_entry(zf_in, info)
                            except Exception as e:
                                stats['failed'] += 1
                                stats['errors'].append(f"{display}: {_zip_error_message(e)}")
                                continue
                            items_to_process.append({
                                'arcname': entry_name,
                                'display_name': display if len(files) > 1 else entry_name,
                                'file_content': content,
                                'filename': entry_name
                            })
                    if not entries:
                        stats['failed'] += 1
                        stats['errors'].append(f"{filename}: Không tìm thấy hình ảnh hợp lệ bên trong file ZIP")
                except archive.ArchiveError as e:
                    stats['failed'] += 1
                    stats['errors'].append(f"{filename}: {e}")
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

