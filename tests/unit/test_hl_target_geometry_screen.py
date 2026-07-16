"""Unit tests for the target-geometry screen runner (RESEARCH-001 §5 / Track-B screen).

Named ``test_hl_*`` so ``make test-hl`` (``-k "test_hl"``) picks them up.
All tests are pure — no network, no filesystem writes, no backtester execution.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Lazy import — the module may not yet exist; fail clearly, not with ImportError
# ---------------------------------------------------------------------------

_ROOT = Path(__file__).resolve().parents[2]
_SCREEN_PATH = _ROOT / "scripts" / "run_target_geometry_screen.py"


def _import_screen():
    """Import the runner module (under scripts/; not on the default path)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "run_target_geometry_screen", _SCREEN_PATH
    )
    assert spec is not None, f"Cannot find {_SCREEN_PATH}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


# ---------------------------------------------------------------------------
# 1. apply_target_preset
# ---------------------------------------------------------------------------

class TestApplyTargetPreset:
    """apply_target_preset(name, base) returns a copy with preset keys overlaid."""

    def test_runner_3r_sets_correct_keys(self) -> None:
        m = _import_screen()
        base = {"taker_fee_bps": 2.5, "other_key": "untouched"}
        result = m.apply_target_preset("runner_3r", base)
        assert result["min_net_r"] == pytest.approx(3.0)
        assert result["min_r"] == pytest.approx(3.0)
        assert result["min_r_range"] == pytest.approx(3.0)

    def test_runner_3r_leaves_other_keys_unchanged(self) -> None:
        m = _import_screen()
        base = {"taker_fee_bps": 2.5, "other_key": "untouched"}
        result = m.apply_target_preset("runner_3r", base)
        assert result["taker_fee_bps"] == pytest.approx(2.5)
        assert result["other_key"] == "untouched"

    def test_reachable_returns_equal_but_not_same(self) -> None:
        m = _import_screen()
        base = {"taker_fee_bps": 2.5, "something": 99}
        result = m.apply_target_preset("reachable", base)
        assert result is not base
        assert result == base  # equal content
        # no preset keys added
        assert "min_net_r" not in result
        assert "min_r" not in result
        assert "min_r_range" not in result

    def test_does_not_mutate_base(self) -> None:
        m = _import_screen()
        base = {"x": 1}
        original = dict(base)
        m.apply_target_preset("runner_3r", base)
        assert base == original

    def test_unknown_preset_raises(self) -> None:
        m = _import_screen()
        with pytest.raises((KeyError, ValueError)):
            m.apply_target_preset("nonexistent_preset", {})


# ---------------------------------------------------------------------------
# 2. paired_verdict
# ---------------------------------------------------------------------------

class TestPairedVerdict:
    """paired_verdict(row_a, row_b, margin) → KEEP-3R | NO-DIFF | WORSE."""

    def test_b_beats_a_beyond_margin_is_keep_3r(self) -> None:
        m = _import_screen()
        row_a = {"net_pnl": 100.0}
        row_b = {"net_pnl": 250.0}
        assert m.paired_verdict(row_a, row_b, margin=50.0) == "KEEP-3R"

    def test_b_worse_beyond_margin_is_worse(self) -> None:
        m = _import_screen()
        row_a = {"net_pnl": 200.0}
        row_b = {"net_pnl": 50.0}
        assert m.paired_verdict(row_a, row_b, margin=50.0) == "WORSE"

    def test_within_margin_is_no_diff(self) -> None:
        m = _import_screen()
        row_a = {"net_pnl": 100.0}
        row_b = {"net_pnl": 120.0}
        assert m.paired_verdict(row_a, row_b, margin=50.0) == "NO-DIFF"

    def test_equal_pnl_is_no_diff(self) -> None:
        m = _import_screen()
        row_a = {"net_pnl": 100.0}
        row_b = {"net_pnl": 100.0}
        assert m.paired_verdict(row_a, row_b, margin=10.0) == "NO-DIFF"

    def test_both_zero_n_pairs_are_no_data(self) -> None:
        """An empty-vs-empty pair (e.g. data source failed) must not read as
        NO-DIFF — that would silently mislabel absence of evidence."""
        m = _import_screen()
        a = {"net_pnl": float("nan"), "n": 0}
        b = {"net_pnl": float("nan"), "n": 0}
        assert m.paired_verdict(a, b) == "NO-DATA"

    def test_one_sided_zero_n_still_compares_pnl(self) -> None:
        """B trading zero on real data is informative (rule kills all plans)."""
        m = _import_screen()
        a = {"net_pnl": 500.0, "n": 10}
        b = {"net_pnl": 0.0, "n": 0}
        assert m.paired_verdict(a, b) == "WORSE"

    def test_b_below_margin_boundary_exactly_is_no_diff(self) -> None:
        m = _import_screen()
        row_a = {"net_pnl": 100.0}
        row_b = {"net_pnl": 50.0}  # delta = −50 == margin
        assert m.paired_verdict(row_a, row_b, margin=50.0) == "NO-DIFF"


# ---------------------------------------------------------------------------
# 3. build_triage_row
# ---------------------------------------------------------------------------

class TestBuildTriageRow:
    """build_triage_row carries through all required columns and sets UNDERPOWERED."""

    def _make_row(self, n: int, **kwargs):
        m = _import_screen()
        defaults = {
            "strategy": "hl_range_reversion",
            "timeframe": "1d",
            "cost_scenario": "12bps",
            "preset": "reachable",
            "net_pnl": 500.0,
            "profit_factor": 1.8,
            "n": n,
            "win_rate": 0.55,
            "target_hit_rate": 0.40,
            "avg_r": 0.8,
            "max_dd": 0.12,
            "regime_mix": {"RANGE": 0.70, "TRENDING": 0.30},
            "symbol": "BTC-USD",
        }
        defaults.update(kwargs)
        return m.build_triage_row(**defaults)

    def test_carries_through_net_pnl(self) -> None:
        row = self._make_row(n=500)
        assert row["net_pnl"] == pytest.approx(500.0)

    def test_carries_through_all_metrics(self) -> None:
        row = self._make_row(n=500)
        assert "profit_factor" in row
        assert "win_rate" in row
        assert "target_hit_rate" in row
        assert "avg_r" in row
        assert "max_dd" in row

    def test_underpowered_flag_below_3000(self) -> None:
        row = self._make_row(n=2999)
        assert row["underpowered"] is True

    def test_not_underpowered_at_3000(self) -> None:
        row = self._make_row(n=3000)
        assert row["underpowered"] is False

    def test_not_underpowered_above_3000(self) -> None:
        row = self._make_row(n=5000)
        assert row["underpowered"] is False

    def test_carries_strategy_and_preset(self) -> None:
        row = self._make_row(n=100, strategy="hl_v_reversal", preset="runner_3r")
        assert row["strategy"] == "hl_v_reversal"
        assert row["preset"] == "runner_3r"


# ---------------------------------------------------------------------------
# 4. target_hit_rate
# ---------------------------------------------------------------------------

class TestTargetHitRate:
    """target_hit_rate(closed_trades) returns share of target-exit trades."""

    def _trade(self, exit_reason: str) -> dict:
        return {"exit_reason": exit_reason, "realized_pnl_usd": 10.0}

    def test_all_target_hits(self) -> None:
        m = _import_screen()
        trades = [self._trade("target_hit")] * 5
        assert m.target_hit_rate(trades) == pytest.approx(1.0)

    def test_no_target_hits(self) -> None:
        m = _import_screen()
        trades = [self._trade("stop_hit"), self._trade("runner_trail_stop")]
        assert m.target_hit_rate(trades) == pytest.approx(0.0)

    def test_mixed(self) -> None:
        m = _import_screen()
        trades = [
            self._trade("target_hit"),
            self._trade("stop_hit"),
            self._trade("target_hit"),
            self._trade("runner_trail_stop"),
        ]
        assert m.target_hit_rate(trades) == pytest.approx(0.5)

    def test_empty_returns_zero_no_divide_by_zero(self) -> None:
        m = _import_screen()
        assert m.target_hit_rate([]) == pytest.approx(0.0)

    def test_time_stop_not_counted_as_target(self) -> None:
        m = _import_screen()
        trades = [self._trade("time_stop"), self._trade("end_of_data")]
        assert m.target_hit_rate(trades) == pytest.approx(0.0)

    def test_partial_tp_fill_counts_via_n_exits(self) -> None:
        """Ratchet mode: TP fills are partial exits, so the final reason is the
        ratcheted stop and n_exits (= tranches_filled + 1) carries the signal."""
        m = _import_screen()
        trades = [
            {"exit_reason": "ratchet_stop", "n_exits": 3},
            {"exit_reason": "stop_hit", "n_exits": 2},
            {"exit_reason": "stop_hit", "n_exits": 1},
            {"exit_reason": "runner_trail_stop", "n_exits": 1},
        ]
        assert m.target_hit_rate(trades) == pytest.approx(0.5)

    def test_rows_without_n_exits_key_default_to_no_fill(self) -> None:
        m = _import_screen()
        trades = [self._trade("ratchet_stop"), self._trade("target_hit")]
        assert m.target_hit_rate(trades) == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# 5. Isolation: the runner imports nothing from agents / executor / run_hl
# ---------------------------------------------------------------------------

class TestIsolation:
    """Static (AST-only) check that the runner has no live-code imports."""

    def _imports(self, path: Path):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        modules = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    modules.append(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                modules.append(node.module)
        return modules

    def test_hl_screen_does_not_import_agents(self) -> None:
        modules = self._imports(_SCREEN_PATH)
        offenders = [m for m in modules if m.split(".")[0] == "agents"]
        assert not offenders, f"runner must not import agents: {offenders}"

    def test_hl_screen_does_not_import_executor(self) -> None:
        modules = self._imports(_SCREEN_PATH)
        offenders = [m for m in modules if m.split(".")[0] == "executor"]
        assert not offenders, f"runner must not import executor: {offenders}"

    def test_hl_screen_does_not_import_run_hl(self) -> None:
        modules = self._imports(_SCREEN_PATH)
        offenders = [m for m in modules if "run_hl" in m]
        assert not offenders, f"runner must not import run_hl: {offenders}"

    def test_hl_screen_file_exists(self) -> None:
        assert _SCREEN_PATH.exists(), f"runner script not found at {_SCREEN_PATH}"


class TestWindowNote:
    """_window_note(tf) renders the Yahoo window line; intraday flags the ceiling."""

    def test_1d_is_multi_year(self) -> None:
        m = _import_screen()
        note = m._window_note("1d")
        assert note.startswith("2018-01-01")
        assert "multi-year" in note

    def test_intraday_tfs_flag_ceiling_and_bull_window(self) -> None:
        m = _import_screen()
        for tf in ("4h", "1h"):  # 1h added 2026-07-16 (frequency extension cells)
            note = m._window_note(tf)
            assert "730-day" in note, f"{tf} must flag the yfinance ceiling"
            assert "bull-flattered" in note, f"{tf} must flag the window bias"


# ---------------------------------------------------------------------------
# 6. _read_journal_rows — must use the sqlite3 DatabaseManager API
# ---------------------------------------------------------------------------

_JOURNAL_INSERT = (
    "INSERT INTO hl_trade_journal ("
    "trade_id, symbol, side, entry_px, exit_px, entry_ts_ms, exit_ts_ms, "
    "time_in_trade_sec, capital_usd, risk_pct, r_unit, realized_R, mae_R, mfe_R, "
    "exit_reason, regime, setup_id, variant, n_exits, intervened, created_at"
    ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
)


class TestReadJournalRows:
    """_read_journal_rows reads exit_reason/regime for one cell via db.execute."""

    @staticmethod
    def _insert(db, trade_id, variant, setup_id, symbol, exit_reason, regime,
                n_exits: int = 1) -> None:
        db.execute(
            _JOURNAL_INSERT,
            (trade_id, symbol, "long", 100.0, 110.0, 0, 60_000, 60.0,
             10_000.0, 0.005, 1.0, 1.0, -0.2, 1.5, exit_reason, regime,
             setup_id, variant, n_exits, 0, 0.0),
        )
        db.commit()

    def test_returns_exit_reason_and_regime_for_matching_cell(self, tmp_path) -> None:
        _import_screen()  # puts src/ on sys.path as a side effect
        from storage import hl_fills_repo
        from storage.database import DatabaseManager

        m = _import_screen()
        db = DatabaseManager(str(tmp_path / "journal.db"))
        hl_fills_repo.initialize_journal(db)

        cell = ("bt_tgt_reac_1d_12bps", "hl_range_reversion", "BTC-USD")
        self._insert(db, "t1", *cell, "target_hit", "range")
        self._insert(db, "t2", *cell, "runner_trail_stop", "trending", n_exits=3)
        # Different variant and different symbol must be excluded.
        self._insert(db, "t3", "bt_tgt_runn_1d_12bps", "hl_range_reversion",
                     "BTC-USD", "target_hit", "range")
        self._insert(db, "t4", "bt_tgt_reac_1d_12bps", "hl_range_reversion",
                     "ETH-USD", "target_hit", "range")

        rows = m._read_journal_rows(
            db, "bt_tgt_reac_1d_12bps", "hl_range_reversion", "BTC-USD"
        )

        assert len(rows) == 2, f"expected the 2 matching rows, got {rows}"
        assert {r["exit_reason"] for r in rows} == {"target_hit", "runner_trail_stop"}
        assert {r["regime"] for r in rows} == {"range", "trending"}
        assert {r["n_exits"] for r in rows} == {1, 3}

    def test_missing_table_is_fail_soft_empty(self, tmp_path) -> None:
        m = _import_screen()
        from storage.database import DatabaseManager

        db = DatabaseManager(str(tmp_path / "empty.db"))  # journal never initialized
        assert m._read_journal_rows(db, "v", "s", "BTC-USD") == []
