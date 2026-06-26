"""Research-factory isolation guard — RESEARCH-001 §9 (HARD boundary).

Static (AST-only, no import execution) enforcement of the one-way boundary:
  - No live module (``src/`` excluding ``src/research/``, plus top-level ``scripts/``) may
    import ``research`` — the research stack must never reach the live bot/engine.
  - ``src/research/`` may not import ``contracts`` (the Polymarket track).

Named ``test_hl_*`` so the ``make test-hl`` ``-k "test_hl"`` gate collects it.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_SRC = _ROOT / "src"
_SCRIPTS = _ROOT / "scripts"
_RESEARCH = _SRC / "research"


def _imported_modules(path: Path) -> Iterator[tuple[str, int]]:
    """Yield (module_name, lineno) for every import statement in a file."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            yield node.module, node.lineno


def _top(module: str) -> str:
    return module.split(".")[0]


def _live_files() -> list[Path]:
    """Every live ``.py`` — ``src/`` minus ``src/research/``, plus ``scripts/``."""
    files = [p for p in _SRC.rglob("*.py") if _RESEARCH not in p.parents]
    if _SCRIPTS.exists():
        files += list(_SCRIPTS.rglob("*.py"))
    return files


def test_hl_research_not_imported_by_live() -> None:
    offenders: list[str] = []
    for path in _live_files():
        for module, lineno in _imported_modules(path):
            if _top(module) == "research" or module.startswith("src.research"):
                offenders.append(f"{path.relative_to(_ROOT)}:{lineno} imports {module!r}")
    assert not offenders, "live code must never import research (RESEARCH-001 §9):\n" + "\n".join(offenders)


def test_hl_research_does_not_import_contracts() -> None:
    assert _RESEARCH.exists(), "src/research/ package missing"
    offenders: list[str] = []
    for path in _RESEARCH.rglob("*.py"):
        for module, lineno in _imported_modules(path):
            if _top(module) == "contracts" or module.startswith("src.contracts"):
                offenders.append(f"{path.relative_to(_ROOT)}:{lineno} imports {module!r}")
    assert not offenders, "research must not import the Polymarket contracts track (§9):\n" + "\n".join(offenders)
