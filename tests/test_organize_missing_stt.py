"""Nghiệm thu: organize chế độ thường không bắt buộc stt (TC1..TC9 của kế hoạch)."""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")
pd = pytest.importorskip("pandas")

from modules.kew import organize_field_zip as ofz
from modules.report import gen_word as gw

BAD_HDR = ["chắc", "name", "file", "img", "imgend", "type", "pdm"]
GOOD_HDR = ["stt", "name", "file", "img", "imgend", "type", "pdm"]
ROWS = [
    [1, "MBA T1", "S0001", 1, 3, "MBA", 1600],
    [2, "Máy nén", "S0002", 4, 6, "device", None],
    [3, "Bơm", "S0003", 7, 9, "device", None],
]


def _xlsx(path: Path, header, rows) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


# TC1 (thuận lợi)
def test_tc1_plans_without_stt(tmp_path):
    p = _xlsx(tmp_path / "a.xlsx", BAD_HDR, ROWS)
    plans, _ = ofz.read_plans_from_excel(str(p))
    assert [(x.s_key, x.img_start, x.img_end) for x in plans] == [
        ("S0001", 1, 3), ("S0002", 4, 6), ("S0003", 7, 9)]
    assert [x.excel_row for x in plans] == [2, 3, 4]
    assert [x.folder_name for x in plans] == ["MBA T1", "Máy nén", "Bơm"]


# TC2
def test_tc2_stt_warning_first_and_unique(tmp_path):
    p = _xlsx(tmp_path / "a.xlsx", BAD_HDR, ROWS)
    _, warns = ofz.read_plans_from_excel(str(p))
    hits = [w for w in warns if "stt" in w and "thứ tự dòng" in w]
    assert len(hits) == 1
    assert warns[0] == hits[0]
    assert "'chắc'" in warns[0]


# TC3
def test_tc3_good_header_no_stt_warning(tmp_path):
    p = _xlsx(tmp_path / "a.xlsx", GOOD_HDR, ROWS)
    plans, warns = ofz.read_plans_from_excel(str(p))
    assert len(plans) == 3
    assert not any("stt" in w for w in warns)


# TC4 (bắt buộc fail)
@pytest.mark.parametrize("first", ["stt", "chắc"])
@pytest.mark.parametrize("missing", ["name", "file", "img", "imgend", "type", "pdm"])
def test_tc4_missing_required_column_raises(tmp_path, first, missing):
    hdr = [first] + [h for h in GOOD_HDR[1:] if h != missing]
    idx = [i for i, h in enumerate(GOOD_HDR) if h != missing]
    rows = [[r[i] for i in idx] for r in ROWS]
    p = _xlsx(tmp_path / "a.xlsx", hdr, rows)
    with pytest.raises(ValueError) as ei:
        ofz.read_plans_from_excel(str(p))
    assert "thiếu các cột bắt buộc" in str(ei.value)
    assert missing in str(ei.value)


# TC5 (biên: hằng số)
def test_tc5_constants(tmp_path):
    assert ofz.PLAN_XLSX_REQUIRED == ("name", "file", "img", "imgend", "type", "pdm")
    assert ofz.FIELD_XLSX_REQUIRED[0] == "stt"
    df = pd.read_excel(_xlsx(tmp_path / "a.xlsx", BAD_HDR, ROWS))
    with pytest.raises(ValueError) as ei:
        ofz.resolve_field_excel_column_map(df)
    assert "stt" in str(ei.value)


# TC6 (end-to-end)
def test_tc6_end_to_end_keeps_user_excel(tmp_path, monkeypatch):
    pytest.importorskip("modules.image.image_api")
    monkeypatch.setattr(ofz, "run_ocr_and_update_excel", lambda **k: [])
    monkeypatch.setattr(ofz, "auto_fill_current_char", lambda **k: [])
    x = _xlsx(tmp_path / "in.xlsx", BAD_HDR, [ROWS[0]])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.write(x, "hien_truong.xlsx")
        for i in (1, 2, 3):
            z.writestr(f"S0001/PS-SD00{i}.BMP", b"BM" + b"\0" * 20)
    out_zip, warns, fatal = ofz.process_field_zip_bytes(buf.getvalue(), str(tmp_path / "w"))
    assert fatal == []
    assert Path(out_zip).exists()
    assert any("stt" in w and "thứ tự dòng" in w for w in warns)
    with zipfile.ZipFile(out_zip) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".xlsx")]
        assert names
        wb = openpyxl.load_workbook(io.BytesIO(z.read(names[0])))
    ws = wb.active
    assert ws["A1"].value == "chắc"
    assert [c.value for c in ws[2]][:7] == ROWS[0]


# TC8 (gen_word (d))
def _t6_rows(hdr):
    h = hdr + ["i_max", "p", "cos_phi"]
    rows = [r + [100, 50, 0.9] for r in ROWS]
    return h, rows


def _zip_of(x: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.write(x, "hien_truong.xlsx")
    return buf.getvalue()


def test_tc8_table6_warning_order_bad_header(tmp_path):
    h, rows = _t6_rows(BAD_HDR)
    _, warns = gw.generate_table6_from_zip(_zip_of(_xlsx(tmp_path / "x.xlsx", h, rows)), tmp_path / "o.docx")
    assert warns[0].startswith("Đã đọc metadata Excel")
    assert "stt" in warns[1] and "thứ tự dòng" in warns[1]


def test_tc8_table6_good_header(tmp_path):
    h, rows = _t6_rows(GOOD_HDR)
    _, warns = gw.generate_table6_from_zip(_zip_of(_xlsx(tmp_path / "x.xlsx", h, rows)), tmp_path / "o.docx")
    assert warns[0].startswith("Đã đọc metadata Excel")
    assert not any("thứ tự dòng" in w for w in warns)


# TC9 (tĩnh)
def test_tc9_gen_word_static_cleanup():
    src = (Path(gw.__file__)).read_text(encoding="utf-8")
    assert "if cm is not None:" not in src
    assert "resolve_field_excel_column_map  # noqa: F401" not in src
    m = re.search(r"(\n*)class FieldExcelColumnError", src)
    assert m and m.group(1) == "\n\n\n"
