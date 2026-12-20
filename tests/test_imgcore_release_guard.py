"""Workflow build-imgcore-wheels: bước guard chặn ghi đè wheel đã phát hành."""
from __future__ import annotations

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

WF = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "build-imgcore-wheels.yml"


@pytest.fixture(scope="module")
def steps():
    return yaml.safe_load(WF.read_text(encoding="utf-8"))["jobs"]["release"]["steps"]


def _idx(steps, pred):
    return next(i for i, s in enumerate(steps) if pred(s))


def test_guard_noi_dung(steps):
    g = next(s for s in steps if s.get("id") == "guard")
    assert "github.token" in g["env"]["GH_TOKEN"]
    for t in ("gh release view", "IMGCORE_TAG", "publish=false", "publish=true",
              "release not found", "exit 1"):
        assert t in g["run"]


def test_guard_thu_tu(steps):
    cargo = _idx(steps, lambda s: "Cargo.toml" in s.get("name", ""))
    guard = _idx(steps, lambda s: s.get("id") == "guard")
    rel = _idx(steps, lambda s: "softprops/action-gh-release" in s.get("uses", ""))
    assert cargo < guard < rel


def test_release_co_dieu_kien_va_giu_with(steps):
    rel = next(s for s in steps if "softprops/action-gh-release" in s.get("uses", ""))
    assert "steps.guard.outputs.publish" in rel["if"] and "'true'" in rel["if"]
    assert rel["with"]["tag_name"] == "${{ env.IMGCORE_TAG }}"
    assert rel["with"]["files"] == "dist/*.whl"


def test_tag_khong_doi():
    d = yaml.safe_load(WF.read_text(encoding="utf-8"))
    assert d["env"]["IMGCORE_TAG"] == "imgcore-v0.3.0"
