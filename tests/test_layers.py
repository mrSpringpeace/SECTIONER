"""Jádro programu se musí obejít bez oken."""
import ast
from pathlib import Path

ROOT = Path(__file__).parent.parent / "sectioner"


def test_core_does_not_import_qt():
    offenders = []
    for layer in ("model", "geometry", "calc", "io"):
        for path in (ROOT / layer).glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
                if isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                offenders += [f"{path.name}: {n}" for n in names if n.startswith("PySide6") or ".gui" in n]
    assert offenders == []
