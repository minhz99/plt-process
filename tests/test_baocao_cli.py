"""Dòng lệnh: TC22."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _cli(cwd, *args, encoding="cp1252"):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING=encoding)
    return subprocess.run([sys.executable, "-m", "modules.baocao_ktnl", *args], cwd=str(cwd),
                          env=env, capture_output=True, timeout=240)


def _json(res):
    return json.loads(res.stdout.decode("utf-8"))


def test_tc22_nam_lenh_tu_cwd_khac(tmp_path):
    res = _cli(tmp_path, "tao", "da")
    assert res.returncode == 0 and "Đã tạo" in res.stdout.decode("utf-8")
    res = _cli(tmp_path, "--json", "kiem", "da")
    assert res.returncode == 0 and _json(res)["ok"] is True
    res = _cli(tmp_path, "xuat", "da", "--khong-word", "--json", "-o", "kq.docx")
    assert res.returncode == 0, res.stderr.decode("utf-8", "replace")
    data = _json(res)
    assert data["ok"] and Path(data["path"]) == tmp_path / "kq.docx" and data["thieu"] and data["doi_chieu"]
    assert (tmp_path / "kq.docx").is_file()
    res = _cli(tmp_path, "muc", "--json")
    assert res.returncode == 0 and {"muc", "cho_hinh"} <= set(_json(res))
    res = _cli(tmp_path, "mau")
    assert res.returncode == 0
    mau = json.loads(res.stdout.decode("utf-8"))
    assert "_giai_thich" in mau
    (tmp_path / "da" / "ho-so.json").write_text(json.dumps(mau, ensure_ascii=False), encoding="utf-8")
    assert _cli(tmp_path, "kiem", "da").returncode == 0


@pytest.mark.parametrize("noi_dung", ['{"qlnl": {"dau_tu": 5}}', "{hỏng"])
def test_tc22_ma_1_ho_so_loi(tmp_path, noi_dung):
    (tmp_path / "da").mkdir()
    (tmp_path / "da" / "ho-so.json").write_text(noi_dung, encoding="utf-8")
    for args in (("kiem", "da"), ("xuat", "da", "--khong-word")):
        res = _cli(tmp_path, *args, "--json")
        assert res.returncode == 1
        data = _json(res)
        assert data["ok"] is False and data["loi"]


def test_tc22_tao_de_la_ma_1(tmp_path):
    assert _cli(tmp_path, "tao", "da").returncode == 0
    assert _cli(tmp_path, "tao", "da").returncode == 1


@pytest.mark.parametrize("args", [(), ("la",), ("kiem",), ("kiem", "khong-co"),
                                  ("xuat", "khong-co"), ("xuat", "da", "--co-la")])
def test_tc22_ma_2(tmp_path, args):
    assert _cli(tmp_path, *args).returncode == 2
