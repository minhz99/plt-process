"""Nghiệm thu 7 lỗi KEW phát hiện khi chạy dự án thật (TC1..TC37). Dữ liệu tổng hợp."""
from __future__ import annotations

import io
import unicodedata
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from modules.kew import current_trend as ct
from modules.kew import organize_field_zip as ofz
from modules.kew.analyse_kew import parse_inps
from modules.report import gen_word as gw
from modules.report import remark_templates as rt
from tests import kew_synth as ks

import openpyxl

TWO = gw._WAVE_TWO_LEVEL
STEADY = {"ổn định", "tương đối ổn định"}


# ════════════════════════ Lỗi 1: tên entry ZIP ════════════════════════

def _raw_zip(raw=(), flagged=()) -> bytes:
    """ZIP có entry (thư mục mã hoá bằng enc, KHÔNG cờ 0x800) và entry cờ UTF-8."""
    bio = io.BytesIO()
    repl = {}
    with zipfile.ZipFile(bio, "w") as z:
        for name in flagged:
            z.writestr(name, b"data")
        for i, (folder, enc, fname) in enumerate(raw):
            encoded = folder.encode(enc)
            holder = chr(ord("Q") + i) * len(encoded)
            repl[holder.encode("ascii")] = encoded
            z.writestr(f"{holder}/{fname}", b"data")
    data = bio.getvalue()
    for old, new in repl.items():
        data = data.replace(old, new)
    return data


def _extract(data: bytes, dest: Path) -> dict[str, list[str]]:
    gw.safe_extract_zip(data, dest)
    return {d.name: sorted(f.name for f in d.iterdir()) for d in dest.iterdir()}


def test_tc1_cp437_one_folder(tmp_path):
    name = "Máy ép viên 2"
    # hai entry cùng thư mục: dựng riêng để dùng chung một tên giữ chỗ
    bio = io.BytesIO()
    holder = "Q" * len(name.encode("cp437"))
    with zipfile.ZipFile(bio, "w") as z:
        z.writestr(f"{holder}/PS-SD001.BMP", b"bmp")
        z.writestr(f"{holder}/a.png", b"png")
    data = bio.getvalue().replace(holder.encode(), name.encode("cp437"))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert not any(i.flag_bits & 0x800 for i in z.infolist())
    assert _extract(data, tmp_path) == {name: ["PS-SD001.BMP", "a.png"]}
    assert unicodedata.is_normalized("NFC", next(tmp_path.iterdir()).name)


def test_tc2_cp1258(tmp_path):
    data = _raw_zip([("Máy bơm 3", "cp1258", "a.png")])
    assert list(_extract(data, tmp_path)) == ["Máy bơm 3"]


def test_tc3_mixed(tmp_path):
    data = _raw_zip(
        raw=[("Máy ép viên 2", "cp437", "PS-SD001.BMP"), ("Máy biến áp T1", "utf-8", "a.png")],
        flagged=["Máy nén khí/a.png"],
    )
    assert set(_extract(data, tmp_path)) == {"Máy nén khí", "Máy ép viên 2", "Máy biến áp T1"}


def test_tc4_score_and_ascii(tmp_path):
    assert gw._vi_name_score("Máy ép viên 2") > gw._vi_name_score("M\xa0y \u201ap vi\u02c6n 2")
    assert gw._vi_name_score("Pump 01_A-b") == 0
    assert gw._vi_name_score("") == 0
    assert gw._vi_name_score("Đ") > 0
    data = _raw_zip([("Pump 01", "ascii", "a.png")], flagged=["Máy/a.png"])
    assert set(_extract(data, tmp_path)) == {"Pump 01", "Máy"}


def test_tc5_zip_slip_and_bad_source(tmp_path):
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as z:
        z.writestr("../evil.txt", b"x")
    gw.safe_extract_zip(bio.getvalue(), tmp_path / "in")
    assert not (tmp_path / "evil.txt").exists()
    with pytest.raises(TypeError):
        gw.safe_extract_zip(123, tmp_path / "bad")


def test_tc6_lookup_after_extract(tmp_path):
    _extract(_raw_zip([("Máy ép viên 2", "cp437", "a.png")]), tmp_path / "x")
    folder = next((tmp_path / "x").iterdir()).name
    wb = openpyxl.Workbook()
    wb.active.append(["stt", "name", "type", "pdm", "current_char"])
    wb.active.append([1, "Máy ép viên 2", "device", 30, "ổn định"])
    p = tmp_path / "m.xlsx"
    wb.save(p)
    meta = gw.read_device_metadata_from_excel(p)
    hit = gw._lookup_device_metadata(meta, folder)
    assert hit and hit["name"] == "Máy ép viên 2"


# ════════════════════════ Lỗi 2: thư mục bọc ════════════════════════

def _bmps(root: Path, folder: str, idx) -> Path:
    d = root / folder
    d.mkdir(parents=True, exist_ok=True)
    for n in idx:
        (d / f"PS-SD{n:03d}.BMP").write_bytes(b"BM")
    return d


K1, K2 = "S2520-Máy nén khí số 1", "S2521-Máy sấy khí"


def _tc7_tree(root: Path) -> None:
    d = _bmps(root, f"KEW/{K1}", [772, 773, 774])
    (d / "INPS2520.KEW").write_bytes(ks.inps_kew_bytes(ks.device_channels()))
    (d / "a.png").write_bytes(ks.overview_png_bytes())
    _bmps(root, f"KEW/{K2}", [775, 776, 777])


def _scan(root):
    return ofz.scan_prearranged_devices(str(root))


def test_tc7_wrapper(tmp_path):
    _tc7_tree(tmp_path)
    devs, warns = _scan(tmp_path)
    assert [(d.folder_name, d.img_start, d.img_end) for d in devs] == [(K1, 772, 774), (K2, 775, 777)]
    assert [d.excel_row for d in devs] == [2, 3]
    assert warns == []


def test_tc8_excel_names(tmp_path):
    _tc7_tree(tmp_path / "in")
    devs, _ = _scan(tmp_path / "in")
    out = tmp_path / "o.xlsx"
    ofz.create_excel_from_prearranged(devs, str(out))
    ws = openpyxl.load_workbook(out).active
    col = [c.value for c in ws[1]].index("name")
    assert [r[col] for r in ws.iter_rows(min_row=2, values_only=True)] == ["Máy nén khí số 1", "Máy sấy khí"]


def test_tc9_two_level_wrapper(tmp_path):
    _bmps(tmp_path, "Proj/KEW/S0001-A", [1])
    _bmps(tmp_path, "Proj/KEW/S0002-B", [2])
    assert [d.folder_name for d in _scan(tmp_path)[0]] == ["S0001-A", "S0002-B"]


def test_tc10_wrapper_plain_names(tmp_path):
    _bmps(tmp_path, "KEW/Máy A", [10])
    _bmps(tmp_path, "KEW/Máy B", [11])
    assert [d.folder_name for d in _scan(tmp_path)[0]] == ["Máy A", "Máy B"]


def test_tc11_old_behaviour(tmp_path):
    _bmps(tmp_path, "Máy bơm/anh", [1])
    (tmp_path / "Tủ X").mkdir()
    (tmp_path / "Tủ X" / "INPS0001.KEW").write_bytes(b"x")
    _bmps(tmp_path, "Tủ X/d1", [1])
    _bmps(tmp_path, "Tủ X/d2", [2])
    devs = {d.folder_name: d.bmp_indices for d in _scan(tmp_path)[0]}
    assert devs == {"Máy bơm": [1], "Tủ X": [1, 2]}


def test_tc12_pure_s_dirs_skipped_and_wrap_order(tmp_path):
    _bmps(tmp_path, "S0001", [1])
    _bmps(tmp_path, "KEW/S0001", [2])
    _bmps(tmp_path, "KEW/S0003-C", [2, 0, 998, 1, 999, 997])
    devs, _ = _scan(tmp_path)
    assert [d.folder_name for d in devs] == ["S0003-C"]
    assert devs[0].bmp_indices == [997, 998, 999, 0, 1, 2]


def test_tc13_duplicate_names(tmp_path):
    # mỗi nhánh A/B là thư mục bọc nhờ con dạng Sxxxx-Tên
    _bmps(tmp_path, "A/S0001-X", [1])
    _bmps(tmp_path, "B/S0001-X", [2])
    devs, warns = _scan(tmp_path)
    assert [d.folder_name for d in devs] == ["S0001-X", "S0001-X_2"]
    assert len([w for w in warns if "trùng tên" in w]) == 1


def test_tc13_depth_limit_and_empty(tmp_path):
    assert _scan(tmp_path) == ([], [])

    def build(root, levels):
        # mỗi lớp bọc có 2 nhánh chứa ảnh
        path = "w"
        _bmps(root, f"{path}/phu", [900])
        for i in range(levels - 1):
            path += "/w"
            _bmps(root, f"{path}/phu{i}", [901 + i])
        _bmps(root, f"{path}/dich", [1])
        return [d.folder_name for d in _scan(root)[0]]

    assert "dich" in build(tmp_path / "d5", 5)      # 5 lớp bọc: còn nhận
    assert "dich" not in build(tmp_path / "d6", 6)  # 6 lớp: bỏ nhánh


def test_tc14_process(tmp_path, monkeypatch):
    import modules.image.ocr_kew as ocr

    monkeypatch.setattr(ocr, "read_device_ocr", lambda *a, **k: ({}, []))
    _tc7_tree(tmp_path / "in")
    (tmp_path / "work").mkdir()
    out, _warns, errors = ofz.process_prearranged_zip_bytes(
        str(tmp_path / "in"), str(tmp_path / "work"), "P")
    assert errors == []
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        parts = [n.split("/") for n in names]
        for k in (K1, K2):
            assert any(k in p[:-1] for p in parts), names
        assert not any("KEW" in p[:-1] for p in parts), names
        xlsx = next(n for n in names if n.endswith(".xlsx"))
        ws = openpyxl.load_workbook(io.BytesIO(z.read(xlsx))).active
    assert ws.max_row == 3


# ════════════════════════ Lỗi 3: Load/Unload ════════════════════════

def _remark(name="Máy nghiền số 1", kind="device", raw_kind=None, current_char="load/unload", **o):
    kw = dict(u_min=390, u_max=405, delta_u=1, delta_i=4, p_kw=30, cos_phi=0.9,
              thd_max=3, tdd_max=8, pdm_kva=None, nominal_voltage=400.0)
    kw.update(o)
    return gw._compose_remarks_from_excel_fields(
        name=name, kind=kind, raw_kind=raw_kind, current_char=current_char, **kw)


@pytest.mark.parametrize("repeat", [False, True])
@pytest.mark.parametrize("raw", [None, "4", "device", "nontai"])
def test_tc16_non_compressor_general_map(raw, repeat):
    s = _remark(raw_kind=raw, is_repeat_category=repeat)
    assert "load/unload" not in s.lower()
    assert "máy nén" not in s.lower()
    if repeat:
        assert TWO in s
    else:
        assert "đóng/ngắt" in s or "hai mức" in s


@pytest.mark.parametrize("repeat", [False, True])
@pytest.mark.parametrize("raw", ["lighting", "vfd", "chiller", "welding", "building", "ups",
                                 "solar", "servo"])
def test_tc16_non_compressor_own_map(raw, repeat):
    """Nhóm có bộ câu riêng (không qua map chung): chỉ cần không nêu Load/Unload."""
    s = _remark(raw_kind=raw, is_repeat_category=repeat)
    assert "load/unload" not in s.lower()
    assert "máy nén khí" not in s.lower()


def test_tc16_name_alone_does_not_make_compressor():
    assert "load/unload" not in _remark(name="Máy nén khí 1").lower()


@pytest.mark.parametrize("raw", ["compressor", "4compressor"])
def test_tc17_compressor_keeps_load_unload(raw):
    assert "load/unload" in _remark(name="MNK 1", raw_kind=raw).lower()


def _mba_wave_sentences(key):
    return rt.get_wave_mba_map("")[key]


def test_tc18_mba():
    s = _remark(name="MBA T1", kind="mba")
    assert "load/unload" not in s.lower() and "máy nén" not in s.lower()
    assert any(x in s for x in _mba_wave_sentences(TWO))


def _bimodal():
    return pd.DataFrame({"AVG_A1[A]": ([10.0] * 10 + [50.0] * 10) * 5})


def test_tc19_bimodal():
    est = gw._estimate_current_char_from_df
    assert est(_bimodal(), name="Máy dập", kind="device") == TWO
    assert est(_bimodal(), name="Máy dập", kind="compressor") == "load/unload"


def test_tc20_two_level_templates():
    s = rt.get_wave_dev_by_category("general", TWO)
    assert len(s) == 5 == len(set(s))
    for x in s:
        for bad in ("load/unload", "máy nén", "bước nhảy", "sụt áp"):
            assert bad not in x.lower()
    assert gw._wave_phrase_from_char(TWO) == TWO


# ════════════════════════ Lỗi 4: viết tắt ════════════════════════

@pytest.mark.parametrize("raw,expected", [
    ("MBA-1250kVA-Loại siêu giảm tổn thất", None),
    ("MSB1 tổng", None), ("PCCC-Bơm", None), ("ĐHKK tầng 2", None), ("T1 MBA", None),
    ("AB", None),
    ("Máy ép viên 2", "máy ép viên 2"), ("Mba trạm", "mba trạm"),
    ("MBAx", "mBAx"), ("", ""),
])
def test_tc21_format_name_mid(raw, expected):
    assert gw._format_name_mid(raw) == (raw if expected is None else expected)


def test_tc22_mba_name_in_remark():
    name = "MBA-1250kVA-Loại siêu giảm tổn thất"
    s = _remark(name=name, kind="mba", current_char="ổn định")
    assert name in s and "mBA-" not in s


# ════════════════════════ Lỗi 5: câu dòng điện MBA ════════════════════════

WAVES = [
    "ổn định", "tương đối ổn định", "ổn định nhưng có biến đổi", "dao động quanh ngưỡng",
    "dao động biên độ lớn", "cao đột biến và có tính chu kỳ", "load/unload", "biên độ nhỏ",
    "biến đổi nhẹ", "dao động nhẹ", "biến đổi liên tục theo tải", "biến đổi liên tục",
    "biến đổi mượt mà theo tần số", "ổn định nhưng có sự biến đổi trong quá trình đo",
    "biến đổi theo ca sản xuất", "dao động liên tục với biên độ lớn", TWO, None,
] + list(dict.fromkeys(gw._CURRENT_CHAR_MAP.values()))


@pytest.mark.parametrize("v", WAVES)
def test_tc23_every_wave_has_mba_key(v):
    phrase = gw._wave_phrase_from_char(v)
    if "load/unload" in phrase.lower():
        phrase = TWO
    assert phrase.strip().lower() in rt.get_wave_mba_map("")


@pytest.mark.parametrize("v", WAVES)
def test_tc24_no_raw_phrase(v):
    s = _remark(name="MBA T1", kind="mba", current_char=v)
    for bad in ("tại thời điểm đo kiểm dao động", "đo kiểm biến đổi", "đo kiểm cao đột biến",
                "đo kiểm load/unload", "đo kiểm biên độ"):
        assert bad not in s.lower()


def test_tc24_map_lists():
    m = rt.get_wave_mba_map("")
    for key, lst in m.items():
        assert lst and len(lst) == len(set(lst)), key
        for x in lst:
            assert "sóng hài" not in x and "THD" not in x and "TDD" not in x, x
    assert m["dao động biên độ lớn"] is m["dao động liên tục với biên độ lớn"]


def test_tc24_unknown_text_fallback():
    s = _remark(name="MBA T1", kind="mba", current_char="răng cưa lạ")
    assert "Biểu đồ dòng điện tiêu thụ tại máy biến áp răng cưa lạ trong thời gian đo kiểm." in s


def test_tc25_rotation():
    pool = _mba_wave_sentences("biến đổi liên tục")
    got = []
    with gw.remark_variety_scope():
        for n in ("MBA T1", "MBA T2", "MBA T3"):
            s = _remark(name=n, kind="mba", current_char="biến đổi liên tục")
            got.append(next(x for x in pool if x in s))
    assert len(set(got)) > 1


# ════════════════════════ Lỗi 6: cảnh báo vô lý ════════════════════════

def _warn(**kw):
    base = dict(thd=None, tdd=None, delta_u=None, delta_i=None, cos_phi=None)
    base.update(kw)
    return gw._implausible_value_warnings("MNK số 2", **base)


def test_tc26_examples():
    w = _warn(thd=244)
    assert len(w) == 1 and "THDmax" in w[0] and "244,00%" in w[0] and "«MNK số 2»" in w[0]
    w = _warn(delta_u=100)
    assert len(w) == 1 and "ΔU" in w[0]


def test_tc26_boundaries():
    assert _warn(thd=50, tdd=200, delta_u=20, delta_i=100, cos_phi=0.05) == []
    assert _warn(thd=0, tdd=0, delta_u=0, delta_i=0, cos_phi=1.0) == []
    assert _warn(cos_phi=-0.9) == []
    w = _warn(thd=50.01, tdd=200.5, delta_u=20.01, delta_i=100.5, cos_phi=0.04)
    assert len(w) == 5
    for line, label in zip(w, ("THDmax", "TDDmax", "ΔU", "ΔI", "cosφ")):
        assert label in line
    assert len(_warn(cos_phi=1.01)) == 1


@pytest.mark.parametrize("field", ["thd", "tdd", "delta_u", "delta_i"])
def test_tc26_negative(field):
    w = _warn(**{field: -1})
    assert len(w) == 1 and "giá trị âm" in w[0]


def test_tc26_missing():
    nan = float("nan")
    assert _warn() == []
    assert _warn(thd=nan, tdd=nan, delta_u=nan, delta_i=nan, cos_phi=nan) == []


def test_tc27_word_unchanged(tmp_path):
    params = {"current_char": "Ổn định", "u_min": 380, "u_max": 395, "thd": 244, "delta_u": 100}

    def run(w):
        return gw._resolve_remarks_field(
            kind="device", folder=tmp_path, name="Bơm 5", user_remarks="",
            nominal_voltage=None, excel_params=dict(params), warnings=w)

    w: list[str] = []
    assert run(w) == run(None)
    bad = [x for x in w if "bất thường" in x]
    assert len(w) == 2 == len(bad), w
    assert "THDmax" in w[0] and "ΔU" in w[1]


# ════════════════════════ Lỗi 7: cắt chuyển tiếp ════════════════════════

def STABLE(n):
    return [50 + 0.3 * ((k % 3) - 1) for k in range(n)]


def _df(values):
    return pd.DataFrame({f"AVG_A{i}[A]": [float(v) for v in values] for i in (1, 2, 3)})


HEAD_OFF = [0] * 15 + STABLE(105)
HEAD_SPIKE = [0] * 10 + [300] * 3 + STABLE(107)
TAIL_OFF = STABLE(100) + [20] * 2 + [0] * 15
LU = [0] * 5 + ([35] * 5 + [100] * 10) * 8
SHIFT = [80] * 60 + [30] * 60


def _in_band(a):
    return bool(((a >= 49) & (a <= 51)).all())


def test_tc29_trim_head():
    a = ct.trim_transients(HEAD_SPIKE)
    assert len(a) == 107 and _in_band(a)
    assert len(ct.trim_transients(HEAD_OFF)) == 105


def test_tc30_trim_tail():
    a = ct.trim_transients(TAIL_OFF)
    assert len(a) == 100 and _in_band(a)


def test_tc31_no_trim():
    for x in ([0, 0, 50, 0, 0], STABLE(120), [0] * 120, []):
        assert np.array_equal(ct.trim_transients(x), np.asarray(x, dtype=float))
    assert len(ct.trim_transients([10] * 30 + [50] * 70)) == 100
    assert np.array_equal(ct.trim_transients([1.0, float("nan"), 2.0]), [1.0, 2.0])


def test_tc31_middle_stop_kept():
    x = STABLE(50) + [0] * 10 + STABLE(50)
    assert len(ct.trim_transients(x)) == 110


def test_tc32_count():
    n = ct.count_level_transitions
    assert n(_bimodal()["AVG_A1[A]"]) == 9
    assert n(SHIFT) == 1
    assert n([10, 50] * 50) == 0
    assert n(STABLE(120)) == 0
    assert n([10, 50, 10, 50, 10]) == 0
    assert n([0] * 50) == 0
    assert n([]) == 0


@pytest.mark.parametrize("blocks,expected_lu", [(3, False), (4, True)])
def test_tc32_transition_threshold(blocks, expected_lu):
    """Đúng ngưỡng: 2 lần chuyển mức không nhận, 3 lần thì nhận."""
    x = [v for i in range(blocks) for v in [35 if i % 2 == 0 else 100] * 30]
    assert ct.count_level_transitions(x) == blocks - 1
    assert (ofz._estimate_current_char_from_df(_df(x)) == "load/unload") is expected_lu
    got = gw._estimate_current_char_from_df(_df(x), kind="compressor")
    assert (got == "load/unload") is expected_lu


@pytest.mark.parametrize("series", [HEAD_OFF, HEAD_SPIKE, TAIL_OFF], ids=["head", "spike", "tail"])
def test_tc33_tc34_start_stop_not_load_unload(series):
    assert ofz._estimate_current_char_from_df(_df(series)) in STEADY
    for k in ("compressor", "device", ""):
        got = gw._estimate_current_char_from_df(_df(series), name="Máy nén khí 1", kind=k)
        assert got in STEADY, (k, got)


def test_tc35_real_load_unload():
    assert ofz._estimate_current_char_from_df(_df(LU)) == "load/unload"
    assert gw._estimate_current_char_from_df(_df(LU), kind="compressor") == "load/unload"
    assert gw._estimate_current_char_from_df(_df(LU), kind="device") == TWO


def test_tc36_single_shift_rejected():
    got = ofz._estimate_current_char_from_df(_df(SHIFT))
    assert got and got != "load/unload"
    for k in ("compressor", "device"):
        got = gw._estimate_current_char_from_df(_df(SHIFT), kind=k)
        assert got and got not in ("load/unload", TWO), (k, got)


def test_tc37_synth_inps_stable(tmp_path):
    p = tmp_path / "INPS0001.KEW"
    p.write_bytes(ks.inps_kew_bytes(ks.device_channels()))
    _, df = parse_inps(str(p))
    assert ofz._estimate_current_char_from_df(df) == "ổn định"


def test_tc37_shared_module(monkeypatch):
    assert "from __future__ import annotations" in Path(ct.__file__).read_text(encoding="utf-8")
    assert ofz.trim_transients is ct.trim_transients
    assert ofz.count_level_transitions is ct.count_level_transitions
    calls = []
    for fname in ("trim_transients", "count_level_transitions"):
        real = getattr(ct, fname)
        monkeypatch.setattr(ct, fname, lambda x, _r=real, _n=fname: (calls.append(_n), _r(x))[1])
    gw._estimate_current_char_from_df(_df(LU), kind="compressor")
    assert set(calls) == {"trim_transients", "count_level_transitions"}


def test_tc9_three_level_wrapper(tmp_path):
    _bmps(tmp_path, "Proj/2026/KEW/S0001-A", [1])
    _bmps(tmp_path, "Proj/2026/KEW/S0002-B", [2])
    devs, _ = _scan(tmp_path)
    assert [(d.folder_name, d.bmp_indices) for d in devs] == [("S0001-A", [1]), ("S0002-B", [2])]


def test_tc11_single_child_chain_stays_one_device(tmp_path):
    _bmps(tmp_path, "Máy bơm/anh/lan1", [1, 2])
    devs, _ = _scan(tmp_path)
    assert [(d.folder_name, d.bmp_indices) for d in devs] == [("Máy bơm", [1, 2])]


def test_tc11_empty_s_named_child_keeps_device_name(tmp_path):
    _bmps(tmp_path, "Máy bơm/anh", [1])
    (tmp_path / "Máy bơm" / "S0001-ghi chú").mkdir()
    devs, _ = _scan(tmp_path)
    assert [d.folder_name for d in devs] == ["Máy bơm"]
