# -*- coding: utf-8 -*-
"""Số chữ số thập phân thích ứng cho mức sử dụng / hệ số đường cơ sở nhỏ."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile

import pytest
from docx import Document
from openpyxl import load_workbook

from modules.ktnl.calc import Regression
from modules.ktnl.gen_dlnl import _baseline_table, generate_dlnl
from modules.ktnl.xlsx_template import write_dlnl_template

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLD = "/tmp/oldmain"

TOE_TBL = 24
ELEC_TBL = 25


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    d = tmp_path_factory.mktemp("sec")
    src = str(d / "s.xlsx")
    write_dlnl_template(src)
    out = str(d / "o.docx")
    xl = str(d / "o.xlsx")
    generate_dlnl(src, out, workdir=str(d / "w"), xlsx_out=xl)
    return out, xl


def _words(path):
    doc = Document(path)
    paras = [p.text for p in doc.paragraphs]
    tabs = [[[c.text for c in r.cells] for r in t.rows] for t in doc.tables]
    return paras, tabs


# ── TC4 ──
def test_tc4_toe_table_four_decimals(built):
    _, tabs = _words(built[0])
    t = tabs[TOE_TBL]
    assert "TOE/tấn" in t[1][3]
    rate_cols = [3, 6, 9]
    for row in t[2:]:
        for c in rate_cols:
            v = row[c]
            if v and v != "-":
                assert re.fullmatch(r"0,0\d{3}", v), (row[0], v)
    assert t[2][3] == "0,0311"
    assert not any(row[c] == "0,03" for row in t[2:] for c in rate_cols)
    assert re.fullmatch(r"0,0\d{3}", t[-1][3])


def test_tc4_toe_remark(built):
    paras, _ = _words(built[0])
    p = next(x for x in paras if "TOE/tấn (năm 2024)" in x)
    vals = re.findall(r"(\d,\d+) TOE/tấn", p)
    assert len(vals) >= 3
    assert vals[0] != vals[1]
    assert all(re.fullmatch(r"0,0\d{3}", v) for v in vals)
    assert "giảm nhẹ 2,7%" in p


# ── TC5 ──
def test_tc5_kwh_per_ton_two_decimals(built):
    paras, tabs = _words(built[0])
    t = tabs[ELEC_TBL]
    assert t[-1][9] == "156,56"
    assert t[-1][3] == "160,54"
    p = next(x for x in paras if "kWh/tấn (năm 2024)" in x)
    assert "160,54 kWh/tấn" in p and "156,61 kWh/tấn" in p


def _dump_old_new(root, out):
    script = os.path.join(ROOT, "tests", "_dump_ab.py")
    code = r'''
import sys, json, hashlib, zipfile, tempfile, os
root, out = sys.argv[1], sys.argv[2]
sys.path.insert(0, root); os.chdir(root)
from docx import Document
from modules.ktnl.gen_dlnl import generate_dlnl
from modules.ktnl.xlsx_template import write_dlnl_template
d = tempfile.mkdtemp(); src = d + "/s.xlsx"; write_dlnl_template(src)
generate_dlnl(src, d + "/o.docx", workdir=d + "/w")
doc = Document(d + "/o.docx")
paras = [p.text for p in doc.paragraphs]
tabs = [[[c.text for c in r.cells] for r in t.rows] for t in doc.tables]
z = zipfile.ZipFile(d + "/o.docx")
imgs = {n: hashlib.md5(z.read(n)).hexdigest() for n in z.namelist() if n.startswith("word/media")}
json.dump({"paras": paras, "tabs": tabs, "imgs": imgs}, open(out, "w"), ensure_ascii=False)
'''
    subprocess.run([sys.executable, "-c", code, root, out], check=True,
                   capture_output=True, cwd=root, timeout=300)
    with open(out, encoding="utf-8") as f:
        return json.load(f)


@pytest.mark.skipif(not os.path.isdir(OLD), reason="cần worktree origin/main ở /tmp/oldmain để so A/B")
def test_tc5_ab_only_toe_changes(tmp_path):
    new = _dump_old_new(ROOT, str(tmp_path / "n.json"))
    old = _dump_old_new(OLD, str(tmp_path / "o.json"))
    assert len(new["paras"]) == len(old["paras"])
    assert len(new["tabs"]) == len(old["tabs"])
    dp = [i for i, (a, b) in enumerate(zip(old["paras"], new["paras"])) if a != b]
    dt = [i for i, (a, b) in enumerate(zip(old["tabs"], new["tabs"])) if a != b]
    assert dt == [TOE_TBL]
    assert len(dp) == 1 and "TOE/tấn" in new["paras"][dp[0]]
    assert "mức sử dụng điện" not in new["paras"][dp[0]]
    di = [k for k in new["imgs"] if old["imgs"].get(k) != new["imgs"][k]]
    assert len(di) == 1 and set(new["imgs"]) == set(old["imgs"])
    # bảng phương trình đường cơ sở giống hệt
    base = [i for i, t in enumerate(new["tabs"]) if t and len(t[0]) > 2 and "Phương trình" in t[0][2]]
    assert base and all(new["tabs"][i] == old["tabs"][i] for i in base)


# ── TC6 ──
def test_tc6_small_a_equation():
    r = Regression(name="T", n=12, a=0.00002345, c=12.3, r2=0.9)
    eq = r.equation()
    assert "0,0000235x" in eq
    assert "0,0000x" not in eq


@pytest.mark.parametrize("a,exp", [(0.0157, 4), (0.0012345, 6), (0.00002345, 7), (None, 4),
                                   (0.01, 4), (0.00999, 6)])
def test_tc6_a_decimals(a, exp):
    assert Regression(name="T", a=a).a_decimals() == exp


def test_tc6_equation_large_a_unchanged():
    r = Regression(name="T", n=5, a=1.8876, c=438809, r2=0.99)
    assert r.equation() == "y = 1,8876x + 438.809"


def test_tc6_baseline_table_a_small():
    r = Regression(name="T", n=12, a=0.0012345, c=12.3, r2=0.9)
    spec = _baseline_table([r])
    texts = [str(getattr(c, "text", c)) for c in spec.rows[0]]
    assert any("0,001235" in t for t in texts)


# ── TC7 ──
def test_tc7_excel_formats(built):
    wb = load_workbook(built[1])
    sh = wb["Suất tiêu hao"]
    fm = {}
    for row in sh.iter_rows():
        for c in row:
            if c.number_format.startswith("#,##0.0"):
                fm[c.number_format] = fm.get(c.number_format, 0) + 1
    assert fm.get("#,##0.0000", 0) >= 3      # TOE: tháng + Trung bình + File gốc
    assert fm.get("#,##0.000", 0) >= 3       # Điện giữ nguyên
    # khối TOE: ô công thức chia có định dạng 4 chữ số
    toe_cells = [c for row in sh.iter_rows() for c in row
                 if c.number_format == "#,##0.0000" and isinstance(c.value, str) and c.value.startswith("=")]
    assert toe_cells
