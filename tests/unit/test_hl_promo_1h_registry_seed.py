"""Unit tests for the hl_range_reversion@1h promotion-attempt registry seeder.

Named ``test_hl_*`` so ``make test-hl`` picks them up. Mirrors the A1 seeder's
contract: 4 pre-registered configs (DOC-004 [2026-07-16] K pre-registration),
full-sample per-trade Sharpe as the single OOS-proxy trial entry, idempotent
appends, and <2-trade configs counting toward N with an empty trial list.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from research.promo_1h_registry_seed import (
    PROMO_CONFIG_COUNT,
    promo_configs,
    seed,
)
from storage import hl_fills_repo
from storage.database import DatabaseManager

_JOURNAL_INSERT = (
    "INSERT INTO hl_trade_journal ("
    "trade_id, symbol, side, entry_px, exit_px, entry_ts_ms, exit_ts_ms, "
    "time_in_trade_sec, capital_usd, risk_pct, r_unit, realized_R, net_realized_R, mae_R, mfe_R, "
    "exit_reason, regime, setup_id, variant, run_id, n_exits, intervened, created_at"
    ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
)

_SEED_KWARGS = {
    "git_sha": "deadbeef",
    "git_dirty": False,
    "timestamp": "2026-07-16T00:00:00+00:00",
}


def _insert_trade(db, trade_id: str, variant: str, realized_r: float) -> None:
    db.execute(
        _JOURNAL_INSERT,
        (trade_id, "BTC", "long", 100.0, 110.0, 0, 60_000, 60.0,
         10_000.0, 0.005, 1.0, realized_r + 10.0, realized_r, -0.2, 1.5, "stop_hit", "RANGE",
         "hl_range_reversion", variant, "promo-run", 1, 0, 0.0),
    )
    db.commit()


@pytest.fixture()
def journal_db(tmp_path) -> str:
    db_path = str(tmp_path / "promo.db")
    db = DatabaseManager(db_path)
    hl_fills_repo.initialize_journal(db)
    for i, r in enumerate((1.0, -1.0, 2.0)):
        _insert_trade(db, f"t{i}", "bt_1h_promo_btc_12", r)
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
