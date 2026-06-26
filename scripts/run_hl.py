#!/usr/bin/env python3
"""Entry point for the Hyperliquid decomposed stack.

Usage:
    python scripts/run_hl.py [--testnet] [--symbols BTC ETH] [--config config/hyperliquid.yaml]
    python scripts/run_hl.py --pipeline-only   # feed Redis only; quiet terminal between sessions
"""

import argparse
import logging
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from redis_layer.client import RedisClient
from config.loader import load_config
from storage import hl_fills_repo
from storage.database import DatabaseManager
from utils.logging import setup_logging
from venues.hyperliquid.config import load_hl_config
from venues.hyperliquid.engine_lock import EngineLockHeldError, HLEngineLock
from venues.hyperliquid.meta import load_meta

_DEFAULT_RISK_CONFIG = {
    "daily_loss_cap_pct": 0.03,
    "session_drawdown_pause_pct": 0.02,
    # Phase 0 cap-stack re-cohere — keep in sync with DEFAULT_HL_RISK_CONFIG. These are
    # leverage MULTIPLES of capital now (coherent with hyperliquid.exits.sizing.max_leverage=3.0):
    # a 1%-risk / 3x position is up to ~3x capital, which the OLD 0.05 / 0.20 backstops
    # would reject downstream. %-based daily/session caps scale but now bite (~3 full losses = halt).
    "max_position_pct": 3.0,
    "max_total_exposure_pct": 6.0,
    "position_size_anomaly_multiplier": 3.0,
    "position_size_anomaly_window": 50,
    "cooldown_sec": 300,
    "max_consecutive_rejects": 5,
    "max_slippage_breaches_in_window": 3,
    "slippage_window": 10,
    "max_ws_disconnects_in_window": 3,
    "ws_disconnect_window_sec": 60,
    "risk_pct": 0.01,
    "k_atr": 2.0,
    # Cost floor on the protective stop — see hl_default_risk_config.py. 3.0 × 12 bps round
    # trip = 36 bps min stop, capping worst-case fee drag at <= 0.33R. 0.0 disables.
    "min_stop_cost_mult": 3.0,
    # SPEC-009 S6 perps guards (Story 05) — wired as live HLRiskAgent vetoes in Story 06.
    "liq_buffer_mult": 2.5,
    "funding_r_threshold": 0.20,
    "maintenance_margin_rate": 0.005,
    # SPEC-009 S10 portfolio/sector heat (Story 07) — sector map for the live agent gate.
    "sector_assignments": {"BTC": "large_cap", "ETH": "large_cap"},
    # SPEC-009 S8/S9 executor lifecycle + failure-safe (Story 06).
    "stop_verify_timeout_sec": 5.0,
    "breakeven_at_r": 1.0,
    "max_consecutive_stop_hits": 5,
    "stop_hit_window_sec": 300,
    # M0.3 restart survival — see hl_default_risk_config. The executor rebuilds
    # open paper positions (tranche ladder + ratchet state) from
    # hl:executor:positions on startup instead of orphaning them.
    "rehydrate_positions": True,
    # Anti-churn whipsaw guards (mean-reversion churn fix) — see hl_default_risk_config.
    # Same-side re-fires are always suppressed; min_hold_sec blocks too-soon reversals;
    # entry_cooldown_sec (0 = off) optionally rate-caps re-entry after an exit.
    "min_hold_sec": 30,
    "entry_cooldown_sec": 0,
    # Phase 3 Slice C manual intents — see hl_default_risk_config. Tighten-only default.
    "manual_stop_widen_allowed": False,
    # DoopieCash structural no-trade-zone veto (snag #50) — see hl_default_risk_config.
    # Reads range_pct from the OnlineFeatureEngine structural range (North Star M1).
    # Mid-range [0.40, 0.60] = side-agnostic Level 3 no-trade zone.
    # Directional: LONG with range_pct >= long_max (0.70), SHORT with <= short_min (0.30).
    # Fail-open when range_pct is absent (warmup) or gate disabled.
    "no_trade_zone_enabled": True,
    "no_trade_zone_mid_low": 0.40,
    "no_trade_zone_mid_high": 0.60,
    "no_trade_zone_long_max": 0.70,
    "no_trade_zone_short_min": 0.30,
    # VOLATILE-regime gate — see hl_default_risk_config.py for full commentary.
    # veto (default) | reduce (apply volatile_size_mult further halving) | off.
    "volatile_regime_mode": "veto",
    # Shadow A/B exit experiment — passive bookkeeping only, never places orders.
    "shadow_exits_enabled": True,
    # Maker execution spike — see hl_default_risk_config.py for full commentary.
    # Default TAKER_IOC preserves existing behavior; set MAKER_POST_ONLY to A/B test.
    "order_intent": "TAKER_IOC",
    "maker_fill_max_wait_sec": 30.0,
    "maker_fee_entry_bps": 1.5,
    "maker_fee_exit_bps": 1.5,
    # Edge-vs-cost entry gate — see hl_default_risk_config.py for full commentary.
    # Vetoes entries whose planned TP1 cannot clear round-trip cost by min_ratio.
    # Measured to TP1 (not the ladder mean); round_trip_bps=12 reflects fees+slippage.
    # Floor = min_ratio × round_trip_bps (2.0 × 12.0 = 24 bps on TP1). 2026-06-15 REC 1.
    "edge_vs_cost_enabled": True,
    "edge_vs_cost_min_ratio": 2.0,
    "edge_vs_cost_round_trip_bps": 12.0,
    # Runner-only Chandelier trail — see hl_default_risk_config.py. Trails the runner
    # of a ratchet ladder once priced rungs fill, instead of riding to time_stop.
    # Exits journal as "runner_trail_stop". 2026-06-15 REC 2.
    "runner_trail_enabled": True,
    # A1 HTF stop floor — see hl_default_risk_config.py for full commentary.
    # Widens min_atr_pct per interval so the stop floor is calibrated to that
    # bar's noise band. Live 1m path is unchanged (no bar_interval stamp → no overlay).
    "stop_params_by_interval": {
        "15m": {"min_atr_pct": 0.0020},
        "1h":  {"min_atr_pct": 0.0050},
        "4h":  {"min_atr_pct": 0.0100},
        "1d":  {"min_atr_pct": 0.0100},  # A3: 100 bps floor — daily noise band (GO candidates run here)
    },
    # A3 Per-interval strategy params — see hl_default_risk_config.py for full commentary.
    # Mirrors _TIMEFRAME_PARAMS in pipeline_backtester.py. GO candidates: hl_range_reversion
    # and hl_v_reversal at 1d. NO-GO (hl_onderbreking) and PRUNE (hl_abrupte_ontsnapping)
    # stay at bar_interval="1m". Keep in sync with DEFAULT_HL_RISK_CONFIG.
    "timeframe_params": {
        "1d": {
            "hl_abrupte_ontsnapping": {"rel_volume_min": 1.8},
        },
    },
    # M3 Deterministic allocator — see hl_default_risk_config.py for full commentary.
    # Keep this block in sync with DEFAULT_HL_RISK_CONFIG (knobs live in both dicts).
    # Enabled 2026-06-15 (paper): allocator now governs the 4 live setups by regime.
    "allocator_enabled": True,
    "allocator_interval_sec": 300.0,
    "allocator_min_weight_floor": 0.25,
    "allocator_max_concurrent_strategies": 4,
    "allocator_max_family_heat_R": 2.0,
    "allocator_family_overrides": {},
    # VOLATILE stays [] on purpose (mirrors volatile_regime_mode="veto", which preempts
    # this gate). When that veto is relaxed, add "hl_v_reversal" to VOLATILE here too.
    # hl_range_reversion is a range-extreme fade — added to "RANGE" and "unknown" (cold-start
    # fallback). NOT added to VOLATILE (a range fade in volatile tape chases a breakout).
    "allocator_regime_rules": {
        # hl_abrupte_ontsnapping PRUNED 2026-06-23 (Phase P — net-negative at every interval).
        # hl_onderbreking PRUNED 2026-06-23 (Phase P — NO-GO A2: fails OOS + bear at 1d).
        # hl_trend_continuation PAUSED 2026-06-20 (net-negative bleeder).
        # hl_ewmac ADDED 2026-06-23 (B1 GO @ 1d, family "trend"). Keep in sync with
        # hl_default_risk_config.DEFAULT_HL_RISK_CONFIG.
        "TRENDING": ["hl_breakout", "hl_v_reversal", "hl_ewmac"],
        # hl_range_reversion shares the "reversion" family with hl_mean_reversion; both are
        # range plays that contend for the same allocator_max_family_heat_R cap (2.0R).
        "RANGE":    ["hl_mean_reversion", "hl_range_reversion"],
        # VOLATILE stays [] on purpose (mirrors volatile_regime_mode="veto", which preempts
        # this gate).
        "VOLATILE": [],
        # hl_abrupte_ontsnapping / hl_onderbreking removed (PRUNED 2026-06-23).
        "unknown":  ["hl_mean_reversion", "hl_range_reversion", "hl_breakout", "hl_v_reversal", "hl_ewmac"],  # hl_trend_continuation PAUSED 2026-06-20
    },
}

_DEFAULT_STRATEGY_CONFIG = {
    # M1: enabled strategies list — registry-driven; append a setup_id here to add
    # a strategy without any kernel change. Matches the registered @register setup_ids.
    "strategies_enabled": [
        # hl_trend_continuation PAUSED 2026-06-20 (net-negative bleeder).
        # hl_abrupte_ontsnapping PRUNED 2026-06-23 (Phase P — net-neg at every interval).
        # hl_onderbreking PRUNED 2026-06-23 (Phase P — NO-GO A2: fails OOS + bear at 1d).
        # Re-add a setup_id here + in allocator_regime_rules to restore it.
        "hl_mean_reversion",
        "hl_range_reversion",
        "hl_breakout",
        "hl_v_reversal",
        # hl_ewmac ENABLED 2026-06-23 — B1 GO @ 1d (net-of-12bps, non-negative 1d-2022
        # bear proxy on BOTH BTC and ETH at the 64/256 speed pair). See DOC-004.
        "hl_ewmac",
    ],
    "imbalance_min": 0.10,
    "confidence": 0.65,
    "default_size": 1.0,
    # Dynamic confidence (2026-06-15 HL trade analysis REC 3) — un-stubs the fixed
    # 0.65/0.62 confidences that made the TA gate (min_confidence_threshold=0.58)
    # theater and pinned trend_continuation above V-Reversal. Confidence now scales
    # with signal strength: a marginal trend lands near confidence_floor (< 0.58 →
    # suppressed = "trade less"); a confirmed V-Reversal sits in a higher band
    # (v_reversal_confidence_floor) so it out-ranks a marginal trend, promoting M1
    # through the existing arbitration. Set confidence_dynamic=False to A/B the stub.
    # Tune the floors to widen/narrow the suppression band. See strategy/confidence.py.
    "confidence_dynamic": True,
    "confidence_floor": 0.50,
    "confidence_ceiling": 0.92,
    "v_reversal_confidence_floor": 0.66,
    "v_reversal_confidence_ceiling": 0.98,
    "adx_trend_min": 25.0,
    "spread_bps_lockout": 20.0,
    "vol_lockout_atr_bps": 100.0,
    "z_threshold": 1.5,
    "vol_cap_bps": 100.0,
    "compression_ratio": 0.90,
    "atr_window": 20,
    "spread_cap_bps": 15.0,
    "imbalance_threshold": 0.05,
    "adx_range_max": 20.0,
    # V-Reversal (APA) plugin knobs (defaults match VReversalStrategy.__init__ fallbacks).
    "v_reversal_impulse_candles": 3,
    "v_reversal_descent_candles": 3,
    # Phase 1 (HL structural-R): the V trough/peak emits a structural stop_px hint a bps
    # buffer beyond it in the loss direction. apply_stop_hint still validates side +
    # min_atr_pct (a trough inside the floor is rejected, ATR plan stands).
    "v_reversal_stop_buffer_bps": 5.0,
    # A3: V-Reversal bar-sampling window = 1d (matches meta.bar_interval="1d").
    # One close is sampled per calendar day; sub-day ticks are collapsed (snag #47).
    # Was 60_000 (1m) at 1m cadence; 86_400_000 = 24h in ms.
    "v_reversal_bar_interval_ms": 86_400_000,
    # Abrupte Ontsnapping (APA) plugin knobs — only those that differ from strategy defaults.
    # Full default set: rel_volume_min=1.8, lookback_bars=10, retest_band_bps=15.0,
    # level_buffer_bps=10.0, imbalance_min=0.05, confidence=0.65, default_size=1.0.
    "rel_volume_min": 1.8,
    "lookback_bars": 10,
    "retest_band_bps": 15.0,
    "level_buffer_bps": 10.0,
    # Onderbreking (APA) plugin knobs — trend-interruption continuation.
    # Full default set: onderbreking_impulse_candles=3, onderbreking_interrupt_candles=2,
    # imbalance_min=0.05, confidence=0.65, default_size=1.0.
    "onderbreking_impulse_candles": 3,
    "onderbreking_interrupt_candles": 2,
    # Range Reversion plugin knobs (Phase 2, structural-R program).
    # Entry band: LONG when range_pct <= long_max; SHORT when range_pct >= short_min.
    # Both are deeper than the no-trade-zone's allowed zone (LONG <0.40, SHORT >0.60)
    # so the plugin enters only the *extreme* edge (0.00-0.20 / 0.80-1.00).
    # Confirmation gate: l2_imbalance must be strictly beyond imbalance_min in the fade
    # direction (0.10 = stricter than the 0.05 house default; counter-trend warrants a
    # higher bar). Stop = Level-2 beyond the extreme in the loss direction (stop_buffer_bps).
    # Tune all three against the soak before loosening.
    "range_reversion_long_max": 0.20,
    "range_reversion_short_min": 0.80,
    "range_reversion_imbalance_min": 0.10,
    "range_reversion_stop_buffer_bps": 10.0,
    # EWMAC (vol-scaled EWMA-crossover trend) plugin knobs — B1 GO @ 1d.
    # The 64/256 speed pair is the only one non-negative in the 1d-2022 bear proxy on
    # BOTH BTC and ETH (16/64 and 48/192 are bear-negative). Forecast = (ema_fast -
    # ema_slow) / ATR; |forecast| >= 0.50 fires; stop = entry ± 2.0×ATR. Bar-sampling
    # window = 1d (86_400_000ms) to match meta.bar_interval="1d" (snag #47 — one close
    # per calendar day, sub-day ticks collapsed). Bidirectional: LONG when fast leads,
    # SHORT when it lags (the systematic short leg). Defaults match EWMACStrategy.
    "ewmac_fast_span": 64,
    "ewmac_slow_span": 256,
    "ewmac_forecast_threshold": 0.50,
    "ewmac_stop_atr_mult": 2.0,
    "ewmac_bar_interval_ms": 86_400_000,
    # Funding Carry (B2) plugin knobs — DORMANT pending the harness GO/NO-GO verdict
    # (NOT in strategies_enabled / allocator_regime_rules; meta.bar_interval="1m"). The
    # carry sleeve holds the side paid funding, gated by carry-vs-cost: it enters only
    # when expected accrued carry over carry_hold_bars clears carry_round_trip_bps (the
    # 12 bps honest cost). Needs the B2 funding feed live (predicted_funding_rate). Flip
    # carry_bar_interval_ms to a slow interval + enable only on a recorded GO. See DOC-004.
    "carry_hold_bars": 7,
    "carry_round_trip_bps": 12.0,
    "carry_stop_atr_mult": 3.0,
    "carry_bar_interval_ms": 86_400_000,
    # SPEC-009 S9.2 / Snag #36 (Story 06): blocking ACTIVE. A signal scoring < 5/9
    # framework fields — notably stop_loss=0 / empty exit rules — is REJECTED at the
    # risk layer. min_fields stays 5: the HL context builder fills at most 5 of the 9
    # framework fields for a complete signal (bias, key_level, setup, stop_loss,
    # exit_rules), so SPEC S13's nominal "7" would block every real signal — see
    # DOC-004 / SPEC-009 S9.2 note. 5 discriminates complete (5) from incomplete (<=3).
    "pre_trade_min_fields": 5,
    "pre_trade_blocking": True,
    # North Star M0.5 — per-strategy management profile (stop style + TP split).
    # DoopieCash mapping: mean-reversion + breakout bank fast (40/40/20 — counter-
    # trend / retrace-prone), trend continuation rides a bigger runner (30/30/40).
    # V-Reversal uses the scalp-fast profile (40/40/20 + ratchet stop).
    # All use the M0.3 manual ratchet (stop → entry after TP1, → TP(k-1) after TPk).
    # Remove an entry to revert that strategy to the legacy single-TP + trail engine.
    "management_profiles": {
        "hl_trend_continuation": {"stop_style": "ratchet", "tp_split": "30_30_40"},
        "hl_mean_reversion": {"stop_style": "ratchet", "tp_split": "40_40_20"},
        # Range Reversion: counter-trend fade → bank fast (40/40/20 + ratchet stop),
        # matching hl_mean_reversion and hl_v_reversal's scalp-fast profile.
        "hl_range_reversion": {"stop_style": "ratchet", "tp_split": "40_40_20"},
        "hl_breakout": {"stop_style": "ratchet", "tp_split": "40_40_20"},
        "hl_v_reversal": {"stop_style": "ratchet", "tp_split": "40_40_20"},
        "hl_abrupte_ontsnapping": {"stop_style": "ratchet", "tp_split": "40_40_20"},
        "hl_onderbreking": {"stop_style": "ratchet", "tp_split": "30_30_40"},
        # EWMAC rides a bigger runner (30/30/40) — a slow systematic trend wants the
        # fat tail, not a fast scalp bank (mirrors trend_continuation's profile).
        "hl_ewmac": {"stop_style": "ratchet", "tp_split": "30_30_40"},
        # Funding Carry rides a slow runner (30/30/40) — carry P&L accrues over a long
        # hold, so it banks the price leg slowly and lets funding compound. DORMANT (B2).
        "hl_funding_carry": {"stop_style": "ratchet", "tp_split": "30_30_40"},
    },
    # A3 Per-interval strategy params — see _DEFAULT_RISK_CONFIG["timeframe_params"] for full
    # commentary. Must mirror hl_default_risk_config.DEFAULT_HL_RISK_CONFIG["timeframe_params"].
    "timeframe_params": {
        "1d": {
            "hl_abrupte_ontsnapping": {"rel_volume_min": 1.8},
        },
    },
}

_DEFAULT_REGIME_CONFIG = {
    "adx_trend_min": 25.0,
    "adx_range_max": 20.0,
    "spread_bps_lockout": 20.0,
    "vol_lockout_atr_bps": 100.0,
    "vol_atr_percentile": 80.0,
    # vol_rel_spike_mult: the relative atr_percentile VOLATILE trigger ALSO requires
    # the current ATR to be >= this multiple of the window median. Pure rank flips a
    # clean ADX-65+ trend to VOLATILE because its ATR is routinely top-20% of its own
    # history (smoothed ATR ranges only ~2x its median in a trend); 1.8x sits at that
    # distribution's ~p95, so clean-trend wiggle stays TRENDING and only a genuine
    # spike trips the veto. The absolute vol_lockout_atr_bps gate is unaffected.
    "vol_rel_spike_mult": 1.8,
    "regime_atr_window": 100,
    "regime_atr_min_samples": 20,
}


def _apply_cli_overrides(cfg, args):
    if not args.testnet and not args.symbols:
        return cfg
    return cfg.__class__(
        mainnet_api=cfg.mainnet_api,
        testnet_api=cfg.testnet_api,
        mainnet_ws=cfg.mainnet_ws,
        testnet_ws=cfg.testnet_ws,
        testnet=True if args.testnet else cfg.testnet,
        symbols=args.symbols or cfg.symbols,
    )


def _block_until_interrupt(logger: logging.Logger) -> None:
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        logger.info("Stopped by user")


def _create_redis_client_from_loaded_config() -> RedisClient:
    global_cfg = load_config()
    return RedisClient(global_cfg.redis)


def _hl_sqlite_path() -> str:
    return os.environ.get("HL_SQLITE_PATH", "data/hl_trading.db")


def _run_pipeline_only(cfg, meta, redis_client, logger):
    from agents.hl_data_pipeline import HLDataPipelineAgent

    global_cfg = load_config()
    pipeline = HLDataPipelineAgent(
        global_cfg, cfg, meta, redis_client, raw_data_dir="data/raw"
    )
    threading.Thread(
        target=pipeline.start, daemon=True, name="hl-data-pipeline"
    ).start()
    logger.info(
        "Pipeline-only mode: updating hl:features / hl:stream:* (no trading loop). Ctrl+C to stop."
    )
    _block_until_interrupt(logger)


def _run_decomposed_stack(cfg, meta, redis_client, args, logger):
    from agents.hl_allocator_agent import HLAllocatorAgent
    from agents.hl_data_pipeline import HLDataPipelineAgent
    from agents.hl_executor_agent import HLExecutorAgent
    from agents.hl_risk_agent import HLRiskAgent
    from agents.hl_ta_agent import HLTAAgent
    from agents.hl_regime_classifier_agent import RegimeClassifierAgent

    global_cfg = load_config()

    logger.info("Initializing HL SQLite database")
    db = DatabaseManager(_hl_sqlite_path())
    hl_fills_repo.initialize(db)

    pipeline = HLDataPipelineAgent(
        global_cfg, cfg, meta, redis_client, raw_data_dir="data/raw"
    )
    threading.Thread(
        target=pipeline.start, daemon=True, name="hl-data-pipeline"
    ).start()
    time.sleep(2)

    ta_agent = HLTAAgent(
        config=global_cfg,
        hl_config=cfg,
        redis_client=redis_client,
        strategy_config=_DEFAULT_STRATEGY_CONFIG,
    )
    threading.Thread(target=ta_agent.start, daemon=True, name="hl-ta-agent").start()
    time.sleep(1)

    risk_agent = HLRiskAgent(
        config=global_cfg,
        hl_config=cfg,
        redis_client=redis_client,
        risk_config=_DEFAULT_RISK_CONFIG,
        strategy_config=_DEFAULT_STRATEGY_CONFIG,
        capital_usd=args.capital,
    )
    threading.Thread(
        target=risk_agent.start, daemon=True, name="hl-risk-agent"
    ).start()
    time.sleep(1)

    executor_agent = HLExecutorAgent(
        config=global_cfg,
        hl_config=cfg,
        redis_client=redis_client,
        risk_config=_DEFAULT_RISK_CONFIG,
        capital_usd=args.capital,
        db=db,
    )
    threading.Thread(
        target=executor_agent.start, daemon=True, name="hl-executor-agent"
    ).start()
    time.sleep(1)

    regime_agent = RegimeClassifierAgent(
        config=global_cfg,
        hl_config=cfg,
        redis_client=redis_client,
        regime_config=_DEFAULT_REGIME_CONFIG,
    )
    threading.Thread(
        target=regime_agent.start, daemon=True, name="hl-regime-agent"
    ).start()

    allocator_agent = HLAllocatorAgent(
        config=global_cfg,
        hl_config=cfg,
        redis_client=redis_client,
        risk_config=_DEFAULT_RISK_CONFIG,
        db=db,
    )
    threading.Thread(
        target=allocator_agent.start, daemon=True, name="hl-allocator-agent"
    ).start()

    logger.info(
        "Decomposed HL stack running (testnet=%s, symbols=%s). Ctrl+C to stop.",
        cfg.testnet,
        cfg.symbols,
    )
    _block_until_interrupt(logger)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Hyperliquid decomposed stack")
    parser.add_argument("--testnet", action="store_true", default=False, help="Force testnet endpoints (overrides YAML)")
    parser.add_argument("--symbols", nargs="+", default=None, help="Override tracked symbols")
    parser.add_argument("--config", default="config/hyperliquid.yaml", help="Config YAML path")
    parser.add_argument("--capital", type=float, default=10_000.0, help="Capital in USD")
    parser.add_argument(
        "--pipeline-only",
        action="store_true",
        default=False,
        help="Only HLDataPipelineAgent (WS → Redis streams/features). No TA, risk, or executor.",
    )
    parser.add_argument(
        "--steal-lock",
        action="store_true",
        default=False,
        help="Take over hl:engine:lock from a crashed engine. Never use while another engine (local or Docker hl_engine) is actually running.",
    )
    return parser


def _acquire_engine_lock(redis_client: RedisClient, *, steal: bool, logger: logging.Logger) -> HLEngineLock:
    lock = HLEngineLock(redis_client.client)
    try:
        lock.acquire(steal=steal)
    except EngineLockHeldError as exc:
        logger.error("%s", exc)
        sys.exit(1)
    lock.start_heartbeat()
    return lock


def main() -> None:
    args = _build_parser().parse_args()

    setup_logging()
    logger = logging.getLogger("polyscalper.run_hl")

    logger.info("Loading config from %s", args.config)
    cfg = load_hl_config(args.config)
    cfg = _apply_cli_overrides(cfg, args)

    logger.info("Bootstrapping asset meta from %s", cfg.api_url)
    try:
        meta = load_meta(cfg.api_url)
    except RuntimeError as exc:
        logger.error("Failed to bootstrap meta: %s", exc)
        sys.exit(1)

    logger.info("Connecting to Redis")
    redis_client = _create_redis_client_from_loaded_config()
    redis_client.connect()

    # One engine per Redis: a second instance (local or Docker hl_engine) would
    # double-consume hl:signals:* and execute every signal twice (2026-06-12).
    lock = _acquire_engine_lock(redis_client, steal=args.steal_lock, logger=logger)
    try:
        if args.pipeline_only:
            _run_pipeline_only(cfg, meta, redis_client, logger)
            return
        _run_decomposed_stack(cfg, meta, redis_client, args, logger)
    finally:
        lock.release()


if __name__ == "__main__":
    main()
