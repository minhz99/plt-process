"""Kho câu nhận xét tự động Bảng 6.3: đa dạng trong một bảng, tất định ngoài scope."""
from __future__ import annotations

import io
import re
import zipfile

import pytest

from modules.report import gen_word as gw
from modules.report import remark_templates as rt

STABLE = rt.T6_STABLE_REMARKS
FIRST = "Thiết bị vận hành ổn định"
DI_LABEL = "Độ lệch pha dòng điện cao"
FORBIDDEN = ("cos", "φ", "sóng hài", "thd", "tdd", "độ lệch chuẩn", "đạt tiêu chuẩn",
             "các thông số đạt", "bất thường")


def _ok(name="", **kw):
    return gw._t6_auto_nhan_xet(4, 0.9, 8, name=name, **kw)


def _bad(name="", **kw):
    return gw._t6_auto_nhan_xet(15, 0.9, 8, name=name, **kw)


def _no_adjacent_duplicate(seq):
    return all(a != b for a, b in zip(seq, seq[1:]))


# ---------- TC1-TC3: kho câu ----------
def test_pool_sizes_unique_and_first_is_old_sentence():
    issue = rt.get_t6_issue_templates("X")
    assert len(STABLE) == 8 and len(set(STABLE)) == len(STABLE)
    assert len(issue) == len(rt.T6_ISSUE_SUFFIXES) >= 5 and len(set(issue)) == len(issue)
    assert len(set(rt.T6_ISSUE_SUFFIXES)) == len(rt.T6_ISSUE_SUFFIXES)
    assert STABLE[0] == FIRST
    assert all(t.startswith("X; ") for t in issue) and "X" not in issue
    assert rt.T6_ISSUE_SUFFIX_MAX_LABELS == 2


@pytest.mark.parametrize("text", list(STABLE) + rt.get_t6_issue_templates("X"))
def test_pool_sentence_rules(text):
    assert not re.search(r"\d", text)
    for word in FORBIDDEN:
        assert word not in text.lower(), (word, text)
    assert not text.endswith(".")
    assert text == text.strip() and "  " not in text and "{" not in text
    assert len(text.removeprefix("X").split()) <= 15


@pytest.mark.parametrize("text", STABLE)
def test_stable_pool_keeps_meaning(text):
    assert "ổn định" in text


@pytest.mark.parametrize("text", rt.get_t6_issue_templates("X"))
def test_issue_pool_starts_with_label(text):
    assert text.startswith("X; ")
    assert text.removeprefix("X; ") in rt.T6_ISSUE_SUFFIXES


# ---------- TC4: ngoài scope ----------
def test_outside_scope_deterministic_by_name():
    names = [f"Thiết bị {i}" for i in range(20)]
    first = [_ok(n) for n in names]
    assert first == [_ok(n) for n in names]
    assert first == [_ok(n) for n in reversed(names)][::-1]   # không phụ thuộc thứ tự gọi
    assert set(first) <= set(STABLE) and len(set(first)) >= 2


def test_outside_scope_violation_deterministic_by_name():
    names = [f"Thiết bị {i}" for i in range(20)]
    first = [_bad(n) for n in names]
    assert first == [_bad(n) for n in names]
    assert set(first) <= set(rt.get_t6_issue_templates(DI_LABEL)) and len(set(first)) >= 2


# ---------- TC5-TC6: trong scope ----------
def test_scope_first_n_stable_all_different():
    n = len(STABLE)
    with gw.remark_variety_scope():
        got = [_ok(f"Máy {i}") for i in range(n)]
    assert sorted(got) == sorted(STABLE)


def test_scope_twenty_stable_no_adjacent_duplicate_and_balanced():
    with gw.remark_variety_scope():
        got = [_ok(f"Máy {i}") for i in range(20)]
    assert _no_adjacent_duplicate(got)
    counts = [got.count(s) for s in STABLE]
    assert max(counts) - min(counts) <= 1


@pytest.mark.parametrize("name", ["", "Máy nén khí"])
def test_scope_identical_names_still_rotate(name):
    with gw.remark_variety_scope():
        got = [_ok(name) for _ in range(len(STABLE) + 1)]
    assert len(set(got[:len(STABLE)])) == len(STABLE)
    assert _no_adjacent_duplicate(got)


def test_scope_five_violations_all_different():
    with gw.remark_variety_scope():
        got = [_bad(f"Máy {i}") for i in range(5)]
    assert len(set(got)) == 5
    assert all(t.startswith(DI_LABEL) for t in got)


def test_scope_interleaved_slots_are_independent():
    with gw.remark_variety_scope():
        got = [(_ok(f"A{i}"), _bad(f"B{i}")) for i in range(5)]
    assert len({a for a, _ in got}) == 5
    assert len({b for _, b in got}) == 5


def test_scope_same_input_same_sequence():
    def run():
        with gw.remark_variety_scope():
            return [_ok(f"Máy {i}") for i in range(12)]

    assert run() == run()


def test_multiple_violations_keep_labels_at_start():
    head = gw._PQ_LABELS["du_dev"][1]
    for i in range(10):
        got = gw._t6_auto_nhan_xet(15, 0.9, 8, name=f"Tủ {i}", delta_u=6, u_min=330, u_max=395)
        assert got.startswith(head), got
        assert DI_LABEL.lower() in got.lower()
        assert not re.search(r"\d", got) and "cos" not in got.lower() and "sóng hài" not in got


def test_harmonics_and_low_pf_never_mentioned():
    with gw.remark_variety_scope():
        got = [gw._t6_auto_nhan_xet(4, 0.2, 60, name=f"Máy {i}", thd=30) for i in range(16)]
    assert set(got) <= set(STABLE)


# ---------- TC7: file docx ----------
def _devices(n, **over):
    base = {"I": 10, "delta_I": 3, "cos_phi": 0.95, "P": 5, "tdd": 5}
    return [{**base, **over, "ten": f"TB-{i:02d}"} for i in range(n)]


def _column(path, n, prefix="TB-"):
    docx = pytest.importorskip("docx")
    rows = [[c.text.strip() for c in r.cells] for t in docx.Document(str(path)).tables for r in t.rows]
    return [next(r for r in rows if f"{prefix}{i:02d}" in r)[-1] for i in range(n)]


@pytest.mark.parametrize("n", [4, 8, 20])
def test_docx_stable_rows_vary_and_repeatable(tmp_path, n):
    pytest.importorskip("docx")
    devices = _devices(n)
    first = _column(gw.generate_table6_docx(devices, tmp_path / "a.docx"), n)
    second = _column(gw.generate_table6_docx(devices, tmp_path / "b.docx"), n)
    assert first == second
    assert set(first) <= set(STABLE)
    assert _no_adjacent_duplicate(first)
    assert len(set(first)) == min(n, len(STABLE))


def test_docx_manual_remark_untouched(tmp_path):
    pytest.importorskip("docx")
    devices = _devices(3)
    devices[1]["nhan_xet"] = "Ghi chú nhập tay của kỹ sư"
    got = _column(gw.generate_table6_docx(devices, tmp_path / "m.docx"), 3)
    assert got[1] == "Ghi chú nhập tay của kỹ sư"
    assert {got[0], got[2]} <= set(STABLE) and got[0] != got[2]


def test_zip_without_excel_rows_vary(tmp_path):
    pytest.importorskip("docx")
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        for i in range(8):
            zf.writestr(f"Project/S{i + 1:03d} - TB-{i:02d}/PS-SD{100 + i}.BMP", b"bmp")
    out, _ = gw.generate_table6_from_zip(bio.getvalue(), tmp_path / "z.docx")
    got = _column(out, 8)
    assert sorted(got) == sorted(STABLE)


# ---------- TC9: biên ----------
def test_empty_name_deterministic():
    assert gw._t6_auto_nhan_xet(4, 0.9, 8) == gw._t6_auto_nhan_xet(4, 0.9, 8)
    assert gw._t6_auto_nhan_xet(4, 0.9, 8) in STABLE
    assert gw._t6_auto_nhan_xet(None, None, None) in STABLE


def test_empty_device_list(tmp_path):
    pytest.importorskip("docx")
    assert gw.generate_table6_docx([], tmp_path / "e.docx").is_file()
    assert gw._REMARK_VARIETY.get() is None


# ---------- TC10: lỗi không được rò trạng thái ----------
def test_missing_template_rejected_without_leak(tmp_path):
    with pytest.raises(FileNotFoundError):
        gw.generate_table6_docx(_devices(2), tmp_path / "x.docx", template_path=tmp_path / "no.docx")
    assert gw._REMARK_VARIETY.get() is None


def test_bad_device_inside_loop_rejected_without_leak(tmp_path):
    with pytest.raises(AttributeError):
        gw.generate_table6_docx(_devices(2) + [None], tmp_path / "x.docx")
    assert gw._REMARK_VARIETY.get() is None
    assert not (tmp_path / "x.docx").exists()


def test_render_error_does_not_leak(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("render hỏng")

    monkeypatch.setattr(gw.DocxTemplate, "render", boom)
    with pytest.raises(RuntimeError):
        gw.generate_table6_docx(_devices(3), tmp_path / "x.docx")
    assert gw._REMARK_VARIETY.get() is None


def test_generating_docx_does_not_change_outside_results(tmp_path):
    pytest.importorskip("docx")
    names = [f"TB-{i:02d}" for i in range(10)]
    before = [_ok(n) for n in names]
    gw.generate_table6_docx(_devices(10), tmp_path / "s.docx")
    assert gw._REMARK_VARIETY.get() is None
    assert [_ok(n) for n in names] == before


# ---------- Vòng sửa 1: TC-R2 đa dạng cấu trúc ----------
def test_stable_pool_structure_is_varied():
    low = [t.lower() for t in STABLE]
    assert sum("thiết bị vận hành ổn định" in t for t in low) <= 2
    assert len({tuple(t.split()[:2]) for t in low}) >= 5
    assert sum(t.startswith("thiết bị") for t in low) <= 3
    assert not any(t.startswith(("ghi nhận", "vận hành")) for t in low)


@pytest.mark.parametrize("text", STABLE)
def test_stable_sentence_claims_nothing_extra(text):
    assert "ổn định" in text and len(text.split()) <= 15
    assert not re.search(r"\d", text)
    for word in ("đạt", "mọi chỉ tiêu", "các thông số", "cos", "φ", "sóng hài"):
        assert word not in text.lower(), (word, text)


# ---------- TC-R3: đuôi cùng mức ----------
@pytest.mark.parametrize("suffix", rt.T6_ISSUE_SUFFIXES)
def test_issue_suffix_same_level(suffix):
    low = suffix.lower()
    assert "theo dõi" in low
    for word in ("vận hành", "khắc phục", "lưu ý"):
        assert word not in low, (word, suffix)
    assert len(suffix.split()) <= 15 and not suffix.endswith(".") and not re.search(r"\d", suffix)


# ---------- TC-R4: không lặp "vận hành" ----------
@pytest.mark.parametrize("key", [k for k in gw._PQ_LABELS if k not in gw._T6_EXCLUDED_VIOLATIONS])
def test_no_repeated_van_hanh_for_any_label(key):
    for text in rt.get_t6_issue_templates(gw._PQ_LABELS[key][1]):
        assert text.lower().count("vận hành") <= 1, text


@pytest.mark.parametrize("scoped", [False, True])
def test_overload_only_says_van_hanh_once(scoped):
    def run():
        return [_ok(f"Bơm {i}", p_kw=100, pdm=50) for i in range(12)]

    if scoped:
        with gw.remark_variety_scope():
            got = run()
    else:
        got = run()
    assert len(set(got)) >= 2
    for text in got:
        assert text.startswith("Vận hành quá tải; "), text
        assert text.lower().count("vận hành") == 1, text


# ---------- TC-R5: 1-2 chỉ tiêu luôn có đuôi ----------
def _joined(*keys):
    return gw._join_mid_sentence([gw._PQ_LABELS[k][1] for k in gw._PQ_ORDER if k in keys])


@pytest.mark.parametrize("scoped", [False, True])
def test_one_violation_always_has_suffix(scoped):
    allowed = rt.get_t6_issue_templates(DI_LABEL)
    if scoped:
        with gw.remark_variety_scope():
            got = [_bad(f"Máy {i}") for i in range(12)]
    else:
        got = [_bad(f"Máy {i}") for i in range(12)]
    assert set(got) <= set(allowed)


@pytest.mark.parametrize("args, over, keys", [
    (15, {"delta_u": 6}, ("delta_u", "delta_i")),
    (15, {"p_kw": 100, "pdm": 50}, ("delta_i", "overload")),
    (4, {"u_min": 330, "u_max": 395}, ("du_dev",)),
    (4, {"delta_u": 6, "p_kw": 100, "pdm": 50}, ("delta_u", "overload")),
])
def test_up_to_two_violations_label_then_suffix(args, over, keys):
    for i in range(12):
        got = gw._t6_auto_nhan_xet(args, 0.9, 8, name=f"Tủ {i}", **over)
        head, sep, tail = got.partition("; ")
        assert (head, sep) == (_joined(*keys), "; "), got
        assert tail in rt.T6_ISSUE_SUFFIXES, got


# ---------- TC-R6: từ 3 chỉ tiêu trở lên, không đuôi ----------
MANY = [
    ({"delta_u": 6, "u_min": 330, "u_max": 395}, ("du_dev", "delta_u", "delta_i")),
    ({"delta_u": 6, "p_kw": 100, "pdm": 50}, ("delta_u", "delta_i", "overload")),
    ({"delta_u": 6, "u_min": 330, "u_max": 395, "p_kw": 100, "pdm": 50},
     ("du_dev", "delta_u", "delta_i", "overload")),
]


@pytest.mark.parametrize("over, keys", MANY)
def test_three_or_more_violations_list_only(over, keys):
    def run():
        return {gw._t6_auto_nhan_xet(15, 0.9, 8, name=f"Tủ {i}", **over) for i in range(12)}

    outside = run()
    with gw.remark_variety_scope():
        inside = run()
    assert outside == inside == {_joined(*keys)}
    text = outside.pop()
    assert ";" not in text
    assert not any(s in text for s in rt.T6_ISSUE_SUFFIXES)
    assert text.lower().count("vận hành") == ("overload" in keys)


def test_list_only_branch_does_not_consume_rotation():
    over = MANY[0][0]
    with gw.remark_variety_scope():
        plain = [_bad(f"Máy {i}") for i in range(10)]
    with gw.remark_variety_scope():
        mixed = []
        for i in range(10):
            _bad(f"Tủ {i}", **over)
            mixed.append(_bad(f"Máy {i}"))
    assert mixed == plain
