import os
import io
import json
import uuid
import zipfile
import platform
import tempfile
from flask import Blueprint, request, jsonify, send_file, current_app
from modules.office import pdf_to_scan as p2s

office_bp = Blueprint('office_bp', __name__)

# Word nhị phân cũ (OLE2 Compound Document); modules/translate dùng cùng hai hàm chuyển đổi bên dưới.
LEGACY_WORD_EXTENSIONS = {'.doc', '.dot'}
OLE_MAGIC = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'


def _get_temp_dir() -> str:
    temp_dir = os.path.join(current_app.root_path if current_app else os.path.abspath('.'), 'temp', 'office_conv')
    os.makedirs(temp_dir, exist_ok=True)
    return temp_dir


# ── XỬ LÝ WORD CŨ QUA COM AUTOMATION (WINDOWS) ──────────────────────────

def convert_legacy_to_modern_bytes(data: bytes, ext: str) -> tuple[bytes, str]:
    """
    Chuyển đổi file Word cũ (.doc) sang OpenXML (.docx).
    Sử dụng Microsoft Word COM Automation trên Windows.
    """
    if platform.system() != 'Windows':
        raise RuntimeError("Chuyển đổi định dạng Word cũ (.doc) hiện chỉ hỗ trợ trên Windows với Microsoft Office.")

    try:
        import pythoncom
        import win32com.client
    except ImportError:
        raise RuntimeError("Thư viện pywin32 chưa được cài đặt trong môi trường Python.")

    pythoncom.CoInitialize()
    temp_dir = _get_temp_dir()
    file_id = str(uuid.uuid4())
    in_path = os.path.join(temp_dir, f"in_{file_id}{ext}")
    
    with open(in_path, 'wb') as f:
        f.write(data)

    out_path = None
    modern_ext = ''
    app = None

    try:
        if ext in LEGACY_WORD_EXTENSIONS:
            modern_ext = '.docx'
            out_path = os.path.join(temp_dir, f"out_{file_id}.docx")
            app = win32com.client.Dispatch('Word.Application')
            app.Visible = False
            app.DisplayAlerts = 0
            doc = app.Documents.Open(in_path, ReadOnly=True, ConfirmConversions=False)
            doc.SaveAs(out_path, FileFormat=16)  # 16 = wdFormatXMLDocument (.docx)
            doc.Close()

        else:
            raise ValueError(f"Định dạng không được hỗ trợ để chuyển đổi: {ext}")

        if not os.path.exists(out_path):
            raise RuntimeError(f"Chuyển đổi thất bại, không tạo được file đầu ra cho {ext}")

        with open(out_path, 'rb') as f:
            converted_data = f.read()

        return converted_data, modern_ext

    finally:
        if app:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()
        for p in [in_path, out_path]:
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass


def convert_modern_to_legacy_bytes(data: bytes, target_ext: str) -> bytes:
    """
    Chuyển đổi OpenXML (.docx) sang định dạng nhị phân cũ (.doc).
    """
    if platform.system() != 'Windows':
        raise RuntimeError("Chuyển đổi sang định dạng Word cũ (.doc) hiện chỉ hỗ trợ trên Windows với Microsoft Office.")

    try:
        import pythoncom
        import win32com.client
    except ImportError:
        raise RuntimeError("Thư viện pywin32 chưa được cài đặt trong môi trường Python.")

    pythoncom.CoInitialize()
    temp_dir = _get_temp_dir()
    file_id = str(uuid.uuid4())
    in_path = None
    out_path = os.path.join(temp_dir, f"out_{file_id}{target_ext}")
    app = None

    try:
        if target_ext in LEGACY_WORD_EXTENSIONS:
            in_path = os.path.join(temp_dir, f"in_{file_id}.docx")
            with open(in_path, 'wb') as f:
                f.write(data)
            app = win32com.client.Dispatch('Word.Application')
            app.Visible = False
            app.DisplayAlerts = 0
            doc = app.Documents.Open(in_path, ReadOnly=True)
            doc.SaveAs(out_path, FileFormat=0)  # 0 = wdFormatDocument (.doc)
            doc.Close()

        else:
            raise ValueError(f"Định dạng đích cũ không hợp lệ: {target_ext}")

        if not os.path.exists(out_path):
            raise RuntimeError(f"Không tạo được file đích {target_ext}")

        with open(out_path, 'rb') as f:
            result_bytes = f.read()

        return result_bytes

    finally:
        if app:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()
        for p in [in_path, out_path]:
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass


# ── API ENDPOINTS ────────────────────────────────────────────────────────────

@office_bp.route('/pdf-to-scan', methods=['POST'])
def pdf_to_scan_endpoint():
    """Chuyển PDF thành bản scan (chỉ ảnh, không còn chữ/metadata). Một hoặc nhiều tệp."""
    files = request.files.getlist('files') or request.files.getlist('file')
    if not files or all(not f.filename for f in files):
        return jsonify({'error': 'Không tìm thấy tệp tin trong yêu cầu'}), 400

    truthy = {'true', '1', 'on', 'yes'}
    try:
        dpi = int(request.form.get('dpi', '150'))
        quality = int(request.form.get('quality', '80'))
        p2s.validate_options(dpi, quality)
    except ValueError as e:
        return jsonify({'error': f'Tham số không hợp lệ: {e}'}), 400
    gray = request.form.get('gray', '').lower() in truthy
    png = request.form.get('png', '').lower() in truthy

    results = []
    stats = {'total': 0, 'success': 0, 'failed': 0, 'errors': []}
    last_error = None   # (message, status)

    for file in files:
        if not file.filename:
            continue
        stats['total'] += 1
        orig_name = os.path.basename(file.filename.replace('\\', '/'))
        stem, ext = os.path.splitext(orig_name)
        status = 400
        try:
            if ext.lower() not in p2s.PDF_EXTENSIONS:
                raise ValueError('Chỉ hỗ trợ tệp PDF (.pdf)')
            data = file.read()
            if not data:
                raise ValueError('Tệp tải lên rỗng')
            out = p2s.scan_pdf_bytes(data, dpi=dpi, quality=quality, gray=gray, png=png, name=orig_name)
            results.append({'filename': f'{stem or "document"}_scan.pdf', 'data': out})
            stats['success'] += 1
            continue
        except (p2s.PdfPasswordError, p2s.PdfInvalidError, ValueError) as e:
            msg = str(e)
        except p2s.PdfToScanError as e:
            msg, status = str(e), 500
        except Exception as e:
            msg, status = f'Lỗi chuyển PDF sang scan: {e}', 500
        stats['failed'] += 1
        full = f'{orig_name}: {msg}'
        stats['errors'].append(full)
        last_error = (full if stats['total'] > 1 else msg, status)

    if stats['total'] == 1:
        if not results:
            return jsonify({'error': last_error[0]}), last_error[1]
        res = results[0]
        resp = send_file(io.BytesIO(res['data']), mimetype='application/pdf',
                         as_attachment=True, download_name=res['filename'])
        resp.headers['X-Office-Stats'] = json.dumps(stats)
        resp.headers['Access-Control-Expose-Headers'] = 'X-Office-Stats'
        return resp

    if not results:
        return jsonify({'error': 'Không có tệp nào được xử lý thành công', 'stats': stats}), 400

    master = io.BytesIO()
    with zipfile.ZipFile(master, 'w', zipfile.ZIP_DEFLATED) as zf:
        used = set()
        for res in results:
            name = res['filename']
            root, e = os.path.splitext(name)
            counter = 1
            while name in used:
                name = f'{root}_{counter}{e}'
                counter += 1
            used.add(name)
            zf.writestr(name, res['data'])
    master.seek(0)
    resp = send_file(master, mimetype='application/zip', as_attachment=True,
                     download_name='pdf_scan_batch.zip')
    resp.headers['X-Office-Stats'] = json.dumps(stats)
    resp.headers['Access-Control-Expose-Headers'] = 'X-Office-Stats'
    return resp


# ── Đóng gói nhiều kết quả thành ZIP ──────────────────────────────────────
BUNDLE_EXTENSIONS = p2s.PDF_EXTENSIONS


def _bundle_basename(raw) -> str:
    s = str(raw or '').replace('\\', '/')
    s = os.path.basename(s)
    s = ''.join(ch for ch in s if ord(ch) >= 32 and ch != ':')
    return s.strip()


def _bundle_safe_name(name: str) -> str:
    s = _bundle_basename(name)
    if s in ('', '.', '..'):
        return 'file'
    return s


def _bundle_download_name(raw) -> str:
    s = _bundle_basename(raw)
    if s in ('', '.', '..'):
        return 'office_batch.zip'
    if not s.lower().endswith('.zip'):
        s += '.zip'
    return s


@office_bp.route('/bundle', methods=['POST'])
def bundle_results():
    """Gói nhiều tệp kết quả (đã xử lý ở client) thành một ZIP."""
    files = request.files.getlist('files')
    if not files:
        return jsonify({'error': 'Không có tệp hợp lệ để đóng gói',
                        'stats': {'total': 0, 'success': 0, 'skipped': []}}), 400

    stats = {'total': len(files), 'success': 0, 'skipped': []}
    buf = tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024)
    used = set()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_STORED) as zf:
        for f in files:
            raw_name = f.filename or ''
            if not raw_name.strip():
                stats['skipped'].append('(không tên): thiếu tên tệp')
                continue
            name = _bundle_safe_name(raw_name)
            ext = os.path.splitext(name)[1].lower()
            if ext not in BUNDLE_EXTENSIONS:
                stats['skipped'].append(f'{name}: định dạng không được hỗ trợ')
                continue
            data = f.read()
            if not data:
                stats['skipped'].append(f'{name}: tệp rỗng')
                continue
            root_name, e = os.path.splitext(name)
            final = name
            counter = 1
            while final in used:
                final = f'{root_name}_{counter}{e}'
                counter += 1
            used.add(final)
            zf.writestr(final, data)
            stats['success'] += 1

    if stats['success'] == 0:
        buf.close()
        return jsonify({'error': 'Không có tệp hợp lệ để đóng gói', 'stats': stats}), 400

    buf.seek(0)
    resp = send_file(buf, mimetype='application/zip', as_attachment=True,
                     download_name=_bundle_download_name(request.form.get('name')))
    resp.headers['X-Office-Stats'] = json.dumps(stats)
    resp.headers['Access-Control-Expose-Headers'] = 'X-Office-Stats'
    return resp
