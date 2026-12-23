"""Hồi quy: đọc cosφ và quy tắc nhận xét hệ số công suất.

Quy tắc hiện tại (commit "Remove low cosφ remarks"): KHÔNG bao giờ sinh nhận xét
cosφ thấp; thiết bị chỉ nhắc cosφ khi ≥ 0,8, MBA chỉ nhắc khi ≥ 0,9.
"""
from __future__ import annotations

import re

import pytest

from modules.report import gen_word as gw
from modules.report import remark_templates as rt

LOW_PF_RE = re.compile(r"(hệ số công suất|cos\s*[φphi]*)[^.]*(thấp|chưa đạt|không đạt)", re.I)
PF_MENTION_RE = re.compile(r"hệ số công suất|hệ số cosφ|cosφ", re.I)


@pytest.mark.parametrize(
    "raw, expected",
    [
        (0.987, 0.987),
        (987, 0.987),          # máy đo xuất dạng phần nghìn
        ("912", 0.912),
        ("0,912", 0.912),      # dấu phẩy kiểu Việt Nam
        (-0.93, -0.93),        # CT đảo chiều
        (-930, -0.93),
        (1, 1.0),
        (None, None),
        ("", None),
        ("—", None),
        (float("nan"), None),
    ],
)
def test_parse_pf_field(raw, expected):
    got = gw._parse_pf_field(raw)
    if expected is None:
        assert got is None
    else:
        assert got == pytest.approx(expected)


@pytest.mark.parametrize(
    "pf, kind, expected",
    [
        (0.997, "device", "rất tốt (trên 0,99)"),
        (0.95, "device", "tốt (trên 0,9)"),
        (0.85, "device", "cao (trên 0,8)"),
        (0.6, "device", "trung bình (dưới 0,8)"),
        (0.3, "device", "thấp (dưới 0,8)"),
        (-0.95, "device", "tốt (trên 0,9)"),
        (0.92, "mba", "cao"),
        (0.8, "mba", "trung bình"),
        (0.5, "mba", "thấp"),
        (None, "device", "chưa xác định"),
    ],
)
def test_pf_phrase(pf, kind, expected):
    assert gw._pf_phrase(pf, kind=kind) == expected


def _device_remark(cos_phi, name="Máy nén khí 1"):
    return gw._compose_remarks_from_excel_fields(
        name=name, kind="device", current_char="Ổn định",
        u_min=380, u_max=395, delta_u=1.2, delta_i=4.5, p_kw=30,
        cos_phi=cos_phi, thd_max=3, tdd_max=8,
    )


def _mba_remark(cos_phi):
    return gw._compose_remarks_from_excel_fields(
        name="MBA T1", kind="mba", current_char="Ổn định",
        u_min=395, u_max=412, delta_u=0.8, delta_i=6.2, p_kw=820,
        cos_phi=cos_phi, thd_max=2.5, tdd_max=6.1, pdm_kva=1600,
    )


@pytest.mark.parametrize("pf, phrase", [
    (0.997, "rất tốt (trên 0,99)"),
    (0.95, "tốt (trên 0,9)"),
    (0.85, "cao (trên 0,8)"),
])
def test_device_remark_mentions_good_pf(pf, phrase):
    text = _device_remark(pf)
    assert phrase in text
    assert not LOW_PF_RE.search(text)


@pytest.mark.parametrize("pf", [0.79, 0.6, 0.3])
def test_device_remark_omits_low_pf(pf):
    text = _device_remark(pf)
    assert not PF_MENTION_RE.search(text), text


def test_device_remark_negative_pf_is_treated_as_abs():
    assert _device_remark(-0.85) == _device_remark(0.85)


def test_mba_remark_mentions_pf_only_from_0_9():
    assert "hệ số công suất" in _mba_remark(0.96).lower()
    for pf in (0.89, 0.85, 0.5):
        text = _mba_remark(pf)
        assert not PF_MENTION_RE.search(text), text


def test_low_pf_does_not_change_short_table_remark():
    kw = dict(name="Máy nén khí 1", u_min=380, u_max=395, delta_u=1.2,
              delta_i=4.5, p_kw=30, thd_max=3, tdd_max=8)
    assert gw._compose_short_remark_for_table(cos_phi=0.3, **kw) == "Đạt tiêu chuẩn, vận hành ổn định."
    assert gw._compose_short_remark_for_table(cos_phi=0.95, **kw) == "Đạt tiêu chuẩn, vận hành ổn định."


def _t6_allowed(expected):
    """Tập câu hợp lệ của Bảng 6.3 ứng với kết luận ``expected`` (câu đạt hoặc nhãn vi phạm)."""
    if expected == "Thiết bị vận hành ổn định":
        return rt.T6_STABLE_REMARKS
    return rt.get_t6_issue_templates(expected)


@pytest.mark.parametrize(
    "delta_i, cos_phi, tdd, expected",
    [
        (5, 0.5, 5, "Thiết bị vận hành ổn định"),
        (5, "0,3", 5, "Thiết bị vận hành ổn định"),
        (25, 0.5, 5, "Độ lệch pha dòng điện cao"),
        (5, 0.95, None, "Thiết bị vận hành ổn định"),  # thiếu TDD → không kết luận vi phạm
    ],
)
def test_table6_auto_remark_ignores_pf(delta_i, cos_phi, tdd, expected):
    assert gw._t6_auto_nhan_xet(delta_i, cos_phi, tdd) in _t6_allowed(expected)


@pytest.mark.parametrize(
    "manual, expected",
    [
        ("Hệ số cosφ thấp, độ lệch pha dòng điện cao", "Độ lệch pha dòng điện cao"),
        ("Độ lệch pha dòng điện cao và cos phi chưa đạt", "Độ lệch pha dòng điện cao"),
        ("cosφ thấp", "Thiết bị vận hành ổn định"),
        ("Sóng hài dòng điện cao", "Thiết bị vận hành ổn định"),
        ("Độ lệch pha dòng điện cao, tổng biến dạng sóng hài dòng điện cao", "Độ lệch pha dòng điện cao"),
        ("Tổng biến dạng sóng hài điện áp cao", "Thiết bị vận hành ổn định"),
        ("Sóng hài điện áp ở mức cao và độ lệch pha dòng điện cao", "Độ lệch pha dòng điện cao"),
        ("THD/TDD vượt ngưỡng cho phép", "Thiết bị vận hành ổn định"),
        ("TDD vượt ngưỡng; vận hành quá tải", "Vận hành quá tải"),
        ("Hệ số cosφ thấp, sóng hài dòng điện cao", "Thiết bị vận hành ổn định"),
        ("Sóng hài điện áp và dòng điện cao", "Thiết bị vận hành ổn định"),
        # biên: không được lọc nhầm
        ("Sóng hài nằm trong ngưỡng cho phép", "Sóng hài nằm trong ngưỡng cho phép"),
        ("Sóng hài không vượt ngưỡng cho phép", "Sóng hài không vượt ngưỡng cho phép"),
        ("Độ lệch pha dòng điện cao", "Độ lệch pha dòng điện cao"),
        ("Vận hành quá tải", "Vận hành quá tải"),
    ],
)
def test_clean_low_cosphi_remark(manual, expected):
    assert gw._clean_low_cosphi_remark(manual) == expected


def test_table6_docx_has_no_low_pf_remark(tmp_path):
    docx = pytest.importorskip("docx")
    out = gw.generate_table6_docx(
        [
            {"ten": "S0001 - Máy nén khí 1", "I": 52.4, "delta_I": 4.5, "cos_phi": 0.52, "P": 30, "tdd": 8},
            {"ten": "Chuyền may", "I": 12, "delta_I": 18.4, "cos_phi": 912, "P": 4.2, "tdd": None},
            {"ten": "Bơm", "I": 20, "delta_I": 3, "cos_phi": 0.6, "P": 11, "tdd": 5,
             "nhan_xet": "Hệ số cosφ thấp, độ lệch pha dòng điện cao"},
        ],
        tmp_path / "t6.docx",
    )
    doc = docx.Document(str(out))
    rows = [[c.text.strip() for c in r.cells] for t in doc.tables for r in t.rows]
    flat = "\n".join(" | ".join(r) for r in rows)
    assert "Máy nén khí 1" in flat and "S0001" not in flat   # bỏ tiền tố Sxxxx
    row1 = next(r for r in rows if any("Máy nén khí 1" in c for c in r))
    assert row1[-1] in rt.T6_STABLE_REMARKS
    assert "> 100%" in flat                                   # TDD thiếu -> "> 100%"
    row = next(r for r in rows if any("Chuyền may" in c for c in r))
    assert "> 100%" in row
    assert not LOW_PF_RE.search(flat), flat


def _t6_rows(tmp_path, tdd_values):
    docx = pytest.importorskip("docx")
    devs = [
        {"ten": f"TB{i}", "I": 10, "delta_I": 3, "cos_phi": 0.95, "P": 5, "tdd": v}
        for i, v in enumerate(tdd_values)
    ]
    out = gw.generate_table6_docx(devs, tmp_path / "t6b.docx")
    doc = docx.Document(str(out))
    rows = [[c.text.strip() for c in r.cells] for t in doc.tables for r in t.rows]
    return [next(r for r in rows if any(f"TB{i}" in c for c in r)) for i in range(len(devs))]


@pytest.mark.parametrize("v", [None, "", "  ", float("nan")])
def test_table6_tdd_missing_shows_gt100(tmp_path, v):
    (row,) = _t6_rows(tmp_path, [v])
    assert "> 100%" in row
    assert "—" not in row   # các ô khác đủ số liệu


def test_table6_other_missing_cells_show_dash(tmp_path):
    docx = pytest.importorskip("docx")
    out = gw.generate_table6_docx(
        [{"ten": "TBX", "I": None, "delta_I": "", "cos_phi": None, "P": None, "tdd": 5}],
        tmp_path / "t6c.docx",
    )
    rows = [[c.text.strip() for c in r.cells] for t in docx.Document(str(out)).tables for r in t.rows]
    row = next(r for r in rows if any("TBX" in c for c in r))
    assert row.count("—") >= 3
    assert "> 100%" not in row


def test_t6_tdd_cell_direct():
    assert gw._t6_tdd_cell(None) == "> 100%"
    assert gw._t6_tdd_cell("") == "> 100%"
    assert gw._t6_tdd_cell(float("nan")) == "> 100%"


def test_table6_manual_remark_filters_pf_and_harmonics(tmp_path):
    docx = pytest.importorskip("docx")
    out = gw.generate_table6_docx(
        [{"ten": "TBM", "I": 10, "delta_I": 3, "cos_phi": 0.6, "P": 5, "tdd": 5,
          "nhan_xet": "Hệ số cosφ thấp, độ lệch pha dòng điện cao, tổng biến dạng sóng hài dòng điện cao"}],
        tmp_path / "t6d.docx",
    )
    rows = [[c.text.strip() for c in r.cells] for t in docx.Document(str(out)).tables for r in t.rows]
    row = next(r for r in rows if any("TBM" in c for c in r))
    remark = row[-1]
    assert remark == "Độ lệch pha dòng điện cao"
    for bad in ("cos", "sóng hài", "thd", "tdd"):
        assert bad not in remark.lower()
    assert not LOW_PF_RE.search("\n".join(" | ".join(r) for r in rows))


@pytest.mark.parametrize("v, text", [(8, "8,00"), (0, "0,00"), ("8,5", "8,50")])
def test_table6_tdd_present_values(tmp_path, v, text):
    (row,) = _t6_rows(tmp_path, [v])
    assert text in row


@pytest.mark.parametrize("v", [None, "", " ", float("nan")])
def test_t6_fmt_missing_is_dash(v):
    assert gw._t6_fmt(v, 2) == "—"


@pytest.mark.parametrize("args, expected", [
    ((4, 0.9, 21), "Thiết bị vận hành ổn định"),
    ((25, 0.5, 35), "Độ lệch pha dòng điện cao"),
])
def test_table6_auto_remark_excludes_harmonics(args, expected):
    assert gw._t6_auto_nhan_xet(*args) in _t6_allowed(expected)
