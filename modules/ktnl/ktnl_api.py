# -*- coding: utf-8 -*-
"""
KTNL API Blueprint: sinh các phần Word của báo cáo kiểm toán năng lượng.

Hai tính năng chính:
- Dữ liệu năng lượng (DLNL): từ file Excel dữ liệu tiêu thụ.
- Giải pháp tiết kiệm năng lượng (GP-TKNL): từ file Excel tính toán giải pháp.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import zipfile
from datetime import datetime

import openpyxl
from flask import Blueprint, jsonify, request, send_file

from modules.ktnl import catalog, narrative, sankey, word_post, xlsx_template
from modules.ktnl.gen_dlnl import generate_dlnl
from modules.ktnl.gen_gp import generate_gp
from modules.ktnl.loader_dlnl import load_dlnl
from modules.ktnl.loader_gp import load_gp
from modules.ktnl.vnnum import is_num, norm_text

ktnl_bp = Blueprint('ktnl_bp', __name__)

KTNL_VERSION = "1.5.0"
ALLOWED_EXT = {".xlsx", ".xlsm", ".xls"}
BASE_DOCX = os.path.join("static", "ktnl-template", "base.docx")
CATALOG_PATH = catalog.CATALOG_PATH
NARRATIVE_PATH = narrative.path_beside(CATALOG_PATH)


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
                    "narr": narr if isinstance(narr, str) else None})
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


def _dlnl_options() -> dict:
    """Tuỳ chọn trình bày phần DLNL: thuật ngữ mục 5.5 và bảng biểu giá điện EVN."""
    term = (request.form.get("sec_term") or "muc_su_dung").strip()
    return {"sec_term": term if term in ("muc_su_dung", "suat_tieu_hao") else "muc_su_dung",
            "include_tariff": _as_bool(request.form.get("include_tariff"), True)}


def _with_excel() -> bool:
    """Người dùng có muốn kèm file Excel tính toán hay không (mặc định có)."""
    return _as_bool(request.form.get("with_excel"), True)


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
    })


@ktnl_bp.route('/sankey', methods=['POST'])
def sankey_png():
    """Vẽ Sankey từ file Excel bảng luồng (Nguồn | Đích | Giá trị), trả về ảnh PNG."""
    f = _get_file("file", "sankey")
    if f is None:
        return jsonify({"error": "Chưa chọn file Excel bảng luồng."}), 400
    workdir = tempfile.mkdtemp(prefix="ktnl_sankey_")
    try:
        path = _save_upload(f, workdir)
        title, edges = sankey.read_sankey_excel(path)
        form_title = (request.form.get("title") or "").strip()
        stages, matrices = sankey.from_edges(edges)
        png = sankey.draw_sankey(workdir, "sankey", stages, matrices,
                                 title=form_title or title,
                                 legend=_as_bool(request.form.get("legend"), True))
        with open(png, "rb") as fh:
            data = fh.read()
        base = _safe_name(os.path.splitext(f.filename or "sankey")[0])
        return send_file(io.BytesIO(data), mimetype="image/png", as_attachment=True,
                         download_name=f"Sankey - {base}.png")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"Lỗi vẽ Sankey: {exc}"}), 500
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@ktnl_bp.route('/sankey-template', methods=['GET'])
def sankey_template():
    """Tải file Excel mẫu bảng luồng cho Sankey."""
    workdir = tempfile.mkdtemp(prefix="ktnl_sankey_")
    try:
        path = sankey.write_template(os.path.join(workdir, "mau-sankey.xlsx"))
        with open(path, "rb") as fh:
            data = fh.read()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return send_file(io.BytesIO(data), as_attachment=True, download_name="Mau Sankey.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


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
            return jsonify({
                "kind": "gp",
                "company": data.company,
                "elec_price": data.elec_price,
                "solutions": [{
                    "index": s.index, "name": s.name, "group": s.group,
                    "kind": s.kind, "sheet": s.sheet,
                    "invest": s.invest, "save_cost": s.save_cost,
                    "save_elec_kwh": s.save_elec_kwh, "save_toe": s.save_toe,
                    "payback_months": s.payback_months,
                    "blocks": [b.kind for b in s.blocks],
                    "phases": s.phases,
                    **_catalog_fields(s.name),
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


def _catalog_fields(name: str) -> dict:
    """Thông tin ghép danh mục và nội dung mô tả kèm theo mỗi giải pháp khi kiểm tra dữ liệu."""
    try:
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
        "narr_ok": m.narr_ok,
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
        path = _save_upload(f, workdir)
        out = os.path.join(workdir, "dlnl.docx")
        xlsx = os.path.join(workdir, "dlnl.xlsx") if _with_excel() else None
        info = generate_dlnl(
            path, out, base_docx=BASE_DOCX, xlsx_out=xlsx,
            chapter_material=int(request.form.get("chapter_material") or 3),
            chapter_energy=int(request.form.get("chapter_energy") or 5),
            section_material=request.form.get("section_material") or "3.2",
            section_price=request.form.get("section_price") or "5.3",
            section_use=request.form.get("section_use") or "5.4",
            section_sec=request.form.get("section_sec") or "5.5",
            **_dlnl_options(),
            workdir=os.path.join(workdir, "fig"))
        if _as_bool(request.form.get("update_fields")):
            word_post.update_fields(out)
        stem = _safe_name(f"DLNL - {info.get('company') or 'Cong ty'}")
        if xlsx:
            return _send_zip([(out, stem + ".docx"), (xlsx, stem + " - Tinh toan.xlsx")],
                             stem + ".zip")
        return _send(out, stem + ".docx")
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
        selection = _parse_selection(request.form.get("selection"))
        has_library = bool(selection) and any(x["src"] == "library" for x in selection)
        if f is None and not has_library:
            return jsonify({"error": "Vui lòng chọn file Excel giải pháp "
                                     "hoặc thêm giải pháp từ thư viện."}), 400
        path = _save_upload(f, workdir) if f is not None else None
        if f is None and any(x["src"] == "excel" for x in selection):
            return jsonify({"error": "Danh sách có giải pháp của file Excel "
                                     "nhưng chưa chọn file."}), 400
        slots_dir = None
        slots_zip = request.files.get("slots")
        if slots_zip and slots_zip.filename:
            slots_dir = os.path.join(workdir, "slots")
            os.makedirs(slots_dir, exist_ok=True)
            with zipfile.ZipFile(slots_zip) as z:
                for member in z.namelist():
                    if member.endswith("/") or ".." in member:
                        continue
                    target = os.path.join(slots_dir, os.path.basename(member))
                    with z.open(member) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
        photo_count = int(request.form.get("photo_slots") or 0)
        photo_slots = photo_count if photo_count > 0 else None
        out = os.path.join(workdir, "gp.docx")
        xlsx = os.path.join(workdir, "gp.xlsx") if _with_excel() else None
        info = generate_gp(
            path, out, base_docx=BASE_DOCX, xlsx_out=xlsx,
            chapter=int(request.form.get("chapter") or 7),
            section_list=request.form.get("section_list") or "7.1",
            section_detail=request.form.get("section_detail") or "7.2",
            section_end=request.form.get("section_end") or "7.3",
            slots_dir=slots_dir, photo_slots=photo_slots,
            include_summary=_as_bool(request.form.get("include_summary"), True),
            base_year_toe=_as_float(request.form.get("base_year_toe")),
            base_year_label=request.form.get("base_year_label") or None,
            use_catalog=_as_bool(request.form.get("use_catalog"), True),
            selection=selection,
            use_library_text=_as_bool(request.form.get("use_library_text"), True),
            highlight_library=_as_bool(request.form.get("highlight_library"), True))
        if _as_bool(request.form.get("update_fields")):
            word_post.update_fields(out)
        stem = _safe_name(f"GP TKNL - {info.get('company') or 'Cong ty'}")
        if xlsx:
            return _send_zip([(out, stem + ".docx"), (xlsx, stem + " - Tinh toan.xlsx")],
                             stem + ".zip")
        return _send(out, stem + ".docx")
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
            generate_dlnl(p, out, base_docx=BASE_DOCX, xlsx_out=xlsx, **_dlnl_options(),
                          workdir=os.path.join(workdir, "fig"))
            stem = _safe_name(f"DLNL - {company or 'Cong ty'}")
            outputs.append((out, stem + ".docx"))
            if xlsx:
                excels.append((xlsx, stem + " - Tinh toan.xlsx"))

        if f_gp is not None or lib_only:
            p = p_gp
            out = os.path.join(workdir, "gp.docx")
            xlsx = os.path.join(workdir, "gp.xlsx") if with_excel else None
            info = generate_gp(p, out, base_docx=BASE_DOCX, xlsx_out=xlsx,
                               include_summary=_as_bool(request.form.get("include_summary"), True),
                               base_year_toe=base_toe, base_year_label=base_label,
                               selection=selection,
                               use_library_text=_as_bool(request.form.get("use_library_text"), True),
                               highlight_library=_as_bool(request.form.get("highlight_library"), True))
            company = company or info.get("company") or ""
            stem = _safe_name(f"GP TKNL - {company or 'Cong ty'}")
            outputs.append((out, stem + ".docx"))
            if xlsx:
                excels.append((xlsx, stem + " - Tinh toan.xlsx"))

        if _as_bool(request.form.get("update_fields")):
            for path, _n in outputs:
                word_post.update_fields(path)

        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        return _send_zip(outputs + excels,
                         _safe_name(f"KTNL - {company or 'Cong ty'} - {stamp}") + ".zip")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:                      # noqa: BLE001
        return jsonify({"error": f"Lỗi khi sinh báo cáo: {exc}"}), 500
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
