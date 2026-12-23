"""Test đầu cuối luồng KEW với bộ ZIP hiện trường tổng hợp (tests/kew_synth.py)."""
from __future__ import annotations

import hashlib
import io
import shutil
import time
import urllib.parse
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("openpyxl")
pytest.importorskip("docx")
pytest.importorskip("docxtpl")
pytest.importorskip("PIL")

import openpyxl
from docx import Document
from docx.oxml.ns import qn
from flask import Flask

from modules.kew import kew_api
from modules.kew import organize_field_zip as ofz
from modules.kew.analyse_kew import analyse_inps, parse_inps
from modules.kew.kew_api import kew_bp
from modules.report import gen_excel_mba, gen_word

from tests import kew_synth as ks

EXCEL_WARN = "Đã dùng metadata Excel: hien_truong.xlsx."
CT_MSG = ("«Biến tần bơm nước B1»: Phát hiện đấu ngược dây CT (Tổng (P < 0)). "
          "Hệ thống đã tự động đảo chiều dữ liệu P và PF.")
MBA, VFD, K2 = "MBA T1", "Biến tần bơm nước B1", "Máy nén khí K2"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_SD_SHA1 = {hashlib.sha1(p.read_bytes()).hexdigest() for p in ks.SD_BMPS}


def _is_stt_warn(w: str) -> bool:
    return "không có cột 'stt'" in w and "'name'" in w and "thứ tự dòng" in w


# ───────────────────────── helpers ─────────────────────────
def _post(client, ep, zip_bytes, name="synth.zip"):
    return client.post(
        f"/api/kew/{ep}",
        data={"zip": (io.BytesIO(zip_bytes), name)},
        content_type="multipart/form-data",
    )


def _body_text(doc) -> str:
    return "".join(doc.element.body.itertext())


def _pos(doc, name: str) -> int:
    return _body_text(doc).casefold().find(name.casefold())


def _table_cells(doc) -> set[str]:
    return {c.text for t in doc.tables for r in t.rows for c in r.cells}


def _row_with(doc, text: str) -> list[str]:
    for t in doc.tables:
        for r in t.rows:
            cells = [c.text for c in r.cells]
            if text in cells:
                return cells
    return []


def _bmp_refs(doc) -> int:
    n = 0
    for b in doc.element.body.iter(qn("a:blip")):
        rid = b.get(qn("r:embed"))
        part = doc.part.related_parts.get(rid)
        if part is not None and hashlib.sha1(part.blob).hexdigest() in _SD_SHA1:
            n += 1
    return n


def _hdr_warnings(resp, key: str) -> str:
    return urllib.parse.unquote(resp.headers.get(key, ""))


def _wait_task(client, tid, timeout=30):
    end = time.time() + timeout
    data = {}
    while time.time() < end:
        data = client.get(f"/api/kew/task-status/{tid}").get_json()
        if data["status"] in ("completed", "failed"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"task {tid} quá hạn: {data}")


def _cleanup_task(tid):
    t = kew_api.kew_tasks.pop(tid, None)
    if t:
        shutil.rmtree(t.get("work_dir") or "", ignore_errors=True)
        rp = t.get("result_path")
        if rp:
            try:
                Path(rp).unlink()
            except OSError:
                pass


def _docx(resp) -> Document:
    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    return Document(io.BytesIO(resp.data))


def _build_word(tmp_path_factory, name, **kw):
    out = tmp_path_factory.mktemp(name) / "out.docx"
    _, warns = gen_word.build_word_report_from_zip(ks.organized_zip_bytes(**kw), out)
    return Document(str(out)), warns


# ───────────────────────── fixtures ─────────────────────────
@pytest.fixture()
def client():
    app = Flask(__name__)
    app.register_blueprint(kew_bp, url_prefix="/api/kew")
    return app.test_client()


@pytest.fixture(scope="module")
def mclient():
    app = Flask(__name__)
    app.register_blueprint(kew_bp, url_prefix="/api/kew")
    return app.test_client()


@pytest.fixture(scope="module")
def org_zip():
    return ks.organized_zip_bytes()


@pytest.fixture(scope="module")
def full_stt(tmp_path_factory):
    return _build_word(tmp_path_factory, "full_stt")


@pytest.fixture(scope="module")
def full_nostt(tmp_path_factory):
    return _build_word(tmp_path_factory, "full_nostt", with_stt=False)


@pytest.fixture(scope="module")
def ch4_resp(mclient, org_zip):
    return _post(mclient, "generate-chapter4", org_zip)


@pytest.fixture(scope="module")
def ch5_resp(mclient, org_zip):
    return _post(mclient, "generate-chapter5", org_zip)


@pytest.fixture(scope="module")
def t6_stt(mclient, org_zip):
    return _post(mclient, "generate-table6", org_zip)


@pytest.fixture(scope="module")
def t6_nostt(mclient):
    return _post(mclient, "generate-table6", ks.organized_zip_bytes(with_stt=False))


@pytest.fixture(scope="module")
def mba_resp(mclient, org_zip):
    return _post(mclient, "generate-excel-mba", org_zip)


# ───────────────────────── TC1 ─────────────────────────
def test_tc1_kew_generator_roundtrip(tmp_path):
    chans = ks.mba_channels()
    p = tmp_path / "INPS0001.KEW"
    p.write_bytes(ks.inps_kew_bytes(chans))
    magic, df = parse_inps(str(p))
    assert magic
    assert len(df) == ks.N_ROWS
    for c in ("AVG_VL1[V]", "AVG_VL1[V]_min", "AVG_VL1[V]_max"):
        assert c in df.columns
    assert not [c for c in df.columns if c.startswith("_blank_")]
    assert not df["DATETIME"].isna().any()
    res = analyse_inps(df)
    for ch in chans:
        exp = ks.expected_stats(ch)
        assert res[ch.name]["avg"] == pytest.approx(exp["avg"], abs=1e-6)
        assert res[ch.name]["recorded_min"] == pytest.approx(exp["min"], abs=1e-6)
        assert res[ch.name]["recorded_max"] == pytest.approx(exp["max"], abs=1e-6)
    assert df.attrs["ct_reversed"] is False

    p2 = tmp_path / "INPS0002.KEW"
    p2.write_bytes(ks.inps_kew_bytes(ks.device_channels(), ct_reversed=True))
    _, df2 = parse_inps(str(p2))
    assert df2.attrs["ct_reversed"] is True
    assert df2.attrs["ct_reversed_details"] == ["Tổng (P < 0)"]


# ───────────────────────── TC2 / TC3 ─────────────────────────
def test_tc2_full_word_with_stt(full_stt):
    doc, warns = full_stt
    assert warns == [EXCEL_WARN, CT_MSG]
    pm, pv, pk = _pos(doc, MBA), _pos(doc, VFD), _pos(doc, K2)
    assert -1 < pm < pv < pk
    assert _bmp_refs(doc) == 4 + 6 + 6


def test_tc2_templates_have_expected_placeholders():
    from docxtpl import DocxTemplate
    base = Path(gen_word.__file__).resolve().parents[2] / "static" / "word-template"
    if not base.is_dir():
        pytest.skip("không thấy thư mục template Word")
    found = {}
    for f in base.glob("*.docx"):
        try:
            found[f.stem.lower()] = DocxTemplate(str(f)).get_undeclared_template_variables()
        except Exception:
            continue
    for stem, imgs in (("device", range(1, 7)), ("device4", range(1, 7))):
        if stem in found:
            assert {f"img{i}" for i in imgs} <= found[stem]
    mba = [v for k, v in found.items() if "mba" in k and "total" not in k]
    if mba:
        assert any({"img1", "img2", "img4", "img6"} <= v for v in mba)


def test_tc3_mba_tables(full_stt):
    doc, _ = full_stt
    cells = _table_cells(doc)
    for v in ("403,0", "397,0", "400,0", "812", "788", "800",
              "0,975", "0,945", "0,960", "465,0", "435,0", "450,0"):
        assert v in cells, v
    row = _row_with(doc, MBA)
    for v in ("1600", "450", "0,960"):
        assert v in row, (v, row)


# ───────────────────────── TC4 ─────────────────────────
def test_tc4_missing_stt_column(full_nostt):
    doc, warns = full_nostt
    assert len(warns) == 3
    assert warns[0] == EXCEL_WARN
    assert _is_stt_warn(warns[1])
    assert warns[2] == CT_MSG
    pm, pk, pv = _pos(doc, MBA), _pos(doc, K2), _pos(doc, VFD)
    assert -1 < pm < pk < pv
    assert _bmp_refs(doc) == 16


# ───────────────────────── TC5 / TC6 ─────────────────────────
def test_tc5_chapter4(ch4_resp):
    assert ch4_resp.mimetype == DOCX_MIME
    doc = _docx(ch4_resp)
    assert _pos(doc, K2) >= 0
    assert _pos(doc, MBA) == -1
    assert _pos(doc, VFD) == -1
    assert _bmp_refs(doc) == 6
    w = _hdr_warnings(ch4_resp, "X-KEW-Word-Warnings")
    assert w == EXCEL_WARN
    assert CT_MSG not in w


def test_tc6_chapter5(ch5_resp):
    doc = _docx(ch5_resp)
    assert _pos(doc, K2) == -1
    pm, pv = _pos(doc, MBA), _pos(doc, VFD)
    assert -1 < pm < pv
    assert _bmp_refs(doc) == 10
    assert "1600" in _row_with(doc, MBA)
    assert _hdr_warnings(ch5_resp, "X-KEW-Word-Warnings") == "; ".join([EXCEL_WARN, CT_MSG])


# ───────────────────────── TC7 / TC8 ─────────────────────────
def _t6_rows(doc):
    return {n: _row_with(doc, n) for n in (VFD, MBA, K2)}


def test_tc7_table6_with_stt(t6_stt):
    doc = _docx(t6_stt)
    assert 0 <= _pos(doc, VFD) < _pos(doc, MBA) < _pos(doc, K2)
    rows = _t6_rows(doc)
    expect = {
        VFD: ("80", "3,2", "0,950", "45", "8,50"),
        MBA: ("830", "4,5", "0,960", "450", "6,50"),
        K2: ("72", "5,1", "0,880", "38", "10,40"),
    }
    for name, vals in expect.items():
        assert rows[name], name
        for v in vals:
            assert v in rows[name], (name, v, rows[name])
        assert rows[name][-1].strip(), name
    assert _hdr_warnings(t6_stt, "X-KEW-Table6-Warnings") == "Đã đọc metadata Excel: hien_truong.xlsx."


def test_tc8_table6_without_stt(t6_nostt):
    doc = _docx(t6_nostt)
    assert 0 <= _pos(doc, K2) < _pos(doc, VFD) < _pos(doc, MBA)
    parts = _hdr_warnings(t6_nostt, "X-KEW-Table6-Warnings").split("; ")
    assert _is_stt_warn(parts[1])


# ───────────────────────── TC9 ─────────────────────────
def _load_xlsm(resp):
    return openpyxl.load_workbook(io.BytesIO(resp.data), keep_vba=True)


def test_tc9_excel_mba(mba_resp):
    assert mba_resp.status_code == 200
    assert mba_resp.mimetype == "application/vnd.ms-excel.sheet.macroEnabled.12"
    wb = _load_xlsm(mba_resp)
    assert MBA in wb.sheetnames
    assert "MBA1" not in wb.sheetnames
    assert VFD not in wb.sheetnames and K2 not in wb.sheetnames
    ws = wb[MBA]
    hdr = [c.value for c in ws[2]][1:1 + len(gen_excel_mba._MBA_COLUMN_MAPPING)]
    assert hdr == list(gen_excel_mba._MBA_COLUMN_MAPPING.values())
    nums = [r[0].value for r in ws.iter_rows(min_row=3, min_col=2, max_col=2)
            if isinstance(r[0].value, (int, float))]
    assert len(nums) == ks.N_ROWS
    assert ws["B3"].value == pytest.approx(792.0)
    assert ws["E3"].value == pytest.approx(440.0)
    for c in ("AE8", "AE14", "AE16", "AE20", "AE23"):
        assert isinstance(ws[c].value, str) and ws[c].value.strip(), c
    assert ws["AE16"].value == gen_word._eval_pf(0.97, 0.95, 0.96)
    if "Tổn thất MBA" in wb.sheetnames:
        t = wb["Tổn thất MBA"]
        assert t["B6"].value == MBA
        assert t["D6"].value == 1600
    tpl = Path(kew_api._MBA_TEMPLATE_PATH)
    if tpl.is_file():
        with zipfile.ZipFile(tpl) as zt, zipfile.ZipFile(io.BytesIO(mba_resp.data)) as zo:
            if "xl/vbaProject.bin" in zt.namelist():
                assert "xl/vbaProject.bin" in zo.namelist()


# ───────────────────────── TC10 ─────────────────────────
def test_tc10_corrupt_kew(client):
    z = ks.organized_zip_bytes(corrupt_kew=MBA)
    r5 = _post(client, "generate-chapter5", z)
    doc = _docx(r5)
    cells = _table_cells(doc)
    assert "—" in cells
    assert "403,0" not in cells
    rx = _post(client, "generate-excel-mba", z)
    assert rx.status_code == 200
    ws = _load_xlsm(rx)[MBA]
    assert ws["B3"].value is None
    assert isinstance(ws["AE8"].value, str) and ws["AE8"].value.strip()


# ───────────────────────── TC11 / TC12 / TC13 ─────────────────────────
def _run_organize(client, zip_bytes, timeout=30):
    r = _post(client, "organize-field-zip", zip_bytes, name="field.zip")
    assert r.status_code == 200, r.get_data(as_text=True)
    tid = r.get_json()["task_id"]
    st = _wait_task(client, tid, timeout)
    return tid, st


def _result_zip(client, tid) -> tuple[bytes, object]:
    r = client.get(f"/api/kew/download-task/{tid}")
    assert r.status_code == 200
    return r.data, r


def _excel_rows(zbytes: bytes, root="KEW_field"):
    with zipfile.ZipFile(io.BytesIO(zbytes)) as z:
        wb = openpyxl.load_workbook(io.BytesIO(z.read(f"{root}/hien_truong.xlsx")))
    ws = wb.active
    hdr = [c.value for c in ws[1]]
    return [dict(zip(hdr, [c.value for c in row])) for row in ws.iter_rows(min_row=2)]


@pytest.fixture(scope="module")
def organized_result(mclient):
    pytest.importorskip("modules.image.image_api")
    tid = None
    mp = pytest.MonkeyPatch()
    mp.setattr(ofz, "run_ocr_and_update_excel", lambda **k: [])
    try:
        tid, st = _run_organize(mclient, ks.field_zip_bytes())
        data, resp = (None, None)
        if st["status"] == "completed":
            data, resp = _result_zip(mclient, tid)
    finally:
        mp.undo()  # hoàn lại ngay để các test khác (OCR thật) không bị ảnh hưởng
    try:
        yield st, data, resp
    finally:
        _cleanup_task(tid)


def test_tc11_organize_field_zip(organized_result):
    st, data, resp = organized_result
    assert st["status"] == "completed", st
    assert st["progress"] == 100
    assert st["warnings"] == []
    assert st["errors"] == []
    assert "X-KEW-Field-Warnings" not in resp.headers
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
    assert "KEW_field/hien_truong.xlsx" in names
    for d in ks.DEVICES:
        pre = f"KEW_field/{d.name}/"
        bmps = {n for n in names if n.startswith(pre) and n.upper().endswith(".BMP")}
        assert bmps == {f"{pre}PS-SD{d.img_start + i:03d}.BMP" for i in range(6)}
        assert f"{pre}INPS{d.s_code[1:]}.KEW" in names
        assert (f"{pre}a.png" in names) == d.with_png
    assert not [n for n in names if n.count("/") == 1 and n.upper().endswith(".BMP")]
    rows = {r["name"]: r for r in _excel_rows(data)}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for d in ks.DEVICES:
            kew = z.read(f"KEW_field/{d.name}/INPS{d.s_code[1:]}.KEW")
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / "x.KEW"
                p.write_bytes(kew)
                _, df = parse_inps(str(p))
            assert rows[d.name]["current_char"] == ofz._estimate_current_char_from_df(df)


def test_tc11_organize_without_stt(client, monkeypatch):
    pytest.importorskip("modules.image.image_api")
    monkeypatch.setattr(ofz, "run_ocr_and_update_excel", lambda **k: [])
    tid, st = _run_organize(client, ks.field_zip_bytes(with_stt=False))
    try:
        assert st["status"] == "completed", st
        assert len(st["warnings"]) == 1
        assert "stt" in st["warnings"][0] and "thứ tự dòng" in st["warnings"][0]
    finally:
        _cleanup_task(tid)


def test_tc12_organize_real_ocr(client):
    pytest.importorskip("modules.image.image_api")
    from modules.image import ocr_kew
    if not hasattr(ocr_kew._core, "scan_digits"):
        pytest.skip("chưa cài plt_imgcore >= 0.3.0 (scan_digits)")
    tid, st = _run_organize(client, ks.field_zip_bytes(), timeout=30)
    try:
        assert st["status"] == "completed", st
        assert st["errors"] == []
        data, _ = _result_zip(client, tid)
        vals, _w = ocr_kew.read_device_ocr(
            list(range(140, 146)), {140 + i: str(ks.SD_BMPS[i]) for i in range(6)})
        rows = _excel_rows(data)
        assert len(rows) == len(ks.DEVICES)
        for row in rows:
            for f in ks.OCR_HDR:
                v = vals[f]
                if v is None:
                    assert row[f] is None, f
                else:
                    assert row[f] == round(v, 4), f
    finally:
        _cleanup_task(tid)


def test_tc13_chain_organize_to_reports(client, organized_result):
    st, data, _ = organized_result
    assert st["status"] == "completed", st
    doc5 = _docx(_post(client, "generate-chapter5", data))
    assert -1 < _pos(doc5, MBA) < _pos(doc5, VFD)
    assert _pos(doc5, K2) == -1
    doc4 = _docx(_post(client, "generate-chapter4", data))
    assert _pos(doc4, K2) >= 0
    assert _pos(doc4, MBA) == -1 and _pos(doc4, VFD) == -1


# ───────────────────────── TC14 ─────────────────────────
@pytest.mark.parametrize("ep", ["generate-chapter5", "generate-chapter4",
                                "generate-table6", "generate-excel-mba"])
def test_tc14a_missing_name_column(client, ep):
    r = _post(client, ep, ks.organized_zip_bytes(drop=("name",)))
    assert r.status_code == 400
    assert "name" in r.get_json()["error"]


@pytest.mark.parametrize("ep", ["generate-chapter4", "generate-chapter5",
                                "generate-table6", "organize-field-zip",
                                "generate-excel-mba"])
def test_tc14b_reject_non_zip_name(client, ep):
    r = _post(client, ep, b"whatever", name="x.txt")
    assert r.status_code == 400
    assert r.get_json()["error"] == "Chỉ chấp nhận file .zip hoặc .rar."


def test_tc14c_bad_zip(tmp_path):
    with pytest.raises(ValueError) as ei:
        gen_word.build_word_report_from_zip(b"not a zip", tmp_path / "o.docx")
    assert "ZIP không hợp lệ" in str(ei.value)
