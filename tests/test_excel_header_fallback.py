"""Nghiệm thu Lỗi 1: header STT Excel hiện trường sai (TC1..TC8)."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")
pd = pytest.importorskip("pandas")

from app import app
from modules.kew import organize_field_zip as ofz
from modules.report import gen_word as gw

BAD_HDR = ["chắc", "name", "file", "img", "imgend", "type", "pdm"]
GOOD_HDR = ["stt", "name", "file", "img", "imgend", "type", "pdm"]
ROWS = [
    ["MBA T1", "S0001", 1, 5, "MBA", 1600],
    ["Máy nén", "S0002", 6, 9, "device", None],
    ["Bơm", "S0003", 10, 12, "4", None],
]


def _xlsx(path: Path, header, rows, first_col=None) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(header)
    for i, r in enumerate(rows):
        ws.append(([first_col[i]] if first_col else [i + 1]) + list(r))
    wb.save(path)
    return path


def _xlsx_raw(path: Path, header, rows) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def _meta_by_name(meta):
    return {v["name"]: v for v in meta.values()}


# ---------------- TC1, TC2 ----------------
def test_tc1_bad_stt_header_infers_row_order(tmp_path):
    p = _xlsx(tmp_path / "a.xlsx", BAD_HDR, ROWS, first_col=[1, 2, 3])
    meta = _meta_by_name(gw.read_device_metadata_from_excel(p))
    assert len(meta) == 3
    assert [meta[n]["kind"] for n in ("MBA T1", "Máy nén", "Bơm")] == ["mba", "device", "device4"]
    assert [meta[n]["stt"] for n in ("MBA T1", "Máy nén", "Bơm")] == [1, 2, 3]
    assert float(meta["MBA T1"]["excel_params"]["pdm"]) == 1600


def test_tc1_stt_is_row_position_not_cell_value(tmp_path):
    # ô cột "chắc" là 9,8,7 nhưng STT phải theo thứ tự dòng
    p = _xlsx(tmp_path / "a.xlsx", BAD_HDR, ROWS, first_col=[9, 8, 7])
    meta = _meta_by_name(gw.read_device_metadata_from_excel(p))
    assert [meta[n]["stt"] for n in ("MBA T1", "Máy nén", "Bơm")] == [1, 2, 3]


def test_tc2_warning_for_missing_stt(tmp_path):
    p = _xlsx(tmp_path / "a.xlsx", BAD_HDR, ROWS, first_col=[1, 2, 3])
    w: list[str] = []
    gw.read_device_metadata_from_excel(p, warnings=w)
    assert len(w) == 1
    assert "stt" in w[0] and "thứ tự dòng" in w[0]


# ---------------- TC3 (bắt buộc fail) ----------------
def test_tc3_missing_type_raises(tmp_path):
    hdr = ["stt", "name", "file", "img", "imgend", "pdm"]
    rows = [[1, "MBA T1", "S0001", 1, 5, 1600]]
    p = _xlsx_raw(tmp_path / "a.xlsx", hdr, rows)
    with pytest.raises(ValueError) as ei:
        gw.read_device_metadata_from_excel(p)
    assert isinstance(ei.value, gw.FieldExcelColumnError)
    assert "type" in str(ei.value)


def test_tc3_missing_name_raises(tmp_path):
    hdr = ["stt", "file", "img", "imgend", "type", "pdm"]
    rows = [[1, "S0001", 1, 5, "MBA", 1600]]
    p = _xlsx_raw(tmp_path / "a.xlsx", hdr, rows)
    with pytest.raises(gw.FieldExcelColumnError) as ei:
        gw.read_device_metadata_from_excel(p)
    assert "name" in str(ei.value)


# ---------------- TC4 ----------------
def test_tc4_good_header_keeps_cell_stt(tmp_path):
    p = _xlsx(tmp_path / "a.xlsx", GOOD_HDR, ROWS, first_col=[3, 1, 2])
    w: list[str] = []
    meta = _meta_by_name(gw.read_device_metadata_from_excel(p, warnings=w))
    assert [meta[n]["stt"] for n in ("MBA T1", "Máy nén", "Bơm")] == [3, 1, 2]
    assert w == []


# ---------------- TC5 ----------------
def test_tc5_plans_no_longer_require_stt(tmp_path):
    p = _xlsx(tmp_path / "a.xlsx", BAD_HDR, ROWS, first_col=[1, 2, 3])
    plans, warns = ofz.read_plans_from_excel(str(p))
    assert len(plans) == 3
    assert any("stt" in w for w in warns)


def test_tc5_column_map_required_param(tmp_path):
    df = pd.read_excel(_xlsx(tmp_path / "a.xlsx", BAD_HDR, ROWS, first_col=[1, 2, 3]))
    with pytest.raises(ValueError) as ei:
        ofz.resolve_field_excel_column_map(df)
    assert "stt" in str(ei.value)
    cm = ofz.resolve_field_excel_column_map(df, required=("name", "type"))
    assert cm["stt"] is None
    assert cm["name"] is not None and cm["type"] is not None
    assert set(ofz.FIELD_XLSX_HEADERS) <= set(cm)


# ---------------- helpers cho ZIP / API ----------------
def _zip_bytes(xlsx_path: Path, folders: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.write(xlsx_path, "hien_truong.xlsx")
        for f in folders:
            z.writestr(f"{f}/a.png", b"\x89PNG\r\n\x1a\n")
            z.writestr(f"{f}/PS-SD001.BMP", b"BM" + b"\0" * 20)
    return buf.getvalue()


@pytest.fixture()
def client():
    app.config["TESTING"] = True
    return app.test_client()


def _post(client, url, data: bytes):
    return client.post(
        url,
        data={"zip": (io.BytesIO(data), "p.zip")},
        content_type="multipart/form-data",
    )


# ---------------- TC6 (bắt buộc fail, API) ----------------
def _no_type_zip(tmp_path):
    hdr = ["stt", "name", "file", "img", "imgend", "pdm"]
    p = _xlsx_raw(tmp_path / "x.xlsx", hdr, [[1, "MBA T1", "S0001", 1, 5, 1600]])
    return _zip_bytes(p, ["MBA T1"])


def test_tc6_excel_mba_api_400(client, tmp_path):
    r = _post(client, "/api/kew/generate-excel-mba", _no_type_zip(tmp_path))
    assert r.status_code == 400
    assert "type" in r.get_json()["error"]


def test_tc6_table6_api_400(client, tmp_path):
    r = _post(client, "/api/kew/generate-table6", _no_type_zip(tmp_path))
    assert r.status_code == 400
    assert "type" in r.get_json()["error"]


# ---------------- TC7 ----------------
def test_tc7_table6_bad_stt_header(tmp_path):
    hdr = ["chắc", "name", "file", "img", "imgend", "type", "pdm", "i_max", "p", "cos_phi"]
    rows = [
        ["MBA T1", "S0001", 1, 5, "MBA", 1600, 100, 50, 0.9],
        ["Máy nén", "S0002", 6, 9, "device", None, 20, 10, 0.8],
        ["Bơm", "S0003", 10, 12, "device", None, 5, 2, 0.7],
    ]
    p = _xlsx_raw(tmp_path / "x.xlsx", hdr, [[i + 1] + r for i, r in enumerate(rows)])
    out = tmp_path / "t6.docx"
    _, warns = gw.generate_table6_from_zip(_zip_bytes(p, []), out)
    docx = pytest.importorskip("docx")
    d = docx.Document(str(out))
    texts = [c.text for t in d.tables for r in t.rows for c in r.cells]
    for n in ("MBA T1", "Máy nén", "Bơm"):
        assert n in texts
    pos = {n: texts.index(n) for n in ("MBA T1", "Máy nén", "Bơm")}
    assert pos["MBA T1"] < pos["Máy nén"] < pos["Bơm"]
    assert any("stt" in w and "thứ tự dòng" in w for w in warns)
    assert not any("Không đọc được cấu trúc Excel" in w for w in warns)


# ---------------- TC8 ----------------
def test_tc8_chapter4_no_type4_reason_nonempty(client, tmp_path):
    rows = [[1, "MBA T1", "S0001", 1, 5, "MBA", 1600], [2, "Máy nén", "S0002", 6, 9, "device", None]]
    p = _xlsx_raw(tmp_path / "x.xlsx", GOOD_HDR, rows)
    data = _zip_bytes(p, ["MBA T1", "Máy nén"])
    r = _post(client, "/api/kew/generate-chapter4", data)
    assert r.status_code == 400
    err = r.get_json()["error"]
    assert err.startswith("Không dựng được section nào: ")
    assert "type=4" in err.split(": ", 1)[1]


def test_tc8_chapter4_function_raises_runtimeerror(tmp_path):
    rows = [[1, "MBA T1", "S0001", 1, 5, "MBA", 1600]]
    p = _xlsx_raw(tmp_path / "x.xlsx", GOOD_HDR, rows)
    with pytest.raises(RuntimeError, match=r"^Không dựng được section nào: .*type=4"):
        gw.build_chapter4_from_zip(_zip_bytes(p, ["MBA T1"]), tmp_path / "o.docx")


def test_tc8_missing_folder_reason_nonempty(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    devices = [{"name": "X", "folder": "khong_ton_tai", "kind": "device4"}]
    with pytest.raises(RuntimeError) as ei:
        gw.build_field_word_report(
            root, tmp_path / "o.docx",
            mba_template=gw.DEFAULT_MBA_TEMPLATE,
            device_template=gw.DEFAULT_DEVICE_TEMPLATE,
            devices=devices, chapter_filter="chapter4",
        )
    msg = str(ei.value)
    assert msg.startswith("Không dựng được section nào: ")
    assert msg.split(": ", 1)[1].strip() != ""
