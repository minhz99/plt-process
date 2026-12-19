"""Hồi quy: _resolve_remarks_field khi current_char có sẵn nhưng u_min/u_max thiếu.

Lỗi cũ: `import os` cục bộ trong nhánh `if not current_char` làm `os` thành biến
cục bộ của cả hàm -> UnboundLocalError khi nhánh đó không chạy.
"""
from __future__ import annotations

import pytest

pytest.importorskip("pandas")
gw = pytest.importorskip("modules.report.gen_word")

from tests.kew_synth import inps_kew_bytes, mba_channels  # noqa: E402


def _call(folder, params):
    return gw._resolve_remarks_field(
        kind="device", folder=folder, name="Bơm nước", user_remarks="",
        nominal_voltage=None, excel_params=params,
    )


def test_current_char_present_umin_umax_missing_reads_inps(tmp_path):
    folder = tmp_path / "S0001"
    folder.mkdir()
    (folder / "INPS0001.KEW").write_bytes(inps_kew_bytes(mba_channels()))
    params = {"current_char": "ổn định", "delta_u": 1.0, "delta_i": 3.0}
    text = _call(folder, params)  # không được ném UnboundLocalError
    assert isinstance(text, str) and text.strip()
    # u_min/u_max được lấy từ INPS (397,0 / 403,0)
    assert "397" in text and "403" in text


def test_current_char_present_umin_umax_missing_no_inps(tmp_path):
    folder = tmp_path / "S0002"
    folder.mkdir()
    text = _call(folder, {"current_char": "ổn định", "delta_u": 1.0, "delta_i": 3.0})
    assert isinstance(text, str)


def test_no_function_local_import_os():
    import inspect
    src = inspect.getsource(gw._resolve_remarks_field)
    assert "import os" not in src
