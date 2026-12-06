"""Cấu hình chung cho test báo cáo Word.

Chạy: ``pytest`` từ thư mục gốc repo (pytest.ini đã đặt pythonpath = .).
Cập nhật snapshot nhận xét: ``UPDATE_GOLDEN=1 pytest tests/test_report_remarks_golden.py``.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

DATA_DIR = Path(__file__).parent / "data"


@pytest.fixture(scope="session")
def sample_devices() -> list[dict]:
    """Bộ dữ liệu mẫu (thông số như cột Excel hiện trường) dùng chung cho các test."""
    return json.loads((DATA_DIR / "sample_devices.json").read_text(encoding="utf-8"))
