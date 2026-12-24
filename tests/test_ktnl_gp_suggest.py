# -*- coding: utf-8 -*-
"""Nghiệm thu vòng 10b: gợi ý GP TKNL từ hồ sơ khảo sát (gp_suggest + POST /api/ktnl/gp-suggest).

Toàn bộ hồ sơ ở đây là dữ liệu tổng hợp.
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from modules.ktnl import catalog, gp_engine, gp_suggest, gp_workbook
from modules.ktnl.loader_gp import GP1_ID
from tests.test_ktnl_gp_layouts import make_client

ROOT = Path(__file__).resolve().parents[1]
URL = "/api/ktnl/gp-suggest"

RO_RI = "khi-nen-01---khac-phuc-ro-ri-khi-nen"
KN_1 = "khi-nen-08---bt-cho-1-mnk"
KN_2 = "khi-nen-05---bt-bdk-cho-cum-2-mnk"
KN_3 = "khi-nen-giai-nhiet-dau-mnk"
KN_NHIEU = "khi-nen-05---bt---bdk-cho-nhieu-mnk"
BOM_2 = "bom-07---bt-cum-2-bom"
BOM_3 = "bom-07---bt-cum-3-bom"
BOM_5 = "bom-07---bt-cum-5-bom"
BOM_NL = "bom-08---bt-bom--chia-tai"
BOM_1_MUA = "bom-01---bt-2-bom-giai-nhiet--chia-mua-dong---mua-he"
BOC_VAN = "nhiet-08---boc-bao-on-van---nl-khi"
SINH_KHOI = "nhiet-14---nhien-lieu-sinh-khoi-thay-than"
DAN_NONG = "lanh-03---tang-cuong-giai-nhiet-dan-nong-dh"
LED_T8 = "chieu-sang-02---thay-huynh-quang-t8-sang-led-t8--truc-tiep"
BU = "dien-02---bu-cosphi"
HAI_1 = "dien-01---khu-hai-1-vi-tri"
HAI_3 = "dien-01---khu-hai-3-vi-tri"
DC_NON_TAI = "khac-11---thay-dong-co-phu-hop-voi-nang-suat"
EMS = "dien-07---ems-iso-50001"
MAI = "nlmt-03---dien-mat-troi-mai-nha-tu-dung"


def dev(ten, he_thong=None, **kw):
    return {"ten": ten, "he_thong": he_thong, **kw}


def run(*devices, survey=(), **kw):
    profile = {"thiet_bi": list(devices), "khao_sat": list(survey), **kw}
    return gp_suggest.suggest(profile)


def by_id(result):
    return {g["id"]: g for g in result["giai_phap"]}


def compressor(n=1, **kw):
    base = dict(so_luong=n, bien_tan=False, gio_ngay=16, p_dinh_muc_kw=37, he_so_su_dung=80)
    base.update(kw)
    return dev("Máy nén khí trục vít", "khi_nen", **base)


def cooling_pump(n=2, **kw):
    base = dict(so_luong=n, bien_tan=False, gio_ngay=12, p_dinh_muc_kw=22, p_do_kw=18,
                he_so_su_dung=80)
    base.update(kw)
    return dev("Bơm giải nhiệt", "bom", **base)


@pytest.fixture(scope="module")
def rules():
    return gp_suggest.load_rules()


@pytest.fixture(scope="module")
def solution_ids():
    return [e["id"] for e in catalog.load_catalog(catalog.CATALOG_PATH)["solutions"]]


# ═════════════════════ luật trong gp_goi_y.json ═════════════════════

def test_rules_cover_every_solution(rules, solution_ids):
    assert set(rules) == set(solution_ids) | {GP1_ID}
    for sid, rule in rules.items():
        assert rule["he_thong"] and set(rule["he_thong"]) <= gp_suggest.SYSTEMS, sid
        assert rule["dau_hieu"].strip() and rule["do_xac_minh"].strip(), sid
        for cond in rule["dieu_kien"]:
            assert cond["khoa"] in {*gp_suggest.NUMBERS, "bien_tan", "so_thiet_bi"}, sid
            assert cond["phep"] in {"=", "<", "<=", ">", ">="}, sid
            assert isinstance(cond["bat_buoc"], bool) and cond["ly_do"].strip(), sid


def test_every_mapped_cell_is_a_real_input_cell_with_matching_label(rules):
    calc = json.loads(Path(gp_workbook.CALC_DIR, "gp_calc.json").read_text(encoding="utf-8"))
    words = {"ngay_nam": ("ngày",), "he_so_su_dung": ("hệ số", "tỉ lệ"),
             "p_dinh_muc_kw": ("công suất",), "p_do_kw": ("công suất",), "cosphi": ("cos",),
             "thdi_pct": ("hài dòng",), "tai_pct": ("tải",), "so_luong": ("số",)}
    bad = []
    for sid, rule in rules.items():
        if not rule["dien_o"]:
            continue
        schema = {o["o"]: o for o in gp_engine.input_schema(sid)["o"]}
        for cell, spec in rule["dien_o"].items():
            key = spec.split("#")[0].split("*")[0]
            item = schema.get(cell)
            if cell not in calc["solutions"][sid]["inputs"] or item is None:
                bad.append((sid, cell, "không có ô"))
            elif item["loai"] not in ("nhap", "mau"):
                bad.append((sid, cell, item["loai"]))
            elif key == "gio_ngay":
                # nhãn có thể là "Thời gian hoạt động trong ngày": đơn vị mới là căn cứ
                label, unit = item["nhan"].lower(), item["don_vi"].lower()
                if "giờ" not in unit or not ("giờ" in label or "trong ngày" in label):
                    bad.append((sid, cell, spec, item["nhan"], item["don_vi"]))
            elif not any(w in item["nhan"].lower() for w in words[key]):
                bad.append((sid, cell, spec, item["nhan"]))
    assert bad == []


# ═════════════════════ thuận lợi ═════════════════════

def test_happy_path_shape_and_evidence():
    result = run(compressor(nguon="bảng thiết bị"), survey=["Phát hiện rò rỉ khí nén tại co nối."],
                 nganh="nha_may", khoa_la=1)
    assert result["canh_bao"] == []
    assert result["giai_phap"][0]["id"] == GP1_ID
    got = by_id(result)
    leak = got[RO_RI]
    assert leak["muc"] == "manh" and leak["thiet_bi"] == ["Máy nén khí trục vít"]
    assert any("Phát hiện rò rỉ khí nén tại co nối." in r for r in leak["ly_do"])
    assert any("bảng thiết bị" in r for r in leak["ly_do"])
    assert leak["nhap"] == {"D8": 16, "D10": 80}
    assert set(leak["nguon_nhap"]) == set(leak["nhap"])
    keys = {"id", "ten", "nhom_danh_muc", "muc", "diem", "thiet_bi", "ly_do", "can_xac_nhan",
            "nhap", "nguon_nhap", "thieu", "thay_the", "than_trong", "do_xac_minh"}
    for item in result["giai_phap"]:
        assert set(item) == keys
        assert not {t["o"] for t in item["thieu"]} & set(item["nhap"])


def test_survey_only_is_to_be_confirmed_and_quotes_sentence():
    leak = by_id(run(survey=["Phát hiện rò rỉ khí nén."]))[RO_RI]
    assert leak["muc"] == "can_xac_nhan" and leak["thiet_bi"] == [] and leak["nhap"] == {}
    assert any("Phát hiện rò rỉ khí nén." in r for r in leak["ly_do"])
    assert leak["can_xac_nhan"]


def test_nhap_loads_into_compute_without_errors():
    result = run(
        compressor(2), cooling_pump(2),
        dev("Điều hòa cục bộ", "dieu_hoa", so_luong=10, p_do_kw=1.1, gio_ngay=9, ngay_nam=300,
            he_so_su_dung=70),
        dev("Bóng đèn huỳnh quang T8", "chieu_sang", so_luong=120, he_so_su_dung=75),
        dev("Máy biến áp", "dien", so_luong=1, cosphi=0.82, gio_ngay=12, he_so_su_dung=60),
        survey=["Dàn nóng bám bụi.", "Phát hiện rò rỉ khí nén."])
    got = by_id(result)
    chosen = [RO_RI, KN_2, BOM_2, DAN_NONG, LED_T8, BU]
    assert set(chosen) <= set(got)
    assert got[BOM_2]["nhap"] == {"D7": 12, "D9": 80, "D11": 22, "D12": 18, "D13": 18}
    assert got[LED_T8]["nhap"] == {"D9": 75, "D11": 120}
    assert got[BU]["nhap"]["D12"] == 0.82
    assert got[DAN_NONG]["nhap"]["D13"] == pytest.approx(11.0)
    out = gp_engine.compute([{"id": s, "nhap": got[s]["nhap"]} for s in chosen])
    assert out["thong_tin_chung"]["loi"] == []
    assert {r["id"]: r["loi"] for r in out["giai_phap"]} == {s: [] for s in [GP1_ID, *chosen]}


def test_three_harmonic_positions_fill_in_order_and_compute():
    result = run(*(dev(f"Máy biến áp {i}", "dien", so_luong=1, thdi_pct=15 + i, p_do_kw=60 * i,
                       gio_ngay=20 + i, he_so_su_dung=70 + i) for i in (1, 2, 3)))
    nhap = by_id(result)[HAI_3]["nhap"]
    assert [nhap[c] for c in ("D13", "E13", "F13")] == [60, 120, 180]
    assert [nhap[c] for c in ("D14", "E14", "F14")] == [16, 17, 18]
    out = gp_engine.compute([{"id": HAI_3, "nhap": nhap}])
    assert all(r["loi"] == [] for r in out["giai_phap"])


# ═════════════════════ ngưỡng và biên ═════════════════════

@pytest.mark.parametrize("cosphi,offered", [(0.89, True), (0.9, False), (0.91, False)])
def test_cosphi_threshold(cosphi, offered):
    result = run(dev("Máy biến áp", "dien", cosphi=cosphi))
    assert (BU in by_id(result)) is offered
    assert (BU in {r["id"] for r in result["khong_phu_hop"]}) is not offered


@pytest.mark.parametrize("tai,offered", [(49, True), (50, False), (51, False)])
def test_underloaded_motor_threshold(tai, offered):
    result = run(dev("Động cơ máy khuấy", "dong_co", tai_pct=tai))
    assert (DC_NON_TAI in by_id(result)) is offered


@pytest.mark.parametrize("thdi,p_do,offered", [(12.1, 50, True), (12, 50, False),
                                               (12.1, 49.9, False)])
def test_harmonic_thresholds(thdi, p_do, offered):
    result = run(dev("Tủ biến tần", "dien", thdi_pct=thdi, p_do_kw=p_do))
    assert (HAI_1 in by_id(result)) is offered


@pytest.mark.parametrize("hours,warned", [(7, True), (8, False), (9, False)])
def test_soft_hours_threshold_only_notes(hours, warned):
    item = by_id(run(compressor(1, gio_ngay=hours)))[KN_1]
    assert any(r.startswith("Lưu ý: chưa đạt số giờ") for r in item["ly_do"]) is warned


@pytest.mark.parametrize("n,expected", [(1, KN_1), (2, KN_2), (3, KN_3), (4, KN_NHIEU),
                                        (12, KN_NHIEU)])
def test_compressor_cluster_variant(n, expected):
    got = by_id(run(compressor(n)))
    station = {KN_1, KN_2, KN_3, KN_NHIEU} & set(got)
    assert len(station) == 1
    chosen = got[station.pop()]
    assert expected == chosen["id"] or expected in chosen["thay_the"]


@pytest.mark.parametrize("n,expected", [(2, BOM_2), (3, BOM_3), (5, BOM_5), (9, BOM_5)])
def test_cooling_pump_cluster_variant(n, expected):
    got = by_id(run(cooling_pump(n)))
    assert expected in got
    assert {BOM_2, BOM_3, BOM_5} & set(got) == {expected}


def test_four_cooling_pumps_still_get_a_vfd_cluster_solution():
    """Cụm 4 bơm giải nhiệt chưa biến tần không được rơi vào khoảng trống giữa cụm 3 và cụm 5."""
    got = by_id(run(cooling_pump(4)))
    assert any(sid.startswith("bom-07") for sid in got), sorted(got)


def test_cluster_from_separate_rows_fills_each_machine_in_order():
    got = by_id(run(cooling_pump(1, p_do_kw=17), cooling_pump(1, p_do_kw=19)))
    assert got[BOM_2]["nhap"]["D12"] == 17 and got[BOM_2]["nhap"]["D13"] == 19
    assert "D11" in got[BOM_2]["nhap"]


def test_differing_machines_leave_shared_cell_empty():
    got = by_id(run(cooling_pump(1, p_dinh_muc_kw=22), cooling_pump(1, p_dinh_muc_kw=30)))
    assert "D11" not in got[BOM_2]["nhap"]


def test_unknown_vfd_asks_and_vfd_present_rejects():
    ask = by_id(run(dev("Bơm nước lạnh", "bom", gio_ngay=12)))[BOM_NL]
    assert ask["muc"] == "can_xac_nhan"
    assert any("biến tần" in q and "(bien_tan)" in q for q in ask["can_xac_nhan"])
    done = run(dev("Bơm nước lạnh", "bom", gio_ngay=12, bien_tan=True))
    assert BOM_NL not in by_id(done)
    assert any(r["id"] == BOM_NL and "đã có biến tần" in r["ly_do"]
               for r in done["khong_phu_hop"])
    assert by_id(run(dev("Bơm nước lạnh", "bom", gio_ngay=12, bien_tan=False)))[BOM_NL]["muc"] \
        == "manh"


def test_wrong_system_is_not_matched():
    result = run(dev("Máy nén khí", "bom", bien_tan=False))
    assert RO_RI not in by_id(result) and KN_1 not in by_id(result)
    assert result["khong_phu_hop"] == [] or all(
        not r["id"].startswith("khi-nen") for r in result["khong_phu_hop"])


def test_group_alternatives_are_disjoint_and_listed(rules):
    result = run(cooling_pump(2), survey=["Lưu lượng bơm cần bám theo phụ tải."])
    assert offered(result, BOM_2) and offered(result, BOM_1_MUA)
    ids = set(by_id(result))
    alternatives = [a for g in result["giai_phap"] for a in g["thay_the"]]
    assert alternatives and not ids & set(alternatives)
    for item in result["giai_phap"]:
        for other in item["thay_the"]:
            assert rules[other]["nhom_trung"] == rules[item["id"]]["nhom_trung"] is not None


def test_toi_da_limits_and_includes_noi_vi():
    profile = {"thiet_bi": [compressor(3), cooling_pump()]}
    full = gp_suggest.suggest(profile)["giai_phap"]
    assert len(full) > 3
    for n in (1, 3, len(full), len(full) + 5):
        got = gp_suggest.suggest(profile, n)["giai_phap"]
        assert got == full[:n]
    assert full[0]["id"] == GP1_ID


def test_strong_before_to_be_confirmed():
    levels = [g["muc"] for g in run(compressor(2), dev("Bơm nước lạnh", "bom"))["giai_phap"][1:]]
    assert "manh" in levels and "can_xac_nhan" in levels
    assert levels == sorted(levels, key=lambda m: m != "manh")


def test_deterministic_and_input_not_mutated():
    profile = {"nganh": "nha_may", "thiet_bi": [compressor(2), cooling_pump()],
               "khao_sat": ["Phát hiện rò rỉ khí nén."]}
    before = copy.deepcopy(profile)
    first = gp_suggest.suggest(profile)
    assert gp_suggest.suggest(profile) == first and profile == before
    code = ("import json,sys; from modules.ktnl import gp_suggest; "
            "print(json.dumps(gp_suggest.suggest(json.load(sys.stdin))))")
    for seed in ("1", "2"):
        out = subprocess.run([sys.executable, "-c", code], input=json.dumps(profile), cwd=ROOT,
                             env={**os.environ, "PYTHONHASHSEED": seed}, capture_output=True,
                             text=True, check=True).stdout
        assert json.loads(out) == first


# ═════════════════════ phủ định và "vẫn còn" ═════════════════════

@pytest.mark.parametrize("sentence,sid", [
    ("Phát hiện rò rỉ khí nén.", RO_RI),
    ("Vẫn còn rò rỉ khí nén.", RO_RI),
    ("Đã khắc phục một phần nhưng vẫn còn rò rỉ khí nén.", RO_RI),
    ("Chưa khắc phục rò rỉ khí nén.", RO_RI),
    ("Nhiều van hơi chưa bọc.", BOC_VAN),
])
def test_positive_sentences_count(sentence, sid):
    assert sid in by_id(run(survey=[sentence]))


@pytest.mark.parametrize("sentence,sid", [
    ("Không phát hiện rò rỉ khí nén.", RO_RI),
    ("Không còn rò rỉ khí nén.", RO_RI),
    ("Chưa thấy rò rỉ khí nén.", RO_RI),
    ("Rò rỉ khí nén đã được khắc phục.", RO_RI),
    ("Đã thay LED toàn bộ, không còn đèn huỳnh quang.", LED_T8),
    ("Đã thay toàn bộ đèn huỳnh quang sang LED.", LED_T8),
])
def test_negated_sentences_do_not_count(sentence, sid):
    assert sid not in by_id(run(survey=[sentence]))


def test_not_yet_replaced_is_not_a_negation():
    assert LED_T8 in by_id(run(survey=["Đèn huỳnh quang chưa thay."]))


@pytest.mark.parametrize("sentence", [
    "Van hơi chưa được bọc bảo ôn.",
    "Đường ống hơi chưa được bọc bảo ôn.",
])
def test_not_yet_insulated_is_evidence(sentence):
    assert BOC_VAN in by_id(run(survey=[sentence]))


@pytest.mark.parametrize("sentence,sid", [
    ("Đã bọc bảo ôn cách nhiệt cho đường ống dẫn hơi.", BOC_VAN),
    ("Đã được bọc bảo ôn cách nhiệt cho đường ống dẫn hơi.", BOC_VAN),
    ("Đã chuyển sang sinh khối.", SINH_KHOI),
])
def test_already_done_is_not_evidence(sentence, sid):
    assert sid not in by_id(run(survey=[sentence]))


# ═════════════════════ ngành ═════════════════════

_FOREIGN = [dev("Lò nung clinker", "khac", gio_ngay=24), dev("Lò nung gạch men", "khac"),
            dev("Trại bò", "khac"), dev("Máy ép nhựa", "khac", gio_ngay=20, bien_tan=False)]
_FOREIGN_SURVEY = ["Nhiệt thải lò nung cao.", "Có chất thải chăn nuôi, hầm biogas.",
                   "Vòng nhiệt máy ép nhựa không bọc.", "Cân nhắc tấm hoạt hoá."]


def test_hospital_gets_no_industrial_only_solutions(rules):
    got = by_id(run(*_FOREIGN, survey=_FOREIGN_SURVEY, nganh="benh_vien"))
    assert not [s for s in got if rules[s]["nganh"] and "benh_vien" not in rules[s]["nganh"]]
    assert not [s for s in got if any(k in s for k in ("xi-mang", "gach-men", "biogas",
                                                        "gia-nhiet-dien-tro"))]


def test_factory_does_get_plastic_moulding_solution():
    got = by_id(run(*_FOREIGN, survey=_FOREIGN_SURVEY, nganh="nha_may"))
    assert "md-09---thay-gia-nhiet-dien-tro---dien-tu" in got


def test_unknown_industry_downgrades_and_asks(rules):
    result = run(*_FOREIGN, survey=_FOREIGN_SURVEY)
    limited = [g for g in result["giai_phap"] if rules[g["id"]]["nganh"]]
    assert limited
    for item in limited:
        assert item["muc"] == "can_xac_nhan"
        assert any("(nganh)" in q for q in item["can_xac_nhan"])


# ═════════════════════ số liệu mâu thuẫn, sai kiểu ═════════════════════

def test_measured_power_at_limit_kept_above_dropped():
    ok = run(cooling_pump(2, p_dinh_muc_kw=10, p_do_kw=13))
    assert ok["canh_bao"] == [] and by_id(ok)[BOM_2]["nhap"]["D12"] == 13
    bad = run(cooling_pump(2, p_dinh_muc_kw=10, p_do_kw=13.01))
    assert any("1,3 lần" in w for w in bad["canh_bao"])
    for item in bad["giai_phap"]:
        assert not {10, 13.01} & set(item["nhap"].values())
        assert not any("nhap" == k for k in item["nguon_nhap"].values())
    assert not {"D11", "D12", "D13"} & set(by_id(bad)[BOM_2]["nhap"])


@pytest.mark.parametrize("key,value,cell", [("cosphi", 1.2, "D12"), ("cosphi", -0.1, "D12"),
                                            ("he_so_su_dung", 101, "D9")])
def test_out_of_range_value_warns_and_is_not_filled(key, value, cell):
    base = dict(cosphi=0.8, he_so_su_dung=60, gio_ngay=12)
    base[key] = value
    result = run(dev("Máy biến áp", "dien", **base), survey=["Tiền phản kháng cao."])
    assert any(f"'{key}'" in w for w in result["canh_bao"])
    assert cell not in by_id(result)[BU]["nhap"]


@pytest.mark.parametrize("key,value", [
    ("so_luong", "hai"), ("so_luong", True), ("p_do_kw", float("nan")),
    ("p_do_kw", float("inf")), ("p_do_kw", -5), ("gio_ngay", 25), ("gio_ngay", [1]),
    ("p_dinh_muc_kw", {"a": 1}), ("p_dinh_muc_kw", 10**400), ("bien_tan", "có"),
    ("bien_tan", 0), ("he_thong", "bếp"), ("he_thong", ["bom"]),
])
def test_bad_types_warn_and_do_not_crash(key, value):
    item = compressor(2)
    item[key] = value
    result = run(item)
    assert any(f"'{key}'" in w for w in result["canh_bao"])
    json.dumps(result, allow_nan=False)


def test_vietnamese_number_string_accepted():
    got = by_id(run(compressor(1, p_dinh_muc_kw="37,5")))
    assert got[KN_1]["nhap"]["D11"] == 37.5


def test_bad_containers_and_items_are_skipped():
    result = gp_suggest.suggest({"nganh": 5, "thiet_bi": "x", "khao_sat": {"a": 1}})
    assert len(result["canh_bao"]) == 2 and [g["id"] for g in result["giai_phap"]] == [GP1_ID]
    result = gp_suggest.suggest({"thiet_bi": [None, 3, {"ten": 7, "loai": None}],
                                 "khao_sat": [None, 5, "Phát hiện rò rỉ khí nén."]})
    assert RO_RI in by_id(result)
    assert len(result["canh_bao"]) == 3


def test_limits_on_devices_and_sentences():
    filler = [{"ten": "Vật khác"}] * gp_suggest.MAX_DEVICES
    result = run(*filler, compressor(2),
                 survey=["Bình thường."] * gp_suggest.MAX_SENTENCES + ["Rò rỉ khí nén."])
    assert RO_RI not in by_id(result) and len(result["canh_bao"]) == 2


@pytest.mark.parametrize("profile", [None, [], "x", 1])
def test_profile_must_be_object(profile):
    with pytest.raises(ValueError):
        gp_suggest.suggest(profile)


@pytest.mark.parametrize("limit", [0, -1, 1.5, "3", True])
def test_invalid_toi_da(limit):
    with pytest.raises(ValueError):
        gp_suggest.suggest({}, limit)


# ═════════════════════ hồ sơ rỗng, luon_hoi ═════════════════════

@pytest.mark.parametrize("profile", [{}, {"thiet_bi": [], "khao_sat": [], "nganh": None},
                                     {"thiet_bi": None, "khao_sat": None}])
def test_empty_profile_only_noi_vi(profile):
    result = gp_suggest.suggest(profile)
    assert [(g["id"], g["muc"], g["nhap"]) for g in result["giai_phap"]] \
        == [(GP1_ID, "can_xac_nhan", {})]
    assert result["khong_phu_hop"] == [] and result["canh_bao"] == []


def test_always_ask_solutions_when_devices_but_no_signal(rules):
    got = by_id(run(dev("Thiết bị văn phòng", "khac")))
    assert set(got) == {GP1_ID, EMS, MAI}
    for sid in (EMS, MAI):
        assert got[sid]["muc"] == "can_xac_nhan" and got[sid]["diem"] == 0
        assert got[sid]["can_xac_nhan"] == [rules[sid]["luon_hoi"]]
        assert got[sid]["thiet_bi"] == [] and got[sid]["nhap"] == {}


@pytest.mark.parametrize("sentence,sid", [
    ("Đã lắp điện mặt trời.", MAI),
    ("Chưa có hệ thống quản lý năng lượng, đã lắp điện mặt trời.", MAI),
    ("Đơn vị đã áp dụng ISO 50001 và có hệ thống quản lý năng lượng.", EMS),
])
def test_answered_question_is_not_asked_again(sentence, sid):
    item = by_id(run(dev("Thiết bị văn phòng", "khac"), survey=[sentence])).get(sid)
    assert item is None


# ═════════════════════ route ═════════════════════

def test_route_ok_matches_function():
    profile = {"nganh": "nha_may", "thiet_bi": [compressor(2)],
               "khao_sat": ["Phát hiện rò rỉ khí nén."]}
    client = make_client()
    res = client.post(URL, json={"ho_so": profile, "toi_da": 3})
    assert res.status_code == 200
    assert res.get_json() == gp_suggest.suggest(profile, 3)
    assert client.post(URL, json={"ho_so": {}}).status_code == 200


@pytest.mark.parametrize("body", [
    "không phải json", "[]", "null", "{}", '{"ho_so": []}', '{"ho_so": "x"}',
    '{"ho_so": {}, "toi_da": 0}', '{"ho_so": {}, "toi_da": "5"}',
    '{"ho_so": {}, "toi_da": true}', "[" * 100000 + "]" * 100000,
])
def test_route_rejects_bad_input_with_400(body):
    res = make_client().post(URL, data=body.encode("utf-8"), content_type="application/json")
    assert res.status_code == 400
    assert any(ord(c) > 127 for c in res.get_json()["error"])


def test_route_get_not_allowed():
    assert make_client().get(URL).status_code == 405


# ═════════════════════ mục G: câu diễn đạt khác với kế hoạch ═════════════════════

LED_SIM = "md-01---thay-huynh-quang-t8-sang-led-t8--su-dung-mo-phong"
KN_CHUNG = "khi-nen-04---1-bt-cho-cum-may-da-co-bdk"
BOM_TIET_LUU = "bom-06---bt-bom--van-dieu-tiet"
BOM_TAN_SO = "bom-03---bdk-cho-cum-bom-da-co-bt--nhieu-bom-hd-tan-so-thap-"
BOM_DC_CU = "bom-02---thay-dong-co--dc-cu-hs-thap"
BOM_DAU = "bom-07---bt-cum-4-bom"
THU_NGUNG = "nhiet-07---thu-hoi-nuoc-ngung"
BAY_HOI = "nhiet-12---kiem-tra-thay-bay-hoi"
XA_DAY = "nhiet-13---thu-hoi-nhiet-xa-day-lo-hoi"
PHIM = "khac-03---phim-dan-cach-nhiet"
THAP = "lanh-05---thay-tgn"
GIAI_NHIET_PHONG = "khi-nen-10---duong-dan-khi-nong-ra-ngoai-mt"
AP_SUAT = "khi-nen-06---phan-chia-ap-suat-mnk"
HAI_2 = "dien-01---khu-hai-2-vi-tri"
BMS = "dien-03---bms"
MAI_DEN = "nlmt-02---dien-mt"
NANG_NHIET = "lanh-08---nang-nhiet-do-nuoc-lanh-chiller"
OXY = "khac-12---giam-sat-oxy"


def offered(result, sid):
    """Có trong gợi ý, kể cả khi đứng làm phương án thay thế."""
    return any(g["id"] == sid or sid in g["thay_the"] for g in result["giai_phap"])


def said(sentence, sid, **kw):
    return offered(run(survey=[sentence], **kw), sid)


def cases(bad, good):
    return ([pytest.param(s, sid, False, id=f"xau-{s}") for s, sid in bad]
            + [pytest.param(s, sid, True, id=f"tot-{s}") for s, sid in good])


# G1-G4: phủ định, liệt kê, "vẫn còn", đã làm một phần
@pytest.mark.parametrize("sentence,sid,expected", cases(
    bad=[("Hệ thống không rò rỉ khí nén.", RO_RI),
         ("Trạm chưa bị rò rỉ khí nén.", RO_RI),
         ("Khu nén chưa có hiện tượng xì khí nén.", RO_RI),
         ("Trong đợt đo không xảy ra rò khí nén.", RO_RI),
         ("Đơn vị không dùng đèn huỳnh quang.", LED_T8),
         ("Phân xưởng không sử dụng đèn huỳnh quang.", LED_T8),
         ("Xưởng đã thay thế đèn huỳnh quang cũ bằng đèn LED.", LED_T8)],
    good=[("Đường ống bị rò rỉ khí nén ở nhiều mối nối.", RO_RI),
          ("Xưởng đang dùng đèn huỳnh quang.", LED_T8),
          ("Đơn vị không thu hồi nước ngưng của lò hơi.", THU_NGUNG)]))
def test_g1_negation(sentence, sid, expected):
    assert said(sentence, sid) is expected


@pytest.mark.parametrize("sentence,sid,expected", cases(
    bad=[("Không ghi nhận tiếng xì, rò khí nén.", RO_RI),
         ("Chưa phát hiện mùi khét, xì khí nén hay rò khí nén.", RO_RI)],
    good=[("Không phát hiện bất thường ở tủ điện, khí nén bị rò tại đầu nối.", RO_RI),
          ("Không thấy rung ồn; rò rỉ khí nén khá nhiều.", RO_RI),
          ("Chưa thấy hư bình tích, nhưng xì khí nén ở van.", RO_RI),
          ("Không phát hiện quá tải, tuy nhiên rò rỉ khí nén tại khớp nối.", RO_RI)]))
def test_g2_negated_list(sentence, sid, expected):
    assert said(sentence, sid) is expected


@pytest.mark.parametrize("sentence,sid,expected", cases(
    bad=[("Không có rò rỉ khí nén, xưởng vẫn đang sản xuất bình thường.", RO_RI),
         ("Chưa thấy rò rỉ khí nén khi dây chuyền đang chạy.", RO_RI)],
    good=[("Tổ bảo trì đã xử lý xì khí nén nhưng vẫn còn xì khí nén tại khớp nối.", RO_RI),
          ("Đã thay đèn LED vài khu, kho vẫn đang dùng đèn huỳnh quang.", LED_T8)]))
def test_g3_still_present(sentence, sid, expected):
    assert said(sentence, sid) is expected


@pytest.mark.parametrize("sentence,sid,expected", cases(
    bad=[("Đã thay hết đèn huỳnh quang.", LED_T8),
         ("Toàn bộ đèn huỳnh quang đã được thay mới.", LED_T8),
         ("Đèn huỳnh quang đã được thay thế 100 %.", LED_T8)],
    good=[("Đèn huỳnh quang được lắp đặt từ năm 2010.", LED_T8),
          ("Đã thay khoảng 45 % đèn huỳnh quang.", LED_T8),
          ("Một phần đèn huỳnh quang đã được thay.", LED_T8),
          ("Một số bộ đèn huỳnh quang đã chuyển sang LED.", LED_T8)]))
def test_g4_partly_done(sentence, sid, expected):
    assert said(sentence, sid) is expected


# G5-G8: cụm máy
@pytest.mark.parametrize("sentence", ["Các máy nén chưa có bộ điều khiển chung.",
                                      "Trạm không có bộ điều khiển chung."])
def test_g5_no_common_controller(sentence):
    got = by_id(run(compressor(5), survey=[sentence]))
    assert not offered({"giai_phap": list(got.values())}, KN_CHUNG)
    assert got[KN_NHIEU]["muc"] == "manh"


def test_g5_common_controller_present():
    assert offered(run(compressor(3), survey=["Trạm khí nén hiện có bộ điều khiển chung."]),
                   KN_CHUNG)


def test_g6_one_of_two_compressors_has_vfd():
    result = run(compressor(1), compressor(1, bien_tan=True))
    assert not offered(result, KN_1)


def test_g6_single_compressor_and_unknown_vfd():
    assert by_id(run(compressor(1)))[KN_1]["muc"] == "manh"
    result = run(compressor(1, bien_tan=None), compressor(1, bien_tan=True))
    assert not offered(result, KN_1)
    assert offered(result, KN_2)
    station = next(g for g in result["giai_phap"] if KN_2 == g["id"] or KN_2 in g["thay_the"])
    assert station["muc"] == "can_xac_nhan"
    assert any("(bien_tan)" in q for q in station["can_xac_nhan"])


def _pump(name, kw=15, **extra):
    return dev(name, "bom", so_luong=1, gio_ngay=14, p_dinh_muc_kw=kw, **extra)


def test_g7_different_pump_kinds_are_not_a_cluster():
    result = run(_pump("Bơm tăng áp khu B", bien_tan=False),
                 _pump("Bơm trung chuyển bể ngầm", bien_tan=False),
                 survey=["Bơm đang khép van để giảm lưu lượng."])
    # câu khảo sát vẫn có thể gợi ý (cần xác nhận), nhưng không được ghép hai bơm này thành cụm
    for item in result["giai_phap"]:
        if item["id"] in (BOM_2, BOM_1_MUA):
            assert item["muc"] == "can_xac_nhan" and item["thiet_bi"] == [] and item["nhap"] == {}
    assert offered(result, BOM_TIET_LUU)
    mixed = run(_pump("Bơm nước lạnh", bien_tan=True), _pump("Bơm nước thải", bien_tan=True),
                survey=["Nhiều bơm chạy tần số thấp cùng lúc."])
    assert not offered(mixed, BOM_TAN_SO)


def test_g7_same_kind_is_a_cluster():
    result = run(_pump("Bơm nước lạnh số 1", bien_tan=True),
                 _pump("Bơm nước lạnh số 2", bien_tan=True),
                 survey=["Nhiều bơm chạy tần số thấp cùng lúc."])
    assert offered(result, BOM_TAN_SO)


def test_g7_motor_replacement_does_not_sum_different_kinds():
    got = by_id(run(_pump("Bơm nước lạnh", 30, p_do_kw=25), _pump("Bơm nước thải", 7, p_do_kw=6),
                    survey=["Động cơ bơm cũ, đã quấn lại nhiều lần."]))[BOM_DC_CU]
    assert got["nhap"].get("D11") != 37 and got["nhap"].get("D12") != 31


@pytest.mark.parametrize("n", [4, 6])
def test_g8_large_condenser_pump_cluster(n):
    got = by_id(run(dev("Bơm nước giải nhiệt", "bom", so_luong=n, bien_tan=False, gio_ngay=18,
                        p_dinh_muc_kw=30)))
    assert BOM_5 in got and BOM_DAU not in got


def test_g8_cooling_water_is_not_oil_cooling():
    base = dict(so_luong=4, bien_tan=False, gio_ngay=18, p_dinh_muc_kw=11)
    bad = run(dev("Bơm nước làm mát khuôn", "bom", **base), nganh="nha_may")
    assert not any(g["id"].startswith("bom-07") for g in bad["giai_phap"])
    good = run(dev("Bơm làm mát dầu", "bom", **base), nganh="nha_may")
    assert offered(good, BOM_DAU)


# G9: sheet không có ô số lượng thì ô công suất là tổng, thiếu số lượng thì để trống
_TOTAL_CELLS = [
    (GIAI_NHIET_PHONG, "Máy nén khí", "khi_nen", "Phòng máy nén nóng.", ["D10"]),
    (BOM_NL, "Bơm nước lạnh", "bom", None, ["D11", "D12"]),
    (BOM_DC_CU, "Bơm cấp nước", "bom", "Bơm xuống cấp.", ["D11", "D12"]),
    ("quat-04---bt-quat--chia-tai", "Quạt hút thải", "quat", "Đang khép van gió của quạt.",
     ["D11", "D12"]),
    ("quat-02---bt-quat--canh-chan", "Quạt hút khói lò", "quat",
     "Quạt đang điều chỉnh bằng cánh hướng.", ["D11", "D12"]),
    (NANG_NHIET, "Chiller", "chiller", None, ["D12"]),
]


@pytest.mark.parametrize("sid,name,system,sentence,cells", _TOTAL_CELLS,
                         ids=[c[0][:7] for c in _TOTAL_CELLS])
@pytest.mark.parametrize("count", [3, None])
def test_g9_power_cells_are_totals(sid, name, system, sentence, cells, count):
    device = dev(name, system, so_luong=count, bien_tan=False, gio_ngay=16, p_dinh_muc_kw=20,
                 p_do_kw=17)
    got = by_id(run(device, survey=[sentence] if sentence else [], nganh="nha_may"))[sid]
    values = {"D10": 17, "D12": 17} if len(cells) == 1 else {"D11": 20, "D12": 17}
    for cell in cells:
        assert got["nhap"].get(cell) == (values[cell] * 3 if count else None), cell


# G10: nhóm trùng
def test_g10_independent_solutions_are_not_merged(rules):
    for sid in ("khac-07---toi-uu-kh-san-xuat", "dien-05---luu-tru-dien-bess-cat-cao-diem",
                "lanh-07---tich-lanh"):
        assert rules[sid].get("nhom_trung") is None, sid
    lamps = dev("Đèn đường chiếu sáng ngoài trời", "chieu_sang", so_luong=40)
    got = by_id(run(lamps, survey=["Khuôn viên mất điện thường xuyên.", "Mái nhà rộng."]))
    assert {MAI, MAI_DEN} <= set(got)
    got = by_id(run(survey=["Toà nhà chưa có BMS.", "Chưa có đồng hồ đo riêng từng khu."],
                    nganh="toa_nha"))
    assert {BMS, EMS} <= set(got)


def test_g10_exclusive_solutions_stay_merged():
    got = by_id(run(cooling_pump(2), survey=["Lưu lượng bơm cần bám theo phụ tải."]))
    assert len({BOM_2, BOM_1_MUA} & set(got)) == 1


# G11
@pytest.mark.parametrize("name,expected", [("Bơm chìm hố thu nước", False),
                                           ("Bơm giếng khoan số 2", False),
                                           ("Bơm cấp nước sạch", True),
                                           ("Động cơ máy nghiền", True)])
def test_g11_well_pumps_left_to_their_own_solution(name, expected):
    assert offered(run(dev(name, None, tai_pct=30)), DC_NON_TAI) is expected


# G12: từ dễ nhầm khi bỏ dấu
@pytest.mark.parametrize("sentence,sid,expected", cases(
    bad=[("Lò dùng dung môi bay hơi bị tắc đường ống.", BAY_HOI),
         ("Khu đóng gói đủ sáng.", LED_SIM),
         ("Xe đường dài đi xa đầy liên tục.", XA_DAY),
         ("Đội trưởng hướng tay về phía kho.", PHIM),
         ("Nhiều công nhân than cảm lạnh.", SINH_KHOI)],
    good=[("Có ba bẫy hơi bị rò trên đường cấp nhiệt.", BAY_HOI),
          ("Khu đóng gói dư sáng so với tiêu chuẩn.", LED_SIM),
          ("Lò hơi xả đáy liên tục.", XA_DAY),
          ("Dãy văn phòng quay về hướng Tây.", PHIM),
          ("Nhiên liệu đốt chính là than cám.", SINH_KHOI),
          ("Phat hien bay hoi bi ro tren duong ong.", BAY_HOI)]))
def test_g12_accent_sensitive_words(sentence, sid, expected):
    assert said(sentence, sid, nganh="nha_may") is expected


# G13
@pytest.mark.parametrize("survey,sid,cell", [([], LED_T8, "D11"),
                                             (["Độ rọi không đạt."], LED_SIM, "D12")],
                         ids=["truc-tiep", "mo-phong"])
@pytest.mark.parametrize("name,filled", [("Bóng huỳnh quang T8 1,2 m", True),
                                         ("Máng đèn huỳnh quang T8", False),
                                         ("Bộ máng đôi huỳnh quang", False)])
def test_g13_lamp_count_only_when_counting_tubes(name, filled, survey, sid, cell):
    item = by_id(run(dev(name, "chieu_sang", so_luong=64, he_so_su_dung=50), survey=survey))[sid]
    assert item["nhap"].get(cell) == (64 if filled else None)


@pytest.mark.parametrize("name", ["Bóng huỳnh quang T5", "Bóng compact huỳnh quang"])
def test_g13_other_tubes_are_not_t8(name):
    result = run(dev(name, "chieu_sang", so_luong=64))
    assert not offered(result, LED_T8) and not offered(result, LED_SIM)


# G14
def _cabinet(name, kw, thdi):
    return dev(name, "dien", so_luong=1, p_do_kw=kw, thdi_pct=thdi, gio_ngay=20, he_so_su_dung=70)


@pytest.mark.parametrize("swap", [False, True])
def test_g14_cooling_pump_column_gets_cooling_pump_cabinet(swap):
    devices = [_cabinet("Tủ bơm cấp nước", 70, 15), _cabinet("Tủ bơm giải nhiệt", 90, 22)]
    nhap = by_id(run(*devices[::-1 if swap else 1]))[HAI_2]["nhap"]
    assert (nhap["D13"], nhap["D14"], nhap["E13"], nhap["E14"]) == (70, 15, 90, 22)


def test_g14_unknown_cabinets_leave_cooling_column_empty():
    nhap = by_id(run(_cabinet("Tủ bơm khu 1", 70, 15), _cabinet("Tủ bơm khu 2", 90, 22)))[HAI_2]["nhap"]
    assert not {"E10", "E12", "E13", "E14"} & set(nhap)


# G15: từ khoá chung cần ngữ cảnh đúng hệ thống
@pytest.mark.parametrize("sentence,sid,expected", cases(
    bad=[("Đường gió lạnh chưa bọc bảo ôn.", BOC_VAN),
         ("Đường nước cấp bị rò, xì hở ở mặt bích.", RO_RI),
         ("Van tiết lưu của dàn lạnh đã cũ.", BOM_TIET_LUU),
         ("Ấm đun ở căng tin có nhiều cáu cặn.", THAP),
         ("Nhà kho thông gió kém.", GIAI_NHIET_PHONG),
         ("Cụm van giảm áp đường nước sinh hoạt.", AP_SUAT),
         ("Van đóng mở đường nước thường xuyên.", BOC_VAN)],
    good=[("Đoạn ống hơi sau lò chưa bọc bảo ôn.", BOC_VAN),
          ("Đầu ra bình tích khí nén bị xì hở.", RO_RI),
          ("Đầu đẩy bơm đang tiết lưu bằng van.", BOM_TIET_LUU),
          ("Tấm trong tháp giải nhiệt đóng nhiều cáu cặn.", THAP),
          ("Buồng đặt máy nén khí thông gió kém.", GIAI_NHIET_PHONG),
          ("Khí nén qua van giảm áp trước khi vào xưởng may.", AP_SUAT),
          ("Van đóng mở trên đường hơi còn để trần.", BOC_VAN)]))
def test_g15_generic_words_need_context(sentence, sid, expected):
    assert said(sentence, sid) is expected


# G16: nhắc tên thiết bị không phải tình trạng
@pytest.mark.parametrize("sentence,sid,expected", cases(
    bad=[("Cục nóng điều hòa lắp ở ban công tầng 3.", DAN_NONG),
         ("Nhân viên vệ sinh dàn nóng theo quý.", DAN_NONG),
         ("Dàn bay hơi đặt trong phòng.", BAY_HOI),
         ("Đơn vị có đo sóng hài tại tủ tổng.", HAI_1)],
    good=[("Cục nóng bị bám bụi dày.", DAN_NONG),
          ("Các dàn nóng đặt nơi bí gió.", DAN_NONG),
          ("Sóng hài dòng điện vượt mức cho phép.", HAI_1)]))
def test_g16_names_alone_are_not_evidence(sentence, sid, expected):
    assert said(sentence, sid) is expected


# G17
@pytest.mark.parametrize("sentence,sid,expected", cases(
    bad=[("Trường đã trang bị hệ thống điện mặt trời trên mái nhà rộng.", MAI),
         ("Mái nhà rộng đang vận hành điện mặt trời.", MAI),
         ("Toà nhà đang vận hành hệ thống BMS.", BMS),
         ("Đơn vị đã áp dụng ISO 50001.", EMS)],
    good=[("Mái nhà rộng, chưa đầu tư điện mặt trời.", MAI),
          ("Đã có kế hoạch đầu tư điện mặt trời.", MAI),
          ("Toà nhà chưa có BMS.", BMS),
          ("Đơn vị chưa áp dụng ISO 50001.", EMS)]))
def test_g17_already_installed(sentence, sid, expected):
    result = run(dev("Thiết bị văn phòng", "khac"), survey=[sentence], nganh="toa_nha")
    assert offered(result, sid) is expected


# G18
@pytest.mark.parametrize("name", ["MBA", "Máy biến áp"])
@pytest.mark.parametrize("n,expected", [(1, HAI_1), (2, HAI_2), (3, HAI_3)])
def test_g18_harmonic_variant_matches_transformer_count(name, n, expected):
    result = run(*(_cabinet(f"{name} T{i}", 80, 16) for i in range(1, n + 1)))
    assert {s for s in (HAI_1, HAI_2, HAI_3) if offered(result, s)} == {expected}


# G19
@pytest.mark.parametrize("raw", ["nha may", "  NHÀ   MÁY ", "Nha-May"])
def test_g19_industry_is_normalised(raw):
    result = run(*_FOREIGN, survey=_FOREIGN_SURVEY, nganh=raw)
    assert result["canh_bao"] == []
    assert by_id(result)["md-09---thay-gia-nhiet-dien-tro---dien-tu"]["muc"] == "manh"


def test_g19_unknown_industry_warns():
    result = run(*_FOREIGN, survey=_FOREIGN_SURVEY, nganh="Cơ sở tổng hợp")
    assert any("ngành" in w for w in result["canh_bao"])
    assert by_id(result)["md-09---thay-gia-nhiet-dien-tro---dien-tu"]["muc"] == "can_xac_nhan"


# G20
@pytest.mark.parametrize("name,expected", [("Máy nén khí lạnh kho lạnh", False),
                                           ("Máy nén khí gas chiller", False),
                                           ("Máy nén khí điều hòa trung tâm", False),
                                           ("Máy nén khí piston", True)])
def test_g20_refrigeration_compressors_excluded(name, expected):
    assert offered(run(dev(name, None, so_luong=1, bien_tan=False, gio_ngay=16)), KN_1) is expected


# G21
def test_g21_reason_texts(rules):
    def texts(sid):
        return " ".join(c["ly_do"] for c in rules[sid]["dieu_kien"]).lower()

    assert "vốn" not in texts(NANG_NHIET)
    assert "nhiên liệu" in texts(OXY) and "tiền điện" not in texts(OXY)


# G22
@pytest.mark.parametrize("p_do,asked", [(20, True), (37.4, True), (37.5, False), (60, False)])
def test_g22_low_measured_power_asks_about_load(p_do, asked):
    result = run(dev("Động cơ máy trộn", "dong_co", p_dinh_muc_kw=75, p_do_kw=p_do))
    item = by_id(result).get(DC_NON_TAI)
    assert (item is not None) is asked
    if asked:
        assert item["muc"] == "can_xac_nhan" and item["diem"] is not None
        assert any("(tai_pct)" in q for q in item["can_xac_nhan"])


# --- Thẩm định lần 2: mỗi lỗi một kịch bản -----------------------------------------------------

def _may(ten, he_thong, so_luong=1, dinh_muc=None, do=None, **them):
    return {"ten": ten, "he_thong": he_thong, "so_luong": so_luong, "p_dinh_muc_kw": dinh_muc,
            "p_do_kw": do, "gio_ngay": 20, **them}


def _goi_y(thiet_bi, *cau, nganh="nha_may"):
    """{id: gợi ý}."""
    ket_qua = gp_suggest.suggest({"nganh": nganh, "thiet_bi": thiet_bi, "khao_sat": list(cau)})
    return {g["id"]: g for g in ket_qua["giai_phap"]}


@pytest.mark.parametrize("thdi, vi_tri", [
    ([20], 1), ([20, 5], 1), ([20, 5, 5], 1), ([20, 20], 2), ([20, 20, 5], 2), ([20, 20, 20], 3)])
def test_harmonic_filter_counts_only_transformers_over_limit(thdi, vi_tri):
    may = [_may(f"Máy biến áp {i}", "dien", 1, 1000, 300, thdi_pct=t) for i, t in enumerate(thdi)]
    assert [k for k in _goi_y(may) if k.startswith("dien-01")] == [f"dien-01---khu-hai-{vi_tri}-vi-tri"]


BOM = [_may("Bơm nước lạnh", "bom", 3, 45, 40, bien_tan=True),
       _may("Bơm giải nhiệt", "bom", 3, 37, 30, bien_tan=True),
       _may("Bơm nước thải", "bom", 2, 5.5, 5)]


def test_survey_sentence_only_applies_to_the_pump_it_names():
    g = _goi_y(BOM, "Động cơ bơm nước thải đã quấn lại nhiều lần.")["bom-02---thay-dong-co--dc-cu-hs-thap"]
    assert (g["thiet_bi"], g["nhap"]["D11"], g["nhap"]["D12"]) == (["Bơm nước thải"], 11, 10)


def test_unnamed_pump_is_asked_and_power_left_blank():
    ra = [g for k, g in _goi_y(BOM, "Bơm đã quấn lại nhiều lần.").items() if "thay-dong-co" in k]
    assert ra and all(g["muc"] == "can_xac_nhan" and not {"D11", "D12"} & set(g["nhap"]) for g in ra)


@pytest.mark.parametrize("cau, id_dung, bien_tan", [
    ("Bơm tăng áp chưa có biến tần, khép van để điều chỉnh lưu lượng.",
     "bom-06---bt-bom--van-dieu-tiet", False),
    ("Bơm tăng áp không có đồng hồ, tiết lưu bằng van tay.", "bom-06---bt-bom--van-dieu-tiet", False)])
def test_missing_equipment_does_not_negate_the_next_clause(cau, id_dung, bien_tan):
    assert id_dung in _goi_y([_may("Bơm tăng áp", "bom", 1, 15, 12, bien_tan=bien_tan)], cau)


@pytest.mark.parametrize("bien_tan, dung, sai", [
    ((True, False), "khi-nen-05---bt-bdk-cho-cum-2-mnk", "khi-nen-02---bdk-cho-cum-mnk-da-co-bt"),
    ((True, True), "khi-nen-02---bdk-cho-cum-mnk-da-co-bt", "khi-nen-05---bt-bdk-cho-cum-2-mnk")])
def test_mixed_compressor_station_gets_one_cluster_option(bien_tan, dung, sai):
    ra = _goi_y([_may(f"Máy nén khí {i}", "khi_nen", 1, 75, 60, bien_tan=b)
                 for i, b in enumerate(bien_tan)])
    assert ra[dung]["muc"] == "manh" and sai not in ra


def test_ec_fan_uses_total_power_and_leaves_new_fan_count_blank():
    nhap = _goi_y([_may("AHU tầng 1", "quat", 3, 15, 13.1)], "Quạt AHU cũ.")["quat-05---ec-fan"]["nhap"]
    assert nhap["D12"] == pytest.approx(39.3) and "D18" not in nhap


def test_low_measured_power_selects_only_the_underloaded_motor():
    g = _goi_y([_may("Động cơ A", "dong_co", 1, 45, 40), _may("Động cơ B", "dong_co", 1, 22, 8)])[
        "khac-11---thay-dong-co-phu-hop-voi-nang-suat"]
    assert (g["thiet_bi"], g["nhap"]["D11"], g["nhap"]["D12"]) == (["Động cơ B"], 22, 8)


@pytest.mark.parametrize("ten, so_bong", [
    ("Bóng đèn huỳnh quang T8", 100), ("Bộ đèn huỳnh quang 2 bóng T8", None),
    ("Máng đèn huỳnh quang T8", None)])
def test_lamp_count_only_filled_for_bulbs(ten, so_bong):
    ra = _goi_y([_may(ten, "chieu_sang", 100)])
    assert ra["chieu-sang-02---thay-huynh-quang-t8-sang-led-t8--truc-tiep"]["nhap"].get("D11") == so_bong


@pytest.mark.parametrize("ten, so_luong, muc", [
    ("Bơm giải nhiệt", 1, "manh"), ("Bơm tăng áp", 1, "manh"), ("Bơm tăng áp", 2, "can_xac_nhan")])
def test_throttled_pump_size(ten, so_luong, muc):
    g = _goi_y([_may(ten, "bom", so_luong, 15, 12, bien_tan=False)], f"{ten} phải khép van.")[
        "bom-06---bt-bom--van-dieu-tiet"]
    assert g["muc"] == muc and ("D11" in g["nhap"]) == (muc == "manh")


@pytest.mark.parametrize("nganh", ["khach_san", "Văn phòng", "truong_hoc", "sieu_thi", "benh_vien"])
def test_bms_for_every_building_type(nganh):
    assert "dien-03---bms" in _goi_y([], "Chưa có hệ thống BMS.", nganh=nganh)
