"""SQLite DDL statements for PolyScalper AI persistence layer."""

TRADES_TABLE = """
CREATE TABLE IF NOT EXISTS trades (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id        TEXT UNIQUE NOT NULL,
    market_id       TEXT NOT NULL,
    direction       TEXT NOT NULL,
    size            REAL NOT NULL,
    outcome         TEXT NOT NULL,
    pnl_pct         REAL NOT NULL,
    timestamp_placed REAL NOT NULL,
    timestamp_fill  REAL,
    expected_cost_bps REAL NOT NULL,
    realized_cost_bps REAL NOT NULL,
    order_intent    TEXT NOT NULL,
    filled          INTEGER NOT NULL DEFAULT 1,
    setup_id        TEXT DEFAULT 'unknown',
    exit_reason_code TEXT DEFAULT 'MANUAL',
    gas_usd         REAL DEFAULT 0.0,
    llm_usd         REAL DEFAULT 0.0,
    -- BTC-specific fields
    btc_price_entry REAL,
    btc_price_exit  REAL,
    volatility_regime TEXT,
    hour_of_day     INTEGER,
    day_of_week     INTEGER,
    atr_pct         REAL,
    simulated       INTEGER DEFAULT 1,
    created_at      REAL NOT NULL
);
"""

TRADES_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_trades_market_id ON trades(market_id);",
    "CREATE INDEX IF NOT EXISTS idx_trades_timestamp ON trades(timestamp_placed);",
    "CREATE INDEX IF NOT EXISTS idx_trades_outcome ON trades(outcome);",
    "CREATE INDEX IF NOT EXISTS idx_trades_setup_id ON trades(setup_id);",
    "CREATE INDEX IF NOT EXISTS idx_trades_regime ON trades(volatility_regime);",
    "CREATE INDEX IF NOT EXISTS idx_trades_hour ON trades(hour_of_day);",
]

PATTERN_MEMORY_TABLE = """
CREATE TABLE IF NOT EXISTS pattern_memory (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id        TEXT NOT NULL,
    setup_id        TEXT NOT NULL,
    regime          TEXT,
    -- Feature vector (normalized)
    rsi             REAL,
    ema_cross       REAL,
    volume_ratio    REAL,
    atr_pct         REAL,
    spread_bps      REAL,
    imbalance       REAL,
    confidence      REAL,
    ev_bps          REAL,
    -- Outcome
    outcome         TEXT NOT NULL,
    pnl_pct         REAL NOT NULL,
    timestamp       REAL NOT NULL,
    FOREIGN KEY (trade_id) REFERENCES trades(trade_id)
);
"""

PATTERN_MEMORY_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_pattern_regime ON pattern_memory(regime);",
    "CREATE INDEX IF NOT EXISTS idx_pattern_setup ON pattern_memory(setup_id);",
    "CREATE INDEX IF NOT EXISTS idx_pattern_timestamp ON pattern_memory(timestamp);",
]

PARAMETER_SNAPSHOTS_TABLE = """
CREATE TABLE IF NOT EXISTS parameter_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source          TEXT NOT NULL,
    parameter_path  TEXT NOT NULL,
    old_value       TEXT,
    new_value       TEXT NOT NULL,
    reason          TEXT,
    timestamp       REAL NOT NULL
);
"""

STRATEGIST_DECISIONS_TABLE = """
CREATE TABLE IF NOT EXISTS strategist_decisions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_tokens   INTEGER,
    completion_tokens INTEGER,
    model           TEXT,
    cost_usd        REAL,
    prompt_summary  TEXT,
    response_raw    TEXT,
    decisions_json  TEXT,
    review_type     TEXT DEFAULT 'regular',
    timestamp       REAL NOT NULL
);
"""

REGIME_HISTORY_TABLE = """
CREATE TABLE IF NOT EXISTS regime_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    regime          TEXT NOT NULL,
    volatility_bucket TEXT NOT NULL,
    confidence      REAL NOT NULL,
    atr_pct         REAL,
    timestamp       REAL NOT NULL
);
"""

REGIME_HISTORY_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_regime_timestamp ON regime_history(timestamp);",
]

LATENCY_EVENTS_TABLE = """
CREATE TABLE IF NOT EXISTS latency_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_id        TEXT NOT NULL,
    agent_name      TEXT NOT NULL,
    stage_name      TEXT NOT NULL,
    start_ms        INTEGER NOT NULL,
    end_ms          INTEGER NOT NULL,
    duration_ms     INTEGER NOT NULL,
    status          TEXT NOT NULL DEFAULT 'success',
    error_msg       TEXT,
    metadata        TEXT,
    archived_at     INTEGER NOT NULL
);
"""

LATENCY_EVENTS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_latency_cycle ON latency_events(cycle_id);",
    "CREATE INDEX IF NOT EXISTS idx_latency_agent ON latency_events(agent_name);",
    "CREATE INDEX IF NOT EXISTS idx_latency_start ON latency_events(start_ms);",
]

LEARNER_WEIGHT_HISTORY_TABLE = """
CREATE TABLE IF NOT EXISTS learner_weight_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            REAL NOT NULL,
    weights_json  TEXT NOT NULL,
    trigger       TEXT NOT NULL DEFAULT 'weight_update',
    update_id     TEXT,
    regime        TEXT,
    previous_weights_json TEXT,
    window_first_trade_id TEXT,
    window_last_trade_id TEXT,
    window_first_ts REAL,
    window_last_ts REAL,
    trade_count INTEGER,
    train_count INTEGER,
    holdout_count INTEGER,
    train_win_rate REAL,
    holdout_win_rate REAL,
    baseline_win_rate REAL
);
"""

LEARNER_WEIGHT_HISTORY_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_learner_wh_ts ON learner_weight_history(ts);",
    "CREATE INDEX IF NOT EXISTS idx_learner_wh_update_id ON learner_weight_history(update_id);",
]

# Champion/challenger shadow evaluation (Story 243). Paired out-of-sample samples
# and the durable promotion/rejection ledger. UNIQUE(challenger_id, opportunity_id)
# makes sample recording idempotent so a re-run never double-counts an opportunity.
CHALLENGER_SHADOW_SAMPLES_TABLE = """
CREATE TABLE IF NOT EXISTS challenger_shadow_samples (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    challenger_id         TEXT NOT NULL,
    opportunity_id        TEXT NOT NULL,
    market_id             TEXT,
    regime                TEXT,
    setup_id              TEXT,
    ts                    REAL NOT NULL,
    champion_id           TEXT,
    champion_decision     INTEGER NOT NULL DEFAULT 0,
    champion_confidence   REAL,
    challenger_decision   INTEGER NOT NULL DEFAULT 0,
    challenger_confidence REAL,
    outcome               TEXT,
    pnl_pct               REAL,
    comparison            TEXT NOT NULL,
    created_at            REAL NOT NULL,
    UNIQUE(challenger_id, opportunity_id)
);
"""

CHALLENGER_SHADOW_SAMPLES_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_challenger_samples_cid ON challenger_shadow_samples(challenger_id);",
    "CREATE INDEX IF NOT EXISTS idx_challenger_samples_ts ON challenger_shadow_samples(ts);",
    "CREATE INDEX IF NOT EXISTS idx_challenger_samples_regime ON challenger_shadow_samples(regime);",
]

CHALLENGER_DECISIONS_TABLE = """
CREATE TABLE IF NOT EXISTS challenger_decisions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    challenger_id       TEXT NOT NULL,
    regime              TEXT,
    entry_type          TEXT NOT NULL,
    action              TEXT NOT NULL,
    reason              TEXT NOT NULL,
    promote             INTEGER NOT NULL DEFAULT 0,
    n_samples           INTEGER NOT NULL,
    n_discordant        INTEGER NOT NULL,
    challenger_wins     INTEGER NOT NULL,
    champion_wins       INTEGER NOT NULL,
    ties                INTEGER NOT NULL,
    p_value             REAL,
    alpha               REAL,
    champion_mean_pnl   REAL,
    challenger_mean_pnl REAL,
    window_first_ts     REAL,
    window_last_ts      REAL,
    ts                  REAL NOT NULL,
    created_at          REAL NOT NULL
);
"""

CHALLENGER_DECISIONS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_challenger_decisions_cid ON challenger_decisions(challenger_id);",
    "CREATE INDEX IF NOT EXISTS idx_challenger_decisions_ts ON challenger_decisions(ts);",
    "CREATE INDEX IF NOT EXISTS idx_challenger_decisions_type ON challenger_decisions(entry_type);",
]

HYPOTHESIS_OUTCOMES_TABLE = """
CREATE TABLE IF NOT EXISTS hypothesis_outcomes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              INTEGER NOT NULL,
    cycle_id        TEXT NOT NULL,
    hypothesis_ids  TEXT NOT NULL,
    market_id       TEXT NOT NULL,
    outcome         TEXT NOT NULL,
    pnl_usdc        REAL NOT NULL
);
"""

HYPOTHESIS_OUTCOMES_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_hyp_outcomes_ts ON hypothesis_outcomes(ts);",
    "CREATE INDEX IF NOT EXISTS idx_hyp_outcomes_market ON hypothesis_outcomes(market_id);",
]

# Post-trade MAE/MFE + R-multiple journal (SPEC-009 S2, S7 — Story 01). Unlike
# hl_fills (initialized separately), this table is included in ALL_TABLES below.
# ``realized_R`` / ``mae_R`` / ``mfe_R`` stay gross price-space observability metrics.
# ``net_realized_R`` is populated by the backtest harness from complete dollar accounting
# (fees, slippage, funding) and is the only R series eligible for promotion decisions.
# ``net_pnl_usd`` (HL PR-25 slice 2 / P3) is that same net accounting's DOLLAR-space
# ancestor — the un-normalized ``net`` the backtester already computes at close
# (``net_realized_R`` is ``net_pnl_usd / (r_distance * initial_size)``), written
# directly rather than re-derived from the ratio (that inversion blows up whenever
# ``r_distance <= 0``, the same edge case documented on ``net_realized_R`` below —
# see B8 in the PR-25 slice-2 brief: when ``r_distance <= 0`` forces
# ``net_realized_R = 0.0``, ``net_pnl_usd`` may still be genuinely nonzero, and
# that is the one place the two net columns are expected to disagree). The backtest
# harness (``variant`` starting ``bt_``) writes these from full replay accounting;
# A2 (Net-Edge Reset story 252) ALSO populates them for LIVE paper closes from
# ``_paper_close_accounting`` (fee+slippage+funding), alongside ``fee_usd`` /
# ``funding_usd`` and an ``accounting_source`` provenance flag ("estimated" for
# paper + backfill, "exchange" once real fills land). Only ``shadow_trail`` rows
# stay NULL — they are the counterfactual arm. Promotion stays run-scoped
# (``run_metrics.load_completed_run_metrics``) so live rows never leak into a gate.
# NOTE: ``hl_fills.net_pnl_usd`` is a DIFFERENT column on a DIFFERENT table (live
# fills, HL_FILLS_TABLE below) — do not conflate the two.
HL_TRADE_JOURNAL_TABLE = """
CREATE TABLE IF NOT EXISTS hl_trade_journal (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id          TEXT NOT NULL,
    symbol            TEXT NOT NULL,
    side              TEXT NOT NULL,
    entry_px          REAL NOT NULL,
    exit_px           REAL NOT NULL,
    entry_ts_ms       INTEGER NOT NULL,
    exit_ts_ms        INTEGER NOT NULL,
    time_in_trade_sec REAL NOT NULL,
    capital_usd       REAL NOT NULL,
    risk_pct          REAL NOT NULL,
    r_unit            REAL NOT NULL,
    realized_R        REAL NOT NULL,
    net_realized_R    REAL,
    net_pnl_usd       REAL,
    fee_usd           REAL,
    funding_usd       REAL,
    accounting_source TEXT,
    mae_R             REAL NOT NULL,
    mfe_R             REAL NOT NULL,
    exit_reason       TEXT NOT NULL,
    regime            TEXT,
    setup_id          TEXT,
    variant           TEXT NOT NULL DEFAULT 'live',
    run_id            TEXT,
    n_exits           INTEGER NOT NULL DEFAULT 1,
    intervened        INTEGER NOT NULL DEFAULT 0,
    created_at        REAL NOT NULL,
    UNIQUE(trade_id, variant)
);
"""

# NOTE: `idx_hl_journal_run_id` (BACKTEST_RUNS_INDEXES, below) looks like it belongs
# in this list — it targets hl_trade_journal too — but it CANNOT be moved here.
# `hl_fills_repo.initialize_journal` creates these indexes BEFORE running
# HL_JOURNAL_MIGRATIONS (see hl_fills_repo.py:39-41), and `run_id` reaches a legacy
# (pre-P0) hl_trade_journal ONLY via that migration's ALTER TABLE. Moving the index
# here raises `OperationalError: no such column: run_id` on any legacy DB. This
# placement is odd but load-bearing — don't "tidy" it without first fixing
# hl_fills_repo's index-before-migration ordering (tracked separately, out of scope
# for this table).
HL_TRADE_JOURNAL_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_hl_journal_exit_ts ON hl_trade_journal(exit_ts_ms);",
    "CREATE INDEX IF NOT EXISTS idx_hl_journal_symbol ON hl_trade_journal(symbol);",
    "CREATE INDEX IF NOT EXISTS idx_hl_journal_setup ON hl_trade_journal(setup_id);",
    "CREATE INDEX IF NOT EXISTS idx_hl_journal_regime ON hl_trade_journal(regime);",
]

# Migrations for existing hl_trade_journal tables.  The rebuild in
# hl_fills_repo.initialize_journal handles the UNIQUE(trade_id) → UNIQUE(trade_id,
# variant) constraint change; these ALTER TABLE statements add the new columns to
# any table that already has the correct constraint but lacks the columns.
HL_JOURNAL_MIGRATIONS: list[tuple[str, str]] = [
    ("variant", "ALTER TABLE hl_trade_journal ADD COLUMN variant TEXT NOT NULL DEFAULT 'live'"),
    ("n_exits", "ALTER TABLE hl_trade_journal ADD COLUMN n_exits INTEGER NOT NULL DEFAULT 1"),
    ("intervened", "ALTER TABLE hl_trade_journal ADD COLUMN intervened INTEGER NOT NULL DEFAULT 0"),
    ("net_realized_R", "ALTER TABLE hl_trade_journal ADD COLUMN net_realized_R REAL"),
    ("run_id", "ALTER TABLE hl_trade_journal ADD COLUMN run_id TEXT"),
    ("net_pnl_usd", "ALTER TABLE hl_trade_journal ADD COLUMN net_pnl_usd REAL"),
    # A2 (Net-Edge Reset story 252): whole-trade estimated fee/funding + provenance.
    ("fee_usd", "ALTER TABLE hl_trade_journal ADD COLUMN fee_usd REAL"),
    ("funding_usd", "ALTER TABLE hl_trade_journal ADD COLUMN funding_usd REAL"),
    ("accounting_source", "ALTER TABLE hl_trade_journal ADD COLUMN accounting_source TEXT"),
]

ALL_TABLES = [
    TRADES_TABLE,
    PATTERN_MEMORY_TABLE,
    PARAMETER_SNAPSHOTS_TABLE,
    STRATEGIST_DECISIONS_TABLE,
    REGIME_HISTORY_TABLE,
    LATENCY_EVENTS_TABLE,
    LEARNER_WEIGHT_HISTORY_TABLE,
    CHALLENGER_SHADOW_SAMPLES_TABLE,
    CHALLENGER_DECISIONS_TABLE,
    HYPOTHESIS_OUTCOMES_TABLE,
    HL_TRADE_JOURNAL_TABLE,
]

ALL_INDEXES = (
    TRADES_INDEXES
    + PATTERN_MEMORY_INDEXES
    + REGIME_HISTORY_INDEXES
    + LATENCY_EVENTS_INDEXES
    + LEARNER_WEIGHT_HISTORY_INDEXES
    + CHALLENGER_SHADOW_SAMPLES_INDEXES
    + CHALLENGER_DECISIONS_INDEXES
    + HYPOTHESIS_OUTCOMES_INDEXES
    + HL_TRADE_JOURNAL_INDEXES
)

HL_FILLS_TABLE = """
CREATE TABLE IF NOT EXISTS hl_fills (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id              TEXT UNIQUE NOT NULL,
    ts                    INTEGER NOT NULL,
    symbol                TEXT NOT NULL,
    side                  TEXT NOT NULL,
    size                  REAL NOT NULL,
    fill_px               REAL NOT NULL,
    slippage_bps          REAL NOT NULL DEFAULT 0.0,
    setup_id              TEXT NOT NULL,
    confidence            REAL NOT NULL,
    exchange_ts           INTEGER NOT NULL,
    capital_usd           REAL NOT NULL,
    pnl_usd               REAL,
    created_at            REAL NOT NULL,
    pre_trade_context     TEXT,
    pre_trade_score       REAL,
    pre_trade_blocked     INTEGER DEFAULT 0,
    pre_trade_block_reason TEXT,
    stop_loss_px          REAL,
    target_px             REAL,
    stop_order_id         TEXT,
    tp_order_id           TEXT,
    lifecycle_state       TEXT,
    stop_verified_ts      REAL,
    flatten_reason        TEXT,
    gross_pnl_usd         REAL,
    fee_usd               REAL,
    builder_fee_usd       REAL,
    funding_usd           REAL,
    net_pnl_usd           REAL,
    accounting_source     TEXT,
    fee_token             TEXT,
    exchange_tid          TEXT,
    exchange_oid          TEXT,
    exchange_hash         TEXT,
    crossed               INTEGER,
    liquidity_role        TEXT,
    raw_payload_json      TEXT
);
"""

HL_FILLS_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_hl_fills_ts ON hl_fills(ts);",
    "CREATE INDEX IF NOT EXISTS idx_hl_fills_symbol ON hl_fills(symbol);",
    "CREATE INDEX IF NOT EXISTS idx_hl_fills_setup_id ON hl_fills(setup_id);",
]

# Migrations for existing hl_fills tables (run when column missing)
HL_FILLS_MIGRATIONS: list[tuple[str, str]] = [
    ("pre_trade_context", "ALTER TABLE hl_fills ADD COLUMN pre_trade_context TEXT"),
    ("pre_trade_score", "ALTER TABLE hl_fills ADD COLUMN pre_trade_score REAL"),
    ("pre_trade_blocked", "ALTER TABLE hl_fills ADD COLUMN pre_trade_blocked INTEGER DEFAULT 0"),
    ("pre_trade_block_reason", "ALTER TABLE hl_fills ADD COLUMN pre_trade_block_reason TEXT"),
    # SPEC-009 Story 06 — protective stop/target + lifecycle columns.
    ("stop_loss_px", "ALTER TABLE hl_fills ADD COLUMN stop_loss_px REAL"),
    ("target_px", "ALTER TABLE hl_fills ADD COLUMN target_px REAL"),
    ("stop_order_id", "ALTER TABLE hl_fills ADD COLUMN stop_order_id TEXT"),
    ("tp_order_id", "ALTER TABLE hl_fills ADD COLUMN tp_order_id TEXT"),
    ("lifecycle_state", "ALTER TABLE hl_fills ADD COLUMN lifecycle_state TEXT"),
    ("stop_verified_ts", "ALTER TABLE hl_fills ADD COLUMN stop_verified_ts REAL"),
    ("flatten_reason", "ALTER TABLE hl_fills ADD COLUMN flatten_reason TEXT"),
    ("gross_pnl_usd", "ALTER TABLE hl_fills ADD COLUMN gross_pnl_usd REAL"),
    ("fee_usd", "ALTER TABLE hl_fills ADD COLUMN fee_usd REAL"),
    ("builder_fee_usd", "ALTER TABLE hl_fills ADD COLUMN builder_fee_usd REAL"),
    ("funding_usd", "ALTER TABLE hl_fills ADD COLUMN funding_usd REAL"),
    ("net_pnl_usd", "ALTER TABLE hl_fills ADD COLUMN net_pnl_usd REAL"),
    ("accounting_source", "ALTER TABLE hl_fills ADD COLUMN accounting_source TEXT"),
    ("fee_token", "ALTER TABLE hl_fills ADD COLUMN fee_token TEXT"),
    ("exchange_tid", "ALTER TABLE hl_fills ADD COLUMN exchange_tid TEXT"),
    ("exchange_oid", "ALTER TABLE hl_fills ADD COLUMN exchange_oid TEXT"),
    ("exchange_hash", "ALTER TABLE hl_fills ADD COLUMN exchange_hash TEXT"),
    ("crossed", "ALTER TABLE hl_fills ADD COLUMN crossed INTEGER"),
    ("liquidity_role", "ALTER TABLE hl_fills ADD COLUMN liquidity_role TEXT"),
    ("raw_payload_json", "ALTER TABLE hl_fills ADD COLUMN raw_payload_json TEXT"),
]

# Backtest-run provenance/state-machine table (HL PR-25 slice 1, P2). Deliberately
# kept OUT of ALL_TABLES/ALL_INDEXES — mirrors the HL_FILLS_TABLE pattern above
# ("Unlike hl_fills (initialized separately), [hl_trade_journal] is included in
# ALL_TABLES"): DatabaseManager._run_migrations never runs HL migrations, so this
# table is initialized by storage.backtest_run_repo.initialize_backtest_runs()
# instead, called from PipelineBacktester._reset() when a db is supplied.
#
# EVERY column ships in this base CREATE TABLE and there is deliberately NO
# migrations list for this table — that designs out the index-before-migration
# ordering class of bug entirely (a REAL, dormant instance of that class exists in
# hl_fills_repo.initialize_journal, which creates indexes before running its
# ALTER-TABLE migrations; it is tracked as its own separate task, out of scope here).
#
# This table is UNRELATED to storage.run_store.RunStore's own "runs" table (a
# different subsystem — the exit-engine validator's decision ledger, in its own
# SQLite file, keyed by autoincrement int). Never conflate the two: backtest_runs
# lives in the SAME SQLite file as hl_trade_journal (so a single connection can
# reconcile expected vs persisted trade counts) and is keyed by the uuid4-hex
# ``run_id`` P0 already embeds in every ``trade_id``.
BACKTEST_RUNS_TABLE = """
CREATE TABLE IF NOT EXISTS backtest_runs (
    run_id                  TEXT PRIMARY KEY,
    status                  TEXT NOT NULL CHECK (status IN ('running','completed','failed')),
    strategy_id             TEXT NOT NULL,
    variant                 TEXT NOT NULL,
    source                  TEXT NOT NULL,
    source_params_json      TEXT NOT NULL,
    config_json             TEXT NOT NULL,
    config_sha256           TEXT NOT NULL,
    event_digest            TEXT,
    event_count             INTEGER,
    observed_bar_ms         INTEGER,
    code_revision           TEXT NOT NULL,
    execution_model_version TEXT NOT NULL,
    started_at              REAL NOT NULL,
    finished_at             REAL,
    expected_trade_count    INTEGER,
    persisted_trade_count   INTEGER,
    assumption_flags_json   TEXT NOT NULL DEFAULT '{}',
    error_summary           TEXT
);
"""

BACKTEST_RUNS_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_backtest_runs_status_started ON backtest_runs(status, started_at);",
    "CREATE INDEX IF NOT EXISTS idx_backtest_runs_strategy_variant ON backtest_runs(strategy_id, variant);",
    # Targets hl_trade_journal, not backtest_runs. This is NOT safe merely because
    # `run_id` appears in HL_TRADE_JOURNAL_TABLE's base CREATE TABLE — on a LEGACY
    # (pre-P0) database, `CREATE TABLE IF NOT EXISTS` is a no-op against the
    # already-existing table, so `run_id` only exists there because it is ALSO one
    # of the ALTER TABLE statements in HL_JOURNAL_MIGRATIONS (below). The real,
    # load-bearing invariant is CALLER ORDERING: `initialize_backtest_runs` must run
    # AFTER `hl_fills_repo.initialize_journal` has already run its migrations —
    # which PipelineBacktester._reset() guarantees (hl_fills_repo.initialize_journal,
    # then backtest_run_repo.initialize_backtest_runs). Move this index earlier or
    # call it out of that order and it raises `OperationalError: no such column:
    # run_id` on any legacy DB.
    "CREATE INDEX IF NOT EXISTS idx_hl_journal_run_id ON hl_trade_journal(run_id);",
]

# ── Migrations (idempotent ALTER TABLE statements) ──────────────────
# Each migration is a (column_name, ALTER TABLE statement) tuple.
# database.py checks column existence before running each one.
TRADES_MIGRATIONS = [
    ("market_slug", "ALTER TABLE trades ADD COLUMN market_slug TEXT"),
    ("hypothesis_ids", "ALTER TABLE trades ADD COLUMN hypothesis_ids TEXT"),
    ("narrative_bias", "ALTER TABLE trades ADD COLUMN narrative_bias REAL"),
    ("learner_weights_snapshot", "ALTER TABLE trades ADD COLUMN learner_weights_snapshot TEXT"),
]

LEARNER_WEIGHT_HISTORY_MIGRATIONS = [
    ("update_id", "ALTER TABLE learner_weight_history ADD COLUMN update_id TEXT"),
    ("regime", "ALTER TABLE learner_weight_history ADD COLUMN regime TEXT"),
    (
        "previous_weights_json",
        "ALTER TABLE learner_weight_history ADD COLUMN previous_weights_json TEXT",
    ),
    (
        "window_first_trade_id",
        "ALTER TABLE learner_weight_history ADD COLUMN window_first_trade_id TEXT",
    ),
    (
        "window_last_trade_id",
        "ALTER TABLE learner_weight_history ADD COLUMN window_last_trade_id TEXT",
    ),
    ("window_first_ts", "ALTER TABLE learner_weight_history ADD COLUMN window_first_ts REAL"),
    ("window_last_ts", "ALTER TABLE learner_weight_history ADD COLUMN window_last_ts REAL"),
    ("trade_count", "ALTER TABLE learner_weight_history ADD COLUMN trade_count INTEGER"),
    ("train_count", "ALTER TABLE learner_weight_history ADD COLUMN train_count INTEGER"),
    ("holdout_count", "ALTER TABLE learner_weight_history ADD COLUMN holdout_count INTEGER"),
    ("train_win_rate", "ALTER TABLE learner_weight_history ADD COLUMN train_win_rate REAL"),
    ("holdout_win_rate", "ALTER TABLE learner_weight_history ADD COLUMN holdout_win_rate REAL"),
    ("baseline_win_rate", "ALTER TABLE learner_weight_history ADD COLUMN baseline_win_rate REAL"),
]
