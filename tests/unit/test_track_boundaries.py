"""Track dependency-boundary guards (arch-audit F1).

Walks the ``src/`` AST and machine-enforces the HARD import rules from
CLAUDE.md, so the boundaries stop being convention-only:

  1. HL code never imports Polymarket ``contracts``. HL code is defined by the
     ``hl_`` filename convention plus everything under ``src/venues/`` — the
     same definition the prefix rule (arch-audit F2/F3) relies on.
  2. Nothing outside ``src/research/`` imports ``research`` — the RESEARCH-001
     meta-labeling factory must stay isolated from the live bot. This is a
     forward guard: it passes vacuously until ``src/research/`` lands, then
     trips the moment live code reaches into it.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"


def _python_files() -> list[Path]:
    return [p for p in SRC.rglob("*.py") if "__pycache__" not in p.parts]


def _imported_roots(path: Path) -> set[str]:
    """Top-level package of every absolute import in *path*."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def _is_hl_module(path: Path) -> bool:
    parts = path.relative_to(SRC).parts
    return path.name.startswith("hl_") or "venues" in parts


def test_hl_code_never_imports_contracts() -> None:
    offenders = sorted(
        str(p.relative_to(SRC))
        for p in _python_files()
        if _is_hl_module(p) and "contracts" in _imported_roots(p)
    )
    assert not offenders, (
        "HARD boundary: HL code must not import Polymarket `contracts` — "
        f"offending modules: {offenders}"
    )


def test_research_factory_isolated_from_live_code() -> None:
    offenders = sorted(
        str(p.relative_to(SRC))
        for p in _python_files()
        if "research" not in p.relative_to(SRC).parts
        and "research" in _imported_roots(p)
    )
    assert not offenders, (
        "HARD boundary: `src/research/` must never be imported by live code — "
        f"offending modules: {offenders}"
    )
