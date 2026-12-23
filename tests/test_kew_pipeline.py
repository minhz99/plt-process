"""Nghiệm thu KEW một lần nạp: /api/kew/process và modules/kew/pipeline.py (TC1-TC18)."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("openpyxl")
pytest.importorskip("docx")
pytest.importorskip("docxtpl")
pytest.importorskip("PIL")
pytest.importorskip("modules.image.image_api")

import openpyxl
from docx import Document
from docx.oxml.ns import qn
from flask import Flask

from modules.compress.rust_backend import OCR_UNAVAILABLE_MSG
from modules.image import ocr_kew
from modules.kew import kew_api, pipeline
from modules.kew import organize_field_zip as ofz
from modules.report import gen_word

from tests import kew_synth as ks

needs_ocr = pytest.mark.skipif(
    not hasattr(ocr_kew._core, "scan_digits"), reason="chưa cài plt_imgcore >= 0.3.0"
)
MBA, VFD, K2 = "MBA T1", "Biến tần bơm nước B1", "Máy nén khí K2"
ALL_KEYS = ["project", "chapter4", "chapter5", "excel_mba", "table6"]
WORD_KEYS = ("chapter4", "chapter5", "table6")
_OLD_EP = {
    "chapter4": "generate-chapter4",
    "chapter5": "generate-chapter5",
    "table6": "generate-table6",
    "excel_mba": "generate-excel-mba",
}


# ───────────────────────── helpers ─────────────────────────
def _make_client():
    app = Flask(__name__)
    app.register_blueprint(kew_api.kew_bp, url_prefix="/api/kew")
    return app.test_client()


@pytest.fixture(scope="module")
def client():
    return _make_client()


def _post(client, ep, data: bytes, name="synth.zip", **form):
    body = {"zip": (io.BytesIO(data), name), **form}
    return client.post(f"/api/kew/{ep}", data=body, content_type="multipart/form-data")


def _wait(client, tid, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        st = client.get(f"/api/kew/task-status/{tid}").get_json()
        if st["status"] != "processing":
            return st
        time.sleep(0.05)
    raise AssertionError("task quá hạn")


class Run:
    """Một lượt /process đã chạy xong, giữ sẵn nội dung các file tải về."""

    def __init__(self, client, data, name="synth.zip", **form):
        r = _post(client, "process", data, name=name, **form)
        assert r.status_code == 200, r.get_data(as_text=True)
        body = r.get_json()
        self.tid, self.project_name = body["task_id"], body["project_name"]
        self.status = _wait(client, self.tid)
        self.files = {f["key"]: f for f in self.status.get("files", [])}
        self.blobs, self.disposition = {}, {}
        for key, f in self.files.items():
            if f["status"] == "ok":
                got = client.get(f"/api/kew/task-file/{self.tid}/{key}")
                assert got.status_code == 200, key
                self.blobs[key] = got.data
                self.disposition[key] = got.headers["Content-Disposition"]
                got.close()

    @property
    def kind(self):
        return self.status["input"]["kind"]

    def project(self) -> dict[str, bytes]:
        """Nội dung hồ sơ, bỏ thư mục gốc KEW_<tên>."""
        return {n.split("/", 1)[1]: b for n, b in _unzip(self.blobs["project"]).items()}

    def close(self):
        task = kew_api.kew_tasks.pop(self.tid, None)
        if task:
            shutil.rmtree(task.get("work_dir") or "", ignore_errors=True)


def _unzip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}


def _zip(files: dict[str, bytes], prefix: str = "") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in files.items():
            z.writestr(prefix + n, b)
    return buf.getvalue()


def _old_bundle(run: "Run") -> dict[str, bytes]:
    """ZIP trọn bộ như bản cũ xuất ra: hồ sơ KEW_<tên>/ kèm BAO_CAO/."""
    files = _unzip(run.blobs["project"])
    for key in ALL_KEYS[1:]:
        if key in run.blobs:
            files[f"BAO_CAO/{run.files[key]['filename']}"] = run.blobs[key]
    return files


def _rows(xlsx: bytes) -> list[dict]:
    ws = openpyxl.load_workbook(io.BytesIO(xlsx)).active
    hdr = [c.value for c in ws[1]]
    return [dict(zip(hdr, [c.value for c in r])) for r in ws.iter_rows(min_row=2)]


def _edit_xlsx(xlsx: bytes, changes: dict[str, dict]) -> bytes:
    wb = openpyxl.load_workbook(io.BytesIO(xlsx))
    ws = wb.active
    hdr = [c.value for c in ws[1]]
    for row in ws.iter_rows(min_row=2):
        for col, val in changes.get(row[hdr.index("name")].value, {}).items():
            row[hdr.index(col)].value = val
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _sha(b: bytes) -> str:
    return hashlib.sha1(b).hexdigest()


def _docx_content(data: bytes):
    """(đoạn văn, bảng, ảnh) theo đúng thứ tự trong thân tài liệu."""
    doc = Document(io.BytesIO(data))
    paras = ["".join(t.text or "" for t in p.iter(qn("w:t")))
             for p in doc.element.body.iter(qn("w:p"))]
    tables = [[[c.text for c in r.cells] for r in t.rows] for t in doc.tables]
    images = []
    for blip in doc.element.body.iter(qn("a:blip")):
        images.append(_sha(doc.part.related_parts[blip.get(qn("r:embed"))].blob))
    return paras, tables, images


def _cell_value(v):
    # Công thức mảng là object: so theo vùng và nội dung công thức
    return (v.ref, v.text) if hasattr(v, "ref") and hasattr(v, "text") else v


def _xlsm_cells(data: bytes) -> dict:
    wb = openpyxl.load_workbook(io.BytesIO(data), keep_vba=True)
    return {
        ws.title: {c.coordinate: _cell_value(c.value) for r in ws.iter_rows() for c in r
                   if c.value is not None}
        for ws in wb.worksheets
    }


def _old_two_step(client, zip_bytes: bytes, *, organize: bool):
    """Luồng cũ: (tùy chọn) organize-field-zip rồi gọi từng endpoint generate."""
    tid = None
    if organize:
        r = _post(client, "organize-field-zip", zip_bytes, name="field.zip")
        tid = r.get_json()["task_id"]
        st = _wait(client, tid)
        assert st["status"] == "completed", st
        got = client.get(f"/api/kew/download-task/{tid}")
        zip_bytes = got.data
        got.close()
    out = {}
    for key, ep in _OLD_EP.items():
        r = _post(client, ep, zip_bytes)
        assert r.status_code == 200, (key, r.get_data(as_text=True)[:300])
        out[key] = r.data
    if tid:
        task = kew_api.kew_tasks.pop(tid)
        shutil.rmtree(task["work_dir"], ignore_errors=True)
    return out


def _assert_same_reports(run: Run, old: dict, keys=(*WORD_KEYS, "excel_mba")):
    for key in keys:
        if key == "excel_mba":
            assert _xlsm_cells(run.blobs[key]) == _xlsm_cells(old[key])
            continue
        new_c, old_c = _docx_content(run.blobs[key]), _docx_content(old[key])
        for part, a, b in zip(("văn bản", "bảng", "ảnh"), new_c, old_c):
            assert a == b, f"{key}: {part} khác luồng hai bước"
        assert new_c[0], key


def _arranged_zip() -> bytes:
    """ZIP đã sắp xếp, chưa có Excel (lấy từ bộ tổng hợp, bỏ Excel)."""
    files = _unzip(ks.organized_zip_bytes())
    return _zip({n: b for n, b in files.items() if not n.endswith(".xlsx")})


def _boom(*a, **k):
    raise AssertionError("không được gọi OCR/ước lượng khi nạp ZIP đã xử lý")


# ───────────────────────── fixtures dùng chung ─────────────────────────
@pytest.fixture(scope="module")
def raw_run(client):
    if not hasattr(ocr_kew._core, "scan_digits"):
        pytest.skip("chưa cài plt_imgcore >= 0.3.0")
    run = Run(client, ks.field_zip_bytes(), name="field.zip")
    yield run
    run.close()


@pytest.fixture(scope="module")
def proc_run(client):
    """ZIP đã xử lý (tổng hợp), không cần OCR."""
    run = Run(client, ks.organized_zip_bytes(), name="synth.zip")
    yield run
    run.close()


@pytest.fixture(scope="module")
def arr_run(client):
    if not hasattr(ocr_kew._core, "scan_digits"):
        pytest.skip("chưa cài plt_imgcore >= 0.3.0")
    run = Run(client, _arranged_zip(), name="arr.zip")
    yield run
    run.close()


# ───────────────────────── TC1 / TC3 ─────────────────────────
def test_tc1_raw_zip_full_result(raw_run):
    st = raw_run.status
    assert st["status"] == "completed", st
    assert st["progress"] == 100 and st["errors"] == []
    assert st["input"]["kind"] == "raw"
    assert st["input"]["devices"] == 3
    assert [f["key"] for f in st["files"]] == ALL_KEYS
    assert [f["status"] for f in st["files"]] == ["ok"] * 5, st["files"]
    for key, f in raw_run.files.items():
        assert f["size"] == len(raw_run.blobs[key]) > 0
        assert set(f) == {"key", "label", "filename", "status", "size", "reason"}
    assert [raw_run.files[k]["filename"] for k in ALL_KEYS] == [
        "field_processed.zip", "Chương 4 field.docx",
        "Chương 5 field.docx", "NX MBA field.xlsm", "Bảng 6.3 field.docx"]
    for k in WORD_KEYS:
        Document(io.BytesIO(raw_run.blobs[k]))
    openpyxl.load_workbook(io.BytesIO(raw_run.blobs["excel_mba"]), keep_vba=True)


def test_tc1_no_bundle_anywhere(raw_run):
    """Không còn khóa bundle, không còn file *_tron_bo.zip trong thư mục làm việc."""
    assert "bundle" not in raw_run.files
    task = kew_api.kew_tasks[raw_run.tid]
    assert set(task["paths"]) == set(ALL_KEYS)
    assert not list(Path(task["work_dir"]).rglob("*_tron_bo*"))
    assert all(n.startswith("KEW_field/") for n in _unzip(raw_run.blobs["project"]))


def test_tc3_overview_images(raw_run, proc_run):
    for run in (raw_run, proc_run):
        files = run.project()
        for d in ks.DEVICES:
            assert f"{d.name}/a.png" in files, d.name
    source = _unzip(ks.organized_zip_bytes())
    for d in ks.DEVICES:
        if d.with_png:
            assert proc_run.project()[f"{d.name}/a.png"] == source[f"KEW_Synth/{d.name}/a.png"]
            assert raw_run.project()[f"{d.name}/a.png"] == ks.overview_png_bytes()


# ───────────────────────── TC2 ─────────────────────────
def test_tc2_raw_same_as_two_step(client, raw_run):
    old = _old_two_step(client, ks.field_zip_bytes(), organize=True)
    _assert_same_reports(raw_run, old)


def test_tc2_processed_same_as_old_generate(client, proc_run):
    assert proc_run.kind == "arranged"
    assert [f["status"] for f in proc_run.status["files"]] == ["ok"] * 5
    old = _old_two_step(client, ks.organized_zip_bytes(), organize=False)
    _assert_same_reports(proc_run, old)


def test_tc2_arranged_same_as_two_step(client, arr_run):
    r = _post(client, "organize-field-zip", _arranged_zip(), name="arr.zip")
    tid = r.get_json()["task_id"]
    assert _wait(client, tid)["status"] == "completed"
    organized = client.get(f"/api/kew/download-task/{tid}").data
    shutil.rmtree(kew_api.kew_tasks.pop(tid)["work_dir"], ignore_errors=True)
    for key in ("chapter5", "table6"):
        got = _post(client, _OLD_EP[key], organized)
        assert got.status_code == 200
        assert _docx_content(arr_run.blobs[key]) == _docx_content(got.data), key


# ───────────────────────── TC4 ─────────────────────────
def test_tc4_arranged_without_excel(arr_run):
    st = arr_run.status
    assert st["status"] == "completed", st
    assert st["input"]["kind"] == "arranged"
    assert "Chưa chọn loại thiết bị" in st["input"]["notice"]
    assert "«Cập nhật báo cáo»" in st["input"]["notice"]
    status = {k: f["status"] for k, f in arr_run.files.items()}
    assert status == {"project": "ok", "chapter4": "skipped",
                      "chapter5": "ok", "excel_mba": "skipped", "table6": "ok"}
    assert arr_run.files["chapter4"]["reason"] == "Không có thiết bị type 4."
    assert arr_run.files["excel_mba"]["reason"] == "Không có thiết bị type = MBA."
    assert len([n for n in arr_run.project() if n.endswith(".xlsx")]) == 1
    assert not [w for w in st["warnings"] if "trước khi tạo báo cáo Word" in w]


def test_tc7_fill_types_then_reload(client, arr_run):
    files = arr_run.project()
    xlsx = next(n for n in files if n.endswith(".xlsx"))
    assert all(not r["file"] for r in _rows(files[xlsx]))
    files[xlsx] = _edit_xlsx(files[xlsx], {MBA: {"type": "MBA", "pdm": 1600},
                                           K2: {"type": "4", "pdm": 55}})
    run = Run(client, _zip(files, "KEW_arr/"), name="arr_tron_bo.zip")
    try:
        assert run.kind == "arranged", run.status
        assert [f["status"] for f in run.status["files"]] == ["ok"] * 5, run.status["files"]
    finally:
        run.close()


# ───────────────────────── TC5 / TC6 ─────────────────────────
@pytest.mark.parametrize("name", ["field_tron_bo.zip", "field_tron_bo (1).zip"])
def test_tc5_reload_old_bundle_no_ocr(client, raw_run, monkeypatch, name):
    for fn in ("run_ocr_and_update_excel", "auto_fill_current_char",
               "run_ocr_on_prearranged", "auto_fill_current_char_prearranged",
               "process_extracted_field_dir", "process_prearranged_zip_bytes"):
        monkeypatch.setattr(ofz, fn, _boom)
    monkeypatch.setattr(ocr_kew, "read_device_ocr", _boom)
    run = Run(client, _zip(_old_bundle(raw_run)), name=name)
    try:
        assert run.status["status"] == "completed", run.status
        assert run.kind == "arranged"
        assert run.status["input"]["devices"] == 3
        assert run.project_name == "field"
        assert run.files["project"]["filename"] == "field_processed.zip"
        before, after = raw_run.project(), run.project()
        assert after["hien_truong.xlsx"] == before["hien_truong.xlsx"]
        assert after == before
        assert not [n for n in after if "BAO_CAO" in n.upper()]
        for k in WORD_KEYS:
            assert _docx_content(run.blobs[k]) == _docx_content(raw_run.blobs[k]), k
    finally:
        run.close()


@pytest.mark.parametrize("wrap", ["", "boc/"])
def test_tc6_edited_values_and_image(client, raw_run, wrap):
    files = _old_bundle(raw_run)
    xlsx = "KEW_field/hien_truong.xlsx"
    files[xlsx] = _edit_xlsx(files[xlsx], {MBA: {"p": 333.0}})
    new_png = ks.overview_png_bytes(color=(200, 20, 20), size=(160, 90))
    files[f"KEW_field/{MBA}/a.png"] = new_png
    run = Run(client, _zip(files, wrap), name="field_tron_bo.zip")
    try:
        assert run.status["status"] == "completed", run.status
        assert run.kind == "arranged"
        assert run.project()[f"{MBA}/a.png"] == new_png
        assert run.project()["hien_truong.xlsx"] == files[xlsx]
        _, tables, images = _docx_content(run.blobs["chapter5"])
        _, _, old_images = _docx_content(raw_run.blobs["chapter5"])
        assert images != old_images
        assert _sha(new_png) in images
        _, t6, _ = _docx_content(run.blobs["table6"])
        row = next(r for t in t6 for r in t if MBA in r)
        assert "333" in row, row
    finally:
        run.close()


# ───────────────────────── TC8 ─────────────────────────
def _field_variant(case: str) -> bytes:
    files = _unzip(ks.field_zip_bytes())
    xlsx = ks.EXCEL_NAME
    if case == "sai_cot_file":
        files[xlsx] = _edit_xlsx(files[xlsx], {d.name: {"file": "S0099"} for d in ks.DEVICES})
    elif case == "thieu_sxxxx":
        files = {n: b for n, b in files.items() if not n.startswith("S0")}
    elif case == "thieu_anh":
        files = {n: b for n, b in files.items() if not n.upper().endswith(".BMP")}
    elif case == "thu_muc_anh":
        files = {(f"anh/{n}" if n.upper().endswith(".BMP") else n): b for n, b in files.items()}
        files[xlsx] = _edit_xlsx(files[xlsx], {d.name: {"file": "S0099"} for d in ks.DEVICES})
    elif case == "thu_muc_anh_thieu_sxxxx":
        files = {(f"anh/{n}" if n.upper().endswith(".BMP") else n): b
                 for n, b in files.items() if not n.startswith("S0")}
    return _zip(files)


@needs_ocr
@pytest.mark.parametrize("case", ["sai_cot_file", "thieu_sxxxx", "thieu_anh",
                                  "thu_muc_anh", "thu_muc_anh_thieu_sxxxx"])
def test_tc8_bad_raw_zip_fails_like_old(client, case):
    data = _field_variant(case)
    r = _post(client, "organize-field-zip", data, name="field.zip")
    tid = r.get_json()["task_id"]
    old = _wait(client, tid)
    shutil.rmtree(kew_api.kew_tasks.pop(tid)["work_dir"], ignore_errors=True)
    run = Run(client, data, name="field.zip")
    try:
        assert old["status"] == "failed", old
        assert run.status["status"] == "failed", run.status
        assert run.kind != "arranged"
        assert run.status["errors"] == [pipeline.shorten_paths(e) for e in old["errors"]]
        assert run.status["files"] == [] and run.blobs == {}
        got = client.get(f"/api/kew/task-file/{run.tid}/project")
        assert got.status_code == 404
    finally:
        run.close()


# ───────────────────────── TC9 (nhận dạng) ─────────────────────────
def _tree(tmp_path: Path, files: dict[str, bytes]) -> Path:
    root = tmp_path / "in"
    root.mkdir()
    for n, b in files.items():
        p = root / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
    return root


def _xl(*rows: tuple[str, str]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(list(ks.REQUIRED_HDR))
    for i, (name, code) in enumerate(rows, 1):
        ws.append([i, name, code, 100, 105, "device", 10, "ổn định"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _dev(prefix: str) -> dict[str, bytes]:
    return {f"{prefix}/INPS0001.KEW": b"x", f"{prefix}/PS-SD100.BMP": b"x"}


@pytest.mark.parametrize("copy_name", ["hien_truong - Copy.xlsx", "hien_truong - bản sao.xlsx",
                                       "hien_truong (1).xlsx"])
def test_tc9_b1_original_beats_copy(tmp_path, copy_name):
    x = _xl(("A", "S0001"))
    root = _tree(tmp_path, {"hien_truong.xlsx": x, copy_name: x, **_dev("A")})
    found = pipeline.detect_input(root)
    assert found.kind == "arranged"
    assert found.excel.name == "hien_truong.xlsx"
    assert any(copy_name in w and "hien_truong.xlsx" in w for w in found.warnings)


def test_tc9_b1_match_count_then_depth_first(tmp_path):
    one, two = _xl(("A", "S0001")), _xl(("A", "S0001"), ("B", "S0002"))
    (tmp_path / "1").mkdir()
    root = _tree(tmp_path / "1", {"a.xlsx": one, "danh_sach_day_du - Copy.xlsx": two,
                                  **_dev("A"), **_dev("B")})
    assert pipeline.detect_input(root).excel.name == "danh_sach_day_du - Copy.xlsx"
    (tmp_path / "2").mkdir()
    root = _tree(tmp_path / "2", {"ten_rat_dai - Copy.xlsx": one, "phu/a.xlsx": one, **_dev("A")})
    assert pipeline.detect_input(root).excel.name == "ten_rat_dai - Copy.xlsx"


def test_tc9_extra_excels_not_in_project(client):
    files = _unzip(ks.organized_zip_bytes())
    main = files[f"KEW_Synth/{ks.EXCEL_NAME}"]
    wrong = _edit_xlsx(main, {MBA: {"p": 111.0}})
    files["KEW_Synth/hien_truong - Copy.xlsx"] = wrong
    files["KEW_Synth/~$hien_truong.xlsx"] = b"lock"
    files[f"KEW_Synth/{MBA}/so_lieu.xlsx"] = wrong
    run = Run(client, _zip(files), reports="table6")
    try:
        assert run.status["status"] == "completed", run.status
        assert run.kind == "arranged"
        project = run.project()
        assert [n for n in project if ".xls" in n] == [ks.EXCEL_NAME]
        assert project[ks.EXCEL_NAME] == main
        _, tables, _ = _docx_content(run.blobs["table6"])
        row = next(r for t in tables for r in t if MBA in r)
        assert "450" in row and "111" not in row
        assert any("hien_truong - Copy.xlsx" in w for w in run.status["warnings"])
        assert not any("~$" in w for w in run.status["warnings"])
    finally:
        run.close()


def test_tc9_device_named_bao_cao(tmp_path):
    root = _tree(tmp_path, {"h.xlsx": _xl(("BAO_CAO", "S0001")), **_dev("BAO_CAO"),
                            "x/bao_cao/cu.docx": b"x", "__MACOSX/y": b"x", ".DS_Store": b"x"})
    pipeline.clean_extracted(root)
    assert (root / "BAO_CAO" / "INPS0001.KEW").is_file()
    assert not (root / "x" / "bao_cao").exists()
    assert not (root / "__MACOSX").exists() and not (root / ".DS_Store").exists()
    found = pipeline.detect_input(root)
    assert found.kind == "arranged"
    assert [d.name for d in found.device_dirs] == ["BAO_CAO"]


def test_tc9_device_named_like_s_folder(tmp_path):
    root = _tree(tmp_path, {"h.xlsx": _xl(("S0447", "S0447")), **_dev("S0447")})
    found = pipeline.detect_input(root)
    assert found.kind == "arranged"
    assert [d.name for d in found.device_dirs] == ["S0447"]


def test_tc9_s_folder_with_other_name_is_raw(tmp_path):
    root = _tree(tmp_path, {"h.xlsx": _xl(("A", "S0447")), "S0447/INPS0001.KEW": b"x",
                            **_dev("A")})
    assert pipeline.detect_input(root).kind == "raw"


def test_tc9_names_match_nothing(tmp_path):
    # Có INPS mà không có ảnh: không đủ để bỏ Excel, vẫn báo lỗi
    root = _tree(tmp_path, {"h.xlsx": _xl(("Alpha", "S0001")), "Beta/INPS0001.KEW": b"x"})
    with pytest.raises(pipeline.PipelineError) as ei:
        pipeline.detect_input(root)
    msg = ei.value.errors[0]
    assert "Không có thư mục thiết bị nào trùng tên" in msg
    assert "Alpha" in msg and "Beta" in msg


def test_tc9_names_match_nothing_but_images_is_arranged(tmp_path):
    root = _tree(tmp_path, {"h.xlsx": _xl(("Alpha", "S0001")), **_dev("Beta")})
    found = pipeline.detect_input(root)
    assert (found.kind, found.excel) == ("arranged", None)
    assert not (root / "h.xlsx").exists()
    assert any("«h.xlsx»" in w and "Không dùng file Excel" in w for w in found.warnings)


@pytest.mark.parametrize("data", [b"not excel", None])
def test_tc9_broken_or_incomplete_excel_is_ignored(tmp_path, data):
    if data is None:
        data = ks.excel_bytes(drop=("name",))
    root = _tree(tmp_path, {"h.xlsx": data, **_dev("Beta")})
    found = pipeline.detect_input(root)
    assert (found.kind, found.excel) == ("arranged", None)
    assert any("«h.xlsx»" in w for w in found.warnings)


def test_tc9_only_xls_rejected(client):
    files = _unzip(_arranged_zip())
    files["KEW_Synth/hien_truong.xls"] = b"old"
    run = Run(client, _zip(files))
    try:
        assert run.status["status"] == "failed"
        assert ".xls cũ chưa được hỗ trợ" in run.status["errors"][0]
    finally:
        run.close()


def test_tc9_missing_rows_and_folders_warned(client):
    files = _unzip(ks.organized_zip_bytes())
    files = {n: b for n, b in files.items() if not n.startswith(f"KEW_Synth/{VFD}/")}
    files.update({f"KEW_Synth/Lạ/{n.rsplit('/', 1)[1]}": b
                  for n, b in list(files.items()) if n.startswith(f"KEW_Synth/{K2}/")})
    files["KEW_Synth/ghi_chu.txt"] = b"x"
    run = Run(client, _zip(files), reports="")
    try:
        assert run.status["status"] == "completed", run.status
        text = "\n".join(run.status["warnings"])
        assert f"«{VFD}»: có trong Excel nhưng không có thư mục thiết bị." in text
        assert "«Lạ»: thư mục thiết bị chưa có dòng trong Excel, đã thêm dòng vào Excel." in text
        assert "Không đưa vào file đo đã xử lý" in text and "ghi_chu.txt" in text
    finally:
        run.close()


# ───────────────────────── TC10 ─────────────────────────
def test_tc10_corrupt_inps(client):
    run = Run(client, ks.organized_zip_bytes(corrupt_kew=K2))
    try:
        assert run.status["status"] == "completed", run.status
        assert f"{K2}/a.png" not in run.project()
        assert any(K2 in w and "a.png" in w and "ảnh mẫu" in w for w in run.status["warnings"])
        assert [f["status"] for f in run.status["files"]] == ["ok"] * 5, run.status["files"]
    finally:
        run.close()


# ───────────────────────── TC11 / TC12 ─────────────────────────
@pytest.mark.parametrize("exc,reason", [
    (RuntimeError("hỏng mẫu"), "hỏng mẫu"),
    (ValueError("sai dữ liệu"), "sai dữ liệu"),
    (KeyError("k"), "Lỗi KeyError: 'k'"),
])
def test_tc11_one_report_fails(client, monkeypatch, exc, reason):
    def bad(zip_bytes, out, **kw):
        Path(out).write_bytes(b"partial")
        raise exc

    monkeypatch.setattr(gen_word, "build_chapter5_from_zip", bad)
    run = Run(client, ks.organized_zip_bytes())
    try:
        assert run.status["status"] == "completed", run.status
        f = run.files["chapter5"]
        assert (f["status"], f["reason"], f["size"]) == ("failed", reason, 0)
        for k in ("project", "chapter4", "excel_mba", "table6"):
            assert run.files[k]["status"] == "ok", k
        assert set(run.blobs) == set(ALL_KEYS) - {"chapter5"}
        assert client.get(f"/api/kew/task-file/{run.tid}/chapter5").status_code == 404
    finally:
        run.close()


@needs_ocr
@pytest.mark.parametrize("make", [ks.field_zip_bytes, _arranged_zip], ids=["raw", "arranged"])
def test_tc12_imgcore_missing(client, monkeypatch, make):
    monkeypatch.setattr(ocr_kew, "_core", None)
    run = Run(client, make())
    try:
        assert run.status["status"] == "failed", run.status
        assert run.status["errors"] == [OCR_UNAVAILABLE_MSG]
    finally:
        run.close()


# ───────────────────────── TC13 ─────────────────────────
@pytest.fixture()
def tmpdir_spy(monkeypatch, tmp_path):
    """Chuyển thư mục tạm về tmp_path để đếm thư mục còn sót."""
    spy = tmp_path / "sys_tmp"
    spy.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(spy))
    return spy


@pytest.mark.parametrize("data,name,form,message", [
    (None, None, {}, "Cần upload file ZIP (form field zip hoặc file)."),
    (b"abc", "x.txt", {}, "Chỉ chấp nhận file .zip hoặc .rar."),
    (b"", "x.zip", {}, "File nén rỗng."),
    (b"not a zip", "x.zip", {}, "File nén không hợp lệ hoặc bị hỏng."),
    (b"PK", "x.zip", {"reports": "chapter4,hack"}, "Danh sách báo cáo không hợp lệ."),
])
def test_tc13_rejected_requests(client, tmpdir_spy, data, name, form, message):
    before = set(kew_api.kew_tasks)
    if data is None:
        r = client.post("/api/kew/process", data=form, content_type="multipart/form-data")
    else:
        r = _post(client, "process", data, name=name, **form)
    assert r.status_code == 400
    assert r.get_json()["error"] == message
    assert not [p for p in tmpdir_spy.iterdir() if p.name.startswith("kew1_")]
    assert set(kew_api.kew_tasks) <= before


def test_tc13_empty_reports_and_file_field(client):
    r = client.post("/api/kew/process", content_type="multipart/form-data",
                    data={"file": (io.BytesIO(ks.organized_zip_bytes()), "S.ZIP"), "reports": ""})
    assert r.status_code == 200
    tid = r.get_json()["task_id"]
    st = _wait(client, tid)
    assert st["status"] == "completed", st
    assert [f["key"] for f in st["files"]] == ["project"]
    assert set(kew_api.kew_tasks[tid]["paths"]) == {"project"}
    assert not list(Path(kew_api.kew_tasks[tid]["work_dir"]).rglob("*_tron_bo*"))
    shutil.rmtree(kew_api.kew_tasks.pop(tid)["work_dir"], ignore_errors=True)


def test_tc13_password_zip(client):
    data = bytearray(_zip({"a.txt": b"x"}))
    data[6] |= 1
    data[data.find(b"PK\x01\x02") + 8] |= 1
    run = Run(client, bytes(data))
    try:
        assert run.status["status"] == "failed"
        assert run.status["errors"] == ["File ZIP có mật khẩu, hãy nén lại không đặt mật khẩu."]
    finally:
        run.close()


# ───────────────────────── TC14 / TC18 ─────────────────────────
def test_tc14_task_file_rejections(client, arr_run, proc_run):
    for url in (
        f"/api/kew/task-file/{proc_run.tid}/nope",
        f"/api/kew/task-file/{proc_run.tid}/..%2f",
        f"/api/kew/task-file/{proc_run.tid}/..%2fupload.zip",
        f"/api/kew/task-file/{proc_run.tid}/..",
        f"/api/kew/task-file/{arr_run.tid}/chapter4",
        "/api/kew/task-file/khong-co/project",
    ):
        assert client.get(url).status_code == 404, url
    assert client.get(f"/api/kew/download-task/{proc_run.tid}").status_code == 404


@pytest.mark.parametrize("tid", ["done", "khong-co"])
def test_tc3_old_bundle_key_is_json_404(client, proc_run, tid):
    tid = proc_run.tid if tid == "done" else tid
    r = client.get(f"/api/kew/task-file/{tid}/bundle")
    assert r.status_code == 404 and r.is_json
    assert r.get_json()["error"]
    assert "Content-Disposition" not in r.headers


def test_tc14_running_task_and_no_server_paths(client, monkeypatch):
    gate = threading.Event()
    real = pipeline.run_pipeline

    def slow(*a, **k):
        assert gate.wait(30)
        return real(*a, **k)

    monkeypatch.setattr(pipeline, "run_pipeline", slow)
    tid = _post(client, "process", ks.organized_zip_bytes(corrupt_kew=K2)).get_json()["task_id"]
    try:
        for key in ("project", "bundle"):
            r = client.get(f"/api/kew/task-file/{tid}/{key}")
            assert r.status_code == 400 and r.get_json()["error"], key
        st = client.get(f"/api/kew/task-status/{tid}").get_json()
        assert set(st) == {"status", "progress", "step", "warnings", "errors", "input", "files",
                           "revision", "update_errors"}
        assert st["revision"] == 0 and st["update_errors"] == []
        assert st["input"] is None and st["files"] == []
    finally:
        gate.set()
    st = _wait(client, tid)
    text = json.dumps(st, ensure_ascii=False)
    work = kew_api.kew_tasks[tid]["work_dir"]
    assert work not in text and Path(work).name not in text and "kew1_" not in text
    shutil.rmtree(kew_api.kew_tasks.pop(tid)["work_dir"], ignore_errors=True)


def test_tc14_system_error_path_hidden(client, monkeypatch):
    def bad(zip_path, work_dir, *a, **k):
        raise OSError(f"không ghi được {Path(work_dir) / 'staging' / 'x.txt'}")

    monkeypatch.setattr(pipeline, "run_pipeline", bad)
    run = Run(client, ks.organized_zip_bytes())
    try:
        assert run.status["errors"] == ["Lỗi hệ thống: không ghi được x.txt"]
    finally:
        run.close()


def test_tc18_old_task_status_has_five_keys(client):
    r = _post(client, "organize-field-zip", _zip({"a.txt": b"x"}))
    tid = r.get_json()["task_id"]
    st = _wait(client, tid)
    assert set(st) == {"status", "progress", "step", "warnings", "errors"}
    shutil.rmtree(kew_api.kew_tasks.pop(tid)["work_dir"], ignore_errors=True)


# ───────────────────────── TC15 ─────────────────────────
@pytest.mark.parametrize("raw,expected", [
    ("../../a", ".._.._a"),
    ("CON", "_CON"),
    ("x" * 300, "x" * 80),
    ("Nhà máy Đông Á", "Nhà máy Đông Á"),
    ("", "file"),
    ("..", "file"),
    ("bc.DOCX", "bc"),
])
def test_tc15_safe_name(raw, expected):
    assert pipeline.safe_project_name(raw, "file.zip") == expected


def test_tc15_safe_name_fallbacks():
    assert pipeline.safe_project_name(None, "..zip") == "KEW"
    name = pipeline.safe_project_name("ế" * 300, "a.zip")
    assert len(name.encode("utf-8")) <= 200
    assert pipeline.safe_project_name("a" * 79 + " b", "a.zip") == "a" * 79


@pytest.mark.parametrize("raw", ["../../a", "CON", "y" * 300, "Nhà máy Đông Á số 1", "ế" * 300])
def test_tc15_process_with_hostile_name(client, raw):
    run = Run(client, ks.organized_zip_bytes(), project_name=raw, reports="table6")
    try:
        assert run.status["status"] == "completed", run.status
        for f in run.status["files"]:
            assert f["status"] == "ok", f
            assert "/" not in f["filename"] and "\\" not in f["filename"]
            assert len(f["filename"].encode("utf-8")) <= 255
            assert "attachment" in run.disposition[f["key"]]
        work = Path(kew_api.kew_tasks[run.tid]["work_dir"]).resolve()
        for p in kew_api.kew_tasks[run.tid]["paths"].values():
            assert Path(p).resolve().parent == work / "out"
        for n in _unzip(run.blobs["project"]):
            assert ".." not in n.split("/") and n.split("/")[0] == f"KEW_{run.project_name}"
    finally:
        run.close()


# ───────────────────────── TC16 ─────────────────────────
def test_tc16_cleanup(monkeypatch, tmp_path):
    now = time.time()
    specs = {
        "running": {"status": "processing", "created_at": now - 7200},
        "fresh": {"status": "completed", "created_at": now - 7200, "finished_at": now - 1700},
        "old": {"status": "completed", "created_at": now - 7200, "finished_at": now - 1801},
        "old_failed": {"status": "failed", "created_at": now - 1801},
    }
    tasks = {}
    for tid, spec in specs.items():
        d = tmp_path / tid
        (d / "out").mkdir(parents=True)
        (d / "out" / "f.zip").write_bytes(b"x")
        tasks[tid] = {**spec, "work_dir": str(d), "result_path": None}
    monkeypatch.setattr(kew_api, "kew_tasks", tasks)
    kew_api._cleanup_old_tasks()
    assert set(tasks) == {"running", "fresh"}
    assert {p.name for p in tmp_path.iterdir()} == {"running", "fresh"}


def test_tc16_finished_at_set_on_completion(proc_run):
    task = kew_api.kew_tasks[proc_run.tid]
    assert task["finished_at"] >= task["created_at"]


# ───────────────────────── TC17 + đồng thời ─────────────────────────
@pytest.mark.parametrize("make", [
    pytest.param(ks.field_zip_bytes, marks=needs_ocr, id="raw"),
    pytest.param(ks.organized_zip_bytes, id="processed"),
])
@pytest.mark.parametrize("reports", [pipeline.REPORT_KEYS, ()], ids=["du_bao_cao", "khong_bao_cao"])
def test_tc17_progress_monotonic(tmp_path, make, reports):
    z = tmp_path / "u.zip"
    z.write_bytes(make())
    seen, inputs = [], []
    result = pipeline.run_pipeline(z, tmp_path / "w", "p", reports=reports,
                                   progress=lambda p, s: seen.append((p, s)),
                                   on_input=inputs.append)
    values = [p for p, _ in seen]
    assert values == sorted(values)
    assert values[0] == 0 and values[-1] == 100
    assert all(s for _, s in seen)
    assert inputs[-1]["devices"] == 3
    assert not z.exists()
    assert [f["key"] for f in result.files] == ["project", *reports]
    assert set(result.paths) == {"project", *reports}
    assert not list((tmp_path / "w").rglob("*_tron_bo*"))


def test_concurrent_tasks_do_not_mix(client, proc_run):
    runs, errors = {}, []

    def go(name):
        try:
            runs[name] = Run(_make_client(), ks.organized_zip_bytes(), project_name=name)
        except Exception as e:  # pragma: no cover - chỉ để báo lại ở luồng chính
            errors.append(e)

    threads = [threading.Thread(target=go, args=(n,)) for n in ("mot", "hai", "ba")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    try:
        assert not errors and len(runs) == 3, errors
        for name, run in runs.items():
            assert [f["status"] for f in run.status["files"]] == ["ok"] * 5, run.status
            assert run.files["project"]["filename"] == f"{name}_processed.zip"
            mine, ref = run.project(), proc_run.project()
            # Excel tổng hợp mỗi lần sinh mang dấu thời gian riêng: so theo dòng
            assert _rows(mine.pop(ks.EXCEL_NAME)) == _rows(ref.pop(ks.EXCEL_NAME))
            assert mine == ref
            for k in WORD_KEYS:
                assert _docx_content(run.blobs[k]) == _docx_content(proc_run.blobs[k])
    finally:
        for run in runs.values():
            run.close()


# ───────────────────────── Vòng 2: V1 ─────────────────────────
def _wrong_code_files(**extra: bytes) -> dict[str, bytes]:
    """Excel trỏ S0099, record ở S0001, BMP đã gom vào thư mục tên thiết bị."""
    return {"h.xlsx": _xl(("MBA T1", "S0099")), "S0001/INPS0001.KEW": b"x",
            "MBA T1/PS-SD641.BMP": b"x", **extra}


def test_v1_wrong_file_column_with_gathered_bmp_is_raw(tmp_path):
    root = _tree(tmp_path, _wrong_code_files())
    assert pipeline.detect_input(root).kind == "raw"


def test_v1_leftover_record_with_inps_in_device_folder_is_processed(tmp_path):
    # Biên ngược: thư mục khớp tên đã có INPS thì record thừa không kéo về ZIP thô
    root = _tree(tmp_path, _wrong_code_files(**{"MBA T1/INPS0009.KEW": b"x"}))
    found = pipeline.detect_input(root)
    assert found.kind == "arranged"
    assert [d.name for d in found.device_dirs] == ["MBA T1"]


def test_v1_leftover_record_without_inps_is_processed(tmp_path):
    files = _wrong_code_files()
    files["S0001/ghi_chu.txt"] = files.pop("S0001/INPS0001.KEW")
    assert pipeline.detect_input(_tree(tmp_path, files)).kind == "arranged"


@needs_ocr
def test_v1_tc8_wrong_code_and_gathered_bmp_never_processed(client):
    """Biến thể TC8: ZIP thô sai cột file, BMP gom theo tên thiết bị."""
    files = _unzip(ks.field_zip_bytes())
    files[ks.EXCEL_NAME] = _edit_xlsx(files[ks.EXCEL_NAME],
                                      {d.name: {"file": "S0099"} for d in ks.DEVICES})
    bmps = sorted(n for n in files if n.upper().endswith(".BMP"))
    for i, n in enumerate(bmps):
        files[f"{ks.DEVICES[i * len(ks.DEVICES) // len(bmps)].name}/{n}"] = files.pop(n)
    run = Run(client, _zip(files), name="field.zip")
    try:
        assert run.status["status"] == "failed", run.status
        assert run.kind == "raw"
        assert run.status["files"] == [] and run.blobs == {}
    finally:
        run.close()


def test_v1_unlink_permission_error_keeps_other_reports(client, monkeypatch):
    real_unlink = Path.unlink
    blocked = []

    def locked(self, *a, **k):
        if self.name == "upload.bin" or (self.suffix == ".docx" and "Chương 5" in self.name):
            blocked.append(self.name)
            raise PermissionError(13, "đang bị giữ", str(self))
        return real_unlink(self, *a, **k)

    def bad(zip_bytes, out, **kw):
        Path(out).write_bytes(b"partial")
        raise RuntimeError("hỏng mẫu")

    monkeypatch.setattr(Path, "unlink", locked)
    monkeypatch.setattr(gen_word, "build_chapter5_from_zip", bad)
    run = Run(client, ks.organized_zip_bytes())
    try:
        assert run.status["status"] == "completed", run.status
        assert "upload.bin" in blocked and any("Chương 5" in n for n in blocked)
        assert run.files["chapter5"]["status"] == "failed"
        assert run.files["chapter5"]["reason"] == "hỏng mẫu"
        for k in ("project", "chapter4", "excel_mba", "table6"):
            assert run.files[k]["status"] == "ok", k
        got = client.get(f"/api/kew/task-file/{run.tid}/chapter5")
        assert got.status_code == 404
    finally:
        monkeypatch.undo()
        run.close()


_WIN_TMP = "C:\\Users\\X\\AppData\\Local\\Temp"


@pytest.mark.parametrize("sep", ["\\", "\\\\", "/"], ids=["don", "kep", "xuoi"])
@pytest.mark.parametrize("sub,kept", [
    (("in", "h.xlsx"), ("h.xlsx",)),
    (("staging", "KEW_p", "a.png"), ("KEW_p", "a.png")),
    (("out", "bc.docx"), ("out", "bc.docx")),
])
def test_v1_shorten_paths_windows(monkeypatch, sep, sub, kept):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: _WIN_TMP)
    monkeypatch.setattr(pipeline.os.path, "realpath", lambda p, *a, **k: p)
    full = sep.join([*_WIN_TMP.split("\\"), "kew1_abc", *sub])
    got = pipeline.shorten_paths(f"[Errno 13] Permission denied: '{full}'")
    monkeypatch.undo()
    assert got == f"[Errno 13] Permission denied: '{sep.join(kept)}'"


def test_v1_shorten_paths_from_real_oserror_str(monkeypatch):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: _WIN_TMP)
    monkeypatch.setattr(pipeline.os.path, "realpath", lambda p, *a, **k: p)
    err = PermissionError(13, "Permission denied", _WIN_TMP + "\\kew1_abc\\in\\h.xlsx")
    assert "\\\\" in str(err)  # str(OSError) nhân đôi dấu gạch
    got = pipeline.shorten_paths(err)
    monkeypatch.undo()
    assert got == "[Errno 13] Permission denied: 'h.xlsx'"


# ───────────────────────── Vòng 2: V2 ─────────────────────────
def _die(*a, **k):
    raise SystemExit  # không phải Exception: chỉ còn nhánh finally bắt được


# pytest báo SystemExit trong luồng nền thành cảnh báo: đây là lỗi cố ý gây ra
@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
@pytest.mark.parametrize("endpoint", ["process", "organize-field-zip"])
def test_v2_worker_dying_marks_task_failed(client, monkeypatch, endpoint):
    monkeypatch.setattr(pipeline, "run_pipeline", _die)
    monkeypatch.setattr(ofz, "process_field_zip_bytes", _die)
    r = _post(client, endpoint, ks.organized_zip_bytes())
    tid = r.get_json()["task_id"]
    try:
        st = _wait(client, tid, timeout=10)
        assert st["status"] == "failed"
        assert st["errors"] == ["Lỗi hệ thống: tiến trình dừng bất thường."]
        assert kew_api.kew_tasks[tid]["finished_at"] >= kew_api.kew_tasks[tid]["created_at"]
    finally:
        shutil.rmtree(kew_api.kew_tasks.pop(tid)["work_dir"], ignore_errors=True)


@pytest.mark.parametrize("status", ["completed", "failed"])
def test_v2_finished_task_not_overwritten(monkeypatch, status):
    task = {"status": status, "errors": ["cũ"], "finished_at": 1.0}
    monkeypatch.setattr(kew_api, "kew_tasks", {"t": dict(task)})
    kew_api._fail_if_unfinished("t")
    kew_api._fail_if_unfinished("khong-co")
    assert kew_api.kew_tasks == {"t": task}


# ───────────────────────── Vòng 2: V3 ─────────────────────────
def test_v3_locked_work_dir_retried_next_cleanup(monkeypatch, tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    (work / "f.zip").write_bytes(b"x")
    tasks = {"t": {"status": "completed", "finished_at": time.time() - 1801,
                   "work_dir": str(work), "result_path": None}}
    monkeypatch.setattr(kew_api, "kew_tasks", tasks)
    with monkeypatch.context() as m:
        m.setattr(kew_api.shutil, "rmtree", lambda *a, **k: None)  # file bị khóa
        kew_api._cleanup_old_tasks()
    assert set(tasks) == {"t"} and work.exists()
    kew_api._cleanup_old_tasks()
    assert tasks == {} and not work.exists()


@pytest.mark.parametrize("exc", [FileNotFoundError, PermissionError])
def test_v3_file_lost_while_sending_is_404(client, proc_run, monkeypatch, exc):
    def lost(*a, **k):
        raise exc("mất file")

    monkeypatch.setattr(kew_api, "send_file", lost)
    r = client.get(f"/api/kew/task-file/{proc_run.tid}/project")
    assert r.status_code == 404
    assert "hết hạn" in r.get_json()["error"]


def test_v3_deleted_result_file_is_404(client):
    run = Run(client, ks.organized_zip_bytes(), reports="table6")
    try:
        Path(kew_api.kew_tasks[run.tid]["paths"]["project"]).unlink()
        assert client.get(f"/api/kew/task-file/{run.tid}/project").status_code == 404
        got = client.get(f"/api/kew/task-file/{run.tid}/table6")
        assert got.status_code == 200
        got.close()
    finally:
        run.close()


# ───────────────────────── Vòng 2: V4 ─────────────────────────
def test_v4_unknown_excel_in_bao_cao_warned(tmp_path):
    root = _tree(tmp_path, {"BAO_CAO/so_lieu_sua.xlsx": b"x", "BAO_CAO/cu.XLS": b"x",
                            "BAO_CAO/NX MBA p.xlsm": b"x", "BAO_CAO/Chương 4 p.docx": b"x"})
    warnings = pipeline.clean_extracted(root)
    text = "\n".join(warnings)
    assert len(warnings) == 2, warnings
    assert "BAO_CAO/so_lieu_sua.xlsx" in text and "BAO_CAO/cu.XLS" in text
    assert "NX MBA" not in text
    assert not (root / "BAO_CAO").exists()


def test_v4_bao_cao_warning_reaches_status(client):
    files = _unzip(ks.organized_zip_bytes())
    files["BAO_CAO/so_lieu_sua.xlsx"] = b"x"
    run = Run(client, _zip(files), reports="")
    try:
        assert run.status["status"] == "completed", run.status
        assert any("so_lieu_sua.xlsx" in w for w in run.status["warnings"])
    finally:
        run.close()


def test_v4_unique_folder_ignores_case():
    used: set[str] = set()
    names = [pipeline._unique_folder(n, used) for n in ("MBA", "mba", "Mba", "mba_2")]
    assert len({n.casefold() for n in names}) == 4, names
    assert names[0] == "MBA" and names[1] == "mba_2"


def test_v4_excel_project_case_clash_and_dropped_excels(tmp_path):
    root = _tree(tmp_path, {
        "h.xlsx": _xl(("Bom", "S0001")),
        "k1/Bom/INPS0001.KEW": b"1", "k2/bom/INPS0002.KEW": b"2",
        "k1/Bom/a.xls": b"x", "k1/Bom/b.XLSB": b"x", "k1/Bom/sub/c.XLSX": b"x",
    })
    dirs = [root / "k1" / "Bom", root / "k2" / "bom"]
    dest = tmp_path / "out"
    warnings = pipeline._build_from_excel(
        root, pipeline.ZipInput("arranged", root / "h.xlsx", dirs), dest)
    folders = sorted(p.name for p in dest.iterdir() if p.is_dir())
    assert len({f.casefold() for f in folders}) == 2, folders
    assert sorted(p.name for p in dest.rglob("*.KEW")) == ["INPS0001.KEW", "INPS0002.KEW"]
    assert [p.name for p in dest.rglob("*") if ".xls" in p.name.lower()] == ["h.xlsx"]
    dropped = [w for w in warnings if "không được đưa vào file đo đã xử lý" in w]
    assert len(dropped) == 3, warnings
    for name in ("k1/Bom/a.xls", "k1/Bom/b.XLSB", "k1/Bom/sub/c.XLSX"):
        assert any(name in w for w in dropped), name


# ───────────────────────── Vòng 2: V5 ─────────────────────────
def test_v5_raw_zip_names_excel_used(tmp_path):
    x = _xl(("A", "S0001"))
    root = _tree(tmp_path, {"phu/b.xlsx": x, "z.xlsx": x, "S0001/INPS0001.KEW": b"x"})
    found = pipeline.detect_input(root)
    assert found.kind == "raw"
    used = Path(ofz.find_first_excel(str(root))).relative_to(root).as_posix()
    assert found.warnings == [f"Có nhiều file Excel: dùng «{used}»."]


def test_v5_raw_zip_single_excel_no_warning(tmp_path):
    root = _tree(tmp_path, {"h.xlsx": _xl(("A", "S0001")), "S0001/INPS0001.KEW": b"x"})
    assert pipeline.detect_input(root).warnings == []


@needs_ocr
def test_v5_warning_reaches_status(client):
    files = _unzip(ks.field_zip_bytes())
    files["zz_phu.xlsx"] = files[ks.EXCEL_NAME]
    run = Run(client, _zip(files), name="field.zip", reports="")
    try:
        assert run.status["status"] == "completed", run.status
        assert f"Có nhiều file Excel: dùng «{ks.EXCEL_NAME}»." in run.status["warnings"]
    finally:
        run.close()
