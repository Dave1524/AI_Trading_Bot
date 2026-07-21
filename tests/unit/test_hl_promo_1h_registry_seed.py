"""Unit tests for the hl_range_reversion@1h promotion-attempt registry seeder.

Named ``test_hl_*`` so ``make test-hl`` picks them up. Mirrors the A1 seeder's
contract: 4 pre-registered configs (DOC-004 [2026-07-16] K pre-registration), each
resolved through ITS ONE completed run (``backtest.run_metrics``, HL PR-25 slice 2 /
P3 — real ``backtest_runs`` manifest + ``hl_trade_journal`` rows), full-sample
per-trade Sharpe as the single OOS-proxy trial entry, idempotent appends, and
<2-trade configs counting toward N with an empty trial list (0 trades in a
COMPLETED run is legit, B5 — the other 3 pre-registered configs below).
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from backtest.journal_bridge import record_backtest_trade
from backtest.run_manifest import BacktestRunManifest, BacktestSourceProvenance
from backtest.run_manifest import config_hash as bt_config_hash
from exits.trade_journal import ClosedTrade
from backtest.run_metrics import RunMetricsError
from research.promo_1h_registry_seed import (
    PROMO_CONFIG_COUNT,
    promo_configs,
    seed,
)
from storage import backtest_run_repo, hl_fills_repo
from storage.database import DatabaseManager

_SEED_KWARGS = {
    "git_sha": "deadbeef",
    "git_dirty": False,
    "timestamp": "2026-07-16T00:00:00+00:00",
}


def _seed_completed_run(
    db: DatabaseManager,
    variant: str,
    realized_rs: list[float],
    code_revision: str = "abc1234",
) -> None:
    """A REAL completed backtest_runs manifest + its journal rows for one variant
    (0 trades is a legit completed run, B5 — used for 3 of the 4 promo configs)."""
    run_id = f"{variant}-run"
    manifest = BacktestRunManifest(
        run_id=run_id,
        strategy_id="hl_range_reversion",
        variant=variant,
        provenance=BacktestSourceProvenance(source="Static", parameters={}),
        config={"bar_interval": "1d"},
        config_sha256=bt_config_hash({"bar_interval": "1d"}),
        code_revision=code_revision,
        execution_model_version="ohlc-threshold-v0",
        started_at=1_000.0,
    )
    backtest_run_repo.start(db, manifest)
    for i, r in enumerate(realized_rs):
        record_backtest_trade(
            db,
            ClosedTrade(
                trade_id=f"{run_id}-t{i}",
                symbol="BTC",
                side="long",
                entry_px=100.0,
                exit_px=110.0,
                entry_ts_ms=i * 60_000,
                exit_ts_ms=60_000 + i * 60_000,
                time_in_trade_sec=60.0,
                capital_usd=10_000.0,
                risk_pct=0.005,
                r_unit=1.0,
                realized_R=r + 10.0,
                mae_R=-0.2,
                mfe_R=1.5,
                exit_reason="stop_hit",
                regime="RANGE",
                setup_id="hl_range_reversion",
                variant=variant,
                run_id=run_id,
                net_realized_R=r,
                net_pnl_usd=r * 100.0,
            ),
        )
    backtest_run_repo.complete(
        db,
        run_id,
        expected_trade_count=len(realized_rs),
        persisted_trade_count=len(realized_rs),
        event_digest="digest",
        event_count=len(realized_rs),
        assumption_flags={},
        observed_bar_ms=60_000,
    )


@pytest.fixture()
def journal_db(tmp_path) -> str:
    db_path = str(tmp_path / "promo.db")
    db = DatabaseManager(db_path)
    hl_fills_repo.initialize_journal(db)
    backtest_run_repo.initialize_backtest_runs(db)
    for variant, _ in promo_configs():
        realized_rs = (1.0, -1.0, 2.0) if variant == "bt_1h_promo_btc_12" else ()
        _seed_completed_run(db, variant, list(realized_rs))
    db.close()
    return db_path


class TestPromoConfigs:
    def test_exactly_four_pre_registered_configs(self) -> None:
        configs = promo_configs()
        assert len(configs) == PROMO_CONFIG_COUNT == 4
        variants = [variant for variant, _ in configs]
        assert variants == [
            "bt_1h_promo_btc_12",
            "bt_1h_promo_eth_12",
            "bt_1h_promo_btc_16",
            "bt_1h_promo_eth_16",
        ]

    def test_params_carry_declared_identity(self) -> None:
        for variant, params in promo_configs():
            assert params["strategy"] == "range_reversion"
            assert params["source"] == "hl"
            assert params["bar_interval"] == "1h"
            assert params["window_start"] == "2023-01-01"
            assert params["gates"] == "off"
            assert params["slippage_bps"] == 3.5
            expected_cost = 12.0 if variant.endswith("_12") else 16.0
            assert params["cost_bps"] == expected_cost


class TestSeed:
    def test_traded_config_logs_sharpe_and_n(self, journal_db, tmp_path) -> None:
        registry = tmp_path / "experiments.jsonl"
        rows = seed(journal_db, registry, **_SEED_KWARGS)
        by_variant = {
            r.params.get("symbol") + "_" + str(int(r.params["cost_bps"])): r
            for r in rows
        }
        traded = by_variant["btc_12"]
        assert traded.n_trades == 3
        assert traded.in_sample_sharpe is not None
        assert traded.oos_fold_sharpes == [traded.in_sample_sharpe]

    def test_empty_configs_count_toward_n_without_trial_sharpe(
        self, journal_db, tmp_path
    ) -> None:
        registry = tmp_path / "experiments.jsonl"
        rows = seed(journal_db, registry, **_SEED_KWARGS)
        empty = [r for r in rows if r.n_trades == 0]
        assert len(empty) == 3
        for row in empty:
            assert row.in_sample_sharpe is None
            assert row.oos_fold_sharpes == []

    def test_idempotent_on_config_hash(self, journal_db, tmp_path) -> None:
        registry = tmp_path / "experiments.jsonl"
        seed(journal_db, registry, **_SEED_KWARGS)
        seed(journal_db, registry, **_SEED_KWARGS)
        lines = [
            json.loads(line)
            for line in registry.read_text().splitlines()
            if line.strip()
        ]
        assert len(lines) == 4
        assert len({line["config_hash"] for line in lines}) == 4


class TestResearchIsolation:
    def test_seeder_imports_nothing_live(self) -> None:
        src = (
            Path(__file__).resolve().parents[2]
            / "src" / "research" / "promo_1h_registry_seed.py"
        )
        tree = ast.parse(src.read_text())
        modules: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                modules.append(node.module)
        offenders = [
            m for m in modules
            if m.split(".")[0] in {"agents", "executor"} or "run_hl" in m
        ]
        assert not offenders, f"seeder must stay research-only: {offenders}"


def test_promo_1h_seed_refuses_a_dirty_revision(tmp_path: Path) -> None:
    """B-DIRTY at THIS seeder's own call site.

    The refusal itself lives in the shared ``run_metrics`` default
    (``require_clean_revision=True``) and is mutation-proven via the A1 seeder,
    but delegation is not a tested property: this seeder could later grow its own
    ``require_clean_revision=False`` and every A1 test would stay green while a
    dirty revision entered the append-only registry through here.
    """
    registry = tmp_path / "experiments.jsonl"
    db_path = str(tmp_path / "dirty_promo.db")
    db = DatabaseManager(db_path)
    hl_fills_repo.initialize_journal(db)
    backtest_run_repo.initialize_backtest_runs(db)
    for variant, _ in promo_configs():
        realized_rs = [1.0, -1.0, 2.0] if variant == "bt_1h_promo_btc_12" else []
        revision = "abc1234-dirty" if variant == "bt_1h_promo_btc_12" else "abc1234"
        _seed_completed_run(db, variant, realized_rs, code_revision=revision)
    db.close()

    with pytest.raises(RunMetricsError, match="dirty"):
        seed(db_path, registry, **_SEED_KWARGS)

    assert not registry.exists()  # refused BEFORE any row was appended
