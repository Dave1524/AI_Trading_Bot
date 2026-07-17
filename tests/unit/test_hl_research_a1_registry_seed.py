"""A1 registry-seed tests — RESEARCH-001 §7 (honest N behind the first §5 read).

Proves the seed enumerates the 12 A1 configs (3 strategies × 2 symbols × 2 sources)
deterministically, reads each config's net-R from the journal read-only, logs its
full-sample per-trade Sharpe as the single-fold OOS proxy (empty folds for <2-trade
configs like ewmac), and is idempotent on the canonical config hash — so a re-seed keeps
N=12 with 8 trial Sharpes. Named ``test_hl_*`` so the ``make test-hl`` ``-k test_hl``
gate collects it; all I/O under ``tmp_path``.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from research import a1_registry_seed
from research.a1_registry_seed import (
    A1_SOURCES,
    A1_STRATEGIES,
    A1_SYMBOLS,
    a1_configs,
    a1_params,
    a1_variant,
    net_r_for_variant,
    seed,
)
from research.deflated_sharpe import sharpe_ratio
from research.experiment_registry import config_hash, n_trials, read, trial_sharpes

_JOURNAL_DDL = """
CREATE TABLE hl_trade_journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id TEXT NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL,
    entry_px REAL NOT NULL, exit_px REAL NOT NULL,
    entry_ts_ms INTEGER NOT NULL, exit_ts_ms INTEGER NOT NULL,
    time_in_trade_sec REAL NOT NULL, capital_usd REAL NOT NULL, risk_pct REAL NOT NULL,
    r_unit REAL NOT NULL, realized_R REAL NOT NULL, net_realized_R REAL,
    mae_R REAL NOT NULL, mfe_R REAL NOT NULL,
    exit_reason TEXT NOT NULL, regime TEXT, setup_id TEXT,
    variant TEXT NOT NULL DEFAULT 'live', run_id TEXT, n_exits INTEGER NOT NULL DEFAULT 1,
    intervened INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL,
    UNIQUE(trade_id, variant)
);
"""

# The 8 non-ewmac A1 variants, each with a short known net-R series (ewmac absent → 0 trades).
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


def _make_journal(path: Path, variant_r: dict[str, list[float]]) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(_JOURNAL_DDL)
    for variant, r_series in variant_r.items():
        for i, r in enumerate(r_series):
            conn.execute(
                "INSERT INTO hl_trade_journal (trade_id, symbol, side, entry_px, exit_px, "
                "entry_ts_ms, exit_ts_ms, time_in_trade_sec, capital_usd, risk_pct, r_unit, "
                "realized_R, net_realized_R, mae_R, mfe_R, exit_reason, variant, run_id, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"{variant}-{i}", "BTC", "LONG", 100.0, 101.0,
                    1000 + i, 2000 + i * 10, 60.0, 1000.0, 0.005, 1.0,
                    r + 10.0, r, -1.0, 1.0, "target", variant, f"{variant}-run", 0.0,
                ),
            )
    conn.commit()
    conn.close()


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
    assert net_r_for_variant(str(journal), "bt_hl_range_reversion_btc") == _TRADED_R[
        "bt_hl_range_reversion_btc"
    ]
    assert net_r_for_variant(str(journal), "bt_hl_ewmac_btc") == []  # 0-trade config absent


def test_hl_a1_net_r_rejects_multiple_runs_for_one_variant(journal: Path) -> None:
    with sqlite3.connect(journal) as conn:
        conn.execute(
            "UPDATE hl_trade_journal SET run_id = 'later-run' "
            "WHERE id = (SELECT MIN(id) FROM hl_trade_journal "
            "WHERE variant = 'bt_hl_range_reversion_btc')"
        )

    with pytest.raises(ValueError, match="multiple run_ids"):
        net_r_for_variant(str(journal), "bt_hl_range_reversion_btc")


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
