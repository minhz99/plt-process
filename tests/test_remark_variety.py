"""Nghiệm thu đa dạng mẫu câu nhận xét KEW trong phạm vi một báo cáo (TC1-TC14)."""
from __future__ import annotations

import hashlib
import random
import re
import threading
from collections import Counter

import pytest

from modules.report import gen_word as gw
from modules.report import remark_templates as rt

N = 15
DEVICE = dict(
    kind="device", raw_kind=None, current_char="ổn định", u_min=395, u_max=405,
    nominal_voltage=400, delta_u=0.3, delta_i=2.0, cos_phi=0.95, thd_max=2.0,
    tdd_max=5.0, p_kw=None, extra_seed="",
)
EXCEL = dict(current_char="ổn định", u_min=395, u_max=405, delta_u=0.3, delta_i=2.0,
             cos_phi=0.95, thd=2.0, tdd=5.0)
QUALITIES = ("tốt", "tương đối tốt", "chưa thực sự tốt")
REQUIRED = {"opening_dev", "wave_general_device", "pf_dev", "volt_verdict",
            "volt_sent", "unb_ok", "harm_ok"}


def compose(name, **over):
    return gw._compose_remarks_from_excel_fields(name=name, **{**DEVICE, **over})


def names(n=N):
    return [f"Tủ điện {i}" for i in range(1, n + 1)]


def run_scope(**over):
    with gw.remark_variety_scope() as st:
        out = [compose(n, **over) for n in names()]
    return out, st


def by_slot(picks):
    res = {}
    for slot, idx in picks:
        res.setdefault(slot, []).append(idx)
    return res


def opening_index(text, name):
    mid = gw._format_name_mid(name)
    found = [i for q in QUALITIES
             for i, s in enumerate(rt.get_device_openings(mid, q)) if text.startswith(s)]
    assert len(found) == 1, text
    return found[0]


def distinct_count(slot):
    """Số chuỗi khác nhau của ô, lấy từ kho mẫu (không suy từ nhật ký picks)."""
    suffix, _, n = slot
    known = {
        "opening_dev": rt.get_device_openings("x", "tốt"),
        "pf_dev": rt.get_pf_dev_templates("0,95", 0.95 if n == 7 else 0.85),
        "volt_verdict": (rt.get_volt_verdict_ok_templates() if slot[1] == "ok"
                         else rt.get_volt_verdict_bad_templates()),
        "wave_general_device": rt.get_wave_dev_by_category("general_device", "ổn định"),
    }
    return len(set(known[suffix])) if suffix in known else None


def assert_rotation(picks):
    for slot, seq in by_slot(picks).items():
        k = distinct_count(slot) or slot[2]
        head = seq[:min(k, len(seq))]
        assert len(set(head)) == len(head), (slot, seq)
        counts = Counter(seq)
        used = list(counts.values()) + [0] * (k - len(counts))
        assert max(used) - min(used) <= 1, (slot, counts)
        if k > 1:
            assert all(a != b for a, b in zip(seq, seq[1:])), (slot, seq)


# ── TC2: ngoài scope giống thuật toán cũ ────────────────────────────
def _old_choice(choices, seed_text, suffix="", extra_seed=""):
    if not choices:
        return ""
    key = f"{seed_text}_{extra_seed}_{suffix}" if (suffix or extra_seed) else seed_text
    seed_int = int(hashlib.md5(key.encode('utf-8')).hexdigest(), 16)
    return random.Random(seed_int).choice(choices)


def test_tc2_matches_old_algorithm():
    gen = random.Random(1234)
    for i in range(600):
        choices = [f"c{j}" for j in range(1 + i % 12)]
        seed = f"Tủ {gen.randrange(10**6)}"
        suffix = gen.choice(["", "pf_dev", "wave_mba", f"s{i}"])
        extra = gen.choice(["", "f_1", 7, f"x{i}"])
        assert gw._REMARK_VARIETY.get() is None
        assert gw._get_random_choice(choices, seed, suffix, extra) == _old_choice(choices, seed, suffix, extra)


# ── TC3, TC4, TC5, TC6 ──────────────────────────────────────────────
def test_tc3_rotation():
    _, st = run_scope()
    assert REQUIRED <= {s[0] for s, _ in st.picks}
    assert_rotation(st.picks)


@pytest.mark.parametrize("over", [
    dict(cos_phi=0.85), dict(u_min=350, u_max=405), dict(u_min=395, u_max=430),
    dict(delta_i=15, tdd_max=30), dict(raw_kind="vsd"), dict(raw_kind="chiller"),
    dict(kind="mba", delta_i=15, u_min=350, u_max=430),
])
def test_tc3_rotation_other_branches(over):
    _, st = run_scope(**over)
    assert st.picks
    for slot, seq in by_slot(st.picks).items():
        if slot[2] > 1:
            assert all(a != b for a, b in zip(seq, seq[1:])), (slot, seq)
            head = seq[:min(3, slot[2])]
            assert len(set(head)) == len(head), (slot, seq)


def test_tc4_adjacent_openings_differ():
    out, _ = run_scope()
    norm = [re.sub(re.escape(gw._format_name_mid(n)), "<TB>", t).split(". ")[0]
            for t, n in zip(out, names())]
    assert all("<TB>" in s for s in norm)
    assert all(a != b for a, b in zip(norm, norm[1:])), norm
    idx = [opening_index(t, n) for t, n in zip(out, names())]
    assert len(set(idx[:11])) == 11


def test_tc5_deterministic():
    out1, st1 = run_scope()
    out2, st2 = run_scope()
    assert out1 == out2
    assert st1.picks == st2.picks


@pytest.mark.parametrize("over", [dict(), dict(kind="mba")])
def test_tc6_first_device_unchanged(over):
    for name in ["Tủ điện 1", "MBA T1", "Máy nén khí 3", "Chuyền may 2"]:
        alone = compose(name, **over)
        with gw.remark_variety_scope():
            assert compose(name, **over) == alone


@pytest.mark.parametrize("waves", [
    ("ổn định", "tương đối ổn định"),
    ("tương đối ổn định", "biến đổi liên tục với biên độ nhỏ"),
])
def test_wave_lists_of_same_length_have_own_slot(waves):
    """Kế hoạch §3: danh sách khác nhau cùng suffix, cùng độ dài phải là hai ô riêng."""
    lists = [rt.get_wave_dev_by_category("general_device", gw._wave_phrase_from_char(w)) for w in waves]
    assert lists[0] != lists[1] and len(lists[0]) == len(lists[1])
    with gw.remark_variety_scope() as st:
        for i, name in enumerate(names(10)):
            compose(name, current_char=waves[i % 2])
    slots = {s for s, _ in st.picks if s[0] == "wave_general_device"}
    assert len(slots) == 2, slots


@pytest.mark.parametrize("waves", [("ổn định", "tương đối ổn định")])
def test_wave_rotation_per_list_when_waves_interleave(waves):
    """Mỗi danh sách 5 câu: 5 thiết bị đầu dùng danh sách đó phải ra 5 câu khác nhau."""
    lists = [rt.get_wave_dev_by_category("general_device", gw._wave_phrase_from_char(w)) for w in waves]
    used = [[], []]
    with gw.remark_variety_scope():
        for i, name in enumerate(names(10)):
            text = compose(name, current_char=waves[i % 2])
            hit = [s for s in lists[i % 2] if s in text]
            assert len(hit) == 1, text
            used[i % 2].append(lists[i % 2].index(hit[0]))
    for seq in used:
        assert len(set(seq)) == len(seq), used


# ── TC7, TC8: biên ──────────────────────────────────────────────────
@pytest.mark.parametrize("seed", [f"s{i}" for i in range(20)])
def test_tc7_duplicate_strings_single_and_empty(seed):
    with gw.remark_variety_scope():
        out = [gw._get_random_choice(["A", "B", "A"], seed) for _ in range(6)]
        assert set(out) == {"A", "B"}
        assert all(a != b for a, b in zip(out, out[1:])), out
        assert [gw._get_random_choice(["X"], seed) for _ in range(3)] == ["X"] * 3
        assert gw._get_random_choice([], seed) == ""
    assert gw._get_random_choice([], seed) == ""


def test_tc8_length_change_same_suffix():
    a, b = [f"a{i}" for i in range(7)], [f"b{i}" for i in range(6)]
    with gw.remark_variety_scope() as st:
        for i in range(10):
            assert gw._get_random_choice(a, f"d{i}", "pf_dev") in a
            assert gw._get_random_choice(b, f"d{i}", "pf_dev") in b
    assert {s for s, _ in st.picks} == {("pf_dev", "", 7), ("pf_dev", "", 6)}


def test_tc8_volt_verdict_two_slots():
    with gw.remark_variety_scope() as st:
        compose("Tủ điện 1")
        compose("Tủ điện 2", u_min=350, u_max=405)
    assert {s for s, _ in st.picks if s[0] == "volt_verdict"} == {
        ("volt_verdict", "ok", 10), ("volt_verdict", "bad", 7)}


# ── TC9, TC10: dọn ngữ cảnh ─────────────────────────────────────────
def test_tc9_cleanup_and_nesting():
    with gw.remark_variety_scope():
        pass
    assert gw._REMARK_VARIETY.get() is None
    with pytest.raises(RuntimeError):
        with gw.remark_variety_scope():
            raise RuntimeError("x")
    assert gw._REMARK_VARIETY.get() is None
    with gw.remark_variety_scope() as outer:
        compose("Tủ điện 1")
        n = len(outer.picks)
        with gw.remark_variety_scope() as inner:
            assert inner is not outer and not inner.picks
            assert gw._REMARK_VARIETY.get() is inner
            compose("Tủ điện 2")
        assert gw._REMARK_VARIETY.get() is outer
        assert len(outer.picks) == n
    assert gw._REMARK_VARIETY.get() is None


def build(tmp_path, monkeypatch, devices):
    captured = []
    monkeypatch.setattr(gw, "auto_pick_device_images", lambda *a, **k: {})
    monkeypatch.setattr(gw, "merge_mba_device_docx",
                        lambda *a, **k: captured.append(k["sections"]))
    root = tmp_path / "root"
    for d in devices:
        (root / d["folder"]).mkdir(parents=True, exist_ok=True)
    res = gw.build_field_word_report(
        root, tmp_path / "o.docx",
        mba_template=gw.DEFAULT_MBA_TEMPLATE, device_template=gw.DEFAULT_DEVICE_TEMPLATE,
        devices=devices, chapter_filter="chapter5",
    )
    return res, captured[-1], root


def specs():
    return [{"name": n, "folder": n, "kind": "device", "excel_params": dict(EXCEL)} for n in names()]


def test_tc10_cleanup_on_build_error(tmp_path, monkeypatch):
    build(tmp_path, monkeypatch, specs()[:2])
    assert gw._REMARK_VARIETY.get() is None

    def boom(*a, **k):
        assert gw._REMARK_VARIETY.get() is not None
        raise RuntimeError("boom")

    monkeypatch.setattr(gw, "_detect_equipment_category", boom)
    with pytest.raises(RuntimeError, match="boom"):
        build(tmp_path, monkeypatch, specs()[:2])
    assert gw._REMARK_VARIETY.get() is None


# ── TC11: đa luồng ──────────────────────────────────────────────────
def test_tc11_threads_isolated():
    expected, _ = run_scope()
    barrier = threading.Barrier(2, timeout=30)
    results, errors = {}, []

    def work(key):
        try:
            with gw.remark_variety_scope():
                out = []
                for n in names():
                    barrier.wait()
                    out.append(compose(n))
            results[key] = out
        except Exception as e:  # pragma: no cover
            errors.append(e)
            barrier.abort()

    threads = [threading.Thread(target=work, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors
    assert results == {0: expected, 1: expected}


def test_tc11_thread_without_scope():
    alone = [compose(n) for n in names()]
    got = {}

    def work():
        got["state"] = gw._REMARK_VARIETY.get()
        got["out"] = [compose(n) for n in names()]

    with gw.remark_variety_scope() as st:
        compose("Tủ điện 99")
        before = len(st.picks)
        t = threading.Thread(target=work)
        t.start()
        t.join(60)
        assert len(st.picks) == before
    assert got == {"state": None, "out": alone}


# ── TC12, TC13: đầu cuối ────────────────────────────────────────────
def test_tc12_end_to_end(tmp_path, monkeypatch):
    res, sections, root = build(tmp_path / "a", monkeypatch, specs())
    remarks = [kw["remarks_device"] for k, kw in sections if k == "device"]
    assert len(remarks) == N and not res[1]
    idx = [opening_index(t, n) for t, n in zip(remarks, names())]
    assert len(set(idx[:11])) == 11, idx
    assert all(a != b for a, b in zip(idx, idx[1:])), idx
    _, sections2, _ = build(tmp_path / "b", monkeypatch, specs())
    assert [kw["remarks_device"] for k, kw in sections2 if k == "device"] == remarks
    assert remarks[0] == gw._resolve_remarks_field(
        kind="device", folder=root / "Tủ điện 1", name="Tủ điện 1", user_remarks="",
        nominal_voltage=None, excel_params=dict(EXCEL), raw_kind="device")
    assert gw._REMARK_VARIETY.get() is None


def test_tc13_conventions(tmp_path, monkeypatch):
    _, sections, _ = build(tmp_path, monkeypatch, specs())
    texts = [kw["remarks_device"] for _, kw in sections]
    texts += run_scope()[0]
    texts += run_scope(cos_phi=0.7)[0]
    mba = run_scope(kind="mba", delta_i=15, thd_max=15, tdd_max=30)[0]
    for t in texts + mba:
        assert "độ lệch chuẩn" not in t.lower()
        for sentence in re.split(r"(?<=\.)\s+", t):
            if "cos" in sentence or "công suất" in sentence:
                assert not re.search(r"(<|dưới)\s*0,8", sentence), sentence
    for t in mba:
        assert "sóng hài" not in t.lower(), t
