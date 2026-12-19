"""Kiểm tĩnh CI, quy ước, synctex, START.cmd (TC4.1, TC4.3, TC5.x, TC6.x, TC8.x)."""
from __future__ import annotations

import functools
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


# ---------------- TC4.1 CI ----------------
def test_tc4_1_workflow_text():
    t = _read(".github/workflows/tests.yml")
    assert re.search(r"^\s*push:", t, re.M)
    assert re.search(r"^\s*pull_request:", t, re.M)
    assert "ubuntu-latest" in t and "windows-latest" in t
    assert 'python-version: "3.12"' in t
    assert "pip install -r requirements-dev.txt" in t and "pillow-heif" in t
    assert "python -m pytest" in t
    assert "cargo test --no-default-features" in t
    assert "rust/plt_imgcore" in t


def test_tc4_1_workflow_yaml():
    yaml = pytest.importorskip("yaml")
    d = yaml.safe_load(_read(".github/workflows/tests.yml"))
    on = d.get("on", d.get(True))
    assert "push" in on and "pull_request" in on
    assert d["permissions"]["contents"] == "read"
    py = d["jobs"]["pytest"]
    assert set(py["strategy"]["matrix"]["os"]) >= {"ubuntu-latest", "windows-latest"}
    setup = [s for s in py["steps"] if str(s.get("uses", "")).startswith("actions/setup-python")]
    assert setup and setup[0]["with"]["python-version"] == "3.12"
    runs = [s.get("run", "") for s in py["steps"]]
    assert any("requirements-dev.txt" in r and "pillow-heif" in r for r in runs)
    assert any("python -m pytest" in r for r in runs)
    cargo = d["jobs"]["cargo"]
    assert cargo["runs-on"] == "ubuntu-latest"
    assert cargo["defaults"]["run"]["working-directory"] == "rust/plt_imgcore"
    assert any("cargo test --no-default-features" in s.get("run", "") for s in cargo["steps"])


# ---------------- TC4.3 ----------------
def test_tc4_3_word_com_unavailable(monkeypatch):
    import platform
    from tests import test_office_converter as toc
    toc._word_com_available.cache_clear()
    try:
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        assert toc._word_com_available() is False
        toc._word_com_available.cache_clear()
        monkeypatch.setattr(platform, "system", lambda: "Windows")
        monkeypatch.setitem(sys.modules, "win32com.client", None)
        monkeypatch.setitem(sys.modules, "pythoncom", None)
        assert toc._word_com_available() is False
    finally:
        toc._word_com_available.cache_clear()


def test_tc4_2_legacy_tests_conditionally_skipped():
    src = _read("tests/test_office_converter.py")
    for name in ("test_api_to_office_legacy_doc", "test_api_to_zip_legacy_doc"):
        m = re.search(r"(@unittest\.skipUnless\([^\n]*\)\n)\s+def %s\(" % name, src)
        assert m, name
        assert "_word_com_available()" in m.group(1)
        assert "Windows" in m.group(1) and "Microsoft Word" in m.group(1)


# ---------------- TC5 ----------------
def _conv(name: str) -> str:
    t = _read(name)
    i = t.index("## Quy ước dự án")
    return t[i:]


def test_tc5_1_claude_agents_identical():
    assert _conv("CLAUDE.md") == _conv("AGENTS.md")


def test_tc5_2_conventions_mention_all():
    sec = _conv("CLAUDE.md")
    for s in ["src/ocr.rs", "ImgcoreMissingError", "modules/image/ocr_kew.py", "src/color.rs",
              "modules/pdf/pdf_api.py", "IMGCORE_TAG",
              "requirements.txt", "requirements-dev.txt", "README.md",
              "docs/huong-dan-rust-compress.md", "START.cmd", "tests.yml"]:
        assert s in sec, s
    assert "_scan_digits_rtl_py" not in sec and "_analyze_image_color_py" not in sec
    assert "bản Python dự phòng, sửa một bản thì sửa cả hai" not in sec
    assert "không còn bản Python dự phòng" in sec


def test_tc5_3_referenced_things_exist():
    assert (ROOT / "rust/plt_imgcore/src/ocr.rs").is_file()
    assert (ROOT / "rust/plt_imgcore/src/color.rs").is_file()
    assert "def _scan_digits_rtl_py" not in _read("modules/image/ocr_kew.py")
    assert "def _match_score" not in _read("modules/image/ocr_kew.py")
    assert "def _analyze_image_color_py" not in _read("modules/pdf/pdf_api.py")
    for rel in ["README.md", "docs/huong-dan-rust-compress.md"]:
        t = _read(rel)
        assert "_scan_digits_rtl_py" not in t and "_analyze_image_color_py" not in t, rel
    assert "/ocr" not in _read("README.md")
    for rel in ["tests/test_ocr_rust.py", "tests/test_pdf_color_rust.py", "tests/test_py39_annotations.py",
                ".github/workflows/build-imgcore-wheels.yml", "requirements-dev.txt",
                "docs/huong-dan-rust-compress.md"]:
        assert (ROOT / rel).is_file(), rel


# ---------------- TC6 ----------------
def test_tc6_1_synctex_removed():
    assert not (ROOT / "docs/huong-dan-danh-gia-chat-luong-dien.synctex.gz").exists()
    assert (ROOT / "docs/huong-dan-danh-gia-chat-luong-dien.tex").is_file()
    assert (ROOT / "docs/huong-dan-danh-gia-chat-luong-dien.pdf").is_file()


def test_tc6_2_gitignore():
    lines = [l.strip() for l in _read(".gitignore").splitlines()]
    assert "*.synctex.gz" in lines


# ---------------- TC8 START.cmd ----------------
@functools.lru_cache(maxsize=None)
def _cmd_lines():
    return tuple(_read("START.cmd").split("\n"))


def _idx(pred, start=0):
    for i, l in enumerate(_cmd_lines()):
        if i >= start and pred(l):
            return i
    raise AssertionError("không tìm thấy dòng")


def test_tc8_1_venv_created_before_activate():
    a = _idx(lambda l: l.strip() == 'if not exist ".venv\\Scripts\\activate.bat" (')
    b = _idx(lambda l: l.strip() == "python -m venv .venv")
    c = _idx(lambda l: l.strip() == "call .venv\\Scripts\\activate.bat")
    assert a < b < c


def test_tc8_2_hash_written_only_after_full_install():
    L = _cmd_lines()
    assert any("hashlib" in l or "certutil -hashfile" in l for l in L)
    assert any("requirements.txt" in l and "hashlib" in l for l in L)
    core = _idx(lambda l: "pip install -r" in l and "plt-req-core" in l)
    full = _idx(lambda l: l.strip() == "python -m pip install -r requirements.txt")
    writes = [i for i, l in enumerate(L) if ".req-hash" in l and ">" in l.replace("=<", "")
              and "echo" in l]
    assert len(writes) == 1
    w = writes[0]
    assert w > full > core
    # nằm trong nhánh else của phép kiểm lỗi bước full
    err = _idx(lambda l: l.strip() == "if errorlevel 1 (", full)
    els = _idx(lambda l: l.strip() == ") else (", err)
    assert err < els < w
    assert not any(".req-hash" in l and ">" in l and "echo" in l for l in L[:core])


def test_tc8_3_imgcore_check_after_hash_and_warnings_kept():
    L = _cmd_lines()
    w = _idx(lambda l: ".req-hash" in l and "echo" in l and ">" in l)
    i = _idx(lambda l: l.lstrip().startswith('python -c "import plt_imgcore'))
    line = L[i]
    assert line == line.lstrip()  # không thụt lề
    assert i > w
    text = "\n".join(L)
    assert "CANH BAO: khong cai duoc plt-imgcore" in text
    assert "CANH BAO: thieu goi plt-imgcore 0.3.0" in text
    for name in ("encode_png", "scan_digits", "page_has_color"):
        assert name in line, name


def test_tc8_4_waitress_unchanged():
    L = _cmd_lines()
    assert ("waitress-serve --host=0.0.0.0 --port=5525 "
            "--max-request-body-size=10737418240 app:app") in [l.strip() for l in L]


def _balance(text: str) -> int:
    n = 0
    for line in text.split("\n"):
        line = re.sub(r'"[^"\n]*"', "", line)
        line = line.replace("^(", "").replace("^)", "")
        n += line.count("(") - line.count(")")
    return n


def test_tc8_5_parentheses_balanced():
    assert _balance(_read("START.cmd")) == 0


def test_tc8_5_checker_detects_imbalance():
    assert _balance("echo ^(ok^)\nif x (\n  echo y\n)") == 0
    assert _balance("if x (\n  echo thieu (loi\n)") != 0
    assert _balance('if x (\n  echo "(" \n)') == 0


def test_tc8_6_gitattributes():
    lines = [l.strip() for l in _read(".gitattributes").splitlines()]
    assert "*.cmd text eol=crlf" in lines
    assert "* text=auto" in lines
