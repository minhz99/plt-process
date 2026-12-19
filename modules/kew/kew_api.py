"""
Module: kew_api.py
Description: Cung cấp các API RESTful để xử lý dữ liệu từ thiết bị KEW6315.
Bao gồm các tính năng: tổ chức hồ sơ hiện trường từ ZIP và sinh các báo cáo (Word, Excel MBA).
"""

import os
import io
import shutil
import tempfile
import traceback
import zipfile
import urllib.parse
from pathlib import Path
from flask import Blueprint, request, jsonify, send_file




# ─── Cấu hình MBA export ─────────────────────────────────────────────────────
from modules.report.gen_excel_mba import (
    _MBA_SKIP_ROWS,
    _mba_extract,
    _mba_write
)

_MBA_TEMPLATE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    '..', '..', 'static', 'excel-template', 'MBA.xlsm'
)

kew_bp = Blueprint('kew_bp', __name__)

import unicodedata
from modules.kew.organize_field_zip import _WIN_RESERVED

_OUT_NAME_MAX_STEM = 180
_OUT_NAME_BAD_CHARS = set('<>:"/\\|?*')


def _safe_out_name(raw, default, exts):
    """Làm sạch tên file đầu ra do người dùng nhập (chống path traversal)."""
    s = unicodedata.normalize("NFC", str(raw or ""))
    s = s.replace("\\", "/").rsplit("/", 1)[-1]
    s = "".join(ch for ch in s
                if ord(ch) >= 32 and ord(ch) != 127 and ch not in _OUT_NAME_BAD_CHARS)
    s = s.strip()
    ext = exts[0]
    stem = s
    for e in exts:
        if s.lower().endswith(e):
            stem, ext = s[:-len(e)], e
            break
    stem = stem.strip().rstrip(" .")
    if not stem:
        return default
    if stem.split(".")[0].strip().upper() in _WIN_RESERVED:
        stem = "_" + stem
    if len(stem) > _OUT_NAME_MAX_STEM:
        stem = stem[:_OUT_NAME_MAX_STEM].rstrip(" .")
    return stem + ext

import threading
import uuid
import time

# Bộ lưu trữ tiến độ tạm thời trong RAM (Thread-safe)
kew_tasks = {}
kew_tasks_lock = threading.Lock()

def _cleanup_old_tasks():
    """Xóa các task cũ để giải phóng tài nguyên hệ thống (temp files & memory)."""
    with kew_tasks_lock:
        now = time.time()
        expired = [tid for tid, task in kew_tasks.items() if now - task.get("created_at", 0) > 1800]
        for tid in expired:
            res_path = kew_tasks[tid].get("result_path")
            if res_path and os.path.isfile(res_path):
                try:
                    os.remove(res_path)
                except Exception:
                    pass
            work_dir = kew_tasks[tid].get("work_dir")
            if work_dir and os.path.exists(work_dir):
                try:
                    shutil.rmtree(work_dir, ignore_errors=True)
                except Exception:
                    pass
            del kew_tasks[tid]


@kew_bp.route("/organize-field-zip", methods=["POST"])
def organize_field_zip():
    """
    API endpoint để tổ chức lại file ZIP hồ sơ hiện trường (Bất đồng bộ).
    
    Thực hiện:
    1. Đọc file Excel kế hoạch trong ZIP.
    2. Khởi chạy luồng xử lý riêng chạy nền.
    3. Trả về task_id ngay lập tức để client poll tiến độ.
    """
    from modules.kew import organize_field_zip as organize_mod

    _cleanup_old_tasks()

    zf = request.files.get("zip") or request.files.get("file")
    if zf is None or not getattr(zf, "filename", None):
        return jsonify({"error": "Cần upload file ZIP (form field zip hoặc file)."}), 400
    if not str(zf.filename).lower().endswith(".zip"):
        return jsonify({"error": "Chỉ chấp nhận file .zip."}), 400

    original_filename = str(zf.filename)
    if original_filename.lower().endswith(".zip"):
        original_filename = original_filename[:-4]

    zip_bytes = zf.read()
    if not zip_bytes:
        return jsonify({"error": "File ZIP rỗng."}), 400

    task_id = str(uuid.uuid4())
    work_dir = tempfile.mkdtemp(prefix=f"kew_field_org_{task_id}_")

    with kew_tasks_lock:
        kew_tasks[task_id] = {
            "status": "processing",
            "progress": 0,
            "step": "Giải nén tệp ZIP hiện trường...",
            "created_at": time.time(),
            "work_dir": work_dir,
            "original_filename": original_filename,
            "result_path": None,
            "warnings": [],
            "errors": []
        }

    def worker_task():
        try:
            def update_progress(pct, step_name):
                with kew_tasks_lock:
                    if task_id in kew_tasks:
                        kew_tasks[task_id]["progress"] = pct
                        kew_tasks[task_id]["step"] = step_name

            out_path, warnings, fatal = organize_mod.process_field_zip_bytes(
                zip_bytes=zip_bytes,
                work_dir=work_dir,
                run_ocr=True,
                ocr_overwrite=True,
                original_filename=original_filename,
                progress_callback=update_progress
            )

            with kew_tasks_lock:
                if task_id in kew_tasks:
                    if fatal:
                        kew_tasks[task_id].update({
                            "status": "failed",
                            "errors": fatal,
                            "warnings": warnings
                        })
                    else:
                        kew_tasks[task_id].update({
                            "status": "completed",
                            "progress": 100,
                            "step": "Hoàn tất xử lý!",
                            "result_path": out_path,
                            "warnings": warnings
                        })
        except Exception as e:
            traceback.print_exc()
            with kew_tasks_lock:
                if task_id in kew_tasks:
                    kew_tasks[task_id].update({
                        "status": "failed",
                        "errors": [f"Lỗi hệ thống: {e}"]
                    })

    threading.Thread(target=worker_task, daemon=True).start()

    return jsonify({"task_id": task_id})


@kew_bp.route("/task-status/<task_id>", methods=["GET"])
def get_task_status(task_id):
    """API truy vấn trạng thái tiến trình của Task."""
    with kew_tasks_lock:
        task = kew_tasks.get(task_id)
    if not task:
        return jsonify({"error": "Không tìm thấy thông tin tiến trình hoặc tiến trình đã quá hạn."}), 404
    
    return jsonify({
        "status": task["status"],
        "progress": task["progress"],
        "step": task["step"],
        "warnings": task["warnings"],
        "errors": task["errors"]
    })


@kew_bp.route("/download-task/<task_id>", methods=["GET"])
def download_task(task_id):
    """API tải file ZIP sau khi task hoàn thành."""
    with kew_tasks_lock:
        task = kew_tasks.get(task_id)
    if not task:
        return jsonify({"error": "Không tìm thấy tệp kết quả hoặc tệp đã bị xóa do hết hạn."}), 404

    if task["status"] != "completed":
        return jsonify({"error": f"Tiến trình chưa hoàn thành. Trạng thái: {task['status']}"}), 400

    out_path = task["result_path"]
    original_filename = task["original_filename"]
    warnings = task["warnings"]

    if not out_path or not os.path.isfile(out_path):
        return jsonify({"error": "Không tìm thấy file kết quả trên máy chủ."}), 404

    try:
        with open(out_path, "rb") as fh:
            buf = io.BytesIO(fh.read())
        buf.seek(0)
        resp = send_file(
            buf,
            as_attachment=True,
            download_name=f"{original_filename}_processed.zip",
            mimetype="application/zip",
        )
        if warnings:
            resp.headers["X-KEW-Field-Warnings"] = urllib.parse.quote("; ".join(warnings))
        return resp
    except Exception as e:
        return jsonify({"error": f"Lỗi khi gửi tệp: {e}"}), 500


@kew_bp.route("/generate-word-report", methods=["POST"])
def generate_word_report():
    """
    API endpoint để sinh báo cáo Word tổng hợp từ hồ sơ thiết bị (file ZIP).
    
    Quy trình xử lý:
    1. Tiếp nhận file ZIP từ client và giải nén vào bộ nhớ tạm.
    2. Duyệt cấu trúc thư mục, nhận diện Máy biến áp (MBA) và thiết bị phụ tải.
    3. Tạo và trộn các section theo thứ tự: Các MBA -> Bảng tổng kết MBA -> Các thiết bị phụ tải.
    4. Trả về file Word hoàn chỉnh cho người dùng.
    
    Returns:
        Response: File .docx báo cáo (application/vnd.openxmlformats-officedocument.wordprocessingml.document) hoặc lỗi JSON.
    """
    from modules.report.gen_word import build_word_report_from_zip

    zf = request.files.get("zip") or request.files.get("file")
    if zf is None or not getattr(zf, "filename", None):
        return jsonify({"error": "Cần upload file ZIP (form field zip hoặc file)."}), 400
    if not str(zf.filename).lower().endswith(".zip"):
        return jsonify({"error": "Chỉ chấp nhận file .zip."}), 400

    zip_bytes = zf.read()
    if not zip_bytes:
        return jsonify({"error": "File ZIP rỗng."}), 400

    out_name = _safe_out_name(request.form.get("filename"), "BaoCao_KEW.docx", (".docx",))

    work = tempfile.mkdtemp(prefix="kew_word_")
    try:
        out_path = os.path.join(work, out_name)
        try:
            _, warnings = build_word_report_from_zip(zip_bytes, out_path)
        except (FileNotFoundError, ValueError) as e:
            return jsonify({"error": str(e)}), 400
        except RuntimeError as e:
            return jsonify({"error": str(e)}), 400
        if not os.path.isfile(out_path):
            return jsonify({"error": "Không tạo được file Word."}), 500

        with open(out_path, "rb") as fh:
            buf = io.BytesIO(fh.read())
        buf.seek(0)
        resp = send_file(
            buf,
            as_attachment=True,
            download_name=out_name,
            mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        if warnings:
            resp.headers["X-KEW-Word-Warnings"] = urllib.parse.quote("; ".join(warnings))
        return resp
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Lỗi sinh báo cáo Word: {e}"}), 500
    finally:
        shutil.rmtree(work, ignore_errors=True)


@kew_bp.route("/generate-chapter4", methods=["POST"])
def generate_chapter4():
    """
    API endpoint để sinh Chương 4 Word: chỉ các thiết bị có ``type=\"4\"``.

    Sử dụng template ``device4.docx`` (cấu trúc giống ``device.docx``).

    Returns:
        Response: File .docx Chương 4 hoặc lỗi JSON.
    """
    from modules.report.gen_word import build_chapter4_from_zip

    zf = request.files.get("zip") or request.files.get("file")
    if zf is None or not getattr(zf, "filename", None):
        return jsonify({"error": "Cần upload file ZIP (form field zip hoặc file)."}), 400
    if not str(zf.filename).lower().endswith(".zip"):
        return jsonify({"error": "Chỉ chấp nhận file .zip."}), 400

    zip_bytes = zf.read()
    if not zip_bytes:
        return jsonify({"error": "File ZIP rỗng."}), 400

    out_name = _safe_out_name(request.form.get("filename"), "Chương 4.docx", (".docx",))

    work = tempfile.mkdtemp(prefix="kew_chap4_")
    try:
        out_path = os.path.join(work, out_name)
        try:
            _, warnings = build_chapter4_from_zip(zip_bytes, out_path)
        except (FileNotFoundError, ValueError) as e:
            return jsonify({"error": str(e)}), 400
        except RuntimeError as e:
            return jsonify({"error": str(e)}), 400
        if not os.path.isfile(out_path):
            return jsonify({"error": "Không tạo được file Word Chương 4."}), 500

        with open(out_path, "rb") as fh:
            buf = io.BytesIO(fh.read())
        buf.seek(0)
        resp = send_file(
            buf,
            as_attachment=True,
            download_name=out_name,
            mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        if warnings:
            resp.headers["X-KEW-Word-Warnings"] = urllib.parse.quote("; ".join(warnings))
        return resp
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Lỗi sinh báo cáo Chương 4: {e}"}), 500
    finally:
        shutil.rmtree(work, ignore_errors=True)


@kew_bp.route("/generate-chapter5", methods=["POST"])
def generate_chapter5():
    """
    API endpoint để sinh Chương 5 Word: MBA + các thiết bị không có ``type=\"4\"``.

    Returns:
        Response: File .docx Chương 5 hoặc lỗi JSON.
    """
    from modules.report.gen_word import build_chapter5_from_zip

    zf = request.files.get("zip") or request.files.get("file")
    if zf is None or not getattr(zf, "filename", None):
        return jsonify({"error": "Cần upload file ZIP (form field zip hoặc file)."}), 400
    if not str(zf.filename).lower().endswith(".zip"):
        return jsonify({"error": "Chỉ chấp nhận file .zip."}), 400

    zip_bytes = zf.read()
    if not zip_bytes:
        return jsonify({"error": "File ZIP rỗng."}), 400

    out_name = _safe_out_name(request.form.get("filename"), "Chương 5.docx", (".docx",))

    work = tempfile.mkdtemp(prefix="kew_chap5_")
    try:
        out_path = os.path.join(work, out_name)
        try:
            _, warnings = build_chapter5_from_zip(zip_bytes, out_path)
        except (FileNotFoundError, ValueError) as e:
            return jsonify({"error": str(e)}), 400
        except RuntimeError as e:
            return jsonify({"error": str(e)}), 400
        if not os.path.isfile(out_path):
            return jsonify({"error": "Không tạo được file Word Chương 5."}), 500

        with open(out_path, "rb") as fh:
            buf = io.BytesIO(fh.read())
        buf.seek(0)
        resp = send_file(
            buf,
            as_attachment=True,
            download_name=out_name,
            mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        if warnings:
            resp.headers["X-KEW-Word-Warnings"] = urllib.parse.quote("; ".join(warnings))
        return resp
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Lỗi sinh báo cáo Chương 5: {e}"}), 500
    finally:
        shutil.rmtree(work, ignore_errors=True)


@kew_bp.route("/generate-table6", methods=["POST"])
def generate_table6():
    """
    API endpoint để sinh bảng tổng hợp kết quả đo kiểm (Table 6).
    
    Trích xuất các chỉ số I, P, PF, THD, TDD từ Excel hiện trường và 
    tạo bảng tổng hợp trong file Word.
    
    Returns:
        Response: File Word chứa Table 6 hoặc lỗi JSON.
    """
    from modules.report.gen_word import generate_table6_from_zip

    zf = request.files.get("zip") or request.files.get("file")
    if zf is None or not getattr(zf, "filename", None):
        return jsonify({"error": "Cần upload file ZIP (form field zip hoặc file)."}), 400
    if not str(zf.filename).lower().endswith(".zip"):
        return jsonify({"error": "Chỉ chấp nhận file .zip."}), 400

    zip_bytes = zf.read()
    if not zip_bytes:
        return jsonify({"error": "File ZIP rỗng."}), 400

    out_name = _safe_out_name(request.form.get("filename"), "Bang_TongHop_Table6.docx", (".docx",))
    work = tempfile.mkdtemp(prefix="kew_table6_")
    try:
        out_path = os.path.join(work, out_name)
        try:
            _, warnings = generate_table6_from_zip(zip_bytes, out_path)
        except (FileNotFoundError, ValueError) as e:
            return jsonify({"error": str(e)}), 400
        except RuntimeError as e:
            return jsonify({"error": str(e)}), 400
        if not os.path.isfile(out_path):
            return jsonify({"error": "Không tạo được bảng tổng hợp."}), 500

        with open(out_path, "rb") as fh:
            buf = io.BytesIO(fh.read())
        buf.seek(0)
        resp = send_file(
            buf,
            as_attachment=True,
            download_name=out_name,
            mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        if warnings:
            resp.headers["X-KEW-Table6-Warnings"] = urllib.parse.quote("; ".join(warnings))
        return resp
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Lỗi sinh bảng tổng hợp: {e}"}), 500
    finally:
        shutil.rmtree(work, ignore_errors=True)
@kew_bp.route("/generate-excel-mba", methods=["POST"])
def generate_excel_mba():
    """
    API endpoint để sinh báo cáo Excel MBA từ hồ sơ thiết bị (file ZIP).
    Sử dụng template MBA.xlsm với logic copy sheet và bảng tổng hợp.
    """
    from modules.report.gen_word import (
        _find_project_root,
        _find_first_excel,
        read_device_metadata_from_excel,
        _lookup_device_metadata,
        _nfc,
        safe_extract_zip,
    )
    from modules.report.gen_excel_mba import generate_mba_excel_from_devices

    zf = request.files.get("zip") or request.files.get("file")
    if zf is None or not getattr(zf, "filename", None):
        return jsonify({"error": "Cần upload file ZIP (form field zip hoặc file)."}), 400
    
    if not str(zf.filename).lower().endswith(".zip"):
        return jsonify({"error": "Chỉ chấp nhận file .zip."}), 400

    zip_bytes = zf.read()
    if not zip_bytes:
        return jsonify({"error": "File ZIP rỗng."}), 400

    out_name = _safe_out_name(request.form.get("filename"), "BaoCao_MBA.xlsm", (".xlsm", ".xlsx"))

    work = tempfile.mkdtemp(prefix="kew_excel_mba_")
    try:
        extract = os.path.join(work, "in")
        os.makedirs(extract, exist_ok=True)
        try:
            safe_extract_zip(zip_bytes, extract)
        except zipfile.BadZipFile as e:
            return jsonify({"error": f"File ZIP không hợp lệ: {e}"}), 400

        project_root = _find_project_root(Path(extract))
        excel_path = _find_first_excel(Path(extract))
        try:
            metadata = read_device_metadata_from_excel(excel_path) if excel_path else {}
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

        raw_dirs = [
            d for d in project_root.iterdir()
            if d.is_dir() and not d.name.startswith(".") and d.name != "__MACOSX"
        ]

        _stt_fallback = 10**9

        def _device_dir_sort_key(p: Path) -> tuple[int, int, str]:
            from modules.report.gen_word import _resolve_word_section_kind
            m = _lookup_device_metadata(metadata, p.name)
            display = _nfc(m.get("name") or p.name)
            kind = _resolve_word_section_kind({"kind": m.get("kind")}, name=display, default_kind=None)
            st = m.get("stt")
            st_val = st if isinstance(st, int) else _stt_fallback
            return (0 if kind == "mba" else 1, st_val, p.name.lower())

        device_dirs = sorted(raw_dirs, key=_device_dir_sort_key)
        
        devices = []
        for d in device_dirs:
            meta = _lookup_device_metadata(metadata, d.name)
            display = _nfc(meta.get("name") or d.name)
            devices.append({
                "name": display,
                "folder": d,
                "kind": meta.get("kind"),
                "excel_params": meta.get("excel_params") or {},
            })

        from modules.report.gen_word import _resolve_word_section_kind

        def _is_mba(d):
            k = d.get("kind")
            spec = {"kind": k} if k is not None else {}
            return _resolve_word_section_kind(spec, name=d.get("name", ""), default_kind=None) == "mba"

        if not any(_is_mba(d) for d in devices):
            return jsonify({"error": (
                "Không có thiết bị MBA nào trong file ZIP (cần ít nhất một thiết bị "
                "có cột type = MBA trong file Excel hiện trường)."
            )}), 400

        template_path = _MBA_TEMPLATE_PATH
        out_path = os.path.join(work, out_name)
        
        try:
            generate_mba_excel_from_devices(devices, out_path, template_path)
        except Exception as e:
            traceback.print_exc()
            return jsonify({"error": f"Lỗi sinh báo cáo Excel MBA: {e}"}), 500

        if not os.path.isfile(out_path):
            return jsonify({"error": "Không tạo được file Excel MBA."}), 500

        with open(out_path, "rb") as fh:
            buf = io.BytesIO(fh.read())
        buf.seek(0)
        
        return send_file(
            buf,
            as_attachment=True,
            download_name=out_name,
            mimetype="application/vnd.ms-excel.sheet.macroEnabled.12" if out_name.endswith(".xlsm") else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Lỗi hệ thống: {e}"}), 500
    finally:
        shutil.rmtree(work, ignore_errors=True)
