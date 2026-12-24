# -*- coding: utf-8 -*-
"""Nghiệm thu vòng 11b: GP93-GP96 (lạnh công nghiệp).

Tính bằng `gp_engine.compute` (không cần LibreOffice); công thức vật lý viết độc lập ở đây.
"""
from __future__ import annotations

import json
import re

import openpyxl
import pytest

from modules.ktnl import catalog, gp_engine, gp_suggest

IDS = {
    "GP93": "lanh-10---ha-ap-suat-ngung-theo-thoi-tiet",
    "GP94": "lanh-11---bien-tan-may-nen-lanh-truc-vit",
    "GP95": "lanh-12---thu-hoi-nhiet-may-nen-lanh",
    "GP96": "lanh-13---xa-bang-theo-nhu-cau",
}
NEW_V12 = list(IDS)
OM_LIFE = {"GP93": (2, 10), "GP94": (2, 10), "GP95": (2, 10), "GP96": (2, 8)}

# bộ số thứ hai: đổi cả ô 'nhap' lẫn hệ số 'giu' và thông tin chung
INFO_ALT = {"D9": 2300, "D11": 21500, "D106": 330, "D107": 18}
ALT = {
    "GP93": {"D10": 45, "D12": 220, "D14": 5.5, "D15": 2.2, "D16": 12500, "E25": 310},
    "GP94": {"D10": 70, "D12": 315, "D13": 55, "D14": 71, "D16": 94, "E26": 520, "E27": 90},
    "GP95": {"D10": 70, "D12": 260, "D13": 2.4, "D14": 80, "D16": 14, "D17": 65, "D18": 2.2,
             "E30": 850},
    "GP96": {"D10": 75, "D12": 340, "D14": 2.2, "E23": 165},
}


def _json(name):
    with open(gp_engine.gp_workbook.CALC_DIR + "/" + name, encoding="utf-8") as f:
        return json.load(f)


def calc_specs():
    return {c["sheet"]: c for c in _json("gp_calc.json")["solutions"].values()}


def examples(sheet):
    return {c: v[2] for c, v in calc_specs()[sheet]["inputs"].items() if v[1] in ("nhap", "giu")}


def info_examples():
    return {c: v[1] for c, v in _json("gp_calc.json")["info"].items()}


def run(tmp_path, sheet, nhap, info=None):
    """(kết quả của giải pháp, sheet đã tính)."""
    out = str(tmp_path / f"{sheet}.xlsx")
    res = gp_engine.compute([{"id": IDS[sheet], "nhom": 2, "nhap": nhap}],
                            info={**info_examples(), **(info or {})}, out_path=out)
    [sol] = [s for s in res["giai_phap"] if s["id"] == IDS[sheet]]
    wb = openpyxl.load_workbook(out, data_only=True)
    [ws] = [w for w in wb if str(w["B3"].value or "") == sol["ten"]]
    return sol, ws


def errors(ws):
    return [(c.coordinate, c.value) for row in ws.iter_rows() for c in row
            if isinstance(c.value, str) and c.value.startswith(("#", "Err:"))]


def physics(sheet, v, info):
    """(điện kWh/năm, dầu DO lít/năm, đầu tư triệu đồng) từ nguyên lý vật lý."""
    hours = info["D106"] * info["D107"] * v["D10"] / 100       # giờ áp dụng trong năm
    if sheet == "GP93":
        saved = v["D12"] * v["D14"] * v["D15"] / 100 * hours
        return saved - v["D16"], 0, v["E25"]
    if sheet == "GP94":
        slide_kw = v["D12"] * v["D14"] / 100
        vsd_kw = v["D12"] * v["D13"] / 100 / (v["D16"] / 100)
        return (slide_kw - vsd_kw) * hours, 0, v["E26"] + v["E27"]
    if sheet == "GP95":
        rejected = v["D12"] + v["D12"] * v["D13"]              # kW nhiệt thải = điện + lạnh
        useful_kj = rejected * v["D16"] / 100 * v["D17"] / 100 * hours * 3600
        oil_kg = useful_kj / (42705 * v["D14"] / 100)
        return -v["D18"] * hours, oil_kg / 850 * 1000, v["E30"]
    return v["D12"] * v["D14"] / 100 * hours, 0, v["E23"]


def check(sol, sheet, nhap, info):
    elec, litres, invest = physics(sheet, nhap, info)
    oil_t = litres * 850 / 1000 / 1000
    got = sol["ket_qua"]
    assert sol["du"] and not sol["loi"]
    assert got["dien_kwh"] == pytest.approx(elec, rel=1e-6)
    if litres:
        assert got["nhien_lieu"] == pytest.approx(litres, rel=1e-6)
        assert got["don_vi_nhien_lieu"] == "lít/năm"
    else:
        assert got["nhien_lieu"] in (None, 0, "")
    assert got["toe"] == pytest.approx(oil_t * 42705 / 41868 + elec * 0.0001543, rel=1e-6)
    assert got["co2"] == pytest.approx(
        oil_t * 73000 * 42705 / 1e9 + elec / 1000 * 0.6187, rel=1e-6)
    cost = (elec * info["D9"] + litres * info["D11"]) / 1e6
    assert got["tiet_kiem"] == pytest.approx(cost, rel=1e-6)
    assert got["dau_tu"] == pytest.approx(invest, rel=1e-6)
    if cost > 0:
        assert got["hoan_von_thang"] == pytest.approx(invest / cost * 12, rel=1e-6)


# ═════════════ tính toán ═════════════

@pytest.mark.parametrize("sheet", NEW_V12)
def test_example_inputs(tmp_path, sheet):
    nhap = examples(sheet)
    sol, ws = run(tmp_path, sheet, nhap)
    check(sol, sheet, nhap, info_examples())
    assert sol["ket_qua"]["tiet_kiem"] > 0
    om_rate, life = OM_LIFE[sheet]
    values = {str(r[1].value): r[3].value for r in ws.iter_rows() if r[1].value}
    assert values["Chi phí vận hành, bảo dưỡng mỗi năm"] == pytest.approx(
        sol["ket_qua"]["dau_tu"] * om_rate / 100)
    assert [v for k, v in values.items() if k.startswith("Tuổi thọ")] == [life]
    assert errors(ws) == []


@pytest.mark.parametrize("sheet", NEW_V12)
def test_physics_other_inputs(tmp_path, sheet):
    v = ALT[sheet]
    spec = calc_specs()[sheet]["inputs"]
    assert set(v) >= {c for c, i in spec.items() if i[1] == "nhap"}
    assert all(v[c] != spec[c][2] for c in v)
    nhap = {**examples(sheet), **v}
    info = {**info_examples(), **INFO_ALT}
    sol, ws = run(tmp_path, sheet, nhap, INFO_ALT)
    check(sol, sheet, nhap, info)
    assert errors(ws) == []


def test_gp94_near_full_load_saves_negative(tmp_path):
    nhap = {**examples("GP94"), "D13": 95, "D14": 97}
    assert physics("GP94", nhap, info_examples())[0] < 0
    sol, ws = run(tmp_path, "GP94", nhap)
    check(sol, "GP94", nhap, info_examples())
    assert sol["ket_qua"]["dien_kwh"] < 0 and sol["ket_qua"]["tiet_kiem"] < 0
    assert errors(ws) == []


@pytest.mark.parametrize("sheet", NEW_V12)
def test_blank_inputs_have_no_error(tmp_path, sheet):
    sol, ws = run(tmp_path, sheet, {})
    assert not sol["du"] and sol["thieu"] and not sol["loi"]
    assert sol["ket_qua"]["tiet_kiem"] is None
    assert errors(ws) == []


@pytest.mark.parametrize("sheet", NEW_V12)
def test_template_leaves_nhap_blank(sheet):
    book = openpyxl.load_workbook(gp_engine.gp_workbook.CALC_DIR + "/gp_calc.xlsx")
    spec = calc_specs()[sheet]["inputs"]
    assert all(book[sheet][c].value is None for c, i in spec.items() if i[1] == "nhap")


@pytest.mark.parametrize("sheet", NEW_V12)
def test_wrong_input_is_rejected(tmp_path, sheet):
    sol, _ = run(tmp_path, sheet, {**examples(sheet), "D12": "mười kW"})
    assert sol["loi"] and not sol["du"]
    assert sol["ket_qua"]["toe"] is None and sol["ket_qua"]["tiet_kiem"] is None


# ═════════════ thư viện và mô tả ═════════════

def test_position_in_order():
    order = _json("gp_catalog.json")["order"]
    start = order.index("lanh-09---thay-chiller-hieu-suat-cao") + 1
    assert order[start:start + 4] == [IDS[s] for s in NEW_V12]
    assert [e["id"] for e in catalog.load_catalog()["solutions"]] == order


@pytest.mark.parametrize("sheet", NEW_V12)
def test_narrative_convention(sheet):
    sid = IDS[sheet]
    narr = _json("gp_narrative.json")
    rec = narr["items"][sid]
    assert narr["by_catalog"][sid] == sid == rec["catalog_id"]
    name = next(e["name"] for e in _json("gp_catalog.json")["solutions"] if e["id"] == sid)
    assert rec["title"] == name
    assert [b["t"] for b in rec["hien_trang"]] == ["p", "p"]
    assert not re.search(r"\d", json.dumps([b["text"] for b in rec["hien_trang"]],
                                           ensure_ascii=False))
    assert [b["text"] for b in rec["de_xuat"] if b["t"] == "h"] == [
        "Nguyên lý kỹ thuật", "Cơ sở tiết kiệm năng lượng", "Nội dung thực hiện",
        "Lưu ý khi triển khai và vận hành"]
    assert rec["de_xuat"][-1]["t"] == "ph"
    assert [b["t"] for b in rec["de_xuat"]].count("ph") == 1


# ═════════════ gợi ý ═════════════

def suggest(devices=(), survey=()):
    res = gp_suggest.suggest({"thiet_bi": list(devices), "khao_sat": list(survey)})
    assert res["canh_bao"] == []
    return res


def offered(res):
    """id được gợi ý, kể cả phương án thay thế."""
    return {x for g in res["giai_phap"] for x in [g["id"], *g["thay_the"]]}


def compressor(he_thong="lanh", ten="Máy nén lạnh trục vít", **kw):
    return {"ten": ten, "he_thong": he_thong, "so_luong": 3, "p_dinh_muc_kw": 90,
            "p_do_kw": 70, "bien_tan": False, "tai_pct": 60, "gio_ngay": 24, **kw}


NEW_IDS = set(IDS.values())


def test_cold_compressor_gets_all_four():
    res = suggest([compressor()])
    assert NEW_IDS <= offered(res)
    cells = {g["id"]: g["nhap"] for g in res["giai_phap"]}
    for sheet in ("GP93", "GP95"):
        if IDS[sheet] in cells:
            assert cells[IDS[sheet]]["D12"] == 210


@pytest.mark.parametrize("he_thong", [None, "khac", "khi_nen", "chiller", "dieu_hoa"])
def test_other_system_gets_none(he_thong):
    assert not NEW_IDS & offered(suggest([compressor(he_thong)]))


def test_air_compressor_name_in_cold_system_gets_none():
    assert not NEW_IDS & offered(suggest([compressor(ten="Máy nén khí trục vít")]))


@pytest.mark.parametrize("change", [{"bien_tan": True}, {"tai_pct": 95}, {"tai_pct": 80}])
def test_gp94_excluded(change):
    got = offered(suggest([compressor(**change)]))
    assert IDS["GP94"] not in got
    assert IDS["GP93"] in got


def test_gp94_just_below_threshold():
    assert IDS["GP94"] in offered(suggest([compressor(tai_pct=79)]))


@pytest.mark.parametrize("sheet,sentence", [
    ("GP93", "Hệ thống kho lạnh giữ áp suất ngưng cố định cả ban đêm."),
    ("GP94", "Van trượt máy nén lạnh thường mở một phần."),
    ("GP95", "Nhiệt thải giàn ngưng của kho lạnh rất lớn."),
    ("GP96", "Dàn lạnh kho đông xả băng theo giờ."),
])
def test_suggest_from_survey(sheet, sentence):
    res = suggest(survey=[sentence])
    assert IDS[sheet] in offered(res)
    assert all(g["muc"] == "can_xac_nhan" for g in res["giai_phap"] if g["id"] == IDS[sheet])


@pytest.mark.parametrize("sheet,sentence", [
    ("GP94", "Máy nén lạnh chạy non tải."),
    ("GP95", "Chưa thu hồi nhiệt máy nén lạnh."),
    ("GP95", "Nhiệt thải máy nén lạnh đang xả bỏ."),
])
def test_suggest_from_survey_naming_cold_compressor(sheet, sentence):
    """Câu khớp đúng từ khoá `khao_sat` của luật phải gợi ý được giải pháp."""
    assert IDS[sheet] in offered(suggest(survey=[sentence]))


@pytest.mark.parametrize("sentence", [
    "Áp suất ngưng Chiller cố định.", "Dàn lạnh điều hòa bám tuyết, dàn lạnh đóng băng.",
    "Van trượt máy nén khí bị kẹt.", "Áp suất ngưng của Chiller cao."])
def test_other_cooling_sentences_do_not_suggest_industrial(sentence):
    assert not NEW_IDS & offered(suggest(survey=[sentence]))


@pytest.mark.parametrize("ten, vang", [
    ("Máy nén piston số 1", {"GP94"}), ("Bơm giải nhiệt máy nén", {"GP93", "GP94", "GP95", "GP96"}),
    ("Quạt giàn ngưng máy nén", {"GP93", "GP94", "GP95"})])
def test_unsuitable_cold_devices(ten, vang):
    assert not {IDS[s] for s in vang} & offered(suggest([compressor(ten=ten)]))
