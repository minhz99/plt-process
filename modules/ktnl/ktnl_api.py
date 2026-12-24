# -*- coding: utf-8 -*-
"""
KTNL API Blueprint: sinh các phần Word của báo cáo kiểm toán năng lượng.

Hai tính năng chính:
- Dữ liệu năng lượng (DLNL): từ file Excel dữ liệu tiêu thụ.
- Giải pháp tiết kiệm năng lượng (GP-TKNL): từ file Excel tính toán giải pháp.
"""
from __future__ import annotations

import functools
import io
import ipaddress
import json
import os
import re
import shutil
import tempfile
import zipfile
import zlib
from datetime import datetime
from urllib.parse import quote, urlsplit

import openpyxl
from flask import Blueprint, current_app, jsonify, request, send_file

from modules.archive import ensure_zip
from modules.ktnl import (ai_assist, catalog, gp_engine, gp_suggest, gp_workbook, narrative,
                          noi_vi, review, word_post, xlsx_template)
from modules.ktnl.gen_dlnl import draft_dlnl, generate_dlnl
from modules.ktnl.gen_gp import draft_gp, generate_gp
from modules.ktnl.loader_dlnl import load_dlnl
from modules.ktnl.loader_gp import load_gp
from modules.ktnl.vnnum import is_num, norm_text

ktnl_bp = Blueprint('ktnl_bp', __name__)

KTNL_VERSION = "1.15.0"
ALLOWED_EXT = {".xlsx", ".xlsm", ".xls"}
BASE_DOCX = os.path.join("static", "ktnl-template", "base.docx")
CATALOG_PATH = catalog.CATALOG_PATH
NARRATIVE_PATH = narrative.path_beside(CATALOG_PATH)
# trường `edits` (nội dung đã sửa) lớn hơn hạn mức trường form mặc định 500 KB của Flask
MAX_FORM_BYTES = 32_000_000
MAX_SLOT_BYTES = 2 * 1024 * 1024
MAX_SLOT_FILES = 400
MAX_SLOT_TOTAL = 20 * 1024 * 1024
_SLOT_NAME = re.compile(r"gp\d+_(hien_trang|de_xuat)(\.md|\.txt)?")


@ktnl_bp.before_request
def _allow_large_fields():
    request.max_form_memory_size = MAX_FORM_BYTES


def _safe_name(name: str) -> str:
    """Bỏ các ký tự không hợp lệ khỏi tên file để an toàn khi lưu và tải về."""
    name = norm_text(name).replace("/", "-").replace("\\", "-")
    keep = [c for c in name if c.isalnum() or c in " ._-()"]
    return "".join(keep).strip() or "bao-cao"


def _check_xlsx(path: str, display_name: str) -> None:
    """Raise ValueError tiếng Việt nếu file không phải workbook .xlsx/.xlsm đọc được."""
    name = os.path.basename(norm_text(display_name)) or "không tên"
    msg = (f"File '{name}' không phải file Excel .xlsx hợp lệ. "
           "Hãy mở bằng Excel và lưu lại dạng .xlsx.")
    if not zipfile.is_zipfile(path):
        raise ValueError(msg)
    try:
        wb = openpyxl.load_workbook(path, read_only=True)
        wb.close()
    except Exception as exc:                      # noqa: BLE001
        raise ValueError(msg) from exc


def _save_upload(file_storage, workdir: str, stem: str = "input") -> str:
    """Lưu file người dùng tải lên vào thư mục tạm, kiểm tra là .xlsx hợp lệ, trả về đường dẫn."""
    ext = os.path.splitext(file_storage.filename or "")[1].lower()
    if ext not in ALLOWED_EXT:
        raise ValueError(f"Định dạng {ext or 'không rõ'} không được hỗ trợ. "
                         "Vui lòng chọn file .xlsx hoặc .xlsm.")
    path = os.path.join(workdir, stem + ext)
    file_storage.save(path)
    _check_xlsx(path, file_storage.filename)
    return path


def _get_file(*names):
    """Lấy file từ request theo một trong các tên trường."""
    for n in names:
        f = request.files.get(n)
        if f and f.filename:
            return f
    return None


def _as_bool(value, default: bool = False) -> bool:
    """Đọc giá trị boolean từ form."""
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _parse_selection(raw):
    """
    Đọc danh sách giải pháp người dùng chọn từ trường form dạng JSON.

    Returns:
        list | None: None nghĩa là không chọn riêng, dùng toàn bộ giải pháp trong Excel.
    """
    if raw is None or not str(raw).strip():
        return None
    try:
        items = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"Danh sách giải pháp đã chọn không hợp lệ: {exc}") from exc
    if not isinstance(items, list):
        raise ValueError("Danh sách giải pháp đã chọn phải là một mảng.")
    out = []
    for it in items[:200]:
        if not isinstance(it, dict):
            continue
        src = "library" if it.get("src") == "library" else "excel"
        narr = it.get("narr")
        out.append({"src": src, "index": it.get("index"), "id": it.get("id"),
                    "narr": narr if isinstance(narr, str) else None,
                    "key": it.get("key") if isinstance(it.get("key"), str) else None})
    if not out:
        raise ValueError("Chưa chọn giải pháp nào để đưa vào báo cáo.")
    return out


def _as_float(value):
    """Đọc giá trị số thực từ form, trả về None nếu không hợp lệ."""
    try:
        return float(str(value).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None


def _send(path: str, download_name: str):
    """Trả file về cho trình duyệt, đọc hết vào bộ nhớ để xoá được thư mục tạm."""
    with open(path, "rb") as f:
        data = f.read()
    return send_file(io.BytesIO(data), as_attachment=True, download_name=download_name,
                     mimetype="application/vnd.openxmlformats-officedocument."
                              "wordprocessingml.document")


def _send_zip(files: list[tuple[str, str]], download_name: str):
    """Nén các file (đường dẫn, tên trong ZIP) và trả về cho trình duyệt."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, name in files:
            z.write(path, name)
    buf.seek(0)
    return send_file(buf, as_attachment=True, mimetype="application/zip",
                     download_name=download_name)


def _form_int(name: str, default: int, lo: int, hi: int, label: str) -> int:
    """Đọc số nguyên trong khoảng cho phép từ form; để trống thì dùng mặc định."""
    raw = (request.form.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = None
    if value is None or not lo <= value <= hi:
        raise ValueError(f"{label} phải là số nguyên từ {lo} đến {hi}.")
    return value


def _dlnl_options() -> dict:
    """Mọi tuỳ chọn trình bày phần DLNL, dùng chung cho Word và bản nháp."""
    return {
        "chapter_material": _form_int("chapter_material", 3, 1, 20, "Số chương nguyên liệu"),
        "chapter_energy": _form_int("chapter_energy", 5, 1, 20, "Số chương năng lượng"),
        **{name: request.form.get(name) or None
           for name in ("section_material", "section_price", "section_use", "section_sec")},
        "include_tariff": _as_bool(request.form.get("include_tariff"), True),
    }


def _refresh_fields(*paths: str) -> None:
    """
    Cập nhật trường và mục lục bằng Word (mặc định bật, update_fields=0 thì bỏ qua).

    Làm trên bản sao và chỉ thay file gốc khi thành công, nên máy không có Word hay
    Word lỗi vẫn trả được file đã sinh.
    """
    if not _as_bool(request.form.get("update_fields"), True):
        return
    for path in paths:
        root, ext = os.path.splitext(path)
        copy = f"{root}.capnhat{ext}"
        try:
            shutil.copyfile(path, copy)
            result = word_post.update_fields(copy)
            if result.get("ok"):
                os.replace(copy, path)
            elif word_post.word_available():
                current_app.logger.warning("KTNL: %s", result.get("message"))
        except Exception as exc:                  # noqa: BLE001
            current_app.logger.warning("KTNL: không cập nhật được bằng Word: %s", exc)


def _extract_slots(file_storage, workdir: str) -> str | None:
    """Giải nén ZIP nội dung hiện trạng/đề xuất; chỉ lấy file đúng tên gpN_*."""
    if not file_storage or not file_storage.filename:
        return None
    slots_dir = os.path.join(workdir, "slots")
    os.makedirs(slots_dir, exist_ok=True)
    upload = os.path.join(workdir, "slots_upload.bin")
    file_storage.save(upload)
    archive_path = ensure_zip(
        upload,
        accept=lambda name: bool(_SLOT_NAME.fullmatch(os.path.basename(name).lower())),
        max_total_bytes=MAX_SLOT_TOTAL + MAX_SLOT_BYTES,
    )
    try:
        with zipfile.ZipFile(archive_path) as z:
            count = total = 0
            for member in z.namelist():
                name = os.path.basename(member).lower()
                if not _SLOT_NAME.fullmatch(name):
                    continue
                count += 1
                if count > MAX_SLOT_FILES:
                    raise ValueError(f"File ZIP có quá {MAX_SLOT_FILES} file nội dung.")
                with z.open(member) as src:
                    content = src.read(MAX_SLOT_BYTES + 1)
                if len(content) > MAX_SLOT_BYTES:
                    raise ValueError(f"File nội dung '{name}' lớn hơn 2 MB.")
                total += len(content)
                if total > MAX_SLOT_TOTAL:
                    raise ValueError("Tổng nội dung giải nén của file ZIP lớn hơn 20 MB.")
                with open(os.path.join(slots_dir, name), "wb") as dst:
                    dst.write(content)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error,
            EOFError) as exc:
        raise ValueError("File ZIP nội dung hiện trạng/đề xuất bị hỏng hoặc không đọc "
                         "được.") from exc
    return slots_dir


def _gp_options(workdir: str, selection: list | None) -> dict:
    """Mọi tuỳ chọn trình bày phần giải pháp, dùng chung cho Word và bản nháp."""
    photo_count = _form_int("photo_slots", 0, 0, 20, "Số khung ảnh")
    return {
        "chapter": _form_int("chapter", 7, 1, 20, "Số chương giải pháp"),
        **{name: request.form.get(name) or None
           for name in ("section_list", "section_detail", "section_end")},
        "slots_dir": _extract_slots(request.files.get("slots"), workdir),
        "photo_slots": photo_count or None,
        "include_summary": _as_bool(request.form.get("include_summary"), True),
        "base_year_toe": _as_float(request.form.get("base_year_toe")),
        "base_year_label": request.form.get("base_year_label") or None,
        "use_catalog": _as_bool(request.form.get("use_catalog"), True),
        "selection": selection,
        "use_library_text": _as_bool(request.form.get("use_library_text"), True),
        "highlight_library": _as_bool(request.form.get("highlight_library"), True),
    }


def _gp_input(f, workdir: str) -> tuple[str | None, list | None]:
    """Kiểm tra file Excel và danh sách chọn của phần giải pháp; trả (đường dẫn, danh sách)."""
    selection = _parse_selection(request.form.get("selection"))
    has_library = bool(selection) and any(x["src"] == "library" for x in selection)
    if f is None and not has_library:
        raise ValueError("Vui lòng chọn file Excel giải pháp hoặc thêm giải pháp từ thư viện.")
    path = _save_upload(f, workdir) if f is not None else None
    if f is None and any(x["src"] == "excel" for x in selection):
        raise ValueError("Danh sách có giải pháp của file Excel nhưng chưa chọn file.")
    return path, selection


def _read_edits() -> dict:
    """Nội dung người dùng đã sửa hoặc duyệt, gửi kèm form."""
    return review.parse_edits(request.form.get("edits"))


def _with_edit_warnings(response, warnings: list[str]):
    """Gắn cảnh báo về bản sửa vào header của file trả về."""
    if warnings:
        brief = [w[:200] for w in warnings[:10]]
        response.headers["X-Ktnl-Edit-Warnings"] = quote(json.dumps(brief, ensure_ascii=False))
    return response


def _with_excel() -> bool:
    """Người dùng có muốn kèm file Excel tính toán hay không (mặc định có)."""
    return _as_bool(request.form.get("with_excel"), True)


_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
_LOCAL_ONLY_MSG = ("Chỉ cài đặt AI được trên máy đang chạy app. "
                   "Hãy mở http://localhost:5525 trên máy đó.")
_JSON_ONLY_MSG = ("Yêu cầu phải gửi dạng application/json. "
                  "Hãy mở http://localhost:5525 trên máy chạy app để cài đặt.")


def _from_this_machine() -> bool:
    """Yêu cầu đến từ chính máy chạy app, mở bằng địa chỉ cục bộ, cùng nguồn gốc."""
    try:
        ip = ipaddress.ip_address(request.remote_addr or "")
        if not (getattr(ip, "ipv4_mapped", None) or ip).is_loopback:
            return False
        host = request.headers.get("Host", "")
        if urlsplit("//" + host).hostname not in _LOCAL_HOSTS:      # chống DNS rebinding
            return False
        origin = request.headers.get("Origin")
        if origin is None:
            return True
        parts = urlsplit(origin)
        return parts.scheme in ("http", "https") and parts.netloc.lower() == host.lower()
    except ValueError:
        return False


def _local_only(view):
    """Chỉ cho máy chạy app gọi; mọi phản hồi không được lưu đệm."""
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if not _from_this_machine():
            result = jsonify({"error": _LOCAL_ONLY_MSG}), 403
        elif request.method not in ("GET", "HEAD") and request.mimetype != "application/json":
            result = jsonify({"error": _JSON_ONLY_MSG}), 403
        else:
            result = view(*args, **kwargs)
        response = current_app.make_response(result)
        response.headers["Cache-Control"] = "no-store"
        return response
    return wrapper


def _ai_form() -> dict:
    """Ba trường url, key, model của yêu cầu cài đặt AI; thiếu hoặc null coi là rỗng."""
    try:
        payload = request.get_json(silent=True)
    except RecursionError:          # JSON lồng quá sâu: silent=True không bắt lỗi này
        payload = None
    if not isinstance(payload, dict):
        raise ValueError("Dữ liệu gửi lên phải là một đối tượng JSON.")
    out = {}
    for name in ("url", "key", "model"):
        value = payload.get(name)
        value = "" if value is None else value
        if not isinstance(value, str):
            raise ValueError(f"Trường '{name}' phải là chuỗi.")
        out[name] = value
    return out


_WRITE_FAILED_MSG = "Không ghi được file cài đặt AI trên máy này."


@ktnl_bp.route('/ai/settings', methods=['GET'])
@_local_only
def ai_settings():
    """Cài đặt AI đang dùng (không gồm khoá)."""
    return jsonify(ai_assist.settings())


@ktnl_bp.route('/ai/settings', methods=['POST'])
@_local_only
def ai_settings_save():
    """Lưu cài đặt AI (JSON {url, key, model}); khoá rỗng là giữ khoá cũ."""
    try:
        ai_assist.save_settings(**_ai_form())
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except OSError as exc:
        current_app.logger.warning("KTNL: lỗi ghi cài đặt AI: %s", type(exc).__name__)
        return jsonify({"error": _WRITE_FAILED_MSG}), 500
    return jsonify(ai_assist.settings())


@ktnl_bp.route('/ai/settings', methods=['DELETE'])
@_local_only
def ai_settings_delete():
    """Xoá cài đặt AI đã lưu trong app."""
    try:
        ai_assist.delete_settings()
    except OSError as exc:
        current_app.logger.warning("KTNL: lỗi xoá cài đặt AI: %s", type(exc).__name__)
        return jsonify({"error": _WRITE_FAILED_MSG}), 500
    return jsonify(ai_assist.settings())


@ktnl_bp.route('/ai/models', methods=['POST'])
@_local_only
def ai_models():
    """Danh sách mô hình của dịch vụ (JSON {url, key})."""
    try:
        form = _ai_form()
        models = ai_assist.list_models(form["url"], form["key"])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except ai_assist.AiError as exc:
        return jsonify({"error": str(exc)}), 502
    except Exception as exc:                      # noqa: BLE001
        current_app.logger.warning("KTNL: lỗi lấy danh sách mô hình: %s", type(exc).__name__)
        return jsonify({"error": "Không lấy được danh sách mô hình."}), 502
    return jsonify({"models": models})


@ktnl_bp.route('/health', methods=['GET'])
def health():
    """Kiểm tra module KTNL đã được nạp và các phụ thuộc sẵn sàng."""
    return jsonify({
        "module": "ktnl",
        "status": "ok",
        "version": KTNL_VERSION,
        "base_docx": os.path.isfile(BASE_DOCX),
        "word_com": word_post.word_available(),
        "catalog": len(catalog.load_catalog(CATALOG_PATH).get("solutions", [])),
        "narratives": len(narrative.load(NARRATIVE_PATH).get("items", {})),
        "ai_host": ai_assist.host(),
    })


@ktnl_bp.route('/template/<kind>', methods=['GET'])
def excel_template(kind: str):
    """Tải file Excel mẫu: 'dlnl' (dữ liệu năng lượng) hoặc 'gp' (giải pháp TKNL)."""
    makers = {"dlnl": (xlsx_template.write_dlnl_template, "Mau DLNL.xlsx"),
              "gp": (xlsx_template.write_gp_template, "Mau GP TKNL.xlsx")}
    if kind not in makers:
        return jsonify({"error": f"Không có mẫu '{kind}'. Dùng dlnl hoặc gp."}), 404
    maker, download = makers[kind]
    workdir = tempfile.mkdtemp(prefix="ktnl_tpl_")
    try:
        path = maker(os.path.join(workdir, "mau.xlsx"))
        with open(path, "rb") as fh:
            data = fh.read()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return send_file(io.BytesIO(data), as_attachment=True, download_name=download,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@ktnl_bp.route('/gp-workbook', methods=['POST'])
def gp_workbook_api():
    """Tạo file Excel nhập số liệu cho các giải pháp đã chọn (JSON {ids, company?})."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Dữ liệu gửi lên phải là một đối tượng JSON."}), 400
    company = payload.get("company")
    company = "" if company is None else company
    if not isinstance(company, str):
        return jsonify({"error": "Trường 'company' phải là chuỗi."}), 400
    workdir = tempfile.mkdtemp(prefix="ktnl_wb_")
    try:
        path = gp_workbook.build_workbook(payload.get("ids"), os.path.join(workdir, "gp.xlsx"),
                                          company=company, catalog_path=CATALOG_PATH)
        with open(path, "rb") as fh:
            data = fh.read()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:                      # noqa: BLE001
        return jsonify({"error": f"Lỗi khi tạo file Excel: {exc}"}), 500
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    name = _safe_name(gp_workbook.clean_company(company)[:80] or "Nhap so lieu")
    return send_file(io.BytesIO(data), as_attachment=True,
                     download_name=f"GP TKNL - {name}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@ktnl_bp.route('/gp-schema', methods=['GET'])
def gp_info_schema():
    """Các ô nhập của sheet 'Thong tin chung'."""
    return jsonify(gp_engine.info_schema())


@ktnl_bp.route('/gp-schema/<solution_id>', methods=['GET'])
def gp_solution_schema(solution_id: str):
    """Các ô nhập của một giải pháp."""
    try:
        return jsonify(gp_engine.input_schema(solution_id, catalog_path=CATALOG_PATH))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@ktnl_bp.route('/gp-compute', methods=['POST'])
def gp_compute_api():
    """Tính giải pháp từ số nhập (JSON {selections, info?, company?, xlsx?})."""
    try:
        payload = request.get_json(silent=True)
    except RecursionError:
        payload = None
    if not isinstance(payload, dict):
        return jsonify({"error": "Dữ liệu gửi lên phải là một đối tượng JSON."}), 400
    company = payload.get("company")
    company = "" if company is None else company
    if not isinstance(company, str):
        return jsonify({"error": "Trường 'company' phải là chuỗi."}), 400
    want_file = payload.get("xlsx", False)
    if not isinstance(want_file, bool):
        return jsonify({"error": "Trường 'xlsx' phải là true hoặc false."}), 400
    workdir = tempfile.mkdtemp(prefix="ktnl_calc_")
    try:
        out = os.path.join(workdir, "gp.xlsx") if want_file else None
        result = gp_engine.compute(payload.get("selections"), payload.get("info"), out,
                                   company, catalog_path=CATALOG_PATH)
        if not want_file:
            del result["duong_dan"]
            return jsonify(result)
        with open(out, "rb") as fh:
            data = fh.read()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:                      # noqa: BLE001
        return jsonify({"error": f"Lỗi khi tính giải pháp: {exc}"}), 500
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    name = _safe_name(gp_workbook.clean_company(company)[:80] or "Tinh toan")
    return send_file(io.BytesIO(data), as_attachment=True,
                     download_name=f"GP TKNL - {name}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@ktnl_bp.route('/gp-suggest', methods=['POST'])
def gp_suggest_api():
    """Gợi ý giải pháp TKNL từ hồ sơ khảo sát: {"ho_so": {...}, "toi_da": số hoặc bỏ trống}."""
    try:
        payload = request.get_json(silent=True)
    except RecursionError:          # JSON lồng quá sâu: silent=True không bắt lỗi này
        payload = None
    if not isinstance(payload, dict):
        return jsonify({"error": "Dữ liệu gửi lên phải là một đối tượng JSON."}), 400
    try:
        return jsonify(gp_suggest.suggest(payload.get("ho_so"), payload.get("toi_da"),
                                          catalog_path=CATALOG_PATH))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:                      # noqa: BLE001
        return jsonify({"error": f"Lỗi khi gợi ý giải pháp: {exc}"}), 500


@ktnl_bp.route('/catalog', methods=['GET'])
def catalog_list():
    """Tra cứu danh mục giải pháp mẫu theo từ khoá và nhóm."""
    q = request.args.get("q", "")
    cat = request.args.get("category", "")
    try:
        limit = max(1, min(300, int(request.args.get("limit") or 200)))
    except ValueError:
        limit = 200
    items = catalog.search(q, cat, limit, CATALOG_PATH)
    brief = [{**{k: e.get(k) for k in ("id", "name", "category", "category_name",
                                       "file", "n_params", "n_inputs", "lifetime",
                                       "narrative_only")},
              "has_narrative": bool(e.get("narrative"))}
             for e in items]
    return jsonify({"categories": catalog.categories(CATALOG_PATH),
                    "count": len(brief), "solutions": brief})


@ktnl_bp.route('/catalog/<solution_id>', methods=['GET'])
def catalog_detail(solution_id: str):
    """Chi tiết một giải pháp mẫu: nhóm thông số, thông số cần nhập, hạng mục đầu tư."""
    data = catalog.load_catalog(CATALOG_PATH)
    for e in data.get("solutions", []):
        if e.get("id") == solution_id:
            out = catalog.public(e)
            out["checklist"] = catalog.input_checklist(e)
            out["location"] = catalog.location_for(e, e.get("name", ""))
            out["narrative_info"] = narrative.summary(e.get("narrative"), NARRATIVE_PATH)
            out["narrative_preview"] = narrative.preview(e.get("narrative"), 700, NARRATIVE_PATH)
            return jsonify(out)
    return jsonify({"error": "Không tìm thấy giải pháp trong danh mục."}), 404


@ktnl_bp.route('/match', methods=['POST'])
def match_names():
    """Ghép một danh sách tên giải pháp với danh mục thư viện."""
    payload = request.get_json(silent=True) or {}
    names = payload.get("names") or []
    if not isinstance(names, list):
        return jsonify({"error": "Trường 'names' phải là danh sách."}), 400
    out = []
    for name in names[:100]:
        m = catalog.match(str(name), CATALOG_PATH)
        out.append({
            "name": name,
            "ok": m.ok,
            "score": m.score,
            "match": m.entry and {k: m.entry.get(k) for k in ("id", "name", "file",
                                                              "category_name", "narrative")},
            "narr_ok": m.narr_ok,
            "location": catalog.location_for(m.entry if m.ok else None, str(name)),
            "checklist": catalog.input_checklist(m.entry) if m.ok else [],
        })
    return jsonify({"results": out})


@ktnl_bp.route('/inspect', methods=['POST'])
def inspect():
    """
    Đọc thử file Excel và trả về tóm tắt nội dung cùng danh sách cảnh báo.

    Dùng để người dùng kiểm tra dữ liệu trước khi sinh báo cáo.
    """
    kind = (request.form.get("kind") or "dlnl").strip().lower()
    f = _get_file("file", "dlnl", "gp")
    if f is None:
        return jsonify({"error": "Vui lòng chọn file Excel."}), 400
    workdir = tempfile.mkdtemp(prefix="ktnl_")
    try:
        path = _save_upload(f, workdir)
        if kind == "gp":
            data = load_gp(path)
            if data.solutions:
                noi_vi.ensure_first(data, list(data.solutions), renumber=False)
            missing_images = noi_vi.image_warning()
            if missing_images:
                data.warnings.append(missing_images)
            return jsonify({
                "kind": "gp",
                "company": data.company,
                "elec_price": data.elec_price,
                "plt": data.plt,
                "solutions": [{
                    "index": s.index, "key": s.key, "name": s.name, "group": s.group,
                    "kind": s.kind, "sheet": s.sheet,
                    "invest": s.invest, "save_cost": s.save_cost,
                    "save_elec_kwh": s.save_elec_kwh, "save_toe": s.save_toe,
                    "payback_months": s.payback_months,
                    "blocks": [b.kind for b in s.blocks],
                    "phases": s.phases,
                    "locked": s.noi_vi,
                    "entry_id": s.entry_id,
                    **({} if s.noi_vi else _catalog_fields(s.name, s.entry_id)),
                } for s in data.solutions],
                "totals": data.totals(),
                "warnings": data.warnings,
            })
        data = load_dlnl(path)
        return jsonify({
            "kind": "dlnl",
            "company": data.company,
            "periods": [{"label": p.short, "months": p.n_months, "partial": p.partial}
                        for p in data.periods],
            "base_period": data.base_period.short if data.base_period else None,
            "fuels": [{"name": s.name, "unit": s.unit,
                       "totals": {p.short: s.year_sum(p) for p in data.periods}}
                      for s in data.active_fuels()],
            "toe": {p.short: sum(v for m in p.months
                                 if is_num(v := data.toe_month.get((p.label, m))))
                    for p in data.periods},
            "products": [s.name for s in data.products],
            "materials": [s.name for s in data.materials],
            "sec": [b.fuel for b in data.sec],
            "baseline_points": len(data.baseline_rows),
            "warnings": data.warnings,
        })
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:                      # noqa: BLE001
        return jsonify({"error": f"Không đọc được file: {exc}"}), 400
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _narr_option(entry: dict | None) -> dict | None:
    """Một phương án nội dung mô tả để người dùng chọn: mục thư viện kèm tóm tắt."""
    if not entry or not entry.get("narrative"):
        return None
    info = narrative.summary(entry["narrative"], NARRATIVE_PATH) or {}
    return {"key": entry["narrative"], "name": entry.get("name"),
            "title": info.get("title") or entry.get("name"),
            "words": (info.get("words_hien_trang", 0) + info.get("words_de_xuat", 0)),
            "flags": info.get("flags", [])}


def _catalog_fields(name: str, entry_id: str | None = None) -> dict:
    """Thông tin ghép danh mục và nội dung mô tả kèm theo mỗi giải pháp khi kiểm tra dữ liệu."""
    try:
        entry = next((e for e in catalog.load_catalog(CATALOG_PATH).get("solutions", [])
                      if entry_id and e.get("id") == entry_id), None)
        if entry:                       # file do công cụ tạo: biết chắc mục thư viện
            m = catalog.Match(entry=catalog.public(entry), score=1.0)
        else:
            m = catalog.match(name, CATALOG_PATH, top=8)
    except Exception:                                  # noqa: BLE001
        return {}
    options = [o for o in (_narr_option(m.entry), *(_narr_option(a) for a in m.alternatives)) if o]
    return {
        "catalog": m.entry and {"id": m.entry.get("id"), "name": m.entry.get("name"),
                                "file": m.entry.get("file"),
                                "category_name": m.entry.get("category_name")},
        "catalog_ok": m.ok,
        "catalog_score": m.score,
        "narr_ok": True if entry else m.narr_ok,
        "narr_options": options[:6],
        "location": catalog.location_for(m.entry if m.ok else None, name),
    }


@ktnl_bp.route('/generate-dlnl', methods=['POST'])
def generate_dlnl_api():
    """Sinh file Word phần Dữ liệu năng lượng từ file Excel DLNL."""
    f = _get_file("file", "dlnl")
    if f is None:
        return jsonify({"error": "Vui lòng chọn file Excel dữ liệu năng lượng."}), 400
    workdir = tempfile.mkdtemp(prefix="ktnl_")
    try:
        edits = _read_edits()
        options = _dlnl_options()
        path = _save_upload(f, workdir)
        out = os.path.join(workdir, "dlnl.docx")
        xlsx = os.path.join(workdir, "dlnl.xlsx") if _with_excel() else None
        info = generate_dlnl(path, out, base_docx=BASE_DOCX, xlsx_out=xlsx, edits=edits,
                             workdir=os.path.join(workdir, "fig"), **options)
        _refresh_fields(out)
        stem = _safe_name(f"DLNL - {info.get('company') or 'Cong ty'}")
        if xlsx:
            response = _send_zip([(out, stem + ".docx"), (xlsx, stem + " - Tinh toan.xlsx")],
                                 stem + ".zip")
        else:
            response = _send(out, stem + ".docx")
        return _with_edit_warnings(response, info["edit_warnings"])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:                      # noqa: BLE001
        return jsonify({"error": f"Lỗi khi sinh báo cáo: {exc}"}), 500
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@ktnl_bp.route('/generate-gp', methods=['POST'])
def generate_gp_api():
    """
    Sinh file Word phần Giải pháp tiết kiệm năng lượng.

    Có thể chọn giải pháp đưa vào báo cáo qua trường `selection` (JSON). Không có
    file Excel thì báo cáo chỉ gồm các giải pháp thêm từ thư viện.
    """
    f = _get_file("file", "gp")
    workdir = tempfile.mkdtemp(prefix="ktnl_")
    try:
        edits = _read_edits()
        path, selection = _gp_input(f, workdir)
        options = _gp_options(workdir, selection)
        out = os.path.join(workdir, "gp.docx")
        xlsx = os.path.join(workdir, "gp.xlsx") if _with_excel() else None
        info = generate_gp(path, out, base_docx=BASE_DOCX, xlsx_out=xlsx, edits=edits,
                           **options)
        _refresh_fields(out)
        stem = _safe_name(f"GP TKNL - {info.get('company') or 'Cong ty'}")
        if xlsx:
            response = _send_zip([(out, stem + ".docx"), (xlsx, stem + " - Tinh toan.xlsx")],
                                 stem + ".zip")
        else:
            response = _send(out, stem + ".docx")
        return _with_edit_warnings(response, info["edit_warnings"])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:                      # noqa: BLE001
        return jsonify({"error": f"Lỗi khi sinh báo cáo: {exc}"}), 500
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@ktnl_bp.route('/generate-all', methods=['POST'])
def generate_all():
    """
    Sinh cả hai phần và trả về một file ZIP.

    Nếu có đủ hai file Excel, tổng tiêu thụ năng lượng năm cơ sở lấy từ file
    dữ liệu năng lượng để viết mục kết luận của phần giải pháp.
    """
    f_dlnl = _get_file("dlnl")
    f_gp = _get_file("gp")
    workdir = tempfile.mkdtemp(prefix="ktnl_")
    try:
        selection = _parse_selection(request.form.get("selection"))
        lib_only = bool(selection) and f_gp is None and all(x["src"] == "library" for x in selection)
        if f_dlnl is None and f_gp is None and not lib_only:
            return jsonify({"error": "Vui lòng chọn ít nhất một file Excel."}), 400
        edits = _read_edits()
        make_gp = f_gp is not None or lib_only
        dlnl_edits = gp_edits = edits
        if f_dlnl is not None and make_gp:
            dlnl_edits = {k: v for k, v in edits.items() if k.startswith("dlnl:")}
            gp_edits = {k: v for k, v in edits.items() if not k.startswith("dlnl:")}
        dlnl_options = _dlnl_options() if f_dlnl is not None else {}
        gp_options = _gp_options(workdir, selection) if make_gp else {}
        edit_warnings: list[str] = []
        p_dlnl = _save_upload(f_dlnl, workdir, "dlnl") if f_dlnl else None
        p_gp = _save_upload(f_gp, workdir, "gp") if f_gp else None
        outputs: list[tuple[str, str]] = []
        excels: list[tuple[str, str]] = []
        with_excel = _with_excel()
        company = ""
        base_toe = _as_float(request.form.get("base_year_toe"))
        base_label = request.form.get("base_year_label") or None

        if f_dlnl is not None:
            p = p_dlnl
            data = load_dlnl(p, strict=True)
            company = company or data.company
            if data.base_period and base_toe is None:
                vals = [v for m in data.base_period.months
                        if is_num(v := data.toe_month.get((data.base_period.label, m)))]
                base_toe = float(sum(vals)) if vals else None
                base_label = base_label or data.base_period.short.lower()
            out = os.path.join(workdir, "dlnl.docx")
            xlsx = os.path.join(workdir, "dlnl.xlsx") if with_excel else None
            info = generate_dlnl(p, out, base_docx=BASE_DOCX, xlsx_out=xlsx, edits=dlnl_edits,
                                 workdir=os.path.join(workdir, "fig"), **dlnl_options)
            edit_warnings += info["edit_warnings"]
            stem = _safe_name(f"DLNL - {company or 'Cong ty'}")
            outputs.append((out, stem + ".docx"))
            if xlsx:
                excels.append((xlsx, stem + " - Tinh toan.xlsx"))

        if make_gp:
            p = p_gp
            out = os.path.join(workdir, "gp.docx")
            xlsx = os.path.join(workdir, "gp.xlsx") if with_excel else None
            gp_options.update(base_year_toe=base_toe, base_year_label=base_label)
            info = generate_gp(p, out, base_docx=BASE_DOCX, xlsx_out=xlsx, edits=gp_edits,
                               **gp_options)
            edit_warnings += info["edit_warnings"]
            company = company or info.get("company") or ""
            stem = _safe_name(f"GP TKNL - {company or 'Cong ty'}")
            outputs.append((out, stem + ".docx"))
            if xlsx:
                excels.append((xlsx, stem + " - Tinh toan.xlsx"))

        _refresh_fields(*(path for path, _n in outputs))

        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        response = _send_zip(outputs + excels,
                             _safe_name(f"KTNL - {company or 'Cong ty'} - {stamp}") + ".zip")
        return _with_edit_warnings(response, edit_warnings)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:                      # noqa: BLE001
        return jsonify({"error": f"Lỗi khi sinh báo cáo: {exc}"}), 500
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# ══════════════════════ Duyệt nội dung ══════════════════════

@ktnl_bp.route('/draft', methods=['POST'])
def draft():
    """Trả các mục văn bản của phần DLNL hoặc giải pháp để xem và sửa trước khi xuất Word."""
    workdir = tempfile.mkdtemp(prefix="ktnl_")
    try:
        kind = (request.form.get("kind") or "").strip().lower()
        if kind == "dlnl":
            f = _get_file("file", "dlnl")
            if f is None:
                return jsonify({"error": "Vui lòng chọn file Excel dữ liệu năng lượng."}), 400
            options = _dlnl_options()
            return jsonify(draft_dlnl(_save_upload(f, workdir), **options))
        if kind == "gp":
            path, selection = _gp_input(_get_file("file", "gp"), workdir)
            return jsonify(draft_gp(path, **_gp_options(workdir, selection)))
        return jsonify({"error": "Trường 'kind' phải là 'dlnl' hoặc 'gp'."}), 400
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:                      # noqa: BLE001
        return jsonify({"error": f"Lỗi khi tạo bản nháp: {exc}"}), 500
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _section_payload() -> dict:
    """Dữ liệu của một mục trong bản nháp, gửi dạng JSON."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValueError("Dữ liệu gửi lên phải là một đối tượng JSON.")
    out: dict = {}
    for name, limit in (("title", 500), ("text", review.MAX_TEXT),
                        ("original", review.MAX_TEXT), ("instruction", 2000)):
        value = payload.get(name)
        value = "" if value is None else value
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"Trường '{name}' phải là chuỗi không quá {limit} ký tự.")
        out[name] = value
    facts = payload.get("facts")
    facts = [] if facts is None else facts
    if (not isinstance(facts, list) or len(facts) > 400
            or not all(isinstance(x, str) and len(x) <= 5000 for x in facts)):
        raise ValueError("Trường 'facts' phải là danh sách tối đa 400 chuỗi, "
                         "mỗi chuỗi không quá 5000 ký tự.")
    out["facts"] = facts
    return out


@ktnl_bp.route('/check-numbers', methods=['POST'])
def check_numbers():
    """Các số trong văn bản đã sửa mà không có trong bản gốc và số liệu nguồn."""
    try:
        p = _section_payload()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"numbers": review.new_numbers(p["text"], [p["original"], *p["facts"]])})


@ktnl_bp.route('/ai/rewrite', methods=['POST'])
def ai_rewrite():
    """Nhờ AI viết lại một mục; kết quả chỉ là đề xuất để người dùng xem."""
    try:
        p = _section_payload()
        text = ai_assist.rewrite(p["title"], p["text"], p["original"], p["facts"],
                                 p["instruction"])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except ai_assist.AiDisabled as exc:
        return jsonify({"error": str(exc)}), 503
    except ai_assist.AiError as exc:
        return jsonify({"error": str(exc)}), 502
    except Exception as exc:                      # noqa: BLE001
        current_app.logger.warning("Gọi AI lỗi: %s", type(exc).__name__)
        return jsonify({"error": "Không gọi được dịch vụ AI."}), 502
    table = re.compile(r"\[\[BẢNG (\d+)")
    lost = sorted(set(table.findall(p["text"])) - set(table.findall(text)), key=int)
    return jsonify({
        "text": text,
        "numbers": review.new_numbers(text, [p["original"], *p["facts"]]),
        "warnings": [f"Kết quả AI làm mất bảng [[BẢNG {k}]]; nếu dùng bản này, bảng sẽ "
                     "không được in." for k in lost],
    })
