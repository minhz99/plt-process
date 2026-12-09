"""Nghiệm thu Lỗi 2: dải ảnh quay vòng ở chế độ thư mục sắp xếp sẵn (TC9..TC13)."""
from __future__ import annotations

from pathlib import Path

import pytest

from modules.kew import organize_field_zip as ofz
from modules.report import gen_word as gw


def _mk(root: Path, folder: str, idx) -> Path:
    d = root / folder
    d.mkdir(parents=True, exist_ok=True)
    for n in idx:
        (d / f"PS-SD{n:03d}.BMP").write_bytes(b"BM")
    return d


WRAP = [997, 998, 999, 0, 1, 2]


# ---------------- TC9 ----------------
def test_tc9_scan_wrap(tmp_path):
    _mk(tmp_path, "Tủ A", [999, 0, 997, 2, 1, 998])
    devs, _ = ofz.scan_prearranged_devices(str(tmp_path))
    assert len(devs) == 1
    d = devs[0]
    assert (d.img_start, d.img_end) == (997, 2)
    assert d.bmp_indices == WRAP


def test_tc9_scan_no_wrap(tmp_path):
    _mk(tmp_path, "Tủ B", range(140, 146))
    d = ofz.scan_prearranged_devices(str(tmp_path))[0][0]
    assert d.bmp_indices == list(range(140, 146))
    assert (d.img_start, d.img_end) == (140, 145)


def test_tc9_scan_empty_folder_skipped(tmp_path):
    (tmp_path / "rong").mkdir()
    assert ofz.scan_prearranged_devices(str(tmp_path))[0] == []


def test_tc9_scan_single_image(tmp_path):
    _mk(tmp_path, "M", [500])
    d = ofz.scan_prearranged_devices(str(tmp_path))[0][0]
    assert (d.img_start, d.img_end, d.bmp_indices) == (500, 500, [500])


# ---------------- TC10 ----------------
def _imgomit_for(tmp_path, idx):
    openpyxl = pytest.importorskip("openpyxl")
    _mk(tmp_path / "in", "Dev", idx)
    devs, _ = ofz.scan_prearranged_devices(str(tmp_path / "in"))
    out = tmp_path / "o.xlsx"
    ofz.create_excel_from_prearranged(devs, str(out))
    ws = openpyxl.load_workbook(out).active
    hdr = {c.value: c.column for c in ws[1]}
    g = lambda k: ws.cell(row=2, column=hdr[k]).value
    return g("img"), g("imgend"), g("imgomit"), out


def test_tc10_full_wrap_no_omit(tmp_path):
    img, imgend, omit, _ = _imgomit_for(tmp_path, WRAP)
    assert (img, imgend) == (997, 2)
    assert omit in (None, "")


def test_tc10_gaps_in_wrap(tmp_path):
    img, imgend, omit, out = _imgomit_for(tmp_path, [995, 997, 999, 1])
    assert (img, imgend) == (995, 1)
    assert omit == "996, 998, 0"
    # điền file/type/pdm rồi đọc lại bằng chế độ thường
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.load_workbook(out)
    ws = wb.active
    hdr = {c.value: c.column for c in ws[1]}
    ws.cell(row=2, column=hdr["file"], value="S0001")
    ws.cell(row=2, column=hdr["type"], value="device")
    ws.cell(row=2, column=hdr["pdm"], value=0)
    wb.save(out)
    plans, warns = ofz.read_plans_from_excel(str(out))
    assert len(plans) == 1
    assert not any("imgomit" in w.lower() for w in warns), warns


def test_tc10_no_wrap_gap(tmp_path):
    _, _, omit, _ = _imgomit_for(tmp_path, [10, 12, 13])
    assert omit == "11"


# ---------------- TC11 ----------------
def test_tc11_ocr_receives_circular_order(tmp_path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    import modules.image.ocr_kew as ocr

    _mk(tmp_path / "in", "Dev", WRAP)
    devs, _ = ofz.scan_prearranged_devices(str(tmp_path / "in"))
    xl = tmp_path / "o.xlsx"
    ofz.create_excel_from_prearranged(devs, str(xl))
    seen = {}

    def fake(bmp_indices, bmp_map, *a, **k):
        seen["idx"] = list(bmp_indices)
        return {}, []

    monkeypatch.setattr(ocr, "read_device_ocr", fake)
    ofz.run_ocr_on_prearranged(str(xl), devs)
    assert seen["idx"] == WRAP
    assert seen["idx"][0] == 997


# ---------------- TC12 ----------------
@pytest.mark.parametrize("s", [
    WRAP, list(range(140, 146)), [995, 997, 999, 1], [7], [], [5, 5, 6],
    [0, 500], [0, 1, 998, 999], [100, 600], list(range(1000)),
])
def test_tc12_helper_matches_gen_word(s):
    expect = [n for n, _ in gw._sort_bmp_entries([(n, Path(f"{n}")) for n in sorted(set(s))])]
    assert ofz._circular_img_order(s) == expect


def test_tc12_helper_examples():
    assert ofz._circular_img_order({997, 998, 999, 0, 1, 2}) == WRAP
    assert ofz._circular_img_order({995, 997, 999, 1}) == [995, 997, 999, 1]
    assert ofz._circular_img_order([]) == []


def test_tc12_list_bmp_in_folder_order(tmp_path):
    d = _mk(tmp_path, "D", WRAP)
    assert [p.name for p in gw.list_bmp_in_folder(d)] == [f"PS-SD{n:03d}.BMP" for n in WRAP]


# ---------------- TC13 ----------------
def test_tc13_iter_range_wrap():
    assert list(ofz._iter_img_range(997, 2)) == WRAP
    assert list(ofz._iter_img_range(5, 5)) == [5]


def test_tc13_read_plans_accepts_wrap(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["stt", "name", "file", "img", "imgend", "type", "pdm"])
    ws.append([1, "Dev", "S0001", 997, 2, "device", 0])
    p = tmp_path / "p.xlsx"
    wb.save(p)
    plans, warns = ofz.read_plans_from_excel(str(p))
    assert len(plans) == 1 and warns == []
