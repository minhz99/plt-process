"""Nghiệm thu loại điểm đường cơ sở (TC15-TC20)."""
from __future__ import annotations

import os
import random

import pytest
from openpyxl import load_workbook

from modules.ktnl.calc import baselines, regress, regress_trimmed
from modules.ktnl.docx_kit import BASE_DOCX  # noqa: F401
from modules.ktnl.gen_dlnl import generate_dlnl
from modules.ktnl.loader_dlnl import load_dlnl
from modules.ktnl.remarks import baseline_trim_note
from modules.ktnl.xlsx_template import write_dlnl_template


# TC15
def test_tc15_outlier_removed():
    xs = list(range(1, 13))
    ys = [2 * x + 1 for x in xs]
    ys[5] = 200
    assert regress(xs, ys).r2 < 0.6
    r = regress_trimmed(xs, ys, "T")
    assert len(r.excluded) == 1 and r.excluded[0]["index"] == 5
    assert r.r2 >= 0.6
    assert r.n == 11 and r.n_all == 12
    assert r.r2_all < 0.6
    assert r.trim_warning == ""
    d = r.to_dict()
    for k in ("name", "n", "n_all", "a", "c", "r2", "r2_all", "excluded", "warning"):
        assert k in d


# TC16
def test_tc16_no_trim_needed():
    xs = list(range(1, 11))
    ys = [3 * x + 2 + (0.1 if x % 2 else -0.1) for x in xs]
    r0, r = regress(xs, ys), regress_trimmed(xs, ys)
    assert r.excluded == [] and r.trim_warning == ""
    assert (r.a, r.c, r.r2) == (r0.a, r0.c, r0.r2)


def test_tc16_exact_threshold_inclusive():
    xs = list(range(1, 11))
    ys = [2 * x + 1 for x in xs]
    r = regress_trimmed(xs, ys, r2_min=1.0 - 1e-12)
    assert r.excluded == []


# TC17
def test_tc17_unreachable():
    r = regress_trimmed([0, 1, 0, 1], [0, 1, 1, 0], "Q")
    assert len(r.excluded) == 1 and r.excluded[0]["index"] == 0
    assert abs(r.r2 - 0.25) < 1e-9
    assert r.n == 3
    assert r.trim_warning


def test_tc17_three_points_cannot_drop():
    r = regress_trimmed([0, 1, 2], [0, 5, 0.5], "Q")
    assert r.r2 < 0.6
    assert r.excluded == [] and r.trim_warning


def test_tc17_labels_recorded():
    xs = list(range(1, 13))
    ys = [2 * x + 1 for x in xs]
    ys[5] = 200
    labels = [("Năm 2024", i + 1) for i in range(12)]
    e = regress_trimmed(xs, ys, labels=labels).excluded[0]
    assert (e["period"], e["month"]) == ("Năm 2024", 6)
    assert e["x"] == 6 and e["y"] == 200


# TC18
def _cases():
    out = [([0, 1, 0, 1], [0, 1, 1, 0]),
           ([1, 2, 3, 4, 5, 6], [5, 1, 6, 2, 7, 1])]
    rng = random.Random(12345)
    for n in range(6, 31):
        for _ in range(4):
            out.append(([rng.uniform(0, 100) for _ in range(n)],
                        [rng.uniform(0, 100) for _ in range(n)]))
    return out


@pytest.mark.parametrize("xs,ys", _cases())
def test_tc18_invariants(xs, ys):
    r = regress_trimmed(xs, ys, "R")
    assert len(r.excluded) <= r.n_all // 2
    assert r.n >= 3
    assert r.n + len(r.excluded) == r.n_all
    assert r.r2 >= 0.6 or (r.trim_warning and r.r2 >= r.r2_all - 1e-12)


# TC20
def _data(tmp_path, mutate=None):
    src = str(tmp_path / "t.xlsx")
    write_dlnl_template(src)
    if mutate:
        wb = load_workbook(src)
        mutate(wb)
        wb.save(src)
    return src


def test_tc20_baselines_trim_false(tmp_path):
    src = _data(tmp_path, _spike)
    d = load_dlnl(src)
    plain = baselines(d, trim=False)
    for r in plain:
        r0 = regress([x.get(list(d.baseline_cols.values())[0]) for x in d.baseline_rows],
                     [x.get(r.name) for x in d.baseline_rows], r.name)
        assert r.excluded == [] and (r.a, r.c, r.r2) == (r0.a, r0.c, r0.r2)
    trimmed = baselines(d)
    assert any(r.excluded for r in trimmed)


def _spike(wb):
    ws = wb["10-Baseline"]
    # dòng 4+ = dữ liệu; ô TOE (cột D) của dòng thứ 7 (tháng 7 năm đầu)
    ws.cell(row=4 + 6, column=4).value = 5000


# TC19
def test_tc19_integration(tmp_path):
    src = _data(tmp_path, _spike)
    d = load_dlnl(src)
    regs0 = baselines(d, trim=False)
    toe0 = next(r for r in regs0 if "TOE" in r.name.upper())
    assert toe0.r2 < 0.6, "tiền điều kiện: R² phải < 0,6"
    row = d.baseline_rows[6]
    period, month = row["period"], row["month"]
    out, xl = str(tmp_path / "o.docx"), str(tmp_path / "o.xlsx")
    info = generate_dlnl(src, out, workdir=str(tmp_path / "w"), xlsx_out=xl)
    b = next(x for x in info["baselines"] if "TOE" in x["name"].upper())
    assert b["excluded"]
    assert any(e["period"] == period and e["month"] == month for e in b["excluded"])
    from docx import Document
    import re
    year = re.search(r"\d{4}", period).group(0)
    notes = [p.text for p in Document(out).paragraphs if p.text.startswith("Ghi chú:")]
    assert any(f"tháng {month}/{year}" in t for t in notes)
    wb = load_workbook(xl)
    ws = wb["Đường cơ sở"]
    texts = [c.value for r in ws.iter_rows() for c in r if isinstance(c.value, str)]
    assert any("Các điểm đã loại khỏi đường cơ sở" in t for t in texts)
    # ô TOE của dòng đó phải trống; ô Điện cùng dòng vẫn còn số
    hdr = next(r for r in ws.iter_rows() if r[0].value == "Kỳ")
    toe_i = next(i for i, c in enumerate(hdr) if c.value and "TOE" in str(c.value))
    ele_i = next(i for i, c in enumerate(hdr) if c.value and "Điện" in str(c.value))
    row_x = next(r for r in ws.iter_rows(min_row=hdr[0].row + 1)
                 if r[0].value == period and r[1].value == month)
    assert row_x[toe_i].value is None
    assert row_x[ele_i].value is not None


def test_note_empty_when_nothing_excluded():
    r = regress_trimmed(list(range(1, 11)), [2 * x + 1 for x in range(1, 11)])
    assert baseline_trim_note(r) == ""


def test_note_text_for_excluded():
    xs = list(range(1, 13))
    ys = [2 * x + 1 for x in xs]
    ys[5] = 200
    r = regress_trimmed(xs, ys, "T", labels=[("Năm 2024", i + 1) for i in range(12)])
    t = baseline_trim_note(r)
    assert t.startswith("Ghi chú:") and "tháng 6/2024" in t
