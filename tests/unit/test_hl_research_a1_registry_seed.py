"""A1 registry-seed tests — RESEARCH-001 §7 (honest N behind the first §5 read).

Proves the seed enumerates the 12 A1 configs (3 strategies × 2 symbols × 2 sources)
deterministically, reads each config's net-R through ITS ONE completed run
(``backtest.run_metrics``, HL PR-25 slice 2 / P3 — a real ``backtest_runs`` manifest +
``hl_trade_journal`` rows, not a bare journal table), logs its full-sample per-trade
Sharpe as the single-fold OOS proxy (empty folds for <2-trade configs like ewmac), and
is idempotent on the canonical config hash — so a re-seed keeps N=12 with 8 trial
Sharpes. Named ``test_hl_*`` so the ``make test-hl`` ``-k test_hl`` gate collects it;
all I/O under ``tmp_path``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backtest.journal_bridge import record_backtest_trade
from backtest.run_manifest import BacktestRunManifest, BacktestRunError, BacktestSourceProvenance
from backtest.run_manifest import config_hash as bt_config_hash
from backtest import run_metrics
from exits.trade_journal import ClosedTrade
from research import a1_registry_seed
from research.a1_registry_seed import (
    A1_SOURCES,
    A1_STRATEGIES,
    A1_SYMBOLS,
    a1_configs,
    a1_params,
    a1_variant,
    net_r_for_completed_run,
    seed,
)
from research.deflated_sharpe import sharpe_ratio
from research.experiment_registry import config_hash, n_trials, read, trial_sharpes
from storage import backtest_run_repo, hl_fills_repo
from storage.database import DatabaseManager

# The 8 non-ewmac A1 variants, each with a short known net-R series (ewmac's 4
# variants get a genuinely COMPLETED 0-trade run instead — the real A1 story,
# per the module docstring: all 12 configs ran, ewmac just produced 0 trades).
_TRADED_R = {
    "bt_hl_range_reversion_btc": [1.0, -0.4, 0.6, -1.0, 1.2],
    "bt_hl_range_reversion_eth": [0.8, -0.5, 0.9],
    "bt_hl_v_reversal_btc": [0.3, -1.0],
    "bt_hl_v_reversal_eth": [-0.6, -0.2, 0.4],
    "bt_yahoo_cmp_range_reversion_btc": [0.5, -0.5, 0.7],
    "bt_yahoo_cmp_range_reversion_eth": [0.6, -0.3],
    "bt_yahoo_cmp_v_reversal_btc": [0.2, -0.9, 0.5],
    "bt_yahoo_cmp_v_reversal_eth": [-0.4, -0.1],
}


def _seed_completed_run(
    db: DatabaseManager,
    variant: str,
    r_series: list[float],
    *,
    code_revision: str = "abc1234",
    run_id: str | None = None,
) -> str:
    """A REAL completed backtest_runs manifest + its journal rows for one variant
    (0 trades is a legit completed run, B5 — used for the 4 ewmac configs)."""
    run_id = run_id if run_id is not None else f"{variant}-run"
    manifest = BacktestRunManifest(
        run_id=run_id,
        strategy_id="hl_test",
        variant=variant,
        provenance=BacktestSourceProvenance(source="Static", parameters={}),
        config={"bar_interval": "1d"},
        config_sha256=bt_config_hash({"bar_interval": "1d"}),
        code_revision=code_revision,
        execution_model_version="ohlc-threshold-v0",
        started_at=1_000.0,
    )
    backtest_run_repo.start(db, manifest)
    for i, r in enumerate(r_series):
        record_backtest_trade(
            db,
            ClosedTrade(
                trade_id=f"{run_id}-t{i}",
                symbol="BTC",
                side="LONG",
                entry_px=100.0,
                exit_px=101.0,
                entry_ts_ms=1_000 + i,
                exit_ts_ms=2_000 + i * 10,
                time_in_trade_sec=60.0,
                capital_usd=1_000.0,
                risk_pct=0.005,
                r_unit=1.0,
                realized_R=r + 10.0,
                mae_R=-1.0,
                mfe_R=1.0,
                exit_reason="target_hit",
                regime=None,
                setup_id=None,
                variant=variant,
                run_id=run_id,
                net_realized_R=r,
                net_pnl_usd=r * 10.0,
            ),
        )
    backtest_run_repo.complete(
        db,
        run_id,
        expected_trade_count=len(r_series),
        persisted_trade_count=len(r_series),
        event_digest="digest",
        event_count=len(r_series),
        assumption_flags={},
        observed_bar_ms=60_000,
    )
    return run_id


def _make_journal(path: Path, variant_r: dict[str, list[float]]) -> None:
    db = DatabaseManager(str(path))
    hl_fills_repo.initialize_journal(db)
    backtest_run_repo.initialize_backtest_runs(db)
    for variant, _ in a1_configs():
        _seed_completed_run(db, variant, variant_r.get(variant, []))
    db.close()


@pytest.fixture()
def journal(tmp_path: Path) -> Path:
    path = tmp_path / "backtest_a1.db"
    _make_journal(path, _TRADED_R)
    return path


@pytest.fixture()
def registry(tmp_path: Path) -> Path:
    return tmp_path / "experiments.jsonl"


def _seed(journal: Path, registry: Path):
    return seed(
        str(journal), str(registry),
        git_sha="deadbeef", git_dirty=False, timestamp="2026-07-08T00:00:00+00:00",
    )


# --- enumeration -------------------------------------------------------------------


def test_hl_a1_enumerates_twelve_distinct_configs() -> None:
    configs = a1_configs()
    assert len(configs) == len(A1_STRATEGIES) * len(A1_SYMBOLS) * len(A1_SOURCES) == 12
    hashes = {config_hash(params) for _, params in configs}
    assert len(hashes) == 12  # every config identity is distinct


def test_hl_a1_variant_names_match_journal_convention() -> None:
    assert a1_variant("hl", "range_reversion", "btc") == "bt_hl_range_reversion_btc"
    assert a1_variant("yahoo_cmp", "v_reversal", "eth") == "bt_yahoo_cmp_v_reversal_eth"


def test_hl_a1_params_carry_identity_fields() -> None:
    params = a1_params("hl", "range_reversion", "btc")
    assert params["strategy"] == "range_reversion"
    assert params["symbol"] == "btc"
    assert params["source"] == "hl"
    assert params["bar_interval"] == "1d"
    assert params["cost_bps"] == 12.0
    assert params["gates"] == "off"


# --- journal read ------------------------------------------------------------------


def test_hl_a1_net_r_reads_series_ordered(journal: Path) -> None:
    db = DatabaseManager(str(journal), read_only=True)
    assert net_r_for_completed_run(db, "bt_hl_range_reversion_btc") == _TRADED_R[
        "bt_hl_range_reversion_btc"
    ]
    assert net_r_for_completed_run(db, "bt_hl_ewmac_btc") == []  # completed, 0 trades (B5)


def test_hl_a1_net_r_rejects_multiple_completed_runs_for_one_variant(journal: Path) -> None:
    """resolve_completed_run_id (B3) refuses >1 completed run for a variant — the
    replacement for the old ad hoc journal-level run_id-collision check."""
    db = DatabaseManager(str(journal))
    _seed_completed_run(
        db, "bt_hl_range_reversion_btc", [0.5], run_id="bt_hl_range_reversion_btc-run-2"
    )
    db.close()

    ro_db = DatabaseManager(str(journal), read_only=True)
    with pytest.raises(run_metrics.RunMetricsError, match="bt_hl_range_reversion_btc-run"):
        net_r_for_completed_run(ro_db, "bt_hl_range_reversion_btc")


# --- seed --------------------------------------------------------------------------


def test_hl_a1_seed_logs_twelve_distinct_configs(journal: Path, registry: Path) -> None:
    rows = _seed(journal, registry)
    assert len(rows) == 12
    assert n_trials(read(registry)) == 12


def test_hl_a1_seed_trial_sharpes_only_traded_configs(journal: Path, registry: Path) -> None:
    _seed(journal, registry)
    # 8 non-ewmac variants have >=2 trades → one trial Sharpe each; 4 ewmac excluded.
    assert len(trial_sharpes(read(registry))) == 8


def test_hl_a1_seed_sharpe_matches_deflated_sharpe(journal: Path, registry: Path) -> None:
    _seed(journal, registry)
    rows = {r.params["source"] + r.params["strategy"] + r.params["symbol"]: r
            for r in read(registry)}
    row = rows["hlrange_reversionbtc"]
    expected = sharpe_ratio(_TRADED_R["bt_hl_range_reversion_btc"])
    assert row.oos_fold_sharpes == [pytest.approx(expected)]
    assert row.in_sample_sharpe == pytest.approx(expected)
    assert row.n_trades == 5


def test_hl_a1_seed_zero_trade_configs_empty_folds(journal: Path, registry: Path) -> None:
    _seed(journal, registry)
    ewmac = [r for r in read(registry) if r.params["strategy"] == "ewmac"]
    assert len(ewmac) == 4  # hl/yahoo × btc/eth
    for row in ewmac:
        assert row.oos_fold_sharpes == []
        assert row.in_sample_sharpe is None
        assert row.n_trades == 0


def test_hl_a1_seed_is_idempotent(journal: Path, registry: Path) -> None:
    _seed(journal, registry)
    _seed(journal, registry)  # re-run must be a no-op on the canonical hash
    assert registry.read_text().strip().count("\n") + 1 == 12
    assert n_trials(read(registry)) == 12


# --- CLI ---------------------------------------------------------------------------


def test_hl_a1_seed_cli_writes_registry(journal: Path, registry: Path) -> None:
    rc = a1_registry_seed.main(["--db", str(journal), "--registry", str(registry)])
    assert rc == 0
    assert registry.exists()
    assert n_trials(read(registry)) == 12


def test_hl_a1_seed_cli_missing_db_returns_1(tmp_path: Path, registry: Path) -> None:
    rc = a1_registry_seed.main(["--db", str(tmp_path / "nope.db"), "--registry", str(registry)])
    assert rc == 1


def test_hl_a1_seed_refuses_a_dirty_revision(tmp_path: Path, registry: Path, capsys) -> None:
    """B-DIRTY: registry seeders (unlike run_backtest.py's summary) use run_metrics'
    DEFAULT require_clean_revision=True — an unknown/dirty config_revision never
    enters the append-only §7 ledger."""
    db_path = tmp_path / "dirty_a1.db"
    db = DatabaseManager(str(db_path))
    hl_fills_repo.initialize_journal(db)
    backtest_run_repo.initialize_backtest_runs(db)
    for variant, _ in a1_configs():
        code_revision = "abc1234-dirty" if variant == "bt_hl_range_reversion_btc" else "abc1234"
        _seed_completed_run(db, variant, _TRADED_R.get(variant, []), code_revision=code_revision)
    db.close()

    rc = a1_registry_seed.main(["--db", str(db_path), "--registry", str(registry)])

    assert rc == 1
    err = capsys.readouterr().out
    assert "ERROR" in err
    assert "dirty" in err
    assert not registry.exists()  # refused BEFORE any row was appended
