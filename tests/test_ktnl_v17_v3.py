"""Vòng 3: ô 'mau'/'giu' bị xoá trống, _PLT kiểu cũ, sửa cấu trúc file không gán nhầm bảng."""
from __future__ import annotations

import re

import openpyxl
import pytest

from modules.ktnl import gp_workbook, loader_gp
from modules.ktnl.loader_gp import load_gp
from tests.test_ktnl_gp_workbook import IDS, SOFFICE, fill, recalc

SID = "khi-nen-05---bt-bdk-cho-cum-2-mnk"


def build(tmp_path, ids=(SID,)):
    return gp_workbook.build_workbook(list(ids), str(tmp_path / "a.xlsx"))


def plt_refs(wb, kind):
    """(sheet, ô, nhãn, ví dụ) của các dòng _PLT thuộc một loại."""
    plt = wb["_PLT"]
    out = []
    for r in range(3, plt.max_row + 1):
        if plt.cell(r, 1).value == kind:
            sheet, coord = plt.cell(r, 4).value.rsplit("!", 1)
            out.append((sheet.strip("'"), coord, plt.cell(r, 5).value, plt.cell(r, 6).value))
    return out


def keep_refs(wb):
    """Dòng 'giu' của các giải pháp ngoài GP1 (sheet GP1 cũng có ô 'giu')."""
    return [x for x in plt_refs(wb, "giu") if x[0] != gp_workbook.GP1_SHEET]


def filled(tmp_path):
    p = build(tmp_path)
    fill(p, p)
    return p


def solution_note(path):
    return [w for w in load_gp(path).warnings
            if w.startswith("Giải pháp 2 '") and ("còn trống" in w or "số ví dụ" in w)]


@pytest.mark.parametrize("blank", [None, "   ", "abc"])
def test_blank_sample_cell_warns(tmp_path, blank):
    p = filled(tmp_path)
    wb = openpyxl.load_workbook(p)
    samples = plt_refs(wb, "mau")
    sheet, coord, label, _ = samples[0]
    wb[sheet][coord] = blank
    wb.save(p)
    (note,) = solution_note(p)
    assert f"còn trống 1 ô bắt buộc ({label})." in note
    assert f"còn {len(samples) - 1}/{len(samples)} ô giữ số ví dụ." in note


@pytest.mark.parametrize("kind", ["mau", "giu"])
def test_blank_cell_clears_dependents(tmp_path, kind):
    p = filled(tmp_path)
    wb, wbf = openpyxl.load_workbook(p, data_only=True), openpyxl.load_workbook(p)
    plt = loader_gp._read_plt(wb, wbf)
    graph = loader_gp._dependents(wbf)
    rec = next(x for x in plt["sols"][SID][kind] if loader_gp._spread(graph, [x["ref"]]))
    deps = loader_gp._spread(graph, [rec["ref"]])
    for sheet, coord in deps:                    # giả giá trị Excel đã tính sẵn
        wb[sheet][coord].value = 1
    wb[rec["ref"][0]][rec["ref"][1]].value = None
    state = loader_gp._prepare_plt(wb, wbf, plt)
    assert state["sols"][SID][0] == [rec["label"]]
    assert all(wb[s][c].value is None for s, c in deps)


@pytest.mark.skipif(not SOFFICE, reason="không có LibreOffice")
@pytest.mark.parametrize("kind,coord", [("mau", "E17"), ("giu", "D15")])
def test_blank_cell_gives_none_after_recalc(tmp_path, kind, coord):
    results = []
    for name, blank in (("day", False), ("trong", True)):
        work = tmp_path / name
        (work / "out").mkdir(parents=True)
        p = filled(work)
        if blank:
            wb = openpyxl.load_workbook(p)
            sheet = next(s for s, c, _l, _e in plt_refs(wb, kind) if c == coord)
            wb[sheet][coord] = None
            wb.save(p)
        data = load_gp(recalc(work / "a.xlsx", work / "out"))
        results.append(next(s for s in data.solutions if s.entry_id == SID))
    full, empty = results
    assert full.save_elec_kwh is not None and full.save_cost is not None
    assert empty.save_elec_kwh is None and empty.save_cost is None


@pytest.mark.parametrize("blank", [None, "", "abc"])
def test_blank_keep_cell_warns(tmp_path, blank):
    p = filled(tmp_path)
    assert not any("còn trống" in w for w in load_gp(p).warnings)
    wb = openpyxl.load_workbook(p)
    sheet, coord, label, example = keep_refs(wb)[0]
    assert wb[sheet][coord].value == example
    wb[sheet][coord] = blank
    wb.save(p)
    (note,) = solution_note(p)
    assert f"còn trống 1 ô bắt buộc ({label})." in note


def test_edited_keep_cell_is_silent(tmp_path):
    p = filled(tmp_path)
    before = load_gp(p).warnings
    wb = openpyxl.load_workbook(p)
    sheet, coord, _label, example = keep_refs(wb)[0]
    wb[sheet][coord] = example + 1
    wb.save(p)
    assert load_gp(p).warnings == before


def test_old_plt_without_keep_rows_still_reads(tmp_path):
    p = filled(tmp_path)
    new = load_gp(p)
    wb = openpyxl.load_workbook(p)
    keep = keep_refs(wb)
    plt = wb["_PLT"]
    for r in range(plt.max_row, 2, -1):
        if plt.cell(r, 1).value == "giu":
            plt.delete_rows(r)
    assert keep and not keep_refs(wb)
    wb.save(p)
    old = load_gp(p)
    assert old.plt and old.warnings == new.warnings
    assert [(s.entry_id, s.sheet) for s in old.solutions] == \
        [(s.entry_id, s.sheet) for s in new.solutions]
    wb[keep[0][0]][keep[0][1]] = None          # file cũ không theo dõi ô này
    wb.save(p)
    assert load_gp(p).warnings == new.warnings


# ══════════════════════ sửa cấu trúc file như Excel ══════════════════════
# openpyxl không tự sửa công thức khi đổi tên/xoá sheet, chèn/xoá dòng nên làm thay Excel.

REF = re.compile(r"(?:'((?:[^']|'')+)'|\b([A-Za-z_]\w*))!\$?([A-Z]{1,3})\$?(\d+)"
                 r"(?::\$?([A-Z]{1,3})\$?(\d+))?|(?<![A-Za-z_!.'\d:])\$?([A-Z]{1,3})\$?(\d+)(?![\w(!])")


def rewrite(wb, fn):
    """fn(sheet, hàng) -> (sheet mới, hàng mới) hoặc None (#REF!)."""
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if not (isinstance(cell.value, str) and cell.value.startswith("=")):
                    continue

                def sub(m, here=ws.title):
                    if m.group(7):
                        new = fn(here, int(m.group(8)))
                        return f"{m.group(7)}{new[1]}" if new else "#REF!"
                    name = (m.group(1) or m.group(2)).replace("''", "'")
                    a = fn(name, int(m.group(4)))
                    if not a:
                        return "#REF!"
                    quoted = a[0].replace("'", "''")
                    text = f"'{quoted}'!{m.group(3)}{a[1]}"
                    if m.group(5):
                        b = fn(name, int(m.group(6)))
                        text += f":{m.group(5)}{b[1]}" if b else ":#REF!"
                    return text

                cell.value = REF.sub(sub, cell.value)


def snapshot(path):
    data = load_gp(path)
    return {s.entry_id or s.key: (s.sheet, [w for w in data.warnings
                                             if w.startswith(f"Giải pháp {s.index} '")
                                             and "còn trống" in w])
            for s in data.solutions}


def anonymize(wb):
    """Đặt lại mọi tên giải pháp để bộ đọc chỉ còn cách ghép theo _PLT."""
    ws = wb["Tong hop"]
    plt = wb["_PLT"]
    rows = {}
    for r in range(3, plt.max_row + 1):
        if plt.cell(r, 1).value == "tt":
            row = int(re.search(r"(\d+)$", plt.cell(r, 4).value).group(1))
            ws.cell(row, 3).value = f"Tên mới {row}"
            rows[plt.cell(r, 2).value] = row
    return rows


@pytest.fixture
def book(tmp_path):
    p = build(tmp_path, IDS)
    wb = openpyxl.load_workbook(p)
    rows = anonymize(wb)
    wb.save(p)
    before = snapshot(p)
    assert set(before) == set(rows) and len(before) == 4
    assert all(sheet for sheet, _w in before.values())
    assert len({sheet for sheet, _w in before.values()}) == 4
    return p, openpyxl.load_workbook(p), rows, before


def test_rename_sheet(book):
    p, wb, _rows, before = book
    old, new = before[IDS[1]][0], "Bảng tôi đặt lại"
    wb[old].title = new
    rewrite(wb, lambda s, r: (new if s == old else s, r))
    wb.save(p)
    after = snapshot(p)
    assert after == {**before, IDS[1]: (new, after[IDS[1]][1])}
    assert [w.split("': ")[1] for w in after[IDS[1]][1]] == \
        [w.split("': ")[1] for w in before[IDS[1]][1]]


def test_delete_solution_sheet(book):
    p, wb, _rows, before = book
    gone = before[IDS[1]][0]
    del wb[gone]
    rewrite(wb, lambda s, r: None if s == gone else (s, r))
    wb.save(p)
    after = snapshot(p)
    assert after[IDS[1]][0] in (None, "")
    for key in before:
        if key != IDS[1]:
            assert after[key] == before[key]
    assert any("đã bị xoá" in w for w in load_gp(p).warnings)


@pytest.mark.parametrize("op", ["insert", "delete"])
def test_rows_changed_in_summary(book, op):
    p, wb, rows, before = book
    ws, at = wb["Tong hop"], rows[IDS[1]]
    step = 1 if op == "insert" else -1

    def move(s, r):
        if s != ws.title:
            return s, r
        if op == "delete" and r == at:
            return None
        return s, r + step if (r >= at if op == "insert" else r > at) else r

    rewrite(wb, move)
    (ws.insert_rows if op == "insert" else ws.delete_rows)(at)
    wb.save(p)
    after = snapshot(p)
    expect = {k: v for k, v in before.items() if op == "insert" or k != IDS[1]}
    assert after == expect


def test_row_inserted_in_solution_sheet(book):
    p, wb, _rows, before = book
    name = before[IDS[0]][0]
    rewrite(wb, lambda s, r: (s, r + 1 if s == name and r >= 3 else r))
    wb[name].insert_rows(3)
    wb.save(p)
    assert snapshot(p) == before


def test_filled_cells_followed_after_row_insert(tmp_path):
    p = filled(tmp_path)
    wb = openpyxl.load_workbook(p)
    (tt,) = [x for x in load_gp(p).solutions if x.entry_id == SID]
    rows = [int(re.sub(r"\D", "", c)) for s, c, _l, _e in plt_refs(wb, "nhap") if s == tt.sheet]
    at = min(rows)
    old = wb["_PLT"]["C3"].value, [c.value for c in wb["_PLT"]["C"]]
    rewrite(wb, lambda s, r: (s, r + 1 if s == tt.sheet and r >= at else r))
    wb[tt.sheet].insert_rows(at)
    assert [c.value for c in wb["_PLT"]["C"]] != old[1]        # tham chiếu _PLT đã dời
    wb.save(p)
    assert not any("còn trống" in w for w in load_gp(p).warnings)


# ══════════════════════ Vòng 4 ══════════════════════

def gp1_notes(data):
    return [w for w in data.warnings if w.startswith("Giải pháp 1 '") and "còn trống" in w]


def gp1_recalc(tmp_path, blank):
    """File đã điền đủ, xoá (tuỳ chọn) một ô của sheet GP1 rồi cho LibreOffice tính lại."""
    (tmp_path / "out").mkdir(parents=True)
    p = filled(tmp_path)
    if blank:
        wb = openpyxl.load_workbook(p)
        wb[gp_workbook.GP1_SHEET][blank] = None
        wb.save(p)
    data = load_gp(recalc(tmp_path / "a.xlsx", tmp_path / "out"))
    return data, next(s for s in data.solutions if s.noi_vi)


GP1_FIELDS = ("rate", "save_elec_kwh", "save_toe", "save_co2", "save_cost", "invest",
              "payback_months")


@pytest.mark.skipif(not SOFFICE, reason="không có LibreOffice")
@pytest.mark.parametrize("coord,label,cleared", [
    ("D7", "Tỷ lệ tiết kiệm",
     {"rate", "save_elec_kwh", "save_toe", "save_co2", "save_cost", "payback_months"}),
    ("D13", "Tổng đầu tư", {"invest", "payback_months"}),
])
def test_gp1_blank_keep_cell(tmp_path, coord, label, cleared):
    full_data, full = gp1_recalc(tmp_path / "day", None)
    assert gp1_notes(full_data) == []
    assert all(getattr(full, f) is not None for f in GP1_FIELDS)

    data, sol = gp1_recalc(tmp_path / "trong", coord)
    (note,) = gp1_notes(data)
    assert f"còn trống 1 ô bắt buộc ({label})" in note
    for f in GP1_FIELDS:
        assert (getattr(sol, f) is None) == (f in cleared), f
    # ngoài cảnh báo ô trống, giải pháp khác không bị ảnh hưởng
    assert solution_value(data) == solution_value(full_data)


def solution_value(data):
    s = next(s for s in data.solutions if s.entry_id == SID)
    return [getattr(s, f) for f in GP1_FIELDS]


def test_gp1_untouched_file_has_no_blank_warning(tmp_path):
    assert gp1_notes(load_gp(filled(tmp_path))) == []


def sample_count(path):
    """Số ô 'mau' được báo còn giữ số ví dụ của giải pháp SID."""
    for note in solution_note(path):
        if "còn nguyên số ví dụ" in note:
            return len(plt_refs(openpyxl.load_workbook(path), "mau"))
        m = re.search(r"còn (\d+)/\d+ ô giữ số ví dụ", note)
        if m:
            return int(m.group(1))
    return 0


def with_sample(tmp_path, cell_value, example):
    """File đã điền, ô 'mau' đầu tiên mang số cell_value còn _PLT ghi ví dụ example."""
    p = filled(tmp_path)
    wb = openpyxl.load_workbook(p)
    sheet, coord, _label, _ex = plt_refs(wb, "mau")[0]
    wb[sheet][coord] = cell_value
    plt = wb["_PLT"]
    r = next(r for r in range(3, plt.max_row + 1) if plt.cell(r, 1).value == "mau")
    plt.cell(r, 6).value = example
    wb.save(p)
    return p, len(plt_refs(wb, "mau"))


def test_exact_sample_is_kept(tmp_path):
    p, total = with_sample(tmp_path, 0.85, 0.85)
    assert sample_count(p) == total


def test_edited_third_decimal_is_not_sample(tmp_path):
    p, total = with_sample(tmp_path, 0.853, 0.85)
    assert sample_count(p) == total - 1
