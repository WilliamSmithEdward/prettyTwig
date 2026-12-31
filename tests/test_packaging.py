"""Verify prettytwig imports only the Python standard library."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "prettytwig"


def test_only_stdlib_runtime_imports() -> None:
    stdlib = sys.stdlib_module_names
    forbidden: list[tuple[str, str]] = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top != "prettytwig" and top not in stdlib:
                        forbidden.append((str(path), top))
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".")[0]
                if top != "prettytwig" and top not in stdlib:
                    forbidden.append((str(path), top))
    assert forbidden == [], f"unexpected third-party imports: {forbidden}"
