"""Reachability guard for the ``trail`` / Chandelier stop-management path.

The live config (``scripts/run_hl.py`` ``management_profiles``) sets every
strategy to ``stop_style: "ratchet"``, which can read as if the ``trail`` style
and ``ChandelierTrail`` were dead code. They are NOT. The ``trail`` style is the
fail-safe / legacy default reached at four live-relevant points:

1. ``normalize_stop_style`` fail-safes empty/unknown wire values to ``trail``.
2. ``ManagementProfile.stop_style`` defaults to ``trail`` (a profile-less signal
   runs the legacy single-TP + Chandelier trail engine).
3. ``chandelier_level`` is called directly by the LIVE executor
   (``_apply_chandelier_trail`` / ``_trail_chandelier_level``), shared by both
   the legacy trail AND the ratchet-runner trail.
4. ``ChandelierTrail`` is used by ``src/backtest/pipeline_backtester.py`` (the
   edge harness) and ``chandelier_level`` by ``src/exits/shadow_exit.py``.

These tests pin that behaviour so a future "dead-code" deletion fails loudly.
Pure synthetic inputs — no Redis, no I/O.
"""

from __future__ import annotations

import inspect

import pytest

from exits.stop_styles import (
    STOP_STYLE_RATCHET,
    STOP_STYLE_TRAIL,
    STOP_STYLES,
    normalize_stop_style,
)


# ---------------------------------------------------------------------------
# normalize_stop_style — both styles resolve; empty/unknown fail-safe to trail
# ---------------------------------------------------------------------------
class TestNormalizeStopStyle:
    @pytest.mark.parametrize(
        "raw",
        [None, "", "   ", "warp_drive", "TRAILING", "0", 42, ["x"], object()],
    )
    def test_empty_or_unknown_failsafes_to_trail(self, raw):
        # Failure-safe default: anything not a recognised style → legacy trail.
        assert normalize_stop_style(raw) == STOP_STYLE_TRAIL

    @pytest.mark.parametrize("raw", ["trail", "TRAIL", "  Trail  ", "tRaIl"])
    def test_trail_resolves(self, raw):
        assert normalize_stop_style(raw) == STOP_STYLE_TRAIL

    @pytest.mark.parametrize("raw", ["ratchet", "RATCHET", "  Ratchet  ", "rAtChEt"])
    def test_ratchet_resolves(self, raw):
        assert normalize_stop_style(raw) == STOP_STYLE_RATCHET

    def test_known_styles_are_exactly_trail_and_ratchet(self):
        assert STOP_STYLES == frozenset({STOP_STYLE_TRAIL, STOP_STYLE_RATCHET})

    def test_trail_is_the_failsafe_default(self):
        # The fail-safe must be ``trail`` (legacy), never ``ratchet`` — a
        # malformed wire value must not silently switch a position's stop style.
        assert normalize_stop_style("definitely-not-a-style") == STOP_STYLE_TRAIL
        assert STOP_STYLE_TRAIL != STOP_STYLE_RATCHET


# ---------------------------------------------------------------------------
# Reachability guard — the Chandelier path is referenced by live + harness code
# ---------------------------------------------------------------------------
class TestChandelierReachability:
    def test_live_executor_calls_chandelier_level(self):
        # Importable + actually invoked in the live executor's trail.
        from agents import hl_executor_agent

        src = inspect.getsource(hl_executor_agent)
        assert "chandelier_level" in src
        assert "_apply_chandelier_trail" in src

    def test_management_profile_defaults_to_trail(self):
        # A profile-less / default signal runs the legacy trail engine.
        from exits.management_profile import ManagementProfile

        assert ManagementProfile().stop_style == STOP_STYLE_TRAIL

    def test_backtester_uses_chandelier_trail(self):
        # The edge harness drives the stateful Chandelier tracker.
        from backtest import pipeline_backtester

        assert "ChandelierTrail" in inspect.getsource(pipeline_backtester)

    def test_shadow_exit_uses_chandelier_level(self):
        from exits import shadow_exit

        assert "chandelier_level" in inspect.getsource(shadow_exit)
