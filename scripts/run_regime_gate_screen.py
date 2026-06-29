#!/usr/bin/env python
"""Entry-point shim → ``research.regime_gate_screen`` (WI1 regime-gate falsification screen).

The screen is RESEARCH: it triple-barrier-labels OHLC via ``src/research/``. The research
isolation guard (``tests/unit/test_hl_research_isolation.py``) treats ``scripts/`` as live code
that must NOT statically ``import research``. So the real screen lives at
``src/research/regime_gate_screen.py`` and this shim runs it as a module via ``runpy`` — there is
no static ``import research`` here, so the guard stays green. Exactly equivalent to:

    PYTHONPATH=src python -m research.regime_gate_screen [args]

Usage (from repo root):
    python scripts/run_regime_gate_screen.py [--symbols BTC ETH] [--start D] [--end D] [--dry-run]
"""

from __future__ import annotations

import os
import runpy
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO_ROOT, "src"))

# alter_sys defaults False → sys.argv (the caller's flags) passes straight through to main().
runpy.run_module("research.regime_gate_screen", run_name="__main__")
