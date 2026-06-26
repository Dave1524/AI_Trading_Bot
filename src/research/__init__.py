"""Research factory package (RESEARCH-001) — research-only, isolated from the live bot.

HARD boundary (RESEARCH-001 §9): nothing in ``src/research/`` may be imported by the
live bot or engine (``src/agents/``, ``src/executor/``, ``scripts/run_hl.py``, …). The
direction is one-way — research may import the shared/live feature primitives
(``src/features/*``, ``domain``) so it computes features identically to serve time, but
the live path never imports research. Enforced by ``tests/unit/test_hl_research_isolation.py``.
"""
