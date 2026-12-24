# -*- coding: utf-8 -*-
"""Vòng 10 (1.14.0): `gp_engine` điền số, tính, ghi file và các route /gp-schema, /gp-compute."""
from __future__ import annotations

import io
import json
import math
import os
import random
import shutil
import subprocess
import time

import openpyxl
import pytest

from modules.ktnl import catalog, gp_engine, gp_workbook
from modules.ktnl.gen_gp import generate_gp
from modules.ktnl.loader_gp import GP1_ID, load_gp
from modules.ktnl.xlsx_calc import Calc, XlError
from tests.test_ktnl_gp_layouts import make_client

LEAK = "khi-nen-01---khac-phuc-ro-ri-khi-nen"
COAL = "md-06---phoi-hop-cap-than-tu-dong"
SPLIT = "khi-nen-06---phan-chia-ap-suat-mnk"
CALC_JSON = json.load(open(os.path.join(gp_workbook.CALC_DIR, "gp_calc.json"),
                           encoding="utf-8"))
ALL_IDS = [e["id"] for e in catalog.load_catalog()["solutions"]]
SOFFICE = shutil.which("soffice") or shutil.which("libreoffice")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def nhap(sid):
    """Số ví dụ cho mọi ô nhập bắt buộc."""
    return {o["o"]: o["vi_du"] for o in gp_engine.input_schema(sid)["o"] if o["loai"] == "nhap"}


def full_info():
    return {o["o"]: o["vi_du"] for o in gp_engine.info_schema()["o"]}


def sel(sid, **kw):
    return {"id": sid, "nhap": nhap(sid), **kw}


def one(result, sid):
    return next(g for g in result["giai_phap"] if g["id"] == sid)


def first_cells(n):
    """n giải pháp đầu thư viện, mỗi giải pháp kèm ô nhập đầu tiên."""
    return [(sid, next(iter(nhap(sid)))) for sid in ALL_IDS[:n]]


@pytest.fixture(scope="module")
def leak_base():
    """Kết quả chuẩn của GP rò rỉ với đủ số ví dụ (dùng chung, chỉ đọc)."""
    return gp_engine.compute([sel(LEAK)], full_info())


@pytest.fixture
def generic(tmp_path):
    """Danh mục có thêm một giải pháp chỉ có mô tả."""
    with open(catalog.CATALOG_PATH, encoding="utf-8") as f:
        data = json.load(f)
    extra = {**data["solutions"][0], "id": "gp-mo-ta", "name": "Giải pháp chỉ có mô tả"}
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps({**data, "solutions": [*data["solutions"], extra]},
                               ensure_ascii=False), encoding="utf-8")
    return str(path)


# ── lược đồ ───────────────────────────────────────────────────────────

def test_input_schema():
    s = gp_engine.input_schema(LEAK)
    assert s["id"] == LEAK and s["ten"] and s["nhom_danh_muc"]
    cells = {o["o"]: o for o in s["o"]}
    assert set(cells) == set(CALC_JSON["solutions"][LEAK]["inputs"])
    for o in s["o"]:
        assert set(o) == {"o", "nhan", "don_vi", "loai", "vi_du"}
        assert o["loai"] in ("nhap", "mau", "giu") and o["nhan"] and isinstance(o["don_vi"], str)
    assert cells["D8"]["vi_du"] == 24 and cells["D8"]["don_vi"]
    assert cells["D13"]["vi_du"] == 10.6


def test_schema_of_every_library_solution():
    for sid in [*ALL_IDS, GP1_ID]:
        s = gp_engine.input_schema(sid)
        assert s["o"] and s["ten"], sid
        assert len({o["o"] for o in s["o"]}) == len(s["o"]), sid
    json.dumps([gp_engine.input_schema(i) for i in ALL_IDS], allow_nan=False)


def test_info_schema():
    cells = {o["o"]: o for o in gp_engine.info_schema()["o"]}
    assert set(cells) == set(CALC_JSON["info"])
    assert cells["D9"]["nhan"] == "Giá điện" and cells["D9"]["vi_du"] == 2000
    assert all(o["loai"] == "nhap" and isinstance(o["don_vi"], str) for o in cells.values())


@pytest.mark.parametrize("sid", ["la", "", "../x", "x" * 500])
def test_unknown_id_raises(sid):
    with pytest.raises(ValueError, match="không có trong thư viện") as e:
        gp_engine.input_schema(sid)
    assert len(str(e.value)) < 150
    with pytest.raises(ValueError, match="không có trong thư viện"):
        gp_engine.compute([{"id": sid}])


# ── tính ──────────────────────────────────────────────────────────────

def test_happy_path_and_groups():
    r = gp_engine.compute([sel(LEAK, nhom=3), sel(SPLIT)],
                          {**full_info()}, company="Giả")
    assert [g["id"] for g in r["giai_phap"]] == [GP1_ID, LEAK, SPLIT]
    assert [g["nhom"] for g in r["giai_phap"]] == [1, 3, 2]
    assert r["duong_dan"] is None and r["thong_tin_chung"] == {"thieu": [], "loi": []}
    g = one(r, LEAK)
    assert g["du"] and g["thieu"] == [] and g["loi"] == []
    k = g["ket_qua"]
    assert set(k) == {"dien_kwh", "nhien_lieu", "don_vi_nhien_lieu", "toe", "co2", "dau_tu",
                      "tiet_kiem", "hoan_von_thang", "npv", "irr"}
    assert k["dien_kwh"] > 0 and k["dau_tu"] > 0 and isinstance(k["npv"], float)
    assert k["tiet_kiem"] == pytest.approx(k["dien_kwh"] * 2000 / 1e6)
    assert k["hoan_von_thang"] == pytest.approx(k["dau_tu"] / k["tiet_kiem"] * 12)
    json.dumps(r, allow_nan=False)


def test_noi_vi():
    r = gp_engine.compute([{"id": GP1_ID, "nhom": 3, "nhap": {"D8": 2025}}],
                          {"D28": 5_000_000, "D9": 2000, **{k: v for k, v in full_info().items()
                                                            if k not in ("D28", "D9")}})
    assert [g["id"] for g in r["giai_phap"]] == [GP1_ID]
    g = r["giai_phap"][0]
    assert g["du"] and g["nhom"] == 3
    assert g["ket_qua"]["dien_kwh"] == pytest.approx(50_000)        # 1% của 5 triệu kWh
    assert g["ket_qua"]["tiet_kiem"] == pytest.approx(100)
    assert g["ket_qua"]["dau_tu"] == 200
    assert g["ket_qua"]["hoan_von_thang"] == pytest.approx(24)
    empty = gp_engine.compute([])["giai_phap"][0]
    assert not empty["du"] and "D8" in {t["o"] for t in empty["thieu"]}


def test_missing_inputs_are_never_replaced_by_examples():
    values = nhap(LEAK)
    del values["E36"]                                   # đơn giá đầu tư
    values["D8"] = "  "
    r = gp_engine.compute([{"id": LEAK, "nhap": values}], full_info())
    g = one(r, LEAK)
    assert {t["o"] for t in g["thieu"]} == {"D8", "E36"} and not g["du"] and not r["du"]
    assert all(set(t) == {"o", "nhan", "don_vi"} and t["nhan"] for t in g["thieu"])
    assert g["ket_qua"]["dau_tu"] is None and g["ket_qua"]["hoan_von_thang"] is None
    assert g["ket_qua"]["dien_kwh"] is None             # phụ thuộc số giờ


def test_missing_info_is_reported_only_when_used():
    r = gp_engine.compute([sel(LEAK)], {"D106": 300})      # chỉ cho số ngày, thiếu giá điện
    missing = {t["o"] for t in r["thong_tin_chung"]["thieu"]}
    assert "D9" in missing and not missing & {"D10", "D106"}
    g = one(r, LEAK)
    assert not g["du"] and g["thieu"] == []
    assert g["ket_qua"]["tiet_kiem"] is None and g["ket_qua"]["dien_kwh"] is not None
    assert g["ket_qua"]["dau_tu"] is not None


def test_zero_is_a_value_not_missing():
    r = gp_engine.compute([{"id": LEAK, "nhap": {**nhap(LEAK), "E36": 0}}], full_info())
    g = one(r, LEAK)
    assert g["du"] and g["ket_qua"]["dau_tu"] == 0


def test_excel_error_result_is_none():
    r = gp_engine.compute([{"id": LEAK, "nhap": nhap(LEAK)}], {**full_info(), "D9": 0})
    g = one(r, LEAK)
    assert g["du"] and g["ket_qua"]["tiet_kiem"] == 0
    assert g["ket_qua"]["hoan_von_thang"] is None


def test_foreign_cells_cannot_overwrite_formulas(tmp_path, leak_base):
    values = {**nhap(LEAK), "D43": 1, "D45": 999, "A1": 5, "Tong hop!D5": 7, "": 1}
    out = str(tmp_path / "a.xlsx")
    g = one(gp_engine.compute([{"id": LEAK, "nhap": values}], full_info(), out), LEAK)
    assert {e["o"] for e in g["loi"]} == {"D43", "D45", "A1", "Tong hop!D5", ""}
    assert not g["du"] and g["ket_qua"] == one(leak_base, LEAK)["ket_qua"]
    wb = openpyxl.load_workbook(out)
    ws = next(w for w in wb if w.title.startswith("2 - "))
    assert str(ws["D43"].value).startswith("=") and str(ws["D45"].value).startswith("=")


def test_bad_values_are_reported_per_cell():
    bad = [True, False, float("nan"), float("inf"), "abc", "10.6", "60%", "=1+1", "1,2,3", [1],
           {"a": 1}, 10 ** 400, "9" * 400]
    cells = first_cells(len(bad))
    r = gp_engine.compute([{"id": sid, "nhap": {**nhap(sid), c: v}}
                           for (sid, c), v in zip(cells, bad)], full_info())
    for (sid, coord), value in zip(cells, bad):
        g = one(r, sid)
        note = (sid, str(value)[:20])
        assert [e["o"] for e in g["loi"]] == [coord], note
        assert len(g["loi"][0]["ly_do"]) < 100, note
        assert coord in {t["o"] for t in g["thieu"]} and not g["du"], note


def test_vietnamese_number_strings():
    pairs = [("55", 55), ("10,6", 10.6), ("1.234,5", 1234.5), ("1.234", 1234), (" 55 ", 55),
             ("\u22125", -5)]
    cells = first_cells(len(pairs))

    def run(k):
        return gp_engine.compute([{"id": sid, "nhap": {**{o: v for o, v in nhap(sid).items() if o != c},
                                                c.lower(): pair[k]}}
                                  for (sid, c), pair in zip(cells, pairs)], full_info())

    text, number = run(0), run(1)
    for sid, _ in cells:
        assert one(text, sid)["loi"] == [], sid
        assert one(text, sid)["ket_qua"] == one(number, sid)["ket_qua"], sid


def test_info_by_label_and_errors(leak_base):
    info = full_info()
    info["giá ĐIỆN"] = info.pop("D9")
    r = gp_engine.compute([sel(LEAK)], {**info, "D99": 1, "D43": 1, "không có": "x"})
    assert one(r, LEAK)["ket_qua"] == one(leak_base, LEAK)["ket_qua"]
    assert {e["o"] for e in r["thong_tin_chung"]["loi"]} == {"D99", "D43", "không có"}
    assert not r["du"]
    r = gp_engine.compute([sel(LEAK)], {**full_info(), "D10": "x"})
    assert [e["o"] for e in r["thong_tin_chung"]["loi"]] == ["D10"] and not r["du"]


def test_sample_cells_are_listed_and_overridable():
    sid = next(s for s, spec in CALC_JSON["solutions"].items()
               if any(v[1] == "mau" for v in spec["inputs"].values()))
    g = one(gp_engine.compute([sel(sid)], full_info()), sid)
    samples = [t["o"] for t in g["con_vi_du"]]
    assert samples
    schema = {o["o"]: o for o in gp_engine.input_schema(sid)["o"]}
    assert {schema[c]["loai"] for c in samples} == {"mau"}
    given = {**nhap(sid), **{c: schema[c]["vi_du"] for c in samples}}
    g2 = one(gp_engine.compute([{"id": sid, "nhap": given}], full_info()), sid)
    assert g2["con_vi_du"] == [] and g2["ket_qua"] == g["ket_qua"]


@pytest.mark.parametrize("selections, info", [
    (None, None), ("x", None), ({"id": LEAK}, None), ([1], None), ([{}], None),
    ([{"id": 1}], None), ([{"id": LEAK, "nhom": 0}], None), ([{"id": LEAK, "nhom": 4}], None),
    ([{"id": LEAK, "nhom": "2"}], None), ([{"id": LEAK, "nhom": True}], None),
    ([{"id": LEAK, "nhom": 2.0}], None), ([{"id": LEAK, "nhap": [1]}], None),
    ([{"id": LEAK}, {"id": LEAK}], None), ([{"id": LEAK}] * 121, None),
    ([], []), ([], "x"), ([], 5),
])
def test_wrong_shapes_raise(selections, info):
    with pytest.raises(ValueError) as e:
        gp_engine.compute(selections, info)
    assert str(e.value)


def test_max_ids_boundary():
    ids = [{"id": f"la-{i}"} for i in range(120)]
    with pytest.raises(ValueError, match="không có trong thư viện"):
        gp_engine.compute(ids)
    with pytest.raises(ValueError, match="tối đa"):
        gp_engine.compute([*ids, {"id": "la-120"}])


def test_description_only_solution(generic):
    s = gp_engine.input_schema("gp-mo-ta", catalog_path=generic)
    assert [o["o"] for o in s["o"]] == ["D7", "D8", "E19"]
    assert s["ten"] == "Giải pháp chỉ có mô tả"
    assert s["o"][0]["don_vi"] == "kWh/năm"
    r = gp_engine.compute([{"id": "gp-mo-ta", "nhap": {"D7": 100000, "D8": 80000, "E19": 100}}],
                          full_info(), catalog_path=generic)
    g = one(r, "gp-mo-ta")
    assert g["du"]
    k = g["ket_qua"]
    assert (k["dien_kwh"], k["tiet_kiem"], k["dau_tu"], k["hoan_von_thang"]) == pytest.approx(
        (20000, 40, 100, 30))
    assert k["npv"] is None and k["irr"] is None
    assert not one(gp_engine.compute([{"id": "gp-mo-ta"}], full_info(),
                                     catalog_path=generic), "gp-mo-ta")["du"]


# ── file ra ───────────────────────────────────────────────────────────

def test_output_file_loads_and_makes_word(tmp_path):
    out = str(tmp_path / "a.xlsx")
    r = gp_engine.compute([sel(LEAK), sel(SPLIT), sel(COAL)], full_info(), out, company="Giả")
    assert r["duong_dan"] == out
    values = openpyxl.load_workbook(out, data_only=True)
    assert values["_PLT"].sheet_state == "hidden"
    assert openpyxl.load_workbook(out).calculation.fullCalcOnLoad
    data = load_gp(out, strict=True)
    assert [s.entry_id for s in data.solutions] == [None, LEAK, SPLIT, COAL]
    for s, g in zip(data.solutions, r["giai_phap"]):
        for attr, key in (("invest", "dau_tu"), ("save_cost", "tiet_kiem")):
            if g["ket_qua"][key] is not None:
                assert getattr(s, attr) == pytest.approx(g["ket_qua"][key]), (g["id"], key)
        assert s.sheet and s.blocks
    word = tmp_path / "a.docx"
    generate_gp(out, str(word))
    assert word.stat().st_size > 10_000


def test_output_of_partial_input_keeps_blank(tmp_path):
    values = nhap(LEAK)
    del values["E36"]
    out = str(tmp_path / "a.xlsx")
    gp_engine.compute([{"id": LEAK, "nhap": values}], full_info(), out)
    s = load_gp(out, strict=True).solutions[1]
    assert s.invest is None and s.payback_months is None and s.save_cost is not None


def test_speed_one_and_all():
    gp_engine.compute([sel(LEAK)], full_info())             # nạp danh mục lần đầu
    selections = [sel(LEAK)]
    info = full_info()
    start = time.perf_counter()
    gp_engine.compute(selections, info)
    assert time.perf_counter() - start < 15          # máy CI chậm hơn
    selections = [sel(sid) for sid in ALL_IDS]
    start = time.perf_counter()
    r = gp_engine.compute(selections, info)
    assert time.perf_counter() - start < 90
    assert len(r["giai_phap"]) == len(ALL_IDS) + 1
    assert not [(g["id"], g["loi"]) for g in r["giai_phap"] if g["loi"]]
    json.dumps(r, allow_nan=False)


@pytest.mark.parametrize("text", ["0.125", "-0.500", "00.123", "10.6", "0.985"])
def test_english_decimals_are_rejected(text):
    assert gp_engine._number(text) is None


@pytest.mark.parametrize("text,value", [("0,125", 0.125), ("1.250", 1250), ("1.234,5", 1234.5)])
def test_vietnamese_numbers(text, value):
    assert gp_engine._number(text) == value


def test_same_cell_with_two_values_is_an_error():
    given, errors = {}, []
    for value in (5, "5", 6):
        gp_engine._put(given, errors, "D7", value)
    assert given == {"D7": 5} and len(errors) == 1


# ── route ─────────────────────────────────────────────────────────────

def test_schema_routes():
    client = make_client()
    res = client.get("/api/ktnl/gp-schema")
    assert res.status_code == 200 and res.get_json() == gp_engine.info_schema()
    res = client.get("/api/ktnl/gp-schema/" + LEAK)
    assert res.status_code == 200 and res.get_json()["o"]
    res = client.get("/api/ktnl/gp-schema/la")
    assert res.status_code == 400 and res.get_json()["error"]


def test_compute_route_json_and_xlsx():
    client = make_client()
    body = {"selections": [sel(LEAK)], "info": full_info(), "company": "Giả"}
    res = client.post("/api/ktnl/gp-compute", json=body)
    assert res.status_code == 200
    data = res.get_json()
    assert "duong_dan" not in data and data["giai_phap"][1]["du"]
    res = client.post("/api/ktnl/gp-compute", json={**body, "xlsx": True})
    assert res.status_code == 200 and res.mimetype == XLSX
    assert "attachment" in res.headers["Content-Disposition"]
    wb = openpyxl.load_workbook(io.BytesIO(res.data), data_only=True)
    assert wb["Tong hop"]["J6"].value == pytest.approx(
        data["giai_phap"][1]["ket_qua"]["tiet_kiem"])


@pytest.mark.parametrize("body", [
    "", "khong phai json", "[]", "null", "1", "[" * 100000, "{}",
    '{"selections": "x"}', '{"selections": [{"id": "la"}]}',
    '{"selections": [{"id": 1}]}', '{"selections": [], "info": []}',
    '{"selections": [], "company": 5}', '{"selections": [], "xlsx": "1"}',
    '{"selections": [], "xlsx": 1}', json.dumps({"selections": [{"id": LEAK}] * 121}),
])
def test_compute_route_rejects(body):
    res = make_client().post("/api/ktnl/gp-compute", data=body, content_type="application/json")
    assert res.status_code == 400 and res.get_json()["error"], body[:80]


def test_compute_route_nan_is_cell_error():
    body = '{"selections": [{"id": "%s", "nhap": {"D12": NaN}}]}' % LEAK
    res = make_client().post("/api/ktnl/gp-compute", data=body, content_type="application/json")
    assert res.status_code == 200 and "NaN" not in res.get_data(as_text=True)
    assert res.get_json()["giai_phap"][1]["loi"][0]["o"] == "D12"


# ── so với LibreOffice ────────────────────────────────────────────────

@pytest.mark.skipif(SOFFICE is None, reason="không có LibreOffice")
@pytest.mark.parametrize("seed", [None, 20261224], ids=["vi_du", "ngau_nhien"])
def test_matches_libreoffice(tmp_path, seed):
    """Mọi ô công thức của gp_calc.xlsx: giá trị của ta trùng giá trị LibreOffice tính lại."""
    rnd = random.Random(seed)

    def pick(v):
        if seed is None:
            return v
        p = rnd.random()
        if p < 0.04:
            return None
        if p < 0.08:
            return 0
        return v * rnd.uniform(0.6, 1.5) if isinstance(v, (int, float)) else v

    wb = openpyxl.load_workbook(os.path.join(gp_workbook.CALC_DIR, "gp_calc.xlsx"))
    for coord, (_label, example) in CALC_JSON["info"].items():
        wb["Thong tin chung"][coord] = pick(example)
    for spec in CALC_JSON["solutions"].values():
        ws = wb[spec["sheet"]]
        for coord, (_label, kind, example) in spec["inputs"].items():
            if kind == "mau" and ws[coord].value is not None:
                example = ws[coord].value
            if not (isinstance(example, str) and example.startswith("=")):
                ws[coord] = pick(example)
    path = tmp_path / "in.xlsx"
    wb.save(path)
    subprocess.run([SOFFICE, "--headless", f"-env:UserInstallation={(tmp_path / 'lo').as_uri()}",
                    "--convert-to", "xlsx:Calc MS Excel 2007 XML", "--outdir",
                    str(tmp_path / "out"), str(path)],
                   check=True, capture_output=True, timeout=180)
    ref = openpyxl.load_workbook(tmp_path / "out" / "in.xlsx", data_only=True)
    ours = Calc(wb).all_formulas()
    assert len(ours) > 18_000

    bad = []
    for (sheet, coord), v in ours.items():
        r = ref[sheet][coord].value
        if isinstance(v, XlError):
            ok = r == v.code
        elif isinstance(v, bool):
            ok = r is v
        elif isinstance(v, str):
            ok = r == v or (v == "" and r is None)
        else:
            tol = 1e-6 if "IRR" in str(wb[sheet][coord].value) else 1e-9
            ok = (isinstance(r, (int, float)) and not isinstance(r, bool)
                  and math.isclose(v, r, rel_tol=tol, abs_tol=tol))
        if not ok:
            bad.append((sheet, coord, v, r, wb[sheet][coord].value))
    assert not bad, f"{len(bad)} ô lệch: {bad[:10]}"
