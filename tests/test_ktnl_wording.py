# -*- coding: utf-8 -*-
"""Nghiệm thu: độ chính xác câu chữ báo cáo KTNL (kết luận GP, đơn vị, dấu nghìn, cảnh báo ô chữ)."""
from __future__ import annotations

import re

import pytest
from docx import Document
from openpyxl import load_workbook

from modules.ktnl import gen_gp
from modules.ktnl.gen_gp import generate_gp
from modules.ktnl.loader_dlnl import load_dlnl
from modules.ktnl.loader_gp import Block, Cellv, Row, load_gp
from modules.ktnl.localize import facts_from_tech
from modules.ktnl.vnnum import text_num_warnings
from modules.ktnl.xlsx_template import write_dlnl_template, write_gp_template

SAVE = ("Công ty cần quan tâm đến và thực hiện các biện pháp tiết kiệm năng lượng, điều đó góp phần "
        "giảm phát thải CO₂ ra ngoài môi trường và giảm ô nhiễm môi trường.")
OLD_TMPL = ("Nhu cầu sử dụng năng lượng của Công ty là tương đối lớn với tổng tiêu thụ trong {label} là {v} TOE. "
            "Là đơn vị tiêu thụ năng lượng lớn trong danh sách cơ sở sử dụng năng lượng trọng điểm, vì vậy "
            "Nhà máy cần quan tâm đến và thực hiện các biện pháp để tiết kiệm năng lượng, điều đó góp phần "
            "giảm phát thải CO₂ ra ngoài môi trường và giảm ô nhiễm môi trường.")


@pytest.fixture(scope="module")
def gp_file(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("wd") / "gp.xlsx")
    write_gp_template(p)
    return p


@pytest.fixture(scope="module")
def dlnl_file(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("wd") / "dlnl.xlsx")
    write_dlnl_template(p)
    return p


def _gen(gp, tmp_path, **kw):
    out = str(tmp_path / "o.docx")
    generate_gp(gp, out, **kw)
    return Document(out)


def _concl(doc):
    ps = [p.text for p in doc.paragraphs]
    hits = [t for t in ps if "điều đó góp phần giảm phát thải" in t
            and ("Tổng tiêu thụ" in t or "Nhu cầu sử dụng" in t or t.startswith("Công ty cần"))]
    assert len(hits) == 1, hits
    return hits[0]


def _alltext(doc):
    ps = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for r in t.rows:
            ps.extend(c.text for c in r.cells)
    return "\n".join(ps)


# ---- TC1-TC5: kết luận GP ----
def test_tc1_below_threshold(gp_file, tmp_path):
    d = _gen(gp_file, tmp_path, base_year_toe=329.7, base_year_label="năm 2025")
    assert _concl(d) == "Tổng tiêu thụ năng lượng của Công ty trong năm 2025 là 329,7 TOE. " + SAVE
    txt = _concl(d)          # nguyên văn GP1 nội vi có các cụm này
    assert "trọng điểm" not in txt and "tương đối lớn" not in txt


def test_tc2_above_threshold_old_sentence(gp_file, tmp_path):
    d = _gen(gp_file, tmp_path, base_year_toe=1500, base_year_label="năm 2025")
    assert _concl(d) == OLD_TMPL.format(label="năm 2025", v="1.500,0")


def test_tc3_boundaries(gp_file, tmp_path):
    assert _concl(_gen(gp_file, tmp_path, base_year_toe=1000, base_year_label="năm 2025")) \
        == OLD_TMPL.format(label="năm 2025", v="1.000,0")
    c = _concl(_gen(gp_file, tmp_path, base_year_toe=999.9, base_year_label="năm 2025"))
    assert c == "Tổng tiêu thụ năng lượng của Công ty trong năm 2025 là 999,9 TOE. " + SAVE
    c = _concl(_gen(gp_file, tmp_path, base_year_toe=0, base_year_label="năm 2025"))
    assert c == "Tổng tiêu thụ năng lượng của Công ty trong năm 2025 là 0,0 TOE. " + SAVE


def test_tc4_no_toe(gp_file, tmp_path):
    c = _concl(_gen(gp_file, tmp_path))
    assert c == SAVE
    assert "trọng điểm" not in c and "Nhà máy" not in c


def test_tc5_threshold_constant_adjustable(gp_file, tmp_path, monkeypatch):
    assert gen_gp.KEY_FACILITY_TOE == 1000
    monkeypatch.setattr(gen_gp, "KEY_FACILITY_TOE", 300)
    c = _concl(_gen(gp_file, tmp_path, base_year_toe=329.7, base_year_label="năm 2025"))
    assert c == OLD_TMPL.format(label="năm 2025", v="329,7")


# ---- TC6: đơn vị ----
@pytest.mark.parametrize("unit,val,exp", [
    ("-", 0.8, "X: 0,80"), ("–", 0.8, "X: 0,80"), ("", 0.8, "X: 0,80"),
    ("%", 25, "X: 25,0%"), ("kW", 125, "X: 125,0 kW"), ("%/năm", 5, "X: 5,0 %/năm"),
])
def test_tc6_units(unit, val, exp):
    dec = 2 if val == 0.8 else 1
    blk = Block(kind="tech", rows=[Row(cells=[Cellv(1), Cellv("x"), Cellv(unit), Cellv(val, dec)])])
    assert facts_from_tech(blk) == [exp]


# ---- TC8: bảng Word giữ "-" ----
def test_tc8_table_unit_dash_kept(gp_file, tmp_path):
    d = _gen(gp_file, tmp_path)
    found = any(len(r.cells) >= 3 and "Hệ số tải trung bình" in r.cells[1].text and r.cells[2].text.strip() == "-"
                for t in d.tables for r in t.rows if len(r.cells) > 2)
    assert found


# ---- TC9: DLNL dấu nghìn ----
def test_tc9_dlnl_tier_warning_vn_thousands(dlnl_file, tmp_path):
    p = str(tmp_path / "d.xlsx")
    wb = load_workbook(dlnl_file)
    wb["06-3 Prices"]["B5"] = 1234567
    wb.save(p)
    d = load_dlnl(p)
    ws = [w for w in d.warnings if "tổng điện ba giá" in w]
    assert ws, d.warnings
    assert re.search(r"tổng điện ba giá \(\d{1,3}(\.\d{3})+ kWh\) lệch quá 0,5% so với bảng tiêu thụ điện "
                     r"\(\d{1,3}(\.\d{3})+ kWh\)\.", ws[0])
    assert not re.search(r"\d,\d{3}", ws[0])


def test_tc9_clean_dlnl_no_tier_warning(dlnl_file):
    assert not any("tổng điện ba giá" in w for w in load_dlnl(dlnl_file).warnings)


# ---- TC10/TC15: text_num_warnings ----
def _found(n):
    return {("S", f"D{i}"): f"{i},5" for i in range(1, n + 1)}


def test_tc10_backward_compatible():
    w = text_num_warnings({("S", "D1"): "1,5"})
    assert w == ["S!D1: '1,5' là chữ, không phải số — đã bỏ qua. Hãy nhập số thuần."]
    assert text_num_warnings({("S", "D1"): "1,5"}, kept=set()) == w


def test_tc15_summary_line():
    f = _found(12)
    allkept = {k for k in f}
    w = text_num_warnings(f, limit=10)
    assert w[-1].endswith("và 2 ô khác là chữ, không phải số — đã bỏ qua.")
    w = text_num_warnings(f, limit=10, kept=allkept)
    assert w[-1].endswith("và 2 ô khác là chữ, không phải số — sẽ in nguyên văn, không dùng để tính toán.")
    mixed = {k for k in list(f)[:11]}      # ô 11 kept, ô 12 không
    w = text_num_warnings(f, limit=10, kept=mixed)
    assert w[-1].endswith("và 2 ô khác là chữ, không phải số.")
    assert len(w) == 11


def test_tc15_limit_exact_no_summary():
    w = text_num_warnings(_found(10), limit=10)
    assert len(w) == 10 and not any("ô khác" in x for x in w)


# ---- TC11-TC14: GP ----
def _mod(src, dst, edits, sheet):
    wb = load_workbook(src)
    for k, v in edits.items():
        wb[sheet][k] = v
    wb.save(dst)
    return dst


def test_tc11_tech_cell_kept_and_printed(gp_file, tmp_path):
    p = _mod(gp_file, str(tmp_path / "g.xlsx"), {"D6": "125,5"}, "1-BT MNK")
    g = load_gp(p)
    assert "1-BT MNK!D6: '125,5' là chữ, không phải số — sẽ in nguyên văn, không dùng để tính toán. Hãy nhập số thuần." in g.warnings
    assert not any("D6" in w and "đã bỏ qua" in w for w in g.warnings)
    out = str(tmp_path / "o.docx")
    generate_gp(p, out)
    cells = [c.text for t in Document(out).tables for r in t.rows for c in r.cells]
    assert "125,5" in cells


def test_tc12_capex_cell_kept(gp_file, tmp_path):
    p = _mod(gp_file, str(tmp_path / "g.xlsx"), {"D15": "2,5"}, "1-BT MNK")
    g = load_gp(p)
    assert "1-BT MNK!D15: '2,5' là chữ, không phải số — sẽ in nguyên văn, không dùng để tính toán. Hãy nhập số thuần." in g.warnings


def test_tc13_cashflow_table_no_warning(gp_file, tmp_path):
    base = load_gp(gp_file)
    n_tables = len(base.solutions[0].blocks)
    p = _mod(gp_file, str(tmp_path / "g.xlsx"),
             {"A31": "Bảng 4. Dòng tiền", "A32": "TT", "B32": "THÔNG SỐ", "C32": "NĂM THỨ 1", "D32": "NĂM THỨ 2",
              "A33": 1, "B33": "Dòng tiền ròng", "C33": "1.234", "D33": 5},
             "1-BT MNK")
    g = load_gp(p)
    assert not any("C33" in w for w in g.warnings), g.warnings
    assert len(g.solutions[0].blocks) == n_tables


def test_tc13b_same_cell_in_normal_table_warns(gp_file, tmp_path):
    # đối chứng: cùng kiểu ô chữ ở bảng không phải dòng tiền thì có cảnh báo
    p = _mod(gp_file, str(tmp_path / "g.xlsx"),
             {"A31": "Bảng 4. Phụ", "A32": "TT", "B32": "THÔNG SỐ", "C32": "ĐƠN VỊ", "D32": "GIÁ TRỊ",
              "A33": 1, "B33": "Chỉ tiêu", "C33": "kW", "D33": "1.234"}, "1-BT MNK")
    g = load_gp(p)
    assert any("D33" in w and "sẽ in nguyên văn" in w for w in g.warnings), g.warnings


def test_tc14_summary_and_constants_still_skipped(gp_file, tmp_path):
    p = _mod(gp_file, str(tmp_path / "g.xlsx"), {"D5": "259,567"}, "Tong hop")
    g = load_gp(p)
    assert "Tong hop!D5: '259,567' là chữ, không phải số — đã bỏ qua. Hãy nhập số thuần." in g.warnings


def test_tc16_templates_clean(gp_file, dlnl_file):
    assert load_gp(gp_file).warnings == []
    assert load_dlnl(dlnl_file).warnings == []
