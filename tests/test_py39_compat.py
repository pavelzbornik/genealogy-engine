"""Verify every Python module in genealogy-engine parses cleanly under Python 3.9 syntax."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _iter_py_files():
    for folder in ("engine", "tests"):
        base = ROOT / folder
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.py")):
            if "node_modules" in p.parts or "__pycache__" in p.parts:
                continue
            yield p
    cli_py = ROOT / "cli.py"
    if cli_py.is_file():
        yield cli_py


def _has_future_annotations(tree: ast.Module) -> bool:
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            if any(alias.name == "annotations" for alias in node.names):
                return True
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            continue
        else:
            break
    return False


def _find_runtime_pep604_unions(tree: ast.Module):
    """Find `X | Y` inside type annotations when `from __future__ import annotations` is absent."""
    bad = []

    def check_ann(expr, lineno):
        if expr is None:
            return
        for sub in ast.walk(expr):
            if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr):
                bad.append(getattr(sub, "lineno", lineno))
                break

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            check_ann(node.returns, node.lineno)
            for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
                check_ann(arg.annotation, arg.lineno)
            if node.args.vararg:
                check_ann(node.args.vararg.annotation, node.args.vararg.lineno)
            if node.args.kwarg:
                check_ann(node.args.kwarg.annotation, node.args.kwarg.lineno)
        elif isinstance(node, ast.AnnAssign):
            check_ann(node.annotation, node.lineno)
    return bad


def test_all_python_files_compatible_with_python_39():
    errors = []
    for path in _iter_py_files():
        src = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(src, filename=str(path), feature_version=(3, 9))
        except SyntaxError as exc:
            errors.append(f"{path.relative_to(ROOT)}:{exc.lineno}: Python 3.9 SyntaxError: {exc.msg}")
            continue
        if not _has_future_annotations(tree):
            lines = _find_runtime_pep604_unions(tree)
            if lines:
                errors.append(
                    f"{path.relative_to(ROOT)}:{lines[0]}: PEP 604 union `X | Y` in runtime annotation "
                    "without `from __future__ import annotations` (breaks Python 3.9)"
                )
    assert not errors, "\n".join(errors)
