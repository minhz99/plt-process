"""Nghiệm thu file mẫu Excel KTNL (TC1-TC7)."""
from __future__ import annotations

import os

import pytest
from flask import Flask
from openpyxl import load_workbook

from modules.ktnl.gen_dlnl import generate_dlnl
from modules.ktnl.gen_gp import generate_gp
from modules.ktnl.ktnl_api import ktnl_bp
from modules.ktnl.loader_dlnl import load_dlnl
from modules.ktnl.loader_gp import load_gp
from modules.ktnl.xlsx_template import write_dlnl_template, write_gp_template

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def dlnl_file(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("tpl") / "dlnl.xlsx")
    assert write_dlnl_template(p) == p
    return p


@pytest.fixture(scope="module")
def gp_file(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("tpl") / "gp.xlsx")
    assert write_gp_template(p) == p
    return p


@pytest.fixture()
def client():
    app = Flask(__name__)
    app.register_blueprint(ktnl_bp, url_prefix="/api/ktnl")
    return app.test_client()


# TC1
def test_tc1_dlnl_template_loads_clean(dlnl_file):
    d = load_dlnl(dlnl_file)
    assert d.warnings == []
    assert d.company
    assert [p.label for p in d.periods] == ["Năm 2024", "Năm 2025", "01 - 08/2026"]
    assert d.periods[-1].partial and d.periods[-1].n_months == 8
    assert d.fuel("Điện").unit == "kWh"
    assert d.fuel("Dầu DO") is not None and d.fuel("Nước") is not None
    for p in d.periods:
        for m in p.months:
            assert isinstance(d.toe_month.get((p.label, m)), (int, float))
    assert d.product_month and d.materials and d.prices and d.costs
    assert d.totals and d.toe_split
    assert len(d.products) >= 2 and len(d.materials) >= 2
    assert len(d.sec) >= 2 and all(b.avg for b in d.sec)
    assert len(d.baseline_rows) == 32
    assert d.factors["toe"]["điện"] == pytest.approx(0.0001543)
    assert d.factors["toe"]["dầu do"] == pytest.approx(1.02)
    assert d.factors["kl_rieng"]["dầu do"] == pytest.approx(845)
    assert d.operating_days and d.operating_hours


# TC2
def test_tc2_gp_template_loads_clean(gp_file):
    g = load_gp(gp_file)
    assert g.warnings == []
    assert len(g.solutions) >= 2
    assert all(s.group for s in g.solutions)
    s1, s2 = g.solutions[0], g.solutions[1]
    assert s1.kind == "A" and s1.sheet is not None
    assert s2.kind == "B"
    assert any(s.phases for s in g.solutions)
    assert g.elec_price == 2000


# TC3
@pytest.mark.parametrize("fx", ["dlnl_file", "gp_file"])
def test_tc3_guide_sheet_and_no_formulas(fx, request):
    path = request.getfixturevalue(fx)
    wb = load_workbook(path)
    assert wb.sheetnames[0] == "Hướng dẫn"
    ws = wb["Hướng dẫn"]
    rows = [r for r in ws.iter_rows(values_only=True) if any(v not in (None, "") for v in r)]
    assert len(rows) >= 5
    for sh in wb.worksheets:
        for row in sh.iter_rows():
            for c in row:
                if isinstance(c.value, str):
                    assert not c.value.startswith("="), (sh.title, c.coordinate)


# TC4
def test_tc4_end_to_end(dlnl_file, gp_file, tmp_path):
    out = str(tmp_path / "d.docx")
    xl = str(tmp_path / "d.xlsx")
    info = generate_dlnl(dlnl_file, out, workdir=str(tmp_path / "w"), xlsx_out=xl)
    assert os.path.exists(out) and os.path.exists(xl)
    assert info["figures"] > 0
    out2 = str(tmp_path / "g.docx")
    generate_gp(gp_file, out2)
    assert os.path.exists(out2)


# TC5
@pytest.mark.parametrize("kind,fname,loader", [
    ("dlnl", "Mau DLNL.xlsx", load_dlnl), ("gp", "Mau GP TKNL.xlsx", load_gp)])
def test_tc5_api_download(client, tmp_path, kind, fname, loader):
    r = client.get(f"/api/ktnl/template/{kind}")
    assert r.status_code == 200
    assert "spreadsheetml" in r.headers["Content-Type"]
    assert fname in r.headers["Content-Disposition"]
    f = tmp_path / "x.xlsx"
    f.write_bytes(r.data)
    assert loader(str(f)).warnings == []


# TC6
@pytest.mark.parametrize("kind", ["abc", "DLNL", "", "dlnl.xlsx"])
def test_tc6_unknown_kind_rejected(client, kind):
    r = client.get(f"/api/ktnl/template/{kind}")
    assert r.status_code == 404
    if kind:
        assert "error" in r.get_json()


# TC7
def test_tc7_ui_buttons():
    with open(os.path.join(ROOT, "templates/components/workspaces/ktnl.html"),
              encoding="utf-8") as f:
        html = f.read()
    assert 'href="/api/ktnl/template/dlnl"' in html
    assert "ktnlGpWorkbook()" in html       # phần GP dùng file nhập số liệu theo giải pháp


# TC1 (tài liệu)
def test_doc_wording():
    txt = open(os.path.join(ROOT, "docs", "huong-dan-ktnl.md"), encoding="utf-8").read()
    txt = " ".join(txt.split())  # câu bị ngắt dòng trong file
    assert "công thức tự loại điểm" not in txt
    assert "công cụ tự loại điểm" in txt


# TC11
def test_tc11_company_constant():
    from modules.ktnl import xlsx_template as xt
    assert xt.COMPANY == "CÔNG TY TNHH ABC (VÍ DỤ)"
    assert not hasattr(xt, "COMPANY_DLNL")
    assert not hasattr(xt, "COMPANY_GP")


def test_tc11_no_phase_key():
    from modules.ktnl import xlsx_template as xt
    sols = xt._gp_solutions()
    assert sols
    assert all("phase" not in s for s in sols)


def test_tc11_company_in_files(dlnl_file, gp_file):
    from modules.ktnl import xlsx_template as xt
    assert load_dlnl(dlnl_file).company == xt.COMPANY
    wb = load_workbook(gp_file)
    assert wb["Thong tin chung"]["A1"].value == xt.COMPANY
    g = load_gp(gp_file)
    assert g.warnings == []
    assert any(s.phases for s in g.solutions)
