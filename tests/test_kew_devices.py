"""Nghiệm thu gói 2 KEW: nhận dạng, bảng thiết bị, dựng lại, RAR (TC9-TC22, B1, B2).

RAR dùng trong file này là RAR4 không nén, dựng ngay trong bộ nhớ từ dữ liệu của
``kew_synth`` (không cần phần mềm ``rar``, không thêm file nhị phân).
"""
from __future__ import annotations

import io
import json
import shutil
import struct
import threading
import time
import unicodedata
import zipfile
import zlib
from pathlib import Path

import pytest

pytest.importorskip("openpyxl")
pytest.importorskip("docx")
pytest.importorskip("docxtpl")
pytest.importorskip("PIL")
pytest.importorskip("modules.image.image_api")

import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.styles import PatternFill

from modules.image import ocr_kew
from modules.kew import device_table, kew_api, pipeline
from modules.kew import organize_field_zip as ofz

from tests import kew_synth as ks
from tests.test_kew_pipeline import (
    K2, MBA, VFD, WORD_KEYS, Run, _boom, _dev, _docx_content, _edit_xlsx, _make_client,
    _post, _rows, _tree, _unzip, _wait, _xl, _xlsm_cells, _zip, needs_ocr,
)

try:
    from unrar.cffi import unrarlib as _unrarlib  # noqa: F401
    HAS_UNRAR = True
except (ImportError, OSError):
    HAS_UNRAR = False
needs_unrar = pytest.mark.skipif(not HAS_UNRAR, reason="chưa cài unrar2-cffi")

NINE = ofz.FIELD_XLSX_OCR
XL = f"KEW_Synth/{ks.EXCEL_NAME}"
FAKE = dict(p=11.111111, cos_phi=0.9, i_max=12, u_min=390, u_max=400,
            delta_u=1.0, delta_i=2.0, thd=3.0, tdd=4.0)


@pytest.fixture(scope="module")
def client():
    return _make_client()


def _devices(client, tid) -> dict:
    r = client.get(f"/api/kew/devices/{tid}")
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def _by_name(payload) -> dict[str, dict]:
    return {d["name"]: d for d in payload["devices"]}


def _rebuild(client, tid, devices, **extra):
    return client.post(f"/api/kew/rebuild/{tid}", json={"devices": devices, **extra})


def _fetch(client, run) -> dict:
    """Trạng thái mới nhất và nội dung các file tải về."""
    st = _wait(client, run.tid)
    blobs = {}
    for f in st["files"]:
        if f["status"] == "ok":
            got = client.get(f"/api/kew/task-file/{run.tid}/{f['key']}")
            assert got.status_code == 200, f["key"]
            blobs[f["key"]] = got.data
            got.close()
    return {"status": st, "blobs": blobs}


def _work(run) -> Path:
    return Path(kew_api.kew_tasks[run.tid]["work_dir"])


@pytest.fixture()
def small(client):
    """Một phiên mới, không tạo báo cáo (nhanh)."""
    run = Run(client, ks.organized_zip_bytes(), reports="")
    assert run.status["status"] == "completed", run.status
    yield run
    run.close()


# ───────────────────────── TC9 ─────────────────────────
def test_tc9_no_processed_kind_left():
    src = Path(pipeline.__file__).read_text(encoding="utf-8")
    assert '"processed"' not in src and "'processed'" not in src


# ───────────────────────── TC10 ─────────────────────────
def test_tc10_only_missing_values_read_from_images(client, monkeypatch):
    calls = []

    def fake_ocr(*, bmp_indices, bmp_map):
        calls.append(Path(bmp_map[bmp_indices[0]]).parent.name)
        return dict(FAKE), []

    monkeypatch.setattr(ocr_kew, "read_device_ocr", fake_ocr)
    files = _unzip(ks.organized_zip_bytes())
    files[XL] = _edit_xlsx(files[XL], {
        MBA: {**dict.fromkeys(NINE), "current_char": None},
        VFD: {**dict.fromkeys(NINE), "p": 45.2, "current_char": None},
        K2: {"type": "4", "pdm": 55, "p": 38.4},
    })
    files.update({f"KEW_Synth/Thiết bị mới/{n.rsplit('/', 1)[1]}": b
                  for n, b in list(files.items()) if n.startswith(f"KEW_Synth/{K2}/")})
    run = Run(client, _zip(files), reports="")
    try:
        assert run.status["status"] == "completed", run.status
        assert run.kind == "arranged"
        assert sorted(calls) == sorted([MBA, "Thiết bị mới"])
        assert "đọc ảnh cho 2 thiết bị còn trống" in run.status["input"]["label"]
        rows = {r["name"]: r for r in _rows(run.project()[ks.EXCEL_NAME])}
        old = {r["name"]: r for r in _rows(files[XL])}
        assert rows[K2] == old[K2]
        assert all(rows[VFD][k] == old[VFD][k] for k in (*NINE, "type", "pdm"))
        assert rows[MBA]["p"] == 11.1111 and rows["Thiết bị mới"]["p"] == 11.1111
        assert rows[MBA]["type"] == "MBA" and rows[MBA]["pdm"] == 1600
        assert rows[MBA]["current_char"] and rows[VFD]["current_char"]
        assert rows["Thiết bị mới"]["stt"] == 4
        assert any("Thiết bị mới" in w and "đã thêm dòng" in w for w in run.status["warnings"])
    finally:
        run.close()


def test_tc10_nothing_missing_keeps_excel_bytes(client, monkeypatch):
    monkeypatch.setattr(ocr_kew, "read_device_ocr", _boom)
    data = ks.organized_zip_bytes()
    run = Run(client, data, reports="")
    try:
        assert run.status["status"] == "completed", run.status
        assert run.project()[ks.EXCEL_NAME] == _unzip(data)[XL]
        assert run.status["input"]["label"] == "File đo đã sắp xếp: giữ số liệu trong Excel"
    finally:
        run.close()


# ───────────────────────── TC11 ─────────────────────────
@needs_ocr
@pytest.mark.parametrize("case", ["khong_khop", "hong"])
def test_tc11_unusable_excel_is_dropped(client, case):
    files = _unzip(ks.organized_zip_bytes())
    if case == "hong":
        files[XL] = b"not excel"
    else:
        files[XL] = _edit_xlsx(files[XL], {d.name: {"name": f"Khác {i}", "p": 777.0}
                                           for i, d in enumerate(ks.DEVICES)})
    run = Run(client, _zip(files), reports="table6")
    try:
        assert run.status["status"] == "completed", run.status
        assert run.kind == "arranged"
        assert any(ks.EXCEL_NAME in w and "Không dùng file Excel" in w
                   for w in run.status["warnings"])
        project = run.project()
        excel = [b for n, b in project.items() if n.endswith(".xlsx")]
        assert len(excel) == 1
        assert {r["name"] for r in _rows(excel[0])} == {MBA, VFD, K2}
        _, tables, _ = _docx_content(run.blobs["table6"])
        cells = [c for t in tables for r in t for c in r]
        assert MBA in cells and not [c for c in cells if "777" in c or c.startswith("Khác")]
    finally:
        run.close()


# ───────────────────────── TC12 (bắt buộc fail) ─────────────────────────
@needs_ocr
def test_tc12_wrong_file_column_in_mother_folder_still_fails(client):
    files = _unzip(ks.field_zip_bytes())
    files[ks.EXCEL_NAME] = _edit_xlsx(files[ks.EXCEL_NAME],
                                      {d.name: {"file": "S0099"} for d in ks.DEVICES})
    bmps = sorted(n for n in files if n.upper().endswith(".BMP"))
    for i, n in enumerate(bmps):
        files[f"{ks.DEVICES[i * 3 // len(bmps)].name}/{n}"] = files.pop(n)
    run = Run(client, _zip(files, "Nhà máy/"), name="field.zip")
    try:
        assert run.status["status"] == "failed", run.status
        assert run.kind == "raw" and run.status["files"] == []
    finally:
        run.close()


@pytest.mark.parametrize("files", [
    {"h.xlsx": _xl(("Alpha", "S0001")), "Me/Beta/INPS0001.KEW": b"x"},
    {"h.xlsx": _xl(("Alpha", "S0001")), "Beta/INPS0001.KEW": b"x", "Gamma/INPS0002.KEW": b"x"},
], ids=["me", "hai"])
def test_tc12_inps_without_images_and_wrong_names_fails(tmp_path, files):
    with pytest.raises(pipeline.PipelineError) as ei:
        pipeline.detect_input(_tree(tmp_path, files))
    assert "Không có thư mục thiết bị nào trùng tên" in ei.value.errors[0]


# ───────────────────────── TC13 + B1 ─────────────────────────
WRAPS = ["Me/", "a/Me/", "a/b/Me/", "a/b/c/Me/"]


def _mother(prefix: str, names, *, noise: bool) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for n in names:
        files.update(_dev(prefix + n))
    if noise:
        files.update({prefix + "ghi_chu.txt": b"x", prefix + "a.png": b"x",
                      prefix + "PS-SD999.BMP": b"x", prefix + "tai_lieu/x.pdf": b"x"})
    return files


@pytest.mark.parametrize("wrap", WRAPS)
@pytest.mark.parametrize("names", [["Bơm"], ["Bơm", "Quạt"]], ids=["mot", "nhieu"])
@pytest.mark.parametrize("noise", [False, True], ids=["sach", "lan_tap"])
def test_tc13_mother_folder_with_and_without_excel(tmp_path, wrap, names, noise):
    (tmp_path / "1").mkdir()
    root = _tree(tmp_path / "1", _mother(wrap, names, noise=noise))
    devices, warnings = ofz.scan_prearranged_devices(str(root))
    assert [d.folder_name for d in devices] == names
    assert pipeline.detect_input(root).kind == "arranged"
    loose = [w for w in warnings if "ảnh BMP nằm ngoài thư mục thiết bị" in w]
    assert len(loose) == (1 if noise else 0), warnings
    if noise:
        assert "«Me»: có 1 ảnh" in loose[0]

    (tmp_path / "2").mkdir()
    files = _mother(wrap, names, noise=noise)
    files[wrap + "h.xlsx"] = _xl(*[(n, f"S000{i}") for i, n in enumerate(names, 1)])
    found = pipeline.detect_input(_tree(tmp_path / "2", files))
    assert found.kind == "arranged" and found.excel.name == "h.xlsx"
    assert sorted(d.name for d in found.device_dirs) == names
    assert any("nằm ngoài thư mục thiết bị" in w for w in found.warnings) == noise


@pytest.mark.parametrize("excel", [False, True])
def test_tc13_inps_outside_images_inside_is_one_device(tmp_path, excel):
    files = {"Me/Bơm/INPS0001.KEW": b"x", "Me/Bơm/anh/PS-SD100.BMP": b"x"}
    if excel:
        files["h.xlsx"] = _xl(("Bơm", "S0001"))
    root = _tree(tmp_path, files)
    if excel:
        assert [d.name for d in pipeline.detect_input(root).device_dirs] == ["Bơm"]
    else:
        devices, _ = ofz.scan_prearranged_devices(str(root))
        assert [d.folder_name for d in devices] == ["Bơm"]


@pytest.mark.parametrize("extra", [
    {}, {"Bơm/PS-SD999.BMP": b"x"},
], ids=["khong_bmp_le", "bmp_le"])
def test_tc13_mother_named_like_excel_row(tmp_path, extra):
    files = {"h.xlsx": _xl(("Bơm", "S0001"), ("Quạt", "S0002"), ("Lò", "S0003")),
             **_dev("Bơm/Quạt"), **_dev("Bơm/Lò"), **extra}
    found = pipeline.detect_input(_tree(tmp_path, files))
    assert sorted(d.name for d in found.device_dirs) == ["Lò", "Quạt"]


@pytest.mark.parametrize("wrap", ["", "Me/"])
def test_b1_matched_folder_with_two_shots_is_one_device(tmp_path, wrap):
    files = {"h.xlsx": _xl(("Máy bơm", "S0001")),
             f"{wrap}Máy bơm/lan1/PS-SD100.BMP": b"x",
             f"{wrap}Máy bơm/lan2/PS-SD101.BMP": b"x"}
    found = pipeline.detect_input(_tree(tmp_path, files))
    assert found.kind == "arranged"
    assert [d.name for d in found.device_dirs] == ["Máy bơm"]


def test_tc13_missing_images_warned(tmp_path):
    root = _tree(tmp_path, {**_dev("A"), "B/INPS0002.KEW": b"x"})
    devices, warnings = ofz.scan_prearranged_devices(str(root))
    assert [d.folder_name for d in devices] == ["A"]
    assert any("«B»" in w and "không có ảnh" in w for w in warnings)


def test_tc13_end_to_end_mother_folder(client, monkeypatch):
    monkeypatch.setattr(ocr_kew, "read_device_ocr", _boom)
    files = _unzip(ks.organized_zip_bytes(root="Nhà máy A"))
    files["Nhà máy A/PS-SD999.BMP"] = files[f"Nhà máy A/{MBA}/PS-SD100.BMP"]
    run = Run(client, _zip(files, "boc/"), reports="table6")
    try:
        assert run.status["status"] == "completed", run.status
        assert run.status["input"]["devices"] == 3
        folders = {n.split("/")[0] for n in run.project() if "/" in n}
        assert folders == {MBA, VFD, K2}
        assert any("«Nhà máy A»: có 1 ảnh BMP" in w for w in run.status["warnings"])
    finally:
        run.close()


@needs_ocr
def test_tc13_end_to_end_mother_folder_without_excel(client):
    files = _unzip(ks.organized_zip_bytes(root="Nhà máy A"))
    files = {n: b for n, b in files.items() if not n.endswith(".xlsx")}
    run = Run(client, _zip(files), reports="")
    try:
        assert run.status["status"] == "completed", run.status
        assert {n.split("/")[0] for n in run.project() if "/" in n} == {MBA, VFD, K2}
    finally:
        run.close()


# ───────────────────────── TC14 ─────────────────────────
def test_tc14_devices_payload_order_fields_and_odd_values(client):
    files = _unzip(ks.organized_zip_bytes())
    files[XL] = _edit_xlsx(files[XL], {
        MBA: {"type": "loại lạ", "current_char": "kiểu riêng", "i_max": "abc", "p": None},
    })
    run = Run(client, _zip(files), reports="")
    try:
        data = _devices(client, run.tid)
        assert data["revision"] == 0
        assert [d["name"] for d in data["devices"]] == [VFD, MBA, K2]  # theo stt
        for d in data["devices"]:
            assert set(d) == {"id", *device_table.FIELDS}
        assert len({d["id"] for d in data["devices"]}) == 3
        mba = _by_name(data)[MBA]
        assert mba["type"] == "loại lạ" and mba["current_char"] == "kiểu riêng"
        assert mba["i_max"] == "abc"
        assert mba["pdm"] == 1600 and mba["nominal_voltage"] is None
        assert [g["label"] for g in data["type_groups"]] == ["Chương 5", "Chương 4"]
        assert data["current_chars"] == list(device_table.CURRENT_CHARS)
        assert str(_work(run)) not in json.dumps(data) and "kew1_" not in json.dumps(data)
    finally:
        run.close()


def test_b2_type_labels():
    ch5, ch4 = device_table.TYPE_GROUPS
    assert all(o["label"].startswith("Ch.4 · ") for o in ch4["options"])
    assert {"value": "4", "label": "Ch.4 · Thiết bị thường"} in ch4["options"]
    assert not any("Ch." in o["label"] for o in ch5["options"])
    assert "MBA" in [o["value"] for o in ch5["options"]]
    assert "4MBA" not in [o["value"] for o in ch4["options"]]


def test_tc14_running_409_unknown_404(client, monkeypatch):
    gate = threading.Event()
    real = pipeline.run_pipeline

    def slow(*a, **k):
        assert gate.wait(30)
        return real(*a, **k)

    monkeypatch.setattr(pipeline, "run_pipeline", slow)
    tid = _post(client, "process", ks.organized_zip_bytes(), reports="").get_json()["task_id"]
    try:
        assert client.get(f"/api/kew/devices/{tid}").status_code == 409
        r = _rebuild(client, tid, [])
        assert r.status_code == 409 and r.get_json()["code"] == "busy"
    finally:
        gate.set()
        _wait(client, tid)
        shutil.rmtree(kew_api.kew_tasks.pop(tid)["work_dir"], ignore_errors=True)
    assert client.get("/api/kew/devices/khong-co").status_code == 404
    assert _rebuild(client, "khong-co", []).status_code == 404
    old = _post(client, "organize-field-zip", _zip({"a.txt": b"x"})).get_json()["task_id"]
    _wait(client, old)
    assert client.get(f"/api/kew/devices/{old}").status_code == 404
    assert _rebuild(client, old, []).status_code == 404
    shutil.rmtree(kew_api.kew_tasks.pop(old)["work_dir"], ignore_errors=True)


# ───────────────────────── TC15 ─────────────────────────
NEW_MBA, NEW_K2 = "MBA T9", "Máy nén khí K3"


@pytest.fixture(scope="module")
def edited(client):
    """Một lượt sửa số, loại, tên, thứ tự; OCR và ước lượng bị cấm gọi."""
    mp = pytest.MonkeyPatch()
    run = Run(client, ks.organized_zip_bytes())
    try:
        before = _devices(client, run.tid)
        d = _by_name(before)
        new = [
            {**d[K2], "name": NEW_K2, "type": "compressor"},
            {**d[MBA], "name": NEW_MBA, "p": "333,5"},
            {**d[VFD], "type": "4vfd", "pdm": 90},
        ]
        mp.setattr(ocr_kew, "read_device_ocr", _boom)
        for fn in ("run_ocr_and_update_excel", "auto_fill_current_char",
                   "run_ocr_on_prearranged", "auto_fill_current_char_prearranged",
                   "_estimate_current_char_from_df"):
            mp.setattr(ofz, fn, _boom)
        r = _rebuild(client, run.tid, new, revision=0)
        assert r.status_code == 200, r.get_json()
        assert r.get_json() == {"task_id": run.tid, "revision": 1}
        after = _fetch(client, run)
        assert after["status"]["status"] == "completed"
        assert after["status"]["update_errors"] == [], after["status"]
        mp.undo()  # fixture cấp module: không để _boom lan sang các test sau
        yield run, before, after
    finally:
        mp.undo()
        run.close()


def test_tc15_reports_follow_table(edited):
    run, _, after = edited
    st, blobs = after["status"], after["blobs"]
    assert st["revision"] == 1
    assert [f["status"] for f in st["files"]] == ["ok"] * 5, st["files"]
    ch4 = json.dumps(_docx_content(blobs["chapter4"]), ensure_ascii=False)
    ch5 = json.dumps(_docx_content(blobs["chapter5"]), ensure_ascii=False)
    assert VFD in ch4 and NEW_K2 not in ch4 and K2 not in ch4
    assert NEW_K2 in ch5 and NEW_MBA in ch5 and VFD not in ch5 and MBA not in ch5
    _, tables, _ = _docx_content(blobs["table6"])
    flat = [r for t in tables for r in t]
    mba_row = next(r for r in flat if NEW_MBA in r)
    assert "334" in mba_row, mba_row  # P = 333,5 làm tròn
    assert not any(K2 in r or MBA in r for r in flat)
    mba_cells = json.dumps(_xlsm_cells(blobs["excel_mba"]), ensure_ascii=False, default=str)
    assert NEW_MBA in mba_cells and MBA not in mba_cells


def test_tc15_project_and_excel_follow_table(edited):
    run, _, after = edited
    archive = _unzip(after["blobs"]["project"])
    root = f"KEW_{run.project_name}/"
    folders = {n[len(root):].split("/")[0] for n in archive
               if n.startswith(root) and n.count("/") > 1}
    assert folders == {NEW_K2, NEW_MBA, VFD}
    rows = _rows(archive[root + ks.EXCEL_NAME])
    assert [(r["stt"], r["name"]) for r in rows] == [(1, NEW_K2), (2, NEW_MBA), (3, VFD)]
    assert rows[1]["p"] == 333.5 and rows[2]["pdm"] == 90 and rows[2]["type"] == "4vfd"
    assert f"{root}{NEW_K2}/INPS0003.KEW" in archive
    assert archive[f"{root}{NEW_K2}/INPS0003.KEW"] == run.project()[f"{K2}/INPS0003.KEW"]
    assert "bundle" not in after["blobs"]
    assert not list(_work(run).rglob("*_tron_bo*"))  # cả sau khi cập nhật


def test_tc15_devices_keep_ids_and_old_version_removed(edited, client):
    run, before, _ = edited
    now = _devices(client, run.tid)
    assert now["revision"] == 1
    assert [d["name"] for d in now["devices"]] == [NEW_K2, NEW_MBA, VFD]
    ids = {d["name"]: d["id"] for d in before["devices"]}
    assert [d["id"] for d in now["devices"]] == [ids[K2], ids[MBA], ids[VFD]]
    work = _work(run)
    assert sorted(p.name for p in work.iterdir()) == ["v1"]


def test_tc15_swap_names_and_case_only(client, small, monkeypatch):
    monkeypatch.setattr(ocr_kew, "read_device_ocr", _boom)
    before = small.project()
    data = _devices(client, small.tid)
    d = _by_name(data)
    new = [{**d[VFD], "name": K2}, {**d[MBA], "name": MBA.lower()}, {**d[K2], "name": VFD}]
    assert _rebuild(client, small.tid, new).status_code == 200
    after = _fetch(client, small)
    assert after["status"]["update_errors"] == [], after["status"]
    project = {n.split("/", 1)[1]: b for n, b in _unzip(after["blobs"]["project"]).items()}
    for old, now in ((VFD, K2), (K2, VFD), (MBA, MBA.lower())):
        mine = {n.split("/", 1)[1]: b for n, b in before.items() if n.startswith(old + "/")}
        got = {n.split("/", 1)[1]: b for n, b in project.items() if n.startswith(now + "/")}
        assert got == mine, old
    rows = {r["name"]: r for r in _rows(project[ks.EXCEL_NAME])}
    assert rows[K2]["p"] == 45.2 and rows[VFD]["p"] == 38.4
    assert rows[MBA.lower()]["p"] == 450


# ───────────────────────── TC21 ─────────────────────────
def test_tc21_rebuild_without_changes_gives_same_reports(client):
    run = Run(client, ks.organized_zip_bytes())
    try:
        data = _devices(client, run.tid)
        assert _rebuild(client, run.tid, data["devices"]).status_code == 200
        after = _fetch(client, run)
        assert after["status"]["update_errors"] == []
        for k in WORD_KEYS:
            assert _docx_content(after["blobs"][k]) == _docx_content(run.blobs[k]), k
        assert _xlsm_cells(after["blobs"]["excel_mba"]) == _xlsm_cells(run.blobs["excel_mba"])
        new = {n.split("/", 1)[1]: b for n, b in _unzip(after["blobs"]["project"]).items()}
        assert new == run.project()  # Excel nguyên byte
    finally:
        run.close()


# ───────────────────────── TC16 ─────────────────────────
def _cache_formulas(path: Path, cached: dict[str, object]) -> None:
    """openpyxl không ghi kết quả công thức: chèn ``<v>`` vào XML của sheet đầu."""
    with zipfile.ZipFile(path) as z:
        parts = {i.filename: z.read(i) for i in z.infolist()}
    xml = parts["xl/worksheets/sheet1.xml"].decode("utf-8")
    for ref, value in cached.items():
        start = xml.index(f'<c r="{ref}"')
        end = xml.index("</c>", start)
        cell = xml[start:end]
        assert "<f>" in cell
        cell = cell.replace("<v></v>", "").replace("<v />", "").replace("<v/>", "")
        xml = xml[:start] + cell + f"<v>{value}</v>" + xml[end:]
    parts["xl/worksheets/sheet1.xml"] = xml.encode("utf-8")
    with zipfile.ZipFile(path, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)


HDR = ["stt", "name", "type", "pdm", "p", "ghi chú riêng", "tính riêng"]


def _project(tmp_path: Path, *, with_stt: bool = True, suffix: str = ".xlsx") -> Path:
    project = tmp_path / "p"
    project.mkdir()
    for n in "ABC":
        (project / n).mkdir()
    if suffix == ".xlsm":
        wb = openpyxl.load_workbook(pipeline._MBA_TEMPLATE, keep_vba=True)
        ws = wb.create_sheet("Data", 0)
    else:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"
    hdr = HDR if with_stt else HDR[1:]
    ws.append(hdr)
    rows = [
        [1, "A", "device", 10, "=200+50", "của A", "=D2*2"],
        [2, "Mồ côi", "device", 5, 1, "không thư mục", None],
        [3, "B", "vfd", 20, 2.5, "của B", None],
        [4, "C", None, 30, 3.5, "của C", None],
    ]
    for r in rows:
        ws.append(r if with_stt else r[1:])
    note = hdr.index("ghi chú riêng") + 1
    ws.cell(2, note).fill = PatternFill(start_color="FF0000", end_color="FF0000", fill_type="solid")
    ws.cell(2, note).comment = Comment("chú thích A", "t")
    ws.row_dimensions[2].height = 33
    other = wb.create_sheet("Khác")
    other["A1"] = "giữ nguyên"
    wb.active = wb.sheetnames.index("Khác")
    excel = project / f"h{suffix}"
    wb.save(excel)
    if with_stt and suffix == ".xlsx":
        _cache_formulas(excel, {"E2": 250, "G2": 20})
    return project


def _apply(project: Path, order: str, **changes) -> openpyxl.Workbook:
    rows = {r.folder: r for r in device_table.load(project)}
    submitted = [{"id": n, **changes.get(n, {})} for n in order]
    values = device_table.validate(rows, submitted, device_table.orphan_names(project))
    excel = device_table.project_excel(project)
    device_table.apply(excel, [(rows[v["id"]], v) for v in values])
    return openpyxl.load_workbook(excel, keep_vba=excel.suffix == ".xlsm")


def test_tc16_reorder_moves_whole_rows(tmp_path):
    ws = _apply(_project(tmp_path), "CBA", B={"pdm": 21}).worksheets[0]
    got = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
    assert got == [
        [1, "C", None, 30, 3.5, "của C", None],
        [2, "B", "vfd", 21, 2.5, "của B", None],
        [3, "A", "device", 10, 250, "của A", 20],  # công thức giữ giá trị đang có
        [4, "Mồ côi", "device", 5, 1, "không thư mục", None],
    ]
    assert ws["F4"].fill.start_color.rgb.endswith("FF0000")
    assert ws["F4"].comment.text == "chú thích A"
    assert ws.row_dimensions[4].height == 33
    assert ws["F2"].comment is None


def test_tc16_edit_only_keeps_positions_and_cached_formula(tmp_path):
    wb = _apply(_project(tmp_path), "ABC", B={"pdm": "22,5"})
    ws = wb.worksheets[0]
    assert [ws.cell(r, 2).value for r in range(2, 6)] == ["A", "Mồ côi", "B", "C"]
    assert [ws.cell(r, 1).value for r in range(2, 6)] == [1, 2, 3, 4]
    assert ws["D4"].value == 22.5 and ws["E2"].value == 250
    assert wb["Khác"]["A1"].value == "giữ nguyên" and wb.sheetnames[0] == "Data"


def test_tc16_no_change_does_not_save(tmp_path):
    project = _project(tmp_path)
    before = (project / "h.xlsx").read_bytes()
    _apply(project, "ABC")
    assert (project / "h.xlsx").read_bytes() == before


def test_tc16_formula_without_value_is_translated(tmp_path):
    project = _project(tmp_path, with_stt=False)
    ws = _apply(project, "CBA").worksheets[0]
    assert [ws.cell(r, 1).value for r in range(2, 6)] == ["C", "B", "A", "Mồ côi"]
    assert "stt" not in [c.value for c in ws[1]]
    assert ws["F4"].value == "=D4*2"  # công thức của A đi theo dòng và dịch tham chiếu
    assert [r.folder for r in device_table.load(project)] == list("CBA")


def test_tc16_xlsm_keeps_macro_and_first_sheet(tmp_path):
    project = _project(tmp_path, suffix=".xlsm")
    wb = _apply(project, "BAC", C={"name": "C mới"})
    ws = wb.worksheets[0]
    assert ws.title == "Data"
    assert [ws.cell(r, 2).value for r in range(2, 6)] == ["B", "A", "C mới", "Mồ côi"]
    with zipfile.ZipFile(project / "h.xlsm") as z:
        assert "xl/vbaProject.bin" in z.namelist()


# ───────────────────────── TC17 (từ chối) ─────────────────────────
@pytest.fixture(scope="module")
def guarded(client):
    """Phiên dùng cho các yêu cầu bị từ chối: có thêm dòng Excel không có thư mục."""
    files = _unzip(ks.organized_zip_bytes())
    wb = openpyxl.load_workbook(io.BytesIO(files[XL]))
    hdr = [c.value for c in wb.active[1]]
    extra = {"stt": 9, "name": "Kho lạnh"}
    wb.active.append([extra.get(h) for h in hdr])
    buf = io.BytesIO()
    wb.save(buf)
    files[XL] = buf.getvalue()
    run = Run(client, _zip(files), reports="")
    assert run.status["status"] == "completed", run.status
    yield run, _devices(client, run.tid)
    run.close()


def _reject(client, guarded, devices, **extra):
    run, _ = guarded
    r = _rebuild(client, run.tid, devices, **extra)
    assert r.status_code == 400, r.get_json()
    st = client.get(f"/api/kew/task-status/{run.tid}").get_json()
    assert st["status"] == "completed" and st["revision"] == 0
    assert client.get(f"/api/kew/task-file/{run.tid}/project").data == run.blobs["project"]
    assert not (_work(run) / "v1").exists()
    return r.get_json()


@pytest.mark.parametrize("name,field,value", [
    (MBA, "name", ""),
    (MBA, "name", "   "),
    (MBA, "name", ".an"),
    (MBA, "name", "__MACOSX"),
    (MBA, "name", "bao_cao"),
    (MBA, "name", "a" * 121),
    (MBA, "name", "a\x01b"),
    (MBA, "name", "MBA [1]"),
    (MBA, "name", ks.EXCEL_NAME),
    (MBA, "name", "Kho lạnh"),
    (MBA, "name", "KHO LẠNH"),
    (MBA, "p", "abc"),
    (MBA, "p", True),
    (MBA, "p", "1e3"),
    (MBA, "p", 1e9),
    (MBA, "cos_phi", "95"),
    (MBA, "cos_phi", -0.1),
    (MBA, "pdm", "1.600"),
    (MBA, "pdm", "1,600"),
    (MBA, "pdm", -1),
    (MBA, "nominal_voltage", 0),
    (MBA, "thd", -2),
    (MBA, "u_min", 500),
    (MBA, "type", "loại lạ"),
    (MBA, "current_char", "tự chế"),
    (MBA, "file", "S0009"),
])
def test_tc17_bad_cell(client, guarded, name, field, value):
    _, data = guarded
    devices = [dict(d) for d in data["devices"]]
    target = next(d for d in devices if d["name"] == name)
    target[field] = value
    body = _reject(client, guarded, devices)
    assert [(e["id"], e["field"]) for e in body["errors"]] == [(target["id"], field)], body
    assert body["error"] == "Có 1 ô cần sửa." and body["errors"][0]["message"]


@pytest.mark.parametrize("first,second", [
    ("Bom", "BOM"),
    ("Bơm", unicodedata.normalize("NFD", "Bơm")),
    ("A/B", "A_B"),
    (K2, K2),
])
def test_tc17_duplicate_names_flag_both(client, guarded, first, second):
    _, data = guarded
    devices = [dict(d) for d in data["devices"]]
    d = {x["name"]: x for x in devices}
    d[VFD]["name"], d[K2]["name"] = first, second
    body = _reject(client, guarded, devices)
    assert {(e["id"], e["field"]) for e in body["errors"]} == {
        (d_["id"], "name") for d_ in (d[VFD], d[K2])}, body


@pytest.mark.parametrize("case", ["thieu", "thua", "trung", "khong_phai_list", "id_so"])
def test_tc17_bad_list(client, guarded, case):
    _, data = guarded
    devices = [dict(d) for d in data["devices"]]
    bad = {
        "thieu": devices[:2],
        "thua": [*devices, {"id": "d99"}],
        "trung": [devices[0], devices[0], devices[2]],
        "khong_phai_list": "abc",
        "id_so": [{"id": 1}, *devices[1:]],
    }[case]
    body = _reject(client, guarded, bad)
    assert len(body["errors"]) == 1 and body["errors"][0]["field"] == ""


def test_tc17_bad_json_and_report_key(client, guarded):
    run, data = guarded
    r = client.post(f"/api/kew/rebuild/{run.tid}", data="{hỏng", content_type="application/json")
    assert r.status_code == 400
    _reject(client, guarded, data["devices"], reports=["hack"])
    _reject(client, guarded, data["devices"], reports="table6")


def test_tc17_formula_like_name_written_as_text(client, small):
    data = _devices(client, small.tid)
    d = _by_name(data)
    new = [{**x, "name": "=1+1"} if x["name"] == K2 else x for x in data["devices"]]
    assert _rebuild(client, small.tid, new).status_code == 200
    after = _fetch(client, small)
    assert after["status"]["update_errors"] == [], after["status"]
    xlsx = _unzip(after["blobs"]["project"])[f"KEW_{small.project_name}/{ks.EXCEL_NAME}"]
    ws = openpyxl.load_workbook(io.BytesIO(xlsx)).active
    cell = next(c for r in ws.iter_rows() for c in r if c.value == "=1+1")
    assert cell.data_type == "s"
    assert d[K2]["id"] == next(x["id"] for x in _devices(client, small.tid)["devices"]
                               if x["name"] == "=1+1")


# ───────────────────────── TC18 ─────────────────────────
@pytest.mark.parametrize("text", ["0,95", "0.95", " 0,95 ", 0.95])
def test_tc18_comma_and_dot_same(tmp_path, text):
    project = _project(tmp_path)
    rows = {r.folder: r for r in device_table.load(project)}
    out = device_table.validate(rows, [{"id": "A", "cos_phi": text}, {"id": "B"}, {"id": "C"}], [])
    assert out[0]["cos_phi"] == 0.95


def test_tc18_untouched_garbage_is_accepted_and_kept(client):
    files = _unzip(ks.organized_zip_bytes())
    files[XL] = _edit_xlsx(files[XL], {MBA: {"i_max": "abc", "cos_phi": 95, "type": "loại lạ"}})
    run = Run(client, _zip(files), reports="")
    try:
        data = _devices(client, run.tid)
        new = [{**x, "p": 7} if x["name"] == MBA else x for x in data["devices"]]
        r = _rebuild(client, run.tid, new)
        assert r.status_code == 200, r.get_json()
        after = _fetch(client, run)
        assert after["status"]["update_errors"] == [], after["status"]
        xlsx = _unzip(after["blobs"]["project"])[f"KEW_{run.project_name}/{ks.EXCEL_NAME}"]
        row = next(r for r in _rows(xlsx) if r["name"] == MBA)
        assert (row["i_max"], row["cos_phi"], row["type"], row["p"]) == ("abc", 95, "loại lạ", 7)
    finally:
        run.close()


# ───────────────────────── TC19 ─────────────────────────
def _fail_zip(*a, **k):
    raise OSError(f"đĩa đầy {a[1]}")


def _die(*a, **k):
    raise SystemExit


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
@pytest.mark.parametrize("target,attr,fake", [
    (ofz, "zip_directory", _fail_zip),
    (device_table, "apply", _fail_zip),
    (ofz, "zip_directory", _die),
], ids=["zip", "ghi_excel", "chet_bat_thuong"])
def test_tc19_failed_update_keeps_old_result(client, small, monkeypatch, target, attr, fake):
    data = _devices(client, small.tid)
    new = [{**x, "name": x["name"] + " mới"} for x in data["devices"]]
    with monkeypatch.context() as m:
        m.setattr(target, attr, fake)
        assert _rebuild(client, small.tid, new).status_code == 200
        st = _wait(client, small.tid)
    assert st["status"] == "completed" and st["revision"] == 0
    assert len(st["update_errors"]) == 1
    text = json.dumps(st, ensure_ascii=False)
    assert str(_work(small)) not in text and "kew1_" not in text
    for key, blob in small.blobs.items():
        assert client.get(f"/api/kew/task-file/{small.tid}/{key}").data == blob
    assert not (_work(small) / "v1").exists()
    assert _devices(client, small.tid) == data
    # sửa tiếp được, lỗi cũ được xóa
    assert _rebuild(client, small.tid, new, revision=0).status_code == 200
    st = _wait(client, small.tid)
    assert st["update_errors"] == [] and st["revision"] == 1


def test_tc19_concurrent_and_stale(client, small, monkeypatch):
    data = _devices(client, small.tid)
    gate = threading.Event()
    real = pipeline.rebuild

    def slow(*a, **k):
        assert gate.wait(30)
        return real(*a, **k)

    monkeypatch.setattr(pipeline, "rebuild", slow)
    codes: list = []

    def go():
        r = _rebuild(_make_client(), small.tid, data["devices"], revision=0)
        codes.append((r.status_code, r.get_json().get("code")))

    threads = [threading.Thread(target=go) for _ in range(2)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        assert sorted(codes, key=str) == [(200, None), (409, "busy")], codes
        assert client.get(f"/api/kew/task-file/{small.tid}/project").status_code == 400
        assert client.get(f"/api/kew/devices/{small.tid}").status_code == 409
    finally:
        gate.set()
    assert _wait(client, small.tid)["revision"] == 1
    r = _rebuild(client, small.tid, data["devices"], revision=0)
    assert r.status_code == 409 and r.get_json()["code"] == "stale"
    assert "cửa sổ khác" in r.get_json()["error"]
    assert client.get(f"/api/kew/task-status/{small.tid}").get_json()["status"] == "completed"
    # lần cập nhật sau dọn bản trước
    assert _rebuild(client, small.tid, data["devices"], revision=1).status_code == 200
    _wait(client, small.tid)
    deadline = time.time() + 10
    while (_work(small) / "v1").exists() and time.time() < deadline:
        time.sleep(0.05)
    assert sorted(p.name for p in _work(small).iterdir()) == ["v2"]


# ───────────────────────── TC20 ─────────────────────────
def test_tc20_ttl_from_last_access(monkeypatch, tmp_path):
    now = time.time()
    hour = 3600
    specs = {
        "moi_vua_dung": {"status": "completed", "finished_at": now - 9 * hour,
                         "last_access": now - 3 * hour, "ttl": 4 * hour},
        "moi_het_han": {"status": "completed", "finished_at": now - 9 * hour,
                        "last_access": now - 4 * hour - 5, "ttl": 4 * hour},
        "cu_31_phut": {"status": "completed", "finished_at": now - 1860},
        "cu_29_phut": {"status": "completed", "finished_at": now - 1740},
        "dang_chay": {"status": "processing", "created_at": now - 9 * hour,
                      "last_access": now - 9 * hour, "ttl": 4 * hour},
    }
    tasks = {}
    for tid, spec in specs.items():
        (tmp_path / tid).mkdir()
        tasks[tid] = {**spec, "work_dir": str(tmp_path / tid), "result_path": None}
    monkeypatch.setattr(kew_api, "kew_tasks", tasks)
    kew_api._cleanup_old_tasks()
    assert set(tasks) == {"moi_vua_dung", "cu_29_phut", "dang_chay"}
    assert {p.name for p in tmp_path.iterdir()} == set(tasks)


def test_tc20_new_task_ttl_and_access_extends(client, small):
    task = kew_api.kew_tasks[small.tid]
    assert task["ttl"] == 4 * 3600
    for url in ("task-status/{}", "devices/{}", "task-file/{}/project"):
        task["last_access"] = 0
        client.get("/api/kew/" + url.format(small.tid)).close()
        assert task["last_access"] > time.time() - 60, url
    task["last_access"] = 0
    _rebuild(client, small.tid, [], revision=0)
    assert task["last_access"] > time.time() - 60


# ───────────────────────── TC22 ─────────────────────────
def _rar4_name(name: str) -> bytes:
    """Trường tên khi có cờ LHD_UNICODE: tên ASCII dự phòng, \\0, tên đã mã hóa.

    Phần mã hóa: HighByte = 0, rồi mỗi 4 đơn vị UTF-16 có một byte cờ 0xAA
    (kiểu 2 = đủ hai byte thấp, cao) đứng trước.
    """
    wide = name.encode("utf-16-le")
    encoded = b"".join(b"\xaa" + wide[i:i + 8] for i in range(0, len(wide), 8))
    return name.encode("ascii", "replace") + b"\0\0" + encoded


def _rar(files: dict[str, bytes]) -> bytes:
    """RAR4 không nén, tên Unicode đúng định dạng WinRAR (chạy được cả trên Windows)."""
    def block(kind: int, flags: int, body: bytes, data: bytes = b"") -> bytes:
        head = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
        return struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head + data

    out = bytearray(b"Rar!\x1a\x07\x00")
    out += block(0x73, 0, b"\0" * 6)
    for name, data in files.items():
        raw = _rar4_name(name.replace("/", "\\"))
        body = struct.pack("<IIBIIBBHI", len(data), len(data), 2, zlib.crc32(data),
                           0x58210000, 29, 0x30, len(raw), 0x20) + raw
        out += block(0x74, 0x8000 | 0x0200, body, data)
    out += block(0x7B, 0x4000, b"")
    return bytes(out)


@needs_unrar
@pytest.mark.parametrize("name", ["du-an.rar", "du-an_tron_bo (2).RAR", "du-an.zip"])
def test_tc22_process_rar(client, monkeypatch, name):
    monkeypatch.setattr(ocr_kew, "read_device_ocr", _boom)
    files = _unzip(ks.organized_zip_bytes())
    run = Run(client, _rar(files), name=name, reports="table6")
    try:
        assert run.status["status"] == "completed", run.status
        assert run.kind == "arranged" and run.project_name == "du-an"
        assert run.files["project"]["filename"] == "du-an_processed.zip"
        source = {n.split("/", 1)[1]: b for n, b in files.items()}
        got = run.project()
        assert set(got) - set(source) == {f"{K2}/a.png"}  # chỉ thêm ảnh còn thiếu
        assert {n: got[n] for n in source} == source
    finally:
        run.close()


@pytest.fixture(scope="module")
def two_forms():
    files = _unzip(ks.organized_zip_bytes())
    return _zip(files), _rar(files)


@needs_unrar
@pytest.mark.parametrize("endpoint,out", [
    ("generate-word-report", "docx"), ("generate-chapter4", "docx"),
    ("generate-chapter5", "docx"), ("generate-table6", "docx"),
    ("generate-excel-mba", "xlsm"),
])
def test_tc22_old_endpoints_accept_rar(client, two_forms, endpoint, out):
    zipped, rarred = two_forms
    a = _post(client, endpoint, zipped, name="d.zip")
    b = _post(client, endpoint, rarred, name="d.rar")
    assert a.status_code == b.status_code == 200, b.get_data(as_text=True)[:300]
    read = _docx_content if out == "docx" else _xlsm_cells
    assert read(a.data) == read(b.data)


@needs_unrar
def test_tc22_organize_field_zip_accepts_rar(client, monkeypatch):
    files = _unzip(ks.organized_zip_bytes())
    seen = {}

    def fake(zip_bytes, original_filename, **k):
        seen.update(names=sorted(_unzip(zip_bytes)), stem=original_filename)
        return None, [], ["dừng ở đây"]

    monkeypatch.setattr(ofz, "process_field_zip_bytes", fake)
    r = _post(client, "organize-field-zip", _rar(files), name="Hồ sơ.rar")
    assert r.status_code == 200
    tid = r.get_json()["task_id"]
    _wait(client, tid)
    shutil.rmtree(kew_api.kew_tasks.pop(tid)["work_dir"], ignore_errors=True)
    assert seen == {"names": sorted(files), "stem": "Hồ sơ"}


@needs_unrar
def test_tc22_password_rar_rejected(client):
    data = (Path(__file__).parent / "data" / "rar" / "mat_khau.rar").read_bytes()
    message = "File RAR có mật khẩu, hãy nén lại không đặt mật khẩu."
    r = _post(client, "generate-chapter5", data, name="a.rar")
    assert r.status_code == 400 and r.get_json()["error"] == message
    run = Run(client, data, name="a.rar")
    try:
        assert run.status["status"] == "failed" and run.status["errors"] == [message]
    finally:
        run.close()


# ───────────────────── Hồi quy vòng 2 (đánh giá vòng 1) ─────────────────────
def _with_formulas(xlsx: bytes, tmp_path: Path, cells: dict[str, tuple[str, object]]) -> bytes:
    """Đặt công thức kèm giá trị Excel đã tính sẵn: ``{ô: (công thức, giá trị)}``."""
    wb = openpyxl.load_workbook(io.BytesIO(xlsx))
    for ref, (formula, _) in cells.items():
        wb.active[ref] = formula
    path = tmp_path / "cong_thuc.xlsx"
    wb.save(path)
    with zipfile.ZipFile(path) as z:
        parts = {i.filename: z.read(i) for i in z.infolist()}
    xml = parts["xl/worksheets/sheet1.xml"].decode("utf-8")
    for ref, (_, value) in cells.items():
        start = xml.index(f'<c r="{ref}"')
        end = xml.index("</c>", start)
        cell = xml[start:end].replace("<v></v>", "").replace("<v />", "").replace("<v/>", "")
        if isinstance(value, str):
            cell = cell.replace(f'<c r="{ref}"', f'<c r="{ref}" t="str"', 1)
        xml = xml[:start] + cell + f"<v>{value}</v>" + xml[end:]
    parts["xl/worksheets/sheet1.xml"] = xml.encode("utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)
    return buf.getvalue()


def _col(xlsx: bytes, field: str) -> str:
    ws = openpyxl.load_workbook(io.BytesIO(xlsx)).active
    return next(c.column_letter for c in ws[1] if c.value == field)


def _metadata(tmp_path: Path, xlsx: bytes) -> dict[str, dict]:
    """Số liệu theo đúng cách báo cáo đọc, khóa theo tên thiết bị."""
    from modules.report import gen_word

    path = tmp_path / "doc_lai.xlsx"
    path.write_bytes(xlsx)
    return {e["name"]: e for e in gen_word.read_device_metadata_from_excel(path).values()}


def _formula_cells(xlsx: bytes, rows: dict[int, tuple], fields: tuple) -> dict:
    """``rows``: {dòng: (giá trị theo ``fields``)} thành công thức có giá trị sẵn."""
    out = {}
    for r, values in rows.items():
        for field, value in zip(fields, values):
            ref = f"{_col(xlsx, field)}{r}"
            if field == "stt":
                formula = "=1" if r == 2 else f"={_col(xlsx, 'stt')}{r - 1}+1"
            elif isinstance(value, str):
                formula = f'="{value}"'
            else:
                formula = f"={value}+0"
            out[ref] = (formula, value)
    return out


def test_r2_formulas_survive_filling_missing_values(client, monkeypatch, tmp_path):
    monkeypatch.setattr(ocr_kew, "read_device_ocr", lambda **k: (dict(FAKE), []))
    files = _unzip(ks.organized_zip_bytes())
    base = _edit_xlsx(files[XL], {VFD: {"current_char": None}})
    # dòng Excel: 2 = K2, 3 = VFD, 4 = MBA
    files[XL] = _with_formulas(base, tmp_path, _formula_cells(
        base, {2: (1, K2, 55, 38.4, 72), 3: (2, VFD, 75, 45.2, 80), 4: (3, MBA, 1600, 450, 830)},
        ("stt", "name", "pdm", "p", "i_max")))
    files.update({f"KEW_Synth/Thiết bị mới/{n.rsplit('/', 1)[1]}": b
                  for n, b in list(files.items()) if n.startswith(f"KEW_Synth/{K2}/")})
    expected = {K2: (1, 55, 38.4, 72), VFD: (2, 75, 45.2, 80), MBA: (3, 1600, 450, 830)}
    run = Run(client, _zip(files), reports="table6")
    try:
        assert run.status["status"] == "completed", run.status
        excel = run.project()[ks.EXCEL_NAME]
        ws = openpyxl.load_workbook(io.BytesIO(excel), data_only=True).active
        hdr = [c.value for c in ws[1]]
        rows = {r[hdr.index("name")]: dict(zip(hdr, r))
                for r in ws.iter_rows(min_row=2, values_only=True)}
        table = _by_name(_devices(client, run.tid))
        meta = _metadata(tmp_path, excel)
        assert set(rows) == set(table) == set(meta) == {*expected, "Thiết bị mới"}
        for name, (stt, pdm, p, i_max) in expected.items():
            assert [rows[name][k] for k in ("stt", "pdm", "p", "i_max")] == [stt, pdm, p, i_max]
            assert (table[name]["pdm"], table[name]["p"], table[name]["i_max"]) == (pdm, p, i_max)
            assert meta[name]["excel_params"]["p"] == p, meta[name]
        assert rows["Thiết bị mới"]["stt"] == 4
        assert rows[VFD]["current_char"]
        _, tables, _ = _docx_content(run.blobs["table6"])
        row = next(r for t in tables for r in t if MBA in r)
        assert "450" in row, row
    finally:
        run.close()


@pytest.mark.parametrize("order", ["giu_thu_tu", "doi_thu_tu"])
@pytest.mark.parametrize("dup_name", [VFD, f"S0002 {VFD}"], ids=["cung_ten", "cung_khoa"])
def test_r2_duplicate_rows_for_one_folder(client, tmp_path, order, dup_name):
    files = _unzip(ks.organized_zip_bytes())
    wb = openpyxl.load_workbook(io.BytesIO(files[XL]))
    ws = wb.active
    hdr = [c.value for c in ws[1]]
    extra = dict(zip(hdr, [c.value for c in ws[3]]))  # dòng VFD
    extra.update(stt=4, name=dup_name, p=77.7)
    ws.append([extra[h] for h in hdr])
    buf = io.BytesIO()
    wb.save(buf)
    files[XL] = buf.getvalue()
    run = Run(client, _zip(files), reports="table6")
    try:
        assert run.status["status"] == "completed", run.status
        assert any("trùng tên" in w for w in run.status["warnings"]), run.status["warnings"]
        data = _devices(client, run.tid)
        assert len(data["devices"]) == 3
        shown = _by_name(data)[VFD]
        assert shown["p"] == 77.7  # dòng cuối
        assert _metadata(tmp_path, run.project()[ks.EXCEL_NAME])[VFD]["excel_params"]["p"] == 77.7

        new = [{**d, "p": 99} if d["name"] == VFD else d for d in data["devices"]]
        if order == "doi_thu_tu":
            new.reverse()
        r = _rebuild(client, run.tid, new)
        assert r.status_code == 200, r.get_json()
        after = _fetch(client, run)
        assert after["status"]["update_errors"] == [], after["status"]
        excel = next(b for n, b in _unzip(after["blobs"]["project"]).items()
                     if n.endswith(".xlsx"))
        table = _devices(client, run.tid)["devices"]
        assert [d["name"] for d in table] == [d["name"] for d in new]
        assert _by_name({"devices": table})[VFD]["p"] == 99
        assert _metadata(tmp_path, excel)[VFD]["excel_params"]["p"] == 99
        kept = [x for x in _rows(excel) if x["name"] in (VFD, dup_name)]
        assert sorted(x["p"] for x in kept) == [45.2, 99], kept  # dòng thừa còn nguyên
        old = next(x for x in kept if x["p"] == 45.2)
        assert (old["pdm"], old["type"], old["file"]) == (75, "vfd", "S0002")
        _, tables, _ = _docx_content(after["blobs"]["table6"])
        # Bảng 6.3 liệt kê mọi dòng Excel (kể cả dòng thừa): chỉ đòi có dòng mang số vừa sửa
        mine = [x for t in tables for x in t if VFD in x]
        assert any("99" in x for x in mine), mine
    finally:
        run.close()


def test_r2_unknown_type_in_nfd_is_not_an_error(client):
    nfd = unicodedata.normalize("NFD", "loại lạ")
    assert nfd != "loại lạ"
    files = _unzip(ks.organized_zip_bytes())
    files[XL] = _edit_xlsx(files[XL], {MBA: {"type": nfd}})
    run = Run(client, _zip(files), reports="")
    try:
        data = _devices(client, run.tid)
        assert _by_name(data)[MBA]["type"] == "loại lạ"
        for sent in (_by_name(data)[MBA]["type"], nfd):
            now = _devices(client, run.tid)
            new = [{**d, "type": sent} if d["name"] == MBA else {**d, "pdm": 91}
                   for d in now["devices"]]
            r = _rebuild(client, run.tid, new)
            assert r.status_code == 200, r.get_json()
            assert _fetch(client, run)["status"]["update_errors"] == []
            assert _by_name(_devices(client, run.tid))[MBA]["type"] == "loại lạ"
    finally:
        run.close()


@pytest.mark.parametrize("typed", ["S1 S2 Bơm", "S0001 S0002 S0003 Bơm"])
def test_r2_repeated_s_prefix_in_name(client, small, tmp_path, typed):
    data = _devices(client, small.tid)
    new = [{**d, "name": typed} if d["name"] == MBA else d for d in data["devices"]]
    r = _rebuild(client, small.tid, new)
    assert r.status_code == 200, r.get_json()
    after = _fetch(client, small)
    assert after["status"]["update_errors"] == [], after["status"]
    project = {n.split("/", 1)[1]: b for n, b in _unzip(after["blobs"]["project"]).items()}
    assert "Bơm" in _by_name(_devices(client, small.tid))
    assert "Bơm/INPS0001.KEW" in project
    assert _metadata(tmp_path, project[ks.EXCEL_NAME])["Bơm"]["excel_params"]["p"] == 450


@needs_ocr
def test_r2_raw_zip_keeps_formula_values(client, monkeypatch, tmp_path):
    seen = []

    def fake_ocr(*, bmp_indices, bmp_map):
        seen.append(bmp_indices[0])
        values = dict(FAKE)
        if bmp_indices[0] == 100:  # MBA: ảnh không đọc được P (ZIP thô ghi đè số OCR đọc được)
            values["p"] = None
        return values, []

    monkeypatch.setattr(ocr_kew, "read_device_ocr", fake_ocr)
    files = _unzip(ks.field_zip_bytes())
    # Excel hiện trường có sẵn cột số liệu: chỉ MBA đã điền P (bằng công thức)
    wb = openpyxl.load_workbook(io.BytesIO(
        ks.excel_bytes(with_ocr=True, with_current_char=False)))
    hdr = [c.value for c in wb.active[1]]
    for row in wb.active.iter_rows(min_row=2):
        for k in NINE:
            row[hdr.index(k)].value = None
    buf = io.BytesIO()
    wb.save(buf)
    base = buf.getvalue()
    cells = _formula_cells(
        base, {2: (1, K2, 55), 3: (2, VFD, 75), 4: (3, MBA, 1600)}, ("stt", "name", "pdm"))
    cells[f"{_col(base, 'p')}4"] = ("=400+50", 450)  # số tự tính, OCR không đọc được thì giữ
    files[ks.EXCEL_NAME] = _with_formulas(base, tmp_path, cells)
    run = Run(client, _zip(files), name="field.zip", reports="table6")
    try:
        assert run.status["status"] == "completed", run.status
        assert run.kind == "raw" and seen
        excel = run.project()[ks.EXCEL_NAME]
        ws = openpyxl.load_workbook(io.BytesIO(excel), data_only=True).active
        hdr = [c.value for c in ws[1]]
        rows = {r[hdr.index("name")]: dict(zip(hdr, r))
                for r in ws.iter_rows(min_row=2, values_only=True)}
        assert {n: (r["stt"], r["pdm"]) for n, r in rows.items()} == {
            K2: (1, 55), VFD: (2, 75), MBA: (3, 1600)}
        assert rows[MBA]["p"] == 450 and rows[VFD]["p"] == 11.1111
        assert all(r["current_char"] for r in rows.values())
        table = _by_name(_devices(client, run.tid))
        meta = _metadata(tmp_path, excel)
        assert set(table) == set(meta) == {K2, VFD, MBA}
        assert (table[MBA]["pdm"], table[MBA]["p"]) == (1600, 450)
        assert meta[MBA]["excel_params"]["p"] == 450
    finally:
        run.close()


# ───────────────────── Hồi quy vòng 3 ─────────────────────
def _rows_first(xlsx: bytes) -> list[dict]:
    """Như ``_rows`` nhưng đọc sheet đầu (sheet đang chọn có thể là biểu đồ)."""
    ws = openpyxl.load_workbook(io.BytesIO(xlsx)).worksheets[0]
    hdr = [c.value for c in ws[1]]
    return [dict(zip(hdr, [c.value for c in r])) for r in ws.iter_rows(min_row=2)]


def _save_bytes(wb) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_r3_active_chartsheet_load_and_edit(client, monkeypatch):
    monkeypatch.setattr(ocr_kew, "read_device_ocr", lambda **k: (dict(FAKE), []))
    files = _unzip(ks.organized_zip_bytes())
    base = _edit_xlsx(files[XL], {VFD: {"current_char": None}})
    wb = openpyxl.load_workbook(io.BytesIO(base))
    chart = BarChart()
    chart.add_data(Reference(wb.worksheets[0], min_col=1, min_row=1, max_row=4),
                   titles_from_data=True)
    sheet = wb.create_chartsheet("Biểu đồ")
    sheet.add_chart(chart)
    wb.active = wb.sheetnames.index("Biểu đồ")
    files[XL] = _save_bytes(wb)
    old = {r["name"]: r for r in _rows_first(base)}

    run = Run(client, _zip(files), reports="table6")
    try:
        assert run.status["status"] == "completed", run.status
        excel = run.project()[ks.EXCEL_NAME]
        rows = {r["name"]: r for r in _rows_first(excel)}
        assert rows[VFD]["current_char"]
        for name in (K2, VFD, MBA):
            assert [rows[name][k] for k in ("stt", "pdm", "p", "i_max")] == [
                old[name][k] for k in ("stt", "pdm", "p", "i_max")]
        assert "Biểu đồ" in openpyxl.load_workbook(io.BytesIO(excel)).sheetnames

        data = _devices(client, run.tid)
        new = [{**d, "p": 99} if d["name"] == VFD else d for d in data["devices"]]
        r = _rebuild(client, run.tid, new)
        assert r.status_code == 200, r.get_json()
        after = _fetch(client, run)
        assert after["status"]["status"] == "completed", after["status"]
        assert after["status"]["update_errors"] == [], after["status"]
        excel = next(b for n, b in _unzip(after["blobs"]["project"]).items()
                     if n.endswith(".xlsx"))
        rows = {r["name"]: r for r in _rows_first(excel)}
        assert rows[VFD]["p"] == 99 and rows[MBA]["p"] == old[MBA]["p"]
        assert _by_name(_devices(client, run.tid))[VFD]["p"] == 99
        _, tables, _ = _docx_content(after["blobs"]["table6"])
        assert any("99" in x for t in tables for x in t if VFD in x)
    finally:
        run.close()


def test_r3_duplicate_warning_follows_current_table(client):
    files = _unzip(ks.organized_zip_bytes())
    wb = openpyxl.load_workbook(io.BytesIO(files[XL]))
    ws = wb.active
    hdr = [c.value for c in ws[1]]
    extra = dict(zip(hdr, [c.value for c in ws[3]]))  # dòng VFD
    extra.update(stt=4, p=77.7)
    ws.append([extra[h] for h in hdr])
    files[XL] = _save_bytes(wb)

    run = Run(client, _zip(files), reports="")
    try:
        assert run.status["status"] == "completed", run.status
        assert any("trùng tên" in w for w in run.status["warnings"]), run.status["warnings"]

        def _update(change) -> tuple[dict, bytes]:
            data = _devices(client, run.tid)
            r = _rebuild(client, run.tid, [change(d) for d in data["devices"]])
            assert r.status_code == 200, r.get_json()
            after = _fetch(client, run)
            assert after["status"]["update_errors"] == [], after["status"]
            excel = next(b for n, b in _unzip(after["blobs"]["project"]).items()
                         if n.endswith(".xlsx"))
            return after["status"], excel

        # Chỉ sửa số: dòng thừa vẫn trùng tên nên cảnh báo vẫn còn, không nhân đôi
        status, _ = _update(lambda d: {**d, "p": 99} if d["name"] == VFD else d)
        assert sum("trùng tên" in w for w in status["warnings"]) == 1, status["warnings"]

        renamed = "Quạt hút mới"
        for change in (lambda d: {**d, "name": renamed} if d["name"] == VFD else d,
                       lambda d: {**d, "pdm": 91} if d["name"] == renamed else d):
            status, excel = _update(change)
            assert not any("trùng tên" in w for w in status["warnings"]), status["warnings"]
            rows = _rows(excel)
            assert [x["p"] for x in rows if x["name"] == VFD] == [45.2], rows  # dòng thừa
            assert [x["p"] for x in rows if x["name"] == renamed] == [99], rows
    finally:
        run.close()


def test_r3_uncached_formula_kept_and_next_stt_not_misread(client, monkeypatch):
    monkeypatch.setattr(ocr_kew, "read_device_ocr", lambda **k: (dict(FAKE), []))
    files = _unzip(ks.organized_zip_bytes())
    base = _edit_xlsx(files[XL], {VFD: {"current_char": None}})
    # dòng Excel: 2 = K2, 3 = VFD, 4 = MBA; openpyxl không lưu kết quả công thức
    wb = openpyxl.load_workbook(io.BytesIO(base))
    stt, p = _col(base, "stt"), _col(base, "p")
    formulas = {f"{stt}4": f"={stt}3+1", f"{p}4": "=400+50"}
    for ref, formula in formulas.items():
        wb.active[ref] = formula
    files[XL] = _save_bytes(wb)
    files.update({f"KEW_Synth/Thiết bị mới/{n.rsplit('/', 1)[1]}": b
                  for n, b in list(files.items()) if n.startswith(f"KEW_Synth/{K2}/")})

    run = Run(client, _zip(files), reports="")
    try:
        assert run.status["status"] == "completed", run.status
        excel = run.project()[ks.EXCEL_NAME]
        ws = openpyxl.load_workbook(io.BytesIO(excel)).active
        assert {ref: ws[ref].value for ref in formulas} == formulas
        rows = {r["name"]: r for r in _rows(excel)}
        assert rows[VFD]["current_char"]
        # «=A3+1» không được đọc thành 31
        assert rows["Thiết bị mới"]["stt"] in (3, 4), rows["Thiết bị mới"]
    finally:
        run.close()
