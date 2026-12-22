"""
API dịch tài liệu Word: trích câu, gợi ý bản dịch, dịch tự động, áp bản dịch.
"""
from __future__ import annotations

import functools
import io
import json
import os
import re
from collections import Counter
from dataclasses import dataclass

from flask import Blueprint, jsonify, request, send_file
from werkzeug.exceptions import HTTPException

from modules.office.office_api import (
    convert_legacy_to_modern_bytes,
    convert_modern_to_legacy_bytes,
    LEGACY_WORD_EXTENSIONS,
    OLE_MAGIC
)
from modules.translate import engine
from modules.translate.docx_text import DocxError, DocxPackage, resolve_items
from modules.translate.engine import LANGUAGE_CODES, should_translate

translate_bp = Blueprint('translate_bp', __name__)

_DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
_DOCM_MIME = 'application/vnd.ms-word.document.macroEnabled.12'
_EXTENSIONS = {'.docx', '.doc', '.docm'}
_INVALID_FILE = 'Tệp không phải Word hợp lệ hoặc đã hỏng'
_APPLY_FORM_LIMIT = 256 * 1024 * 1024


class _ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class _Upload:
    filename: str
    base: str
    ext: str
    data: bytes
    legacy: bool


def _json_errors(view):
    @functools.wraps(view)
    def wrapper():
        try:
            return view()
        except _ApiError as e:
            return jsonify({'error': str(e)}), e.status
        except DocxError as e:
            return jsonify({'error': str(e)}), 400
        except HTTPException:
            raise
        except Exception as e:
            return jsonify({'error': f'Lỗi khi xử lý file Word: {e}'}), 500
    return wrapper


def _open_upload() -> _Upload:
    if 'file' not in request.files:
        raise _ApiError('Không tìm thấy tệp tin trong yêu cầu')
    file = request.files['file']
    filename = re.split(r'[\\/]', file.filename or '')[-1]
    if not filename:
        raise _ApiError('Tên tệp không hợp lệ')
    base, ext = os.path.splitext(filename)
    ext = ext.lower()
    if ext not in _EXTENSIONS:
        raise _ApiError('Chỉ hỗ trợ tệp tài liệu Word (.docx, .doc, .docm)')

    data = file.read()
    legacy = False
    if not data.startswith(b'PK'):
        if data.startswith(OLE_MAGIC):
            if 'EncryptedPackage'.encode('utf-16-le') in data:
                raise _ApiError('Tệp có mật khẩu mở, hãy bỏ mật khẩu rồi thử lại')
        elif ext not in LEGACY_WORD_EXTENSIONS:
            raise _ApiError(_INVALID_FILE)
        try:
            data, _ = convert_legacy_to_modern_bytes(data, '.doc')
        except Exception as e:
            raise _ApiError(f'Lỗi chuyển đổi file .doc cũ sang docx: {e}')
        legacy = True
    return _Upload(filename, base, ext, data, legacy)


def _send_document(upload: _Upload, pkg: DocxPackage, stats: dict):
    out = pkg.to_bytes()
    ext, mimetype = ('.docm', _DOCM_MIME) if pkg.is_macro else ('.docx', _DOCX_MIME)
    if upload.legacy:
        ext, mimetype = '.docx', _DOCX_MIME
        if upload.ext == '.doc':
            try:
                out = convert_modern_to_legacy_bytes(out, '.doc')
                ext, mimetype = '.doc', 'application/msword'
            except Exception:
                pass

    resp = send_file(io.BytesIO(out), mimetype=mimetype, as_attachment=True,
                     download_name=f'{upload.base}_translated{ext}')
    resp.headers['X-Translate-Stats'] = json.dumps(stats)
    resp.headers['Access-Control-Expose-Headers'] = 'X-Translate-Stats, Content-Disposition'
    return resp


def _check_languages(src, tgt):
    if not (isinstance(src, str) and isinstance(tgt, str)
            and src in LANGUAGE_CODES and tgt in LANGUAGE_CODES and tgt != 'auto'):
        raise _ApiError('Ngôn ngữ không được hỗ trợ')


def _failure_reason(network: bool) -> str:
    if network:
        return 'Không kết nối được dịch vụ dịch, hãy kiểm tra Internet rồi thử lại'
    return 'Dịch vụ dịch không trả bản dịch, hãy thử lại sau'


def _translate(texts, src, tgt):
    try:
        return engine.translate_texts(texts, src=src, tgt=tgt)
    except engine.TranslateError as e:
        raise _ApiError(str(e), 502)


# ── API ENDPOINTS ────────────────────────────────────────────────────────────

@translate_bp.route('/extract', methods=['POST'])
@_json_errors
def extract_segments():
    """Trích các câu của file Word cho chế độ biên tập song ngữ."""
    upload = _open_upload()
    units = DocxPackage(upload.data).units
    counts = Counter(u.text for u in units)
    segments = []
    for unit in units:
        translatable = should_translate(unit.text)
        segments.append({
            'id': unit.id,
            'text': unit.text,
            'count': counts[unit.text],
            'translatable': translatable,
            'translated': '' if translatable else unit.text,
            'tagged': unit.tagged,
        })
    return jsonify({
        'filename': upload.filename,
        'total_segments': len(segments),
        'segments': segments
    })


@translate_bp.route('/suggest', methods=['POST'])
@_json_errors
def suggest_translation():
    """Gợi ý bản dịch cho danh sách câu trong bảng song ngữ."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise _ApiError('Dữ liệu gửi lên không hợp lệ')
    texts = body.get('texts')
    if not isinstance(texts, list) or not texts or not all(isinstance(t, str) for t in texts):
        raise _ApiError('Danh sách văn bản trống hoặc không hợp lệ')
    src = body.get('src_lang', 'auto')
    tgt = body.get('tgt_lang', 'vi')
    _check_languages(src, tgt)

    try:
        result = engine.translate_texts(texts, src=src, tgt=tgt)
    except engine.TranslateError as e:
        return jsonify({'error': str(e), 'network': True,
                        'failed': list(range(len(texts)))}), 502

    translations, failed = [], []
    needed = 0
    for index, text in enumerate(texts):
        clean = text.strip()
        if not clean:
            translations.append('')
            continue
        translatable = should_translate(clean)
        needed += translatable
        if clean in result.translations:
            translations.append(result.translations[clean] if translatable else text)
        else:
            translations.append('')
            failed.append(index)

    if needed and len(failed) == needed:
        return jsonify({'error': _failure_reason(result.network),
                        'failed': failed, 'network': result.network}), 502
    return jsonify({'translations': translations, 'failed': failed})


@translate_bp.route('/auto', methods=['POST'])
@_json_errors
def translate_auto():
    """Dịch toàn bộ file Word và trả về file đã dịch."""
    upload = _open_upload()
    src = request.form.get('src_lang', 'auto')
    tgt = request.form.get('tgt_lang', 'vi')
    _check_languages(src, tgt)

    pkg = DocxPackage(upload.data)
    if not pkg.units:
        raise _ApiError('Tài liệu không chứa văn bản nào để dịch')

    texts = [u.text for u in pkg.units]
    result = _translate(texts, src, tgt)
    failed = set(result.failed)
    needed = [u for u in pkg.units if should_translate(u.text)]
    failed_units = sum(1 for u in needed if u.text in failed)
    if needed and failed_units == len(needed):
        raise _ApiError(_failure_reason(result.network), 502)

    pkg.apply({u.id: result.translations[u.text] for u in needed if u.text in result.translations})
    return _send_document(upload, pkg, {
        'total_segments': len(pkg.units),
        'unique_segments': len(set(texts)),
        'failed_segments': failed_units
    })


def _parse_id(value) -> int:
    if not isinstance(value, bool):
        try:
            number = int(value)
            if not isinstance(value, float) or number == value:
                return number
        except (TypeError, ValueError, OverflowError):
            pass
    raise _ApiError('Mã câu trong dữ liệu bản dịch không hợp lệ')


def _parse_items(raw: str) -> list:
    """Chuỗi JSON (list hoặc dict) -> [(id | None, orig | None, text)]."""
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise _ApiError('Định dạng dữ liệu bản dịch không hợp lệ')

    if isinstance(data, dict):
        entries = [{'id': key, 'text': value} for key, value in data.items()]
    elif isinstance(data, list):
        entries = data
    else:
        raise _ApiError('Định dạng dữ liệu bản dịch không hợp lệ')

    items = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise _ApiError('Định dạng dữ liệu bản dịch không hợp lệ')
        item_id, orig, text = entry.get('id'), entry.get('orig'), entry.get('text')
        if item_id is None and orig is None:
            raise _ApiError('Mỗi bản dịch phải có id hoặc câu gốc')
        if item_id is not None:
            item_id = _parse_id(item_id)
        if not (orig is None or isinstance(orig, str)) or not (text is None or isinstance(text, str)):
            raise _ApiError('Câu gốc và bản dịch phải là chuỗi')
        items.append((item_id, orig, text or ''))
    return items


@translate_bp.route('/apply', methods=['POST'])
@_json_errors
def apply_translations():
    """Áp danh sách câu người dùng đã biên tập vào file Word gốc."""
    # Mặc định Flask chặn trường form trên 500.000 byte.
    request.max_form_memory_size = _APPLY_FORM_LIMIT
    raw = request.form.get('translations', '')
    upload = _open_upload()
    if not raw:
        raise _ApiError('Thiếu dữ liệu bản dịch')
    items = _parse_items(raw)

    pkg = DocxPackage(upload.data)
    applied = pkg.apply(resolve_items(pkg.units, items))
    return _send_document(upload, pkg, {
        'total_segments': len(pkg.units),
        'applied_segments': applied
    })
