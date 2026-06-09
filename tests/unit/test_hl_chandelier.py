"""Unit tests for the pure Chandelier trailing-stop calculator (SPEC-009 S3.3, S5).

Pure synthetic inputs — no Redis, no I/O. Active management (updating live stop
orders) is Story 06; this story only provides the pure ratchet function and the
stateful highest-high tracker.

Chandelier:
    LONG  = HighestHigh(n_trail) - k_trail * ATR
    SHORT = LowestLow(n_trail)  + k_trail * ATR
The level RATCHETS (only tightens in the trade's favor); it never widens.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from exits.chandelier import ChandelierTrail, chandelier_level


# ---------------------------------------------------------------------------
# Stateless single-bar level
# ---------------------------------------------------------------------------


class TestChandelierLevelStateless:
    def test_long_level(self):
        # HH=100, ATR=2, k=3 -> 100 - 6 = 94
        assert chandelier_level(100.0, 2.0, k=3.0) == pytest.approx(94.0)

    def test_default_k_is_three(self):
        assert chandelier_level(100.0, 2.0) == pytest.approx(94.0)

    def test_short_direction_is_symmetric(self):
        # SHORT: LL + k*ATR -> 100 + 6 = 106
        assert chandelier_level(100.0, 2.0, k=3.0, side="SHORT") == pytest.approx(106.0)

    def test_custom_k(self):
        assert chandelier_level(50.0, 1.0, k=2.5) == pytest.approx(47.5)


# ---------------------------------------------------------------------------
# Stateful tracker — warmup, value, ratchet
# ---------------------------------------------------------------------------


class TestChandelierTrailLong:
    def test_warmup_returns_none(self):
        trail = ChandelierTrail(period=22, k=3.0)
        for _ in range(21):  # one short of period
            assert trail.update(100.0, 2.0) is None

    def test_after_warmup_returns_value(self):
        trail = ChandelierTrail(period=5, k=3.0)
        level = None
        for _ in range(5):
            level = trail.update(100.0, 2.0)
        assert level == pytest.approx(94.0)  # 100 - 3*2

    def test_tracks_highest_high(self):
        trail = ChandelierTrail(period=3, k=3.0)
        trail.update(100.0, 2.0)
        trail.update(110.0, 2.0)  # spike
        level = trail.update(105.0, 2.0)
        # HH over the last 3 bars is 110 -> 110 - 6 = 104
        assert level == pytest.approx(104.0)

    def test_ratchet_does_not_lower_within_window(self):
        # A spike raises the level; subsequent lower highs must NOT lower it
        # (Chandelier ratchets in the trade's favor).
        trail = ChandelierTrail(period=22, k=3.0)
        for _ in range(22):
            trail.update(100.0, 2.0)
        high_level = trail.update(120.0, 2.0)  # spike -> 120 - 6 = 114
        assert high_level == pytest.approx(114.0)
        # Now feed lower highs; ratcheted level must not retreat below 114.
        for h in (101.0, 102.0, 99.0, 100.0):
            level = trail.update(h, 2.0)
            assert level is not None
            assert level >= high_level

    def test_reset_clears_state(self):
        trail = ChandelierTrail(period=3, k=3.0)
        for _ in range(3):
            trail.update(100.0, 2.0)
        trail.reset()
        # Warmup restarts after reset.
        assert trail.update(100.0, 2.0) is None
        assert trail.update(100.0, 2.0) is None
        assert trail.update(100.0, 2.0) == pytest.approx(94.0)


class TestChandelierTrailShort:
    def test_short_ratchet_only_tightens_downward(self):
        # SHORT trail = LowestLow + k*ATR; ratchets DOWN as price falls,
        # never widens back up.
        trail = ChandelierTrail(period=22, k=3.0, side="SHORT")
        for _ in range(22):
            trail.update(100.0, 2.0)  # warmup at 100 -> 100 + 6 = 106
        low_level = trail.update(80.0, 2.0)  # new low -> 80 + 6 = 86
        assert low_level == pytest.approx(86.0)
        for h in (99.0, 101.0, 95.0):  # higher lows must not widen the stop
            level = trail.update(h, 2.0)
            assert level is not None
            assert level <= low_level


# ---------------------------------------------------------------------------
# Failure-safe + purity
# ---------------------------------------------------------------------------


class TestChandelierFailureSafe:
    def test_none_atr_returns_none_no_raise(self):
        trail = ChandelierTrail(period=3, k=3.0)
        for _ in range(3):
            trail.update(100.0, 2.0)
        assert trail.update(100.0, None) is None

    def test_no_contracts_import(self):
        import exits.chandelier as mod

        tree = ast.parse(Path(mod.__file__).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "contracts" not in alias.name
            elif isinstance(node, ast.ImportFrom):
                assert node.module is None or "contracts" not in node.module
