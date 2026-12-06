"""Snapshot nhận xét Word cho bộ dữ liệu mẫu (tests/data/sample_devices.json).

Nhận xét chọn mẫu câu bằng hạt giống md5 nên kết quả cố định. Khi cố ý đổi văn
phong / mẫu câu, chạy lại với ``UPDATE_GOLDEN=1`` rồi review diff của
``tests/data/remarks_golden.json`` trước khi commit.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from modules.report import gen_word as gw

GOLDEN = Path(__file__).parent / "data" / "remarks_golden.json"


def _render_all(samples, tmp_path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for dev in samples:
        folder = tmp_path / dev["id"]
        folder.mkdir(exist_ok=True)
        p = dev["params"]
        out[dev["id"]] = {
            "remark": gw._resolve_remarks_field(
                kind=dev["kind"], folder=folder, name=dev["name"], user_remarks="",
                nominal_voltage=None, excel_params=p,
            ),
            "short": gw._compose_short_remark_for_table(
                name=dev["name"], kind=dev["kind"],
                cos_phi=gw._parse_pf_field(p.get("cos_phi")),
                u_min=gw._parse_float_field(p.get("u_min")),
                u_max=gw._parse_float_field(p.get("u_max")),
                delta_u=gw._parse_float_field(p.get("delta_u")),
                delta_i=gw._parse_float_field(p.get("delta_i")),
                p_kw=gw._parse_float_field(p.get("p")),
                pdm_kva=gw._parse_float_field(p.get("pdm")),
                thd_max=gw._parse_float_field(p.get("thd")),
                tdd_max=gw._parse_float_field(p.get("tdd")),
            ),
            "table6": gw._t6_auto_nhan_xet(
                p.get("delta_i"), p.get("cos_phi"), p.get("tdd"),
                name=dev["name"], kind=dev["kind"], p_kw=p.get("p"), pdm=p.get("pdm"),
                u_min=p.get("u_min"), u_max=p.get("u_max"),
                delta_u=p.get("delta_u"), thd=p.get("thd"),
            ),
        }
    return out


def test_remarks_match_golden(sample_devices, tmp_path):
    got = _render_all(sample_devices, tmp_path)
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pytest.skip("Đã ghi lại remarks_golden.json")
    assert GOLDEN.is_file(), "Thiếu golden — chạy UPDATE_GOLDEN=1 pytest để tạo"
    expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert got.keys() == expected.keys()
    for key in expected:
        assert got[key] == expected[key], f"Nhận xét của mẫu {key!r} đã thay đổi"


def test_remarks_are_deterministic(sample_devices, tmp_path):
    assert _render_all(sample_devices, tmp_path) == _render_all(sample_devices, tmp_path)
