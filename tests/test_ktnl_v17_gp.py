"""Nghiệm thu GP TKNL hai vòng: GP1 nội vi, vòng Excel, cảnh báo, giao diện."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

import openpyxl
import pytest
from docx import Document

from modules.ktnl import catalog, gp_workbook, noi_vi
from modules.ktnl.docx_kit import BASE_DOCX, DocBuilder
from modules.ktnl.gen_gp import generate_gp
from modules.ktnl.loader_gp import Block, Cellv, GpData, Row, Solution, load_gp
from modules.ktnl.localize import facts_from_tech
from modules.ktnl.xlsx_template import write_gp_template
from tests.test_ktnl_gp_layouts import make_client, post
from tests.test_ktnl_gp_workbook import IDS, SOFFICE, fill, recalc

ROOT = Path(__file__).resolve().parent.parent


def _data(kwh, price):
    d = GpData(elec_year_kwh=kwh, elec_price=price)
    d.constants = {"toe": {"điện": 0.0001543}, "co2": {"điện": 0.6187}}
    return d


# ══════════════════════ GP1 ══════════════════════

def test_gp1_always_first_even_when_not_selected(tmp_path):
    src = write_gp_template(str(tmp_path / "g.xlsx"))
    for selection in (None, [{"src": "library", "id": IDS[0]}]):
        info = generate_gp(src, str(tmp_path / "o.docx"), selection=selection)
        assert info["solutions"][0]["name"] == noi_vi.load()["name"]
        assert [s["index"] for s in info["solutions"]] == list(
            range(1, len(info["solutions"]) + 1))


def test_gp1_reports_differ_only_in_number_paragraphs():
    texts = []
    for kwh, price, year in ((1_000_000.0, 2000.0, "năm 2024"), (5_500_000.0, 1800.0, "năm 2025")):
        d = _data(kwh, price)
        s = noi_vi.ensure_first(d, [])
        s.invest = kwh / 10_000
        b = DocBuilder(7, BASE_DOCX)
        noi_vi.write(b, d, s, "7.2", year)
        texts.append([p.text for p in b.doc.paragraphs])
    a, b_ = texts
    assert len(a) == len(b_)
    diff = [i for i, (x, y) in enumerate(zip(a, b_)) if x != y]
    assert len(diff) == 2
    assert "kWh điện/năm" in a[diff[0]] and a[diff[1]].startswith("Đầu tư cho việc")
    head_c = next(i for i, t in enumerate(a) if t.startswith("c. Tính toán"))
    assert diff[0] > head_c                                   # chỉ phần cuối đổi


@pytest.mark.parametrize("rate,warns", [(0.1, True), (1.0, False), (1.004, False), (1.5, True),
                                        (None, False)])
def test_gp1_rate_warning(rate, warns):
    d = _data(None, None)
    s = Solution(index=1, name="Quản lý nội vi", rate=rate)
    d.solutions = [s]
    noi_vi.ensure_first(d, [s])
    hit = [w for w in d.warnings if "mẫu báo cáo dùng 1%" in w]
    assert bool(hit) is warns
    if rate == 0.1:
        assert "0,1% điện năng" in hit[0]


def test_gp1_rate_warning_computed_from_kwh():
    d = _data(1_000_000.0, 2000.0)
    s = Solution(index=1, name="Quản lý nội vi", save_elec_kwh=1000.0)
    d.solutions = [s]
    noi_vi.ensure_first(d, [s])
    assert any("0,1% điện năng" in w for w in d.warnings)
    assert s.save_elec_kwh == 1000.0                          # giữ số trong Excel


def _with_subrows(tmp_path, main=None):
    path = write_gp_template(str(tmp_path / "g.xlsx"))
    wb = openpyxl.load_workbook(path)
    ws = wb["Tong hop"]
    ws.insert_rows(6, 2)
    ws["C5"] = "Quản lý nội vi"
    for c in "DEFGHI":
        ws[f"{c}5"] = None
    if main:
        ws["D5"] = main
    for r, no, kwh, invest, save in ((6, "1.1", 1000, 10, 2), (7, "1.2", 500, 5, 1)):
        ws[f"B{r}"], ws[f"C{r}"] = no, "Hạng mục giả"
        ws[f"D{r}"], ws[f"G{r}"], ws[f"H{r}"] = kwh, invest, save
    wb.save(path)
    return load_gp(path)


def test_blank_noi_vi_row_sums_subrows(tmp_path):
    data = _with_subrows(tmp_path)
    s = data.solutions[0]
    assert (s.save_elec_kwh, s.invest, s.save_cost) == (1500, 15, 3)
    assert s.payback_months == pytest.approx(60)
    assert any("đã cộng 2 dòng con" in w for w in data.warnings)


def test_filled_noi_vi_row_is_not_summed(tmp_path):
    data = _with_subrows(tmp_path, main=777)
    assert data.solutions[0].save_elec_kwh == 777
    assert not any("dòng con" in w for w in data.warnings)


@pytest.mark.parametrize("value,dec,kept", [(0, 0, False), (0.0, 2, False), (0.001, 2, False),
                                            (0.01, 2, True), (5, 0, True), (-3, 0, True)])
def test_facts_drop_zero(value, dec, kept):
    row = Row(cells=[Cellv("1"), Cellv("Số lượng đèn"), Cellv("chiếc"), Cellv(value, dec)])
    assert bool(facts_from_tech(Block(kind="tech", rows=[row]))) is kept


def test_subrows_one_level_only_and_text_number_warned(tmp_path):
    path = write_gp_template(str(tmp_path / "g.xlsx"))
    wb = openpyxl.load_workbook(path)
    ws = wb["Tong hop"]
    ws.insert_rows(6, 5)
    ws["C5"] = "Quản lý nội vi"
    for c in "DEFGHI":
        ws[f"{c}5"] = None
    rows = ((6, "1.1", "Hạng mục giả", 1000), (7, "1.2.", "Hạng mục giả", 500),
            (8, None, "1.3 Hạng mục giả", 250), (9, "1.1.1", "Cấp cháu", 7000),
            (10, "1.4", "Số dạng chữ", "9000"))
    for r, no, name, kwh in rows:
        ws[f"B{r}"], ws[f"C{r}"], ws[f"D{r}"] = no, name, kwh
    wb.save(path)
    data = load_gp(path)
    assert data.solutions[0].save_elec_kwh == 1750            # không cộng 1.1.1, chữ
    assert any("đã cộng 3 dòng con" in w for w in data.warnings)
    assert any("D10" in w and "9000" in w for w in data.warnings)


# ══════════════════════ file Excel ══════════════════════

def test_gp38_d10_is_number():
    wb = openpyxl.load_workbook(ROOT / "static" / "ktnl-template" / "gp_calc.xlsx")
    cell = wb["GP38"]["D10"]
    assert cell.data_type == "n" and cell.value == 0.5


def test_every_visible_sheet_fits_page_width(tmp_path):
    ids = [e["id"] for e in catalog.load_catalog()["solutions"]]
    p = gp_workbook.build_workbook(ids, str(tmp_path / "all.xlsx"))
    wb = openpyxl.load_workbook(p)
    for ws in wb:
        if ws.sheet_state != "visible":
            continue
        assert ws.sheet_properties.pageSetUpPr.fitToPage, ws.title
        assert (ws.page_setup.fitToWidth, ws.page_setup.fitToHeight,
                ws.page_setup.orientation) == (1, 0, "portrait"), ws.title


@pytest.mark.skipif(SOFFICE is None, reason="không có LibreOffice")
def test_full_loop_choose_download_fill_reload_word(tmp_path):
    client = make_client()
    res = client.post("/api/ktnl/gp-workbook", json={"ids": IDS, "company": "Công ty Giả"})
    assert res.status_code == 200
    blank = tmp_path / "blank.xlsx"
    blank.write_bytes(res.data)
    fill(str(blank), tmp_path / "filled.xlsx")
    (tmp_path / "out").mkdir()
    saved = Path(recalc(tmp_path / "filled.xlsx", tmp_path / "out")).read_bytes()

    info = post(client, "inspect", files={"file": (saved, "g.xlsx")}, form={"kind": "gp"})
    assert info.status_code == 200
    d = info.get_json()
    assert d["plt"] and d["solutions"][0]["locked"]
    assert [s["entry_id"] for s in d["solutions"][1:]] == IDS
    selection = [{"src": "excel", "index": s["index"], "key": s["key"], "narr": None}
                 for s in reversed(d["solutions"])]            # đổi thứ tự, GP1 vẫn đầu
    res = post(client, "generate-gp", files={"file": (saved, "g.xlsx")},
               form={"selection": json.dumps(selection), "with_excel": "0"})
    assert res.status_code == 200, res.get_data(as_text=True)[:500]
    text = "\n".join(p.text for p in Document(io.BytesIO(res.data)).paragraphs)
    heads = re.findall(r"Giải pháp TKNL số (\d+): “(.+?)”", text)
    assert [n for n, _ in heads] == ["1", "2", "3", "4"]
    assert heads[0][1] == noi_vi.load()["name"]
    assert "[Bổ sung điện tiết kiệm]" not in text


# ══════════════════════ giao diện ══════════════════════

def test_gp_workspace_has_no_old_controls():
    html = (ROOT / "templates" / "components" / "workspaces" / "ktnl.html").read_text(
        encoding="utf-8")
    gp = html[html.index('id="workspace-ktnl-gp"'):]
    for old in ("Kiểm tra dữ liệu GP", "Tải mẫu Excel GP", "Xóa lựa chọn", "Bỏ chọn",
                "Chọn tất cả", "Chỉ nhóm", "Thứ tự như file Excel", "Tạo cả hai",
                "ktnl_update_fields", "ktnl_gp_update_fields", "ktnl_photo_slots",
                "ktnl_include_summary", "ktnl_use_library", "ktnl_highlight", "ktnl_slots",
                "/api/ktnl/template/gp", "ktnlGenerate('all')"):
        assert old not in gp, old
    js = (ROOT / "static" / "js" / "ktnl_handler.js").read_text(encoding="utf-8")
    for fn in ("ktnlSelAll", "ktnlSelGroup", "ktnlSelRestoreOrder", "ktnlSelAddLibrary",
               "ktnlSelRemove", "generate-all"):
        assert fn not in js, fn
