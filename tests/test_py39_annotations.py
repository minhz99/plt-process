"""Nghiệm thu Python 3.9: annotation `X | Y` phải kèm `from __future__ import annotations` (TC2.x)."""
from __future__ import annotations

import ast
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
