"""Nghiệm thu Python 3.9: annotation `X | Y` phải kèm `from __future__ import annotations` (TC2.x)."""
from __future__ import annotations

import ast
import io
import subprocess
import sys
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _has_future_annotations(tree: ast.Module) -> bool:
    return any(
        isinstance(n, ast.ImportFrom) and n.module == "__future__"
        and any(a.name == "annotations" for a in n.names)
        for n in tree.body
    )


def _annotations(tree: ast.AST):
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            a = n.args
            allargs = list(a.posonlyargs) + list(a.args) + list(a.kwonlyargs)
            if a.vararg:
                allargs.append(a.vararg)
            if a.kwarg:
                allargs.append(a.kwarg)
            for arg in allargs:
                if arg.annotation is not None:
                    yield arg.annotation
            if getattr(n, "returns", None) is not None:
                yield n.returns
        elif isinstance(n, ast.AnnAssign):
            yield n.annotation


def _has_union_bitor(node: ast.AST) -> bool:
    return any(isinstance(x, ast.BinOp) and isinstance(x.op, ast.BitOr) for x in ast.walk(node))


def violates(source: str) -> bool:
    """True nếu mã nguồn dùng `X | Y` trong annotation mà thiếu future import."""
    tree = ast.parse(source)
    if _has_future_annotations(tree):
        return False
    return any(_has_union_bitor(a) for a in _annotations(tree))


def _sources():
    files = sorted((ROOT / "modules").rglob("*.py")) + [ROOT / "app.py"]
    return [f for f in files if "__pycache__" not in f.parts]


def test_tc2_1_no_violation_in_repo():
    files = _sources()
    assert len(files) > 20
    bad = [str(f.relative_to(ROOT)) for f in files
           if violates(f.read_text(encoding="utf-8"))]
    assert not bad, bad


def test_tc2_2_checker_detects_violation():
    src = "def f(x: int | None = None) -> str | None: ..."
    assert violates(src) is True
    assert violates("from __future__ import annotations\n" + src) is False
    assert violates('def f(x: "int | None" = None) -> "str | None": ...') is False
    assert violates("def f(*a: int | str, **k: int | str): ...") is True
    assert violates("class A:\n    y: int | None = None\n") is True
    assert violates("def g():\n    def h(z: list[int] | None): ...\n") is True
    assert violates("x = 1 | 2\ndef f(a: int): ...") is False


@pytest.mark.parametrize("rel", [
    "modules/qr/qr_api.py",
    "modules/image/kew6315_layout.py",
    "modules/image/image_api.py",
    "modules/report/gen_excel_mba.py",
])
def test_tc2_3_future_import_present(rel):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    assert _has_future_annotations(tree), rel


# ══════════════════════ Cú pháp chạy được trên Python 3.9-3.11 (TC59) ══════════════════════

def _git_sources() -> list[Path]:
    """Mọi file .py được git theo dõi hoặc mới tạo; không có git thì duyệt thư mục."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "*.py"],
            cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
        files = [ROOT / name for name in out.split("\0") if name]
    except (OSError, subprocess.CalledProcessError):
        files = [f for f in ROOT.rglob("*.py")
                 if not {".venv", "venv", "__pycache__", "target", "node_modules"} & set(f.parts)]
    return [f for f in files if f.is_file()]


def fstring_violations(source: str) -> list[int]:
    """
    Số dòng có biểu thức f-string mà Python dưới 3.12 không đọc được (cần tokenize 3.12+):
    dấu '\\', chú thích, dùng lại ngoặc của f-string bao ngoài, hoặc xuống dòng khi
    f-string không phải ba ngoặc.
    """
    bad: list[int] = []
    stack: list[list] = []          # [ngoặc, độ sâu ngoặc nhọn]
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        outer = [quote for quote, depth in stack if depth > 0]
        if tok.type == tokenize.FSTRING_END:
            stack.pop()
            continue
        if outer:
            multiline = tok.type in (tokenize.NL, tokenize.COMMENT) or tok.line.endswith("\\\n")
            if ("\\" in tok.string or any(q in tok.string for q in outer)
                    or tok.type == tokenize.COMMENT
                    or (multiline and any(len(q) == 1 for q in outer))):
                bad.append(tok.start[0])
        if tok.type == tokenize.FSTRING_START:
            stack.append([tok.string.lstrip("rRfFbB"), 0])
        elif stack and tok.type == tokenize.OP and tok.string in ("{", "}"):
            stack[-1][1] += 1 if tok.string == "{" else -1
    return sorted(set(bad))


def _syntax_errors(source: str, name: str) -> list[int]:
    if sys.version_info < (3, 12):
        try:
            compile(source, name, "exec")
        except SyntaxError as exc:
            return [exc.lineno or 0]
        return []
    ast.parse(source, name, feature_version=(3, 9))
    return fstring_violations(source)


def test_tc59_every_tracked_file_parses_before_312():
    files = _git_sources()
    names = {f.relative_to(ROOT).as_posix() for f in files}
    assert len(files) > 100
    assert {"app.py", "modules/ktnl/gen_gp.py", "modules/ktnl/localize.py"} <= names
    bad = []
    for f in files:
        lines = _syntax_errors(f.read_text(encoding="utf-8-sig"), str(f))
        bad += [f"{f.relative_to(ROOT)}:{n}" for n in lines]
    assert not bad, bad


# mã nguồn mẫu viết bằng chuỗi thường để chính file này không vi phạm
BAD_312 = {
    "nhay-nguoc-trong-bieu-thuc": "x = f\"{'a'.strip(' \\\"')}\"\n",
    "nhay-nguoc-xuong-dong": "x = f\"{chr(10).join(['\\n'])}\"\n",
    "trung-ngoac": "x = f\"{d[\"k\"]}\"\n",
    "trung-ngoac-don": "x = f'{d['k']}'\n",
    "fstring-long-cung-ngoac": "x = f\"{f\"{a}\"}\"\n",
    "xuong-dong": "x = f\"{a +\n b}\"\n",
    "chu-thich": "x = f\"\"\"{a  # c\n}\"\"\"\n",
    "trung-ba-ngoac": "x = f\"\"\"{\"\"\"a\"\"\"}\"\"\"\n",
    "trong-dinh-dang-long": "x = f\"{a:{d[\"w\"]}}\"\n",
}
GOOD_312 = {
    "khac-ngoac": "x = f\"{d['k']}\"\n",
    "nhay-nguoc-ngoai-bieu-thuc": "x = f\"a\\n{b}\\t\"\n",
    "ngoac-nhon-chu": "x = f\"{{\\\"}}{a}\"\n",
    "ba-ngoac-xuong-dong": "x = f\"\"\"{a +\n b}\"\"\"\n",
    "dict-trong-bieu-thuc": "x = f\"{ {'a': 1}['a']:>{w}}\"\n",
    "long-khac-ngoac": "x = f\"{f'{a}'}\"\n",
    "chuoi-thuong": "x = 'a\\n' + \"'\"\n",
}


@pytest.mark.parametrize("name", BAD_312)
def test_tc59_checker_rejects(name):
    assert _syntax_errors(BAD_312[name], name)


@pytest.mark.parametrize("name", GOOD_312)
def test_tc59_checker_accepts(name):
    assert _syntax_errors(GOOD_312[name], name) == []
