# -*- coding: utf-8 -*-
"""Giải pháp nội vi cố định (GP1)."""
from __future__ import annotations

from docx import Document

from modules.ktnl import noi_vi
from modules.ktnl.gen_gp import generate_gp
from modules.ktnl.loader_gp import GpData


def data_with(kwh=15313600.0, price=1916.6):
    d = GpData(elec_year_kwh=kwh, elec_price=price)
    d.constants = {"toe": {"điện": 0.0001543}, "co2": {"điện": 0.6187}}
    return d


def test_auto_numbers_and_warning():
    d = data_with()
    s = noi_vi.ensure_first(d, [])
    v = noi_vi.values(d, s)
    assert (v["ty_le"], v["kwh"], v["trieu"], v["dau_tu"]) == ("1", "153.136", "293,5", "200")
    assert s.invest == 200 and d.solutions == [s]
    assert any("tự thêm" in w for w in d.warnings)


def test_missing_price_has_no_made_up_numbers():
    d = data_with(price=None)
    s = noi_vi.ensure_first(d, [])
    assert s.invest is None and s.save_cost is None and s.save_elec_kwh is None
    v = noi_vi.values(d, s)
    assert v["kwh"] is None and v["trieu"] is None and v["dau_tu"] == "200"


def test_library_only_report(tmp_path):
    out = str(tmp_path / "o.docx")
    info = generate_gp(None, out, selection=[{"src": "library",
                                              "id": "khi-nen-01---khac-phuc-ro-ri-khi-nen"}])
    assert info["solutions"][0]["name"] == noi_vi.load()["name"]
    assert info["figures"] == 9
    text = "\n".join(p.text for p in Document(out).paragraphs)
    assert f"Giải pháp TKNL số 1: “{noi_vi.load()['name']}”" in text
    assert "[Bổ sung điện tiết kiệm]" in text
