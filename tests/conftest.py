"""Cấu hình chung cho test báo cáo Word.

Chạy: ``pytest`` từ thư mục gốc repo (pytest.ini đã đặt pythonpath = .).
Cập nhật snapshot nhận xét: ``UPDATE_GOLDEN=1 pytest tests/test_report_remarks_golden.py``.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

DATA_DIR = Path(__file__).parent / "data"


@pytest.fixture(autouse=True)
def _no_word(monkeypatch):
    """Cập nhật bằng Word là mặc định: test không được mở Microsoft Word thật."""
    from modules.ktnl import word_post
    monkeypatch.setattr(word_post, "word_available", lambda: False)


@pytest.fixture(autouse=True)
def _ai_settings_in_tmp(monkeypatch, tmp_path):
    """Test không được đọc hay ghi cài đặt AI (khoá API) thật của người dùng."""
    from modules.ktnl import ai_assist
    monkeypatch.setattr(ai_assist, "SETTINGS_PATH", str(tmp_path / "ktnl_ai.json"))


@pytest.fixture(autouse=True)
def _du_an_ktnl_in_tmp(monkeypatch, tmp_path):
    """Test không được ghi dự án KTNL vào thư mục người dùng."""
    monkeypatch.setenv("PLT_BAOCAO_KTNL_DIR", str(tmp_path / "bao-cao-ktnl"))


@pytest.fixture(scope="session")
def sample_devices() -> list[dict]:
    """Bộ dữ liệu mẫu (thông số như cột Excel hiện trường) dùng chung cho các test."""
    return json.loads((DATA_DIR / "sample_devices.json").read_text(encoding="utf-8"))
