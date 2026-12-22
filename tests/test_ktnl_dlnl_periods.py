"""Nghiệm thu KTNL 1.6.0, phần dữ liệu năng lượng (TC11-TC13). Số liệu giả."""
from __future__ import annotations

import pytest
from docx import Document
from openpyxl import load_workbook

from modules.ktnl import remarks, xlsx_template
from modules.ktnl.gen_dlnl import generate_dlnl
from modules.ktnl.loader_dlnl import Period, _parse_period_label, load_dlnl
from modules.ktnl.vnnum import vn_num

SERIES_KEYS = ("prod", "elec", "bt", "cd", "td", "c_bt", "c_cd", "c_td", "do", "water", "toe",
               "c_elec", "c_do", "c_water")


def partial_book(tmp_path, start, end, *, tier_end=None, name="p.xlsx"):
    """File mẫu với kỳ dở dang đổi thành tháng start..end."""
    original = xlsx_template._dlnl_numbers
    label = f"{start:02d} - {end:02d}/2026"

    def patched():
        out = original()
        d = out[-1]
        d["label"], d["n"] = label, end
        for k in SERIES_KEYS:
            d[k] = [v if start <= m <= end else None for m, v in enumerate(d[k], 1)]
        return out

    path = str(tmp_path / name)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(xlsx_template, "_dlnl_numbers", patched)
        xlsx_template.write_dlnl_template(path)
    if tier_end is not None:
        wb = load_workbook(path)
        ws = wb["06-3 Prices"]
        top = 1 + 17 * 2
        for m in range(tier_end + 1, 13):
            for c in range(2, 10):
                ws.cell(top + 3 + m, c).value = None
        wb.save(path)
    return path


def month_table(docx_path, needle):
    """Bảng tháng x kỳ có ô tiêu đề chứa needle: {nhãn dòng: các ô}."""
    for t in Document(docx_path).tables:
        head = " ".join(c.text for r in t.rows[:2] for c in r.cells)
        if t.rows[0].cells[0].text == "Tháng" and needle in head:
            return {r.cells[0].text: [c.text for c in r.cells] for r in t.rows}
    raise AssertionError(f"không thấy bảng {needle}")


def all_text(docx_path):
    return "\n".join(p.text for p in Document(docx_path).paragraphs)


# ══════════════════════ TC11 ══════════════════════

def test_tc11_months_march_to_august(tmp_path):
    path = partial_book(tmp_path, 3, 8)
    data = load_dlnl(path)
    p = data.periods[-1]
    assert (p.partial, p.start, p.n_months, p.months) == (True, 3, 6, [3, 4, 5, 6, 7, 8])
    expected = [data.product_month[(p.label, m)] for m in range(3, 9)]
    assert all(v is not None for v in expected)

    out, xlsx = str(tmp_path / "o.docx"), str(tmp_path / "o.xlsx")
    generate_dlnl(path, out, xlsx_out=xlsx)

    rows = month_table(out, "Sản lượng sản phẩm")
    assert [rows[str(m)][-1] for m in (1, 2, 9)] == ["-", "-", "-"]
    assert [rows[str(m)][-1] for m in range(3, 9)] == [vn_num(v, 0) for v in expected]
    assert rows["Tổng"][-1] == vn_num(sum(expected), 0)

    text = all_text(out)
    assert "từ tháng 3 đến tháng 8 năm 2026" in text
    assert "6 tháng đầu năm" not in text and "rong từ tháng" not in text

    # Excel: cột của kỳ dở dang nằm đúng dòng tháng
    grid = list(load_workbook(xlsx)["Sản phẩm"].iter_rows(values_only=True))
    head = next(i for i, row in enumerate(grid) if row[0] == "Tháng")
    col = grid[head].index(p.short)
    column = {row[0]: row[col] for row in grid[head + 1: head + 13]}
    assert column == {m: (expected[m - 3] if 3 <= m <= 8 else None) for m in range(1, 13)}


def test_tc11_from_january_keeps_wording(tmp_path):
    path = partial_book(tmp_path, 1, 8)
    assert load_dlnl(path).periods[-1].months == list(range(1, 9))
    out = str(tmp_path / "o.docx")
    generate_dlnl(path, out)
    assert "8 tháng đầu năm 2026" in all_text(out)
    assert "từ tháng 1" not in all_text(out)


def test_tc11_three_price_sheet_shorter(tmp_path):
    p = load_dlnl(partial_book(tmp_path, 3, 8, tier_end=6)).periods[-1]
    assert p.months == [3, 4, 5, 6]


@pytest.mark.parametrize("label,months", [("03 - 08/2026", [3, 4, 5, 6, 7, 8]),
                                          ("T3-T3/2026", [3]), ("12-12/2026", [12]),
                                          ("01-12/2026", list(range(1, 13)))])
def test_tc11_period_boundaries(label, months):
    assert _parse_period_label(label).months == months


def test_tc11_phrases():
    mid = Period("03 - 08/2026", 2026, n_months=6, partial=True, start=3)
    one = Period("03 - 03/2026", 2026, n_months=1, partial=True, start=3)
    head = Period("01 - 08/2026", 2026, n_months=8, partial=True)
    full = Period("Năm 2025", 2025)
    assert remarks.when(mid) == "từ tháng 3 đến tháng 8 năm 2026"
    assert remarks.when(one) == "tháng 3 năm 2026"
    assert remarks.when(head) == "8 tháng đầu năm 2026"
    assert remarks.within(mid) == remarks.when(mid)
    assert remarks.within(full) == "trong năm 2025"
    assert remarks.span([full, mid]) == "2025 - 08/2026"
    assert remarks.span([mid]).startswith("03/2026")


# ══════════════════════ TC12: thiếu tháng trong năm đủ ══════════════════════

@pytest.fixture()
def book(tmp_path):
    path = str(tmp_path / "t.xlsx")
    xlsx_template.write_dlnl_template(path)
    return path


def _energy_cell(ws, name, month, col):
    row = next(r for r in range(1, ws.max_row + 1)
               if ws.cell(r, 1).value == "Thống kê tiêu thụ" and ws.cell(r, 2).value == name)
    first = next(r for r in range(row + 3, row + 6) if ws.cell(r, 1).value == 1)
    return ws.cell(first + month - 1, col)


def _set(path, sheet_edits):
    wb = load_workbook(path)
    for fn in sheet_edits:
        fn(wb)
    wb.save(path)
    return load_dlnl(path)


def _gaps(data):
    return [w for w in data.warnings if "thiếu số liệu tháng" in w]


def test_tc12_template_has_no_gap_warning(book):
    assert _gaps(load_dlnl(book)) == []


def test_tc12_fuel_blank_months(book):
    def edit(wb):
        for m in (3, 5):
            _energy_cell(wb["07-Energy"], "Dầu DO", m, 4).value = None      # năm 2025

    assert _gaps(_set(book, [edit])) == [
        "Năm 2025: Dầu DO thiếu số liệu tháng 3, 5; tổng năm và nhận xét tăng/giảm có thể sai."]


def test_tc12_zero_is_data(book):
    def edit(wb):
        for m in (3, 5):
            _energy_cell(wb["07-Energy"], "Dầu DO", m, 4).value = 0

    assert _gaps(_set(book, [edit])) == []


def test_tc12_whole_year_without_data_is_silent(book):
    def edit(wb):
        for m in range(1, 13):
            _energy_cell(wb["07-Energy"], "Dầu DO", m, 4).value = None

    assert not any("Dầu DO" in w for w in _gaps(_set(book, [edit])))


@pytest.mark.parametrize("name,edit", [
    ("TOE", lambda wb: setattr(_energy_cell(wb["07-Energy"], "TOE", 4, 3), "value", None)),
    ("sản lượng", lambda wb: setattr(wb["04-Product"].cell(4 + 4, 4), "value", None)),
])
def test_tc12_toe_and_product(book, name, edit):
    hits = _gaps(_set(book, [edit]))
    assert len(hits) == 1
    assert hits[0].startswith(f"Năm 2025: {name} thiếu số liệu tháng 4;")


# ══════════════════════ TC13: câu chữ ══════════════════════

Y = [Period(f"Năm {y}", y) for y in (2023, 2024, 2025)]


@pytest.mark.parametrize("share,word", [(45, "tỷ trọng lớn nhất"), (59.9, "tỷ trọng lớn nhất"),
                                        (60, "áp đảo"), (72, "áp đảo")])
def test_tc13_cost_note(share, word):
    rest = 100 - share
    text = remarks.cost_note([(Y[-1], [("Điện", share), ("Dầu DO", rest / 2),
                                       ("Nước", rest / 2)])], Y[-1:])
    assert word in text
    assert ("áp đảo" in text) is (share >= 60)


@pytest.mark.parametrize("b,word", [(120, "tăng"), (80, "giảm"), (100.5, "tương đối ổn định"),
                                    (101, "tương đối ổn định")])
def test_tc13_two_years(b, word):
    ps = Y[:2]
    text = remarks.yearly_trend("điện", "kWh", ps, {ps[0].label: 100, ps[1].label: b})
    assert f"điện {word} trong giai đoạn" in text
    assert "liên tục" not in text


def test_tc13_three_years_rising():
    totals = {p.label: v for p, v in zip(Y, (100, 120, 140))}
    assert "xu hướng tăng liên tục" in remarks.yearly_trend("điện", "kWh", Y, totals)


@pytest.mark.parametrize("periods", [Y, Y[-1:]])
def test_tc13_series_note_opening(periods):
    qty = {(p.label, m): 100 for p in periods for m in p.months}
    text = remarks.series_note("điện", "kWh", periods, qty)
    assert "có sự thay đổi giữa các tháng và các năm" not in text
    assert text.startswith("Bảng và biểu đồ trên thể hiện điện của Công ty theo từng tháng")
    if len(periods) == 1:
        assert "các năm" not in text
