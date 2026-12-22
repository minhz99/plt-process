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

_TASK_TTL_SECONDS = 1800
_ABORTED_MESSAGE = "Lỗi hệ thống: tiến trình dừng bất thường."


def _fail_if_unfinished(task_id):
    """Worker thoát mà chưa ghi trạng thái kết thúc thì đánh dấu ``failed``."""
    with kew_tasks_lock:
        task = kew_tasks.get(task_id)
        if task and task["status"] == "processing":
            task.update({
                "status": "failed",
                "finished_at": time.time(),
                "errors": [_ABORTED_MESSAGE],
            })


def _cleanup_old_tasks():
    """Xóa task đã xong quá hạn (temp files & memory); không đụng task đang chạy."""
    with kew_tasks_lock:
        now = time.time()
        expired = [
            tid for tid, task in kew_tasks.items()
            if task.get("status") != "processing"
            and now - task.get("finished_at", task.get("created_at", 0)) > _TASK_TTL_SECONDS
        ]
        removed = [(tid, kew_tasks.pop(tid)) for tid in expired]
    for tid, task in removed:
        res_path = task.get("result_path")
        if res_path and os.path.isfile(res_path):
            try:
                os.remove(res_path)
            except OSError:
                pass
        work_dir = task.get("work_dir")
        if work_dir and os.path.exists(work_dir):
            shutil.rmtree(work_dir, ignore_errors=True)
            # Còn file bị khóa: giữ task để lần dọn sau thử lại
            if os.path.exists(work_dir):
                with kew_tasks_lock:
                    kew_tasks[tid] = task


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
                            "finished_at": time.time(),
                            "errors": fatal,
                            "warnings": warnings
                        })
                    else:
                        kew_tasks[task_id].update({
                            "status": "completed",
                            "finished_at": time.time(),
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
                        "finished_at": time.time(),
                        "errors": [f"Lỗi hệ thống: {e}"]
                    })
        finally:
            _fail_if_unfinished(task_id)

    threading.Thread(target=worker_task, daemon=True).start()

    return jsonify({"task_id": task_id})


@kew_bp.route("/task-status/<task_id>", methods=["GET"])
def get_task_status(task_id):
    """API truy vấn trạng thái tiến trình của Task."""
    with kew_tasks_lock:
        task = kew_tasks.get(task_id)
        if task:
            keys = ["status", "progress", "step", "warnings", "errors"]
            if "files" in task:
                keys += ["input", "files"]
            data = {k: task[k] for k in keys}
    if not task:
        return jsonify({"error": "Không tìm thấy thông tin tiến trình hoặc tiến trình đã quá hạn."}), 404

    return jsonify(data)


@kew_bp.route("/process", methods=["POST"])
def process_kew():
    """Một lần nạp ZIP: xử lý hồ sơ KEW và tạo các báo cáo (chạy nền).

    Form: ``zip`` (hoặc ``file``), ``project_name`` (tùy chọn), ``reports``
    (khóa ngăn bằng dấu phẩy; không gửi = tất cả, rỗng = chỉ hồ sơ).
    """
    from modules.compress.rust_backend import ImgcoreMissingError
    from modules.kew import pipeline

    _cleanup_old_tasks()

    zf = request.files.get("zip") or request.files.get("file")
    if zf is None or not getattr(zf, "filename", None):
        return jsonify({"error": "Cần upload file ZIP (form field zip hoặc file)."}), 400
    if not str(zf.filename).lower().endswith(".zip"):
        return jsonify({"error": "Chỉ chấp nhận file .zip."}), 400

    raw_reports = request.form.get("reports")
    if raw_reports is None:
        reports = list(pipeline.REPORT_KEYS)
    else:
        reports = [r.strip() for r in raw_reports.split(",") if r.strip()]
        if any(r not in pipeline.REPORT_KEYS for r in reports):
            return jsonify({"error": "Danh sách báo cáo không hợp lệ."}), 400

    project_name = pipeline.safe_project_name(request.form.get("project_name"), str(zf.filename))

    work_dir = tempfile.mkdtemp(prefix="kew1_")
    zip_path = Path(work_dir) / "upload.zip"
    started = False
    try:
        zf.save(str(zip_path))
        if zip_path.stat().st_size == 0:
            return jsonify({"error": "File ZIP rỗng."}), 400
        if not zipfile.is_zipfile(zip_path):
            return jsonify({"error": "File ZIP không hợp lệ hoặc bị hỏng."}), 400

        task_id = str(uuid.uuid4())
        with kew_tasks_lock:
            kew_tasks[task_id] = {
                "status": "processing",
                "progress": 0,
                "step": "Giải nén tệp ZIP...",
                "created_at": time.time(),
                "work_dir": work_dir,
                "original_filename": project_name,
                "result_path": None,
                "warnings": [],
                "errors": [],
                "input": None,
                "files": [],
                "paths": {},
            }

        def update(values):
            with kew_tasks_lock:
                if task_id in kew_tasks:
                    kew_tasks[task_id].update(values)

        def finish(status, **values):
            update({"status": status, "finished_at": time.time(), **values})

        def worker_task():
            try:
                result = pipeline.run_pipeline(
                    zip_path,
                    Path(work_dir),
                    project_name,
                    reports,
                    progress=lambda pct, step: update({"progress": pct, "step": step}),
                    on_input=lambda info: update({"input": info}),
                )
                finish("completed", progress=100, step="Hoàn tất", input=result.input,
                       files=result.files, paths=result.paths, warnings=result.warnings)
            except pipeline.PipelineError as e:
                finish("failed", errors=e.errors, warnings=e.warnings)
            except ImgcoreMissingError as e:
                finish("failed", errors=[str(e)])
            except Exception as e:
                pipeline.log_exception(e)
                finish("failed", errors=[pipeline.shorten_paths(f"Lỗi hệ thống: {e}")])
            finally:
                _fail_if_unfinished(task_id)

        threading.Thread(target=worker_task, daemon=True).start()
        started = True
        return jsonify({"task_id": task_id, "project_name": project_name})
    finally:
        if not started:
            shutil.rmtree(work_dir, ignore_errors=True)


@kew_bp.route("/task-file/<task_id>/<key>", methods=["GET"])
def download_task_file(task_id, key):
    """Tải một file kết quả theo khóa trong danh sách ``files`` của task."""
    missing = {"error": "Không tìm thấy tệp kết quả hoặc tệp đã bị xóa do hết hạn."}
    with kew_tasks_lock:
        task = kew_tasks.get(task_id)
        status = task["status"] if task else None
        path = task.get("paths", {}).get(key) if task else None
    if not task:
        return jsonify(missing), 404
    if status == "processing":
        return jsonify({"error": "Tiến trình chưa hoàn thành."}), 400
    if not path or not os.path.isfile(path):
        return jsonify(missing), 404
    try:
        return send_file(str(path), as_attachment=True, download_name=Path(path).name)
    except OSError:  # file bị dọn giữa lúc kiểm tra và lúc mở
        return jsonify(missing), 404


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
    from modules.report.gen_word import safe_extract_zip
    from modules.report.gen_excel_mba import (
        NO_MBA_MESSAGE,
        collect_report_devices,
        is_mba_device,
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

        try:
            devices = collect_report_devices(Path(extract))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

        if not any(is_mba_device(d) for d in devices):
            return jsonify({"error": NO_MBA_MESSAGE}), 400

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
