# -*- coding: utf-8 -*-
"""Nghiệm thu vòng 11: GP89-GP92 và mã hệ thống "lanh".

Tính bằng `gp_engine.compute` (không cần LibreOffice); công thức vật lý viết độc lập ở đây.
"""
from __future__ import annotations

import json
import re

import openpyxl
import pytest

from modules.ktnl import catalog, gp_engine, gp_suggest
from tests.test_ktnl_gp_calc import _json

IDS = {
    "GP89": "quat-07---bien-tan-quat-thap-giai-nhiet",
    "GP90": "nlmt-04---den-duong-nang-luong-mat-troi",
    "GP91": "quat-08---bien-tan-do-may-thoi-khi",
    "GP92": "nlmt-05---nuoc-nong-mat-troi-thay-dien",
}
NEW_V11 = list(IDS)

# số kiểm tay trong kế hoạch (INFO: điện 2000 đ/kWh, 300 ngày, 24 giờ)
HAND = {"GP89": 7747.99, "GP90": 22173.75, "GP91": 15768, "GP92": 46585}
HAND_INVEST = {"GP89": 33 + 8, "GP90": 45 * (2.2 + 0.15), "GP91": 2 * 17.4 + 35 + 36,
               "GP92": 60 * 6}
OM_LIFE = {"GP89": (2, 8), "GP90": (5, 8), "GP91": (5, 8), "GP92": (2, 10)}

# bộ số thứ hai: đổi cả ô 'nhap' lẫn hệ số 'giu'
INFO_ALT = {"D9": 2300, "D106": 280, "D107": 16}
ALT = {
    "GP89": {"D10": 55, "D12": 3, "D13": 7.5, "D15": 62, "D16": 95, "D17": 6, "D18": 1200,
             "E28": 41, "E29": 9},
    "GP90": {"D7": 11.5, "D8": 340, "D10": 80, "D11": 250, "D13": 72, "D14": 83,
             "E23": 3.1, "E24": 0.2},
    "GP91": {"D7": 7200, "D9": 37, "D11": 28, "D12": 97, "E22": 40, "E23": 42, "E24": 50},
    "GP92": {"D7": 320, "D9": 8000, "D10": 60, "D11": 22, "D12": 85, "D14": 90, "D15": 4.8,
             "D16": 50, "D17": 900, "E29": 7},
}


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
    """(điện tiết kiệm kWh/năm, đầu tư triệu đồng) từ nguyên lý vật lý."""
    if sheet == "GP89":
        hours = info["D106"] * info["D107"] * v["D10"] / 100
        after = v["D13"] * (v["D15"] / 100) ** 3 / ((v["D16"] / 100) * (1 - v["D17"] / 100))
        return (v["D12"] * (v["D13"] - after) * hours - v["D18"],
                v["D12"] * v["E28"] + v["E29"])
    if sheet == "GP90":
        kwh = v["D10"] * v["D11"] / 1000 * v["D7"] * v["D8"] * v["D14"] / 100
        return kwh, v["D13"] * (v["E23"] + v["E24"])
    if sheet == "GP91":
        after = v["D9"] * (1 - v["D11"] / 100) / (v["D12"] / 100)
        return (v["D9"] - after) * v["D7"], 2 * v["E22"] + v["E23"] + v["E24"]
    need = v["D9"] * 4.186 * (v["D10"] - v["D11"]) / 3600 * v["D7"]     # kWh nhiệt/năm
    sun = v["D14"] * v["D15"] * v["D16"] / 100 * v["D7"]
    return min(need, sun) / (v["D12"] / 100) - v["D17"], v["D14"] * v["E29"]


def check(sol, kwh, invest, price):
    got = sol["ket_qua"]
    assert sol["du"] and not sol["loi"]
    assert got["dien_kwh"] == pytest.approx(kwh, rel=1e-6)
    assert got["toe"] == pytest.approx(kwh * 0.0001543, rel=1e-6)
    assert got["co2"] == pytest.approx(kwh / 1000 * 0.6187, rel=1e-6)
    assert got["tiet_kiem"] == pytest.approx(kwh * price / 1e6, rel=1e-6)
    assert got["dau_tu"] == pytest.approx(invest, rel=1e-6)
    assert got["nhien_lieu"] in (None, 0, "")


# ═════════════ tính toán ═════════════

@pytest.mark.parametrize("sheet", NEW_V11)
def test_hand_numbers(tmp_path, sheet):
    sol, ws = run(tmp_path, sheet, examples(sheet))
    assert info_examples()["D9"] == 2000
    check(sol, sol["ket_qua"]["dien_kwh"], HAND_INVEST[sheet], 2000)
    assert sol["ket_qua"]["dien_kwh"] == pytest.approx(HAND[sheet], abs=0.01)
    assert sol["ket_qua"]["hoan_von_thang"] == pytest.approx(
        HAND_INVEST[sheet] / (sol["ket_qua"]["dien_kwh"] * 2000 / 1e6) * 12, rel=1e-6)
    om_rate, life = OM_LIFE[sheet]
    values = {str(r[1].value): r[3].value for r in ws.iter_rows() if r[1].value}
    assert values["Chi phí vận hành, bảo dưỡng mỗi năm"] == pytest.approx(
        HAND_INVEST[sheet] * om_rate / 100)
    assert calc_specs()[sheet]["inputs"]
    assert life in [v for k, v in values.items() if k.startswith("Tuổi thọ")]
    assert errors(ws) == []


@pytest.mark.parametrize("sheet", NEW_V11)
def test_physics_other_inputs(tmp_path, sheet):
    v = ALT[sheet]
    spec = calc_specs()[sheet]["inputs"]
    assert set(v) >= {c for c, i in spec.items() if i[1] == "nhap"}
    assert all(v[c] != spec[c][2] for c in v)
    nhap = {**examples(sheet), **v}
    info = {**info_examples(), **INFO_ALT}
    sol, ws = run(tmp_path, sheet, nhap, INFO_ALT)
    check(sol, *physics(sheet, nhap, info), INFO_ALT["D9"])
    assert errors(ws) == []


def test_gp92_heat_is_capped_by_demand(tmp_path):
    nhap = {**examples("GP92"), "D14": 200}
    need = 5000 * 4.186 * 30 / 3600 * 365
    assert 200 * 4.3 * 0.45 * 365 > need
    sol, ws = run(tmp_path, "GP92", nhap)
    check(sol, need / 0.9 - 500, 200 * 6, 2000)
    assert errors(ws) == []
    # thêm diện tích không làm tăng tiết kiệm
    more, _ = run(tmp_path, "GP92", {**nhap, "D14": 400})
    assert more["ket_qua"]["dien_kwh"] == pytest.approx(sol["ket_qua"]["dien_kwh"])
    assert more["ket_qua"]["dau_tu"] == pytest.approx(2400)


def test_gp89_full_speed_saves_negative(tmp_path):
    sol, ws = run(tmp_path, "GP89", {**examples("GP89"), "D15": 100, "D18": 0})
    want = (3 - 3 / (0.96 * 0.92)) * 7200 * 0.7
    assert want < 0
    check(sol, want, 41, 2000)
    assert sol["ket_qua"]["tiet_kiem"] < 0
    assert errors(ws) == []


@pytest.mark.parametrize("sheet", NEW_V11)
def test_blank_inputs_have_no_error(tmp_path, sheet):
    sol, ws = run(tmp_path, sheet, {})
    assert not sol["du"] and sol["thieu"] and not sol["loi"]
    assert sol["ket_qua"]["tiet_kiem"] is None
    assert errors(ws) == []


@pytest.mark.parametrize("sheet", NEW_V11)
def test_template_leaves_nhap_blank(sheet):
    book = openpyxl.load_workbook(gp_engine.gp_workbook.CALC_DIR + "/gp_calc.xlsx")
    spec = calc_specs()[sheet]["inputs"]
    assert all(book[sheet][c].value is None for c, i in spec.items() if i[1] == "nhap")


def test_wrong_input_is_rejected(tmp_path):
    sol, _ = run(tmp_path, "GP91", {**examples("GP91"), "D9": "mười kW"})
    assert sol["loi"] and not sol["du"] and sol["ket_qua"]["dien_kwh"] is None


# ═════════════ thư viện và mô tả ═════════════

def test_position_in_order():
    order = _json("gp_catalog.json")["order"]
    for new, before in (("GP89", "quat-01---lap-bdk-on-off-quat-tgn"),
                        ("GP91", "quat-06---may-thoi-khi-turbo-xlnt"),
                        ("GP90", "nlmt-02---dien-mt"),
                        ("GP92", "nlmt-01---binh-nuoc-nong-nlmt")):
        assert order[order.index(before) + 1] == IDS[new]
    assert [e["id"] for e in catalog.load_catalog()["solutions"]] == order


@pytest.mark.parametrize("sheet", NEW_V11)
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


def dev(ten, he_thong, **kw):
    return {"ten": ten, "he_thong": he_thong, **kw}


CASES = {
    "GP89": dev("Quạt tháp giải nhiệt", "chiller", so_luong=2, p_do_kw=3, p_dinh_muc_kw=3.7,
                bien_tan=False, gio_ngay=24),
    "GP90": dev("Đèn đường", "chieu_sang", so_luong=45, gio_ngay=10, ngay_nam=365),
    "GP91": dev("Máy thổi khí", "nuoc_thai", so_luong=2, p_do_kw=5.4, bien_tan=False,
                gio_ngay=24),
    "GP92": dev("Bình nước nóng", "dien", so_luong=10, ngay_nam=365),
}
CELLS = {
    "GP89": {"D12": 2, "D13": 3},
    "GP90": {"D7": 10, "D8": 365, "D10": 45},
    "GP91": {"D9": 10.8},
    "GP92": {"D7": 365},
}
# (giải pháp mới, phương án cùng nhóm loại trừ)
RIVALS = {"GP89": "quat-01---lap-bdk-on-off-quat-tgn",
          "GP91": "quat-06---may-thoi-khi-turbo-xlnt",
          "GP90": "nlmt-02---dien-mt",
          "GP92": "nlmt-01---binh-nuoc-nong-nlmt"}
GROUPS = {"GP89": "quat-thap", "GP91": "may-thoi-khi", "GP90": "den-ngoai-troi",
          "GP92": "nuoc-nong"}


@pytest.mark.parametrize("sheet", NEW_V11)
def test_suggest_from_device(sheet):
    res = suggest([CASES[sheet]])
    sid = IDS[sheet]
    assert sid in offered(res)
    main = [g for g in res["giai_phap"] if sid in (g["id"], *g["thay_the"])]
    assert len(main) == 1
    if main[0]["id"] == sid:
        assert CELLS[sheet].items() <= main[0]["nhap"].items()


@pytest.mark.parametrize("sheet", NEW_V11)
def test_suggest_exclusion_group(sheet):
    rules = gp_suggest.load_rules()
    assert rules[IDS[sheet]]["nhom_trung"] == GROUPS[sheet]
    assert rules[RIVALS[sheet]]["nhom_trung"] == GROUPS[sheet]
    res = suggest([CASES[sheet]])
    shown = [g["id"] for g in res["giai_phap"]
             if rules[g["id"]].get("nhom_trung") == GROUPS[sheet]]
    assert len(shown) == 1


@pytest.mark.parametrize("sheet,sentence", [
    ("GP89", "Quạt tháp giải nhiệt chưa có biến tần."),
    ("GP90", "Đèn đường bật suốt đêm."),
    ("GP91", "Chưa có đầu đo oxy hòa tan."),
    ("GP92", "Đun nước nóng bằng điện."),
])
def test_suggest_from_survey(sheet, sentence):
    res = suggest(survey=[sentence])
    assert IDS[sheet] in offered(res)
    assert all(g["muc"] == "can_xac_nhan" for g in res["giai_phap"] if g["id"] == IDS[sheet])


@pytest.mark.parametrize("sheet", ["GP89", "GP91"])
def test_suggest_rejects_existing_vfd(sheet):
    res = suggest([{**CASES[sheet], "bien_tan": True}])
    assert IDS[sheet] not in offered(res)


@pytest.mark.parametrize("sheet,sentence", [
    ("GP90", "Đơn vị đã lắp đèn đường năng lượng mặt trời."),
    ("GP92", "Đơn vị đã lắp nước nóng năng lượng mặt trời."),
])
def test_suggest_already_done(sheet, sentence):
    assert IDS[sheet] not in offered(suggest([CASES[sheet]], [sentence]))


@pytest.mark.parametrize("name", ["Máy nén trục vít Hệ -45°C", "Máy nén lạnh trục vít",
                                  "Máy nén piston kho lạnh"])
def test_cold_compressor_gets_no_air_solutions(name):
    assert "lanh" in gp_suggest.SYSTEMS
    res = suggest([dev(name, "lanh", so_luong=3, p_dinh_muc_kw=90, p_do_kw=70,
                       bien_tan=False, gio_ngay=24)])
    assert not [i for i in offered(res) if i.startswith("khi-nen")]


def test_same_compressor_as_air_system_does_get_air_solutions():
    """Đối chứng: khác mã hệ thống thì luật khí nén vẫn nhận."""
    res = suggest([dev("Máy nén trục vít", "khi_nen", so_luong=1, p_dinh_muc_kw=90,
                       bien_tan=False, gio_ngay=24)])
    assert [i for i in offered(res) if i.startswith("khi-nen")]


def test_cooling_tower_fan_in_cold_system():
    assert IDS["GP89"] in offered(suggest([{**CASES["GP89"], "he_thong": "lanh"}]))


def test_unknown_system_code_warns():
    res = gp_suggest.suggest({"thiet_bi": [dev("Máy nén lạnh", "lanh_sau")], "khao_sat": []})
    assert any("he_thong" in w or "hệ thống" in w for w in res["canh_bao"])


@pytest.mark.parametrize("name, he_thong, sheet", [
    ("Đèn đường năng lượng mặt trời", "chieu_sang", "GP90"),
    ("Bình nước nóng năng lượng mặt trời", "khac", "GP92"), ("Bình nước nóng gas", "khac", "GP92")])
def test_existing_solar_or_gas_device_is_not_replaced(name, he_thong, sheet):
    assert IDS[sheet] not in offered(suggest([dev(name, he_thong, so_luong=5, gio_ngay=10)]))


@pytest.mark.parametrize("sentence", [
    "Có điểm rò rỉ môi chất tại máy nén lạnh.", "Phòng máy nén lạnh thông gió kém."])
def test_cold_compressor_sentence_is_not_compressed_air(sentence):
    assert not [i for i in offered(suggest([], [sentence])) if i.startswith("khi-nen")]
