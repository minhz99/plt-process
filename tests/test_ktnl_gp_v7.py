# -*- coding: utf-8 -*-
"""Vòng 7: GP52-54 chỉ tính tổn thất cáp và máy biến áp; câu chữ Word khi không hoàn vốn.

Công thức kiểm viết độc lập theo kế hoạch; phần tính bằng LibreOffice tự skip khi máy không có.
"""
from __future__ import annotations

import subprocess
from unittest.mock import MagicMock

import openpyxl
import pytest
from docx import Document

from modules.ktnl import finance, gen_gp, gp_workbook, loader_gp
from tests.test_ktnl_gp_calc import INFO, SOFFICE, TPL, _json, _key
from tests.test_ktnl_gp_workbook import fill

SHEETS = ["GP52", "GP53", "GP54"]
needs_office = pytest.mark.skipif(SOFFICE is None, reason="không có LibreOffice")


def _specs():
    return {c["sheet"]: (sid, c) for sid, c in _json("gp_calc.json")["solutions"].items()}


# hai bộ số: ví dụ của file và một bộ khác hẳn (đổi cả giờ, hệ số, tổn hao bộ lọc, tỷ giá)
ALT_INFO = {"D6": 25000, "D9": 2300, "D106": 280}
ALT = {
    "GP52": {"D8": 16, "E8": 18, "F8": 20, "D10": 70, "E10": 60, "F10": 90,
             "D12": 1600, "E12": 800, "F12": 2000, "D13": 420, "E13": 210, "F13": 630,
             "D14": 45, "E14": 62, "F14": 28, "D15": 3, "E15": 1.5, "F15": 2.5,
             "D16": 1.2, "E16": 0.8, "F16": 1.6, "D20": 8, "E20": 12, "F20": 5,
             "D21": 0.4, "E21": 0.3, "F21": 0.9, "E53": 25},
    "GP53": {"D8": 18, "D10": 65, "E10": 75, "D12": 90, "E12": 55, "D13": 61, "E13": 33,
             "D14": 55, "E14": 40, "D15": 4, "E15": 3, "D16": 2, "E16": 1.5,
             "D20": 9, "E20": 11, "D21": 0.2, "E21": 0.1, "E52": 22},
    "GP54": {"D7": 20, "D9": 70, "D11": 250, "D12": 190, "D13": 48, "D14": 3.5, "D15": 1.8,
             "D19": 7, "D20": 0.6},
}


def expected(sheet, v, info):
    """(kWh trước, kWh sau, đầu tư triệu) tính từ nguyên lý, không đọc công thức Excel."""
    days, rate = info["D106"], info["D6"]
    before = after = 0.0
    if sheet == "GP54":
        columns = [("D", v["D7"], v["D9"], v["D12"], v["D13"], v["D14"], v["D15"], v["D19"],
                    v["D20"])]
    else:
        columns = []
        for c in ("DEF" if sheet == "GP52" else "DE"):
            hours = v[f"{c}8"] if sheet == "GP52" else v["D8"]
            columns.append((c, hours, *(v[f"{c}{r}"] for r in (10, 13, 14, 15, 16, 20, 21))))
    for _c, hours, use, power, thd1, cable, trafo, thd2, filt in columns:
        loss1 = power * (cable + trafo) / 100
        loss2 = loss1 * (1 + (thd2 / 100) ** 2) / (1 + (thd1 / 100) ** 2)
        run = hours * days * use / 100
        before += power * run
        after += (power - loss1 + loss2 + filt) * run
    if sheet == "GP54":
        filters = v["D11"] * rate / 1e6 * 55
        invest = filters * 1.10 * 1.12
    elif sheet == "GP53":
        filters = (v["D12"] + v["E12"]) * rate / 1e6 * 70
        invest = (filters + 2 * v["E52"]) * 1.12 * 1.13
    else:
        filters = sum(v[f"{c}13"] for c in "DEF") * rate / 1e6 * 50 * 2
        invest = (filters + 3 * v["E53"]) * 1.12 * 1.13
    return before, after, invest


def _values(name, spec):
    """Số của một lượt tính: ô trong inputs, thay bằng bộ ALT khi name == 'alt'."""
    values = {c: i[2] for c, i in spec["inputs"].items()}
    if name == "alt":
        values.update(ALT[spec["sheet"]])
    return values


def _info(name):
    info = {c: i[1] for c, i in _json("gp_calc.json")["info"].items()}
    return {**info, **(ALT_INFO if name == "alt" else {})}


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    if SOFFICE is None:
        pytest.skip("không có LibreOffice")
    base = tmp_path_factory.mktemp("v7")
    paths = []
    for name in ("base", "alt", "blank"):
        wb = openpyxl.load_workbook(TPL / "gp_calc.xlsx")
        for coord, value in _info(name).items():
            wb[INFO][coord] = value
        for sheet in SHEETS:
            spec = _specs()[sheet][1]
            for coord, value in _values(name, spec).items():
                blank = name == "blank" and spec["inputs"][coord][1] != "giu"
                wb[sheet][coord] = None if blank else value
        paths.append(base / f"{name}.xlsx")
        wb.save(paths[-1])
    subprocess.run([SOFFICE, f"-env:UserInstallation={(base / 'profile').as_uri()}",
                    "--headless", "--convert-to", "xlsx", "--outdir", str(base / "out"),
                    *map(str, paths)], check=True, capture_output=True, timeout=400)
    return {n: openpyxl.load_workbook(base / "out" / f"{n}.xlsx", data_only=True)
            for n in ("base", "alt", "blank")}


def _errors(ws):
    return [(c.coordinate, c.value) for row in ws.iter_rows() for c in row
            if isinstance(c.value, str) and c.value.startswith(("#", "Err:"))]


def test_alt_set_changes_every_input():
    for sheet in SHEETS:
        inputs = _specs()[sheet][1]["inputs"]
        need = {c for c, i in inputs.items() if i[1] in ("nhap", "mau")
                and c[0] != {"GP52": "G", "GP53": "F"}.get(sheet)}
        assert need <= set(ALT[sheet])
        assert all(ALT[sheet][c] != inputs[c][2] for c in need)


@pytest.mark.parametrize("name", ["base", "alt"])
@pytest.mark.parametrize("sheet", SHEETS)
def test_numbers_match_independent_formulas(runs, name, sheet):
    specs = {s: c for s, (_sid, c) in _specs().items()}
    wb = runs[name]
    before, after, invest = expected(sheet, _values(name, specs[sheet]), _info(name))
    kwh = before - after
    assert _errors(wb[sheet]) == []
    assert kwh > 0
    assert _key(wb, specs, sheet, "elec") == pytest.approx(kwh, rel=1e-6)
    assert _key(wb, specs, sheet, "cost") == pytest.approx(kwh * _info(name)["D9"] / 1e6,
                                                           rel=1e-6)
    assert _key(wb, specs, sheet, "invest") == pytest.approx(invest, rel=1e-6)
    assert _key(wb, specs, sheet, "toe") == pytest.approx(kwh * 0.0001543, rel=1e-6)
    assert _key(wb, specs, sheet, "co2") == pytest.approx(kwh / 1000 * 0.6187, rel=1e-6)


def test_plan_hand_check(runs):
    specs = {s: c for s, (_sid, c) in _specs().items()}
    assert _key(runs["base"], specs, "GP54", "elec") == pytest.approx(1748, abs=1)
    assert runs["base"]["GP53"]["D27"].value == pytest.approx(1711, abs=1)


@pytest.mark.parametrize("sheet", SHEETS)
def test_blank_inputs_have_no_error(runs, sheet):
    """Bỏ trống mọi ô nhập thì đầu tư bằng 0: chỉ B/C (chia cho chi phí 0) được lỗi, như bản cũ."""
    ws = runs["blank"][sheet]
    ratio = {r for r in range(1, ws.max_row + 1)
             if any(k in str(ws.cell(r, 2).value) for k in ("lợi ích/chi phí", "PV(B) / PV(C)"))}
    assert len(ratio) == 2
    assert [e for e in _errors(ws) if ws[e[0]].row not in ratio] == []


@needs_office
def test_large_filter_loss_gives_negative_saving_and_word(tmp_path):
    specs = _specs()
    ids = [specs[s][0] for s in SHEETS]
    built = gp_workbook.build_workbook(ids, str(tmp_path / "a.xlsx"))
    fill(built, tmp_path / "filled.xlsx")
    wb = openpyxl.load_workbook(tmp_path / "filled.xlsx")
    [ws] = [w for w in wb if w["B20"].value == "Công suất tổn hao của bộ lọc"]
    ws["D20"] = 50
    wb.save(tmp_path / "filled.xlsx")
    subprocess.run([SOFFICE, f"-env:UserInstallation={(tmp_path / 'p').as_uri()}", "--headless",
                    "--convert-to", "xlsx", "--outdir", str(tmp_path / "out"),
                    str(tmp_path / "filled.xlsx")], check=True, capture_output=True, timeout=240)
    out = str(tmp_path / "out" / "filled.xlsx")
    data = loader_gp.load_gp(out, strict=True)
    [bad] = [s for s in data.solutions if s.entry_id == ids[2]]
    assert bad.save_cost < 0 and bad.invest > 0
    gen_gp.generate_gp(out, str(tmp_path / "gp.docx"))
    text = "\n".join(p.text for p in Document(str(tmp_path / "gp.docx")).paragraphs)
    assert "Giải pháp chưa đạt hiệu quả đầu tư theo các chỉ tiêu tính toán." in text
    assert "các giải pháp số 2, 3 và 4 chưa đạt hiệu quả đầu tư" in text
    assert f"giải pháp làm chi phí năng lượng tăng {gen_gp.vn_num(-bad.save_cost, 1)} triệu" in text
    assert "IRR -" not in text and "IRR −" not in text
    assert "bình quân -" not in text and "bình quân −" not in text


# ═════════════ Câu chữ Word ═════════════

OLD_FEASIBLE = ("Tuy nhiên, theo đánh giá của chúng tôi, các giải pháp tiết kiệm năng lượng đã đề "
                "xuất ở trên là khả thi về mặt kỹ thuật cũng như có độ hấp dẫn về hiệu quả đầu tư.")
OLD_OPENING = ("Các giải pháp tiết kiệm năng lượng được đề xuất trong báo cáo đều có tiềm năng mang "
               "lại hiệu quả kinh tế và lợi ích thiết thực cho Công ty. Tuy nhiên, ")
GOOD, BAD, LOSS = (100, 60), (100, 5), (100, -6)      # (đầu tư, tiết kiệm) triệu VNĐ


def _solution(index, invest, cost):
    return loader_gp.Solution(
        index=index, name=f"Giải pháp thử {index}", group=2, invest=invest, save_cost=cost,
        save_elec_kwh=cost * 500, save_toe=1.0, save_co2=1.0,
        finance=finance.analyse(invest, cost) if cost > 0 else None)


def _paragraphs(*pairs):
    data = loader_gp.GpData(solutions=[_solution(i, *p) for i, p in enumerate(pairs, 1)])
    b = MagicMock()
    gen_gp._write_summary_section(b, data, "1.2")
    gen_gp._write_conclusion(b, data, "7.3", 500.0, "năm 2025")
    for s in data.solutions:
        gen_gp._write_finance_remark(b, s)
    return [c.args[0] for c in b.para.call_args_list]


def test_all_profitable_keeps_old_sentences():
    text = _paragraphs(GOOD, GOOD)
    assert OLD_FEASIBLE in text
    assert any(p.startswith(OLD_OPENING) for p in text)
    assert not any("chưa đạt hiệu quả" in p for p in text)


@pytest.mark.parametrize("pairs, which, others, opening", [
    ([BAD, GOOD, GOOD], "giải pháp số 1", True, "Phần lớn các giải pháp"),
    ([GOOD, BAD], "giải pháp số 2", True,                       # đúng một nửa
     "Các giải pháp tiết kiệm năng lượng được đề xuất trong báo cáo có mức"),
    ([BAD, GOOD, LOSS], "các giải pháp số 1 và 3", True,
     "Các giải pháp tiết kiệm năng lượng được đề xuất trong báo cáo có mức"),
    ([BAD, BAD, LOSS], "các giải pháp số 1, 2 và 3", False,
     "Các giải pháp tiết kiệm năng lượng được đề xuất trong báo cáo có mức"),
])
def test_weak_solutions_are_named(pairs, which, others, opening):
    text = _paragraphs(*pairs)
    assert OLD_FEASIBLE not in text
    [feasible] = [p for p in text if "khả thi về mặt kỹ thuật" in p]
    if others:
        assert f"Riêng {which} chưa đạt hiệu quả đầu tư" in feasible
    else:                               # mọi giải pháp đều chưa đạt: không nói "Riêng"
        assert "Tuy nhiên, các giải pháp này chưa đạt hiệu quả đầu tư" in feasible
        assert "Riêng " not in feasible
    assert ("Các giải pháp còn lại" in feasible) is others
    assert any(p.startswith(opening) for p in text)
    assert not any(p.startswith(OLD_OPENING) for p in text)


@pytest.mark.parametrize("pair", [LOSS, (100, 0)])
def test_no_saving_still_has_verdict(pair):
    [verdict] = [p for p in _paragraphs(pair) if p.startswith("Như vậy")]
    assert verdict.endswith("Giải pháp chưa đạt hiệu quả đầu tư theo các chỉ tiêu tính toán.")
    assert not any(k in verdict for k in ("hoàn vốn", "NPV", "IRR", "lợi ích/chi phí"))
    assert not any("bình quân −" in p or "bình quân -" in p for p in _paragraphs(pair))
    if pair[1] < 0:
        assert "giải pháp làm chi phí năng lượng tăng 6,0 triệu VNĐ/năm." in verdict
        assert "tiết kiệm" not in verdict
    else:
        assert "giải pháp tiết kiệm 0" in verdict and "chi phí năng lượng tăng" not in verdict


def test_all_weak_single_solution():
    [feasible] = [p for p in _paragraphs(LOSS) if "khả thi về mặt kỹ thuật" in p]
    assert "Tuy nhiên, giải pháp này chưa đạt hiệu quả đầu tư" in feasible


def test_weak_is_named_when_another_solution_has_no_numbers():
    data = loader_gp.GpData(solutions=[
        _solution(1, *BAD), loader_gp.Solution(index=2, name="Chưa có số liệu", group=2)])
    b = MagicMock()
    gen_gp._write_summary_section(b, data, "1.2")
    [feasible] = [c.args[0] for c in b.para.call_args_list
                  if "khả thi về mặt kỹ thuật" in c.args[0]]
    assert "Riêng giải pháp số 1 chưa đạt hiệu quả đầu tư" in feasible
    assert "Các giải pháp còn lại" not in feasible


@pytest.mark.parametrize("sheet, total, formula", [
    ("GP52", "G21", "=SUM(D21:F21)"), ("GP53", "F21", "=SUM(D21:E21)")])
def test_filter_loss_total_cell(sheet, total, formula):
    assert openpyxl.load_workbook(TPL / "gp_calc.xlsx")[sheet][total].value == formula


@pytest.mark.parametrize("sheet, total", [("GP52", "G21"), ("GP53", "F21")])
def test_filter_loss_total_value(runs, sheet, total):
    spec = _specs()[sheet][1]
    for name in ("base", "alt"):
        values = _values(name, spec)
        want = sum(values[f"{c}21"] for c in ("DEF" if sheet == "GP52" else "DE"))
        assert runs[name][sheet][total].value == pytest.approx(want)


def test_negative_irr_is_not_written():
    assert finance.analyse(*BAD).irr < 0
    [verdict] = [p for p in _paragraphs(BAD) if p.startswith("Như vậy")]
    assert "NPV đạt" in verdict and "IRR" not in verdict
