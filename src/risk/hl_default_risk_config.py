"""Default HL risk-config dict shared by run_hl.py, the reset-halt script,
and the dashboard /api/hl/reset-halt route.

Centralised here to avoid drift between the long-running executor and the
operator reset paths — both must agree on cooldowns and trip thresholds.
"""

from __future__ import annotations

from typing import Any

DEFAULT_HL_RISK_CONFIG: dict[str, Any] = {
    "daily_loss_cap_pct": 0.03,
    "session_drawdown_pause_pct": 0.02,
    # Phase 0 cap-stack re-cohere (HL structural-R program). At 1% risk / 3x leverage
    # a single position is up to ~3x capital ($30k on $10k), so the HLRiskLimits
    # backstop gates must admit it — the OLD 0.05 / 0.20 (fraction-of-capital, sub-1x)
    # would reject every genuinely-sized trade downstream. These are leverage MULTIPLES
    # of capital now, coherent with hyperliquid.exits.sizing.max_leverage (3.0).
    #   max_position_pct       — per-trade notional backstop (HLRiskLimits.check_position_size).
    #   max_total_exposure_pct — open + new notional backstop (HLRiskLimits.check_exposure);
    #                            6.0 admits ~2 concurrent full-3x positions.
    # %-based gates (daily_loss_cap_pct, session_drawdown_pause_pct) scale automatically
    # but now BITE: at 1% risk ~3 full-loss trades hit the daily halt (intended).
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
    # Cost floor on the protective stop (fix-hl-interval-aware-stop-cost-floor). No stop —
    # ATR-derived OR strategy-hint — may sit tighter than min_stop_cost_mult × the true
    # round-trip cost (edge_vs_cost_round_trip_bps, shared knob). At 3.0 × 12 bps = 36 bps
    # the worst-case fee drag is <= 0.33R, lifting 1m entries off the ~12 bps fee-bleed that
    # made structural-level entries net-negative. 0.0 disables (pre-fix bare-ATR floor).
    "min_stop_cost_mult": 3.0,
    # Fee-floor ROSTER ADMISSION guard (Net-Edge Reset C1, 2026-07-31). A separate,
    # stricter knob from min_stop_cost_mult above: min_stop_cost_mult gates the entry
    # stop itself (3.0x); fee_floor_stop_mult gates whether a strategy may be ON THE
    # ROSTER at all (strategies_enabled / allocator_regime_rules), read only by the
    # offline guard src/strategy/fee_floor.py + tests/unit/test_hl_fee_floor_guard.py —
    # never by live trade generation. Arithmetic: floor >= 5.0 x 12 bps (
    # edge_vs_cost_round_trip_bps) = 60 bps -> fee-in-R = round_trip_bps / floor <= 0.20.
    # This is the number that retired the 1m book: at 5.0x, 1m's 36 bps floor (3.0x)
    # fails and no interval below 1h can pass without C2/C4 widening its
    # stop_params_by_interval floor first (by design — see the C1 brief).
    "fee_floor_stop_mult": 5.0,
    # SPEC-009 S6 perps guards (Story 05)
    "liq_buffer_mult": 2.5,            # stop must be <= 1/2.5 of the liquidation distance
    "funding_r_threshold": 0.20,       # ADVISORY: flag when funding > 20% of initial R
    "maintenance_margin_rate": 0.005,  # [VERIFY] per-asset HL maintenance-margin tier (Tier-1 ~0.5%)
    # SPEC-009 S10/S13 portfolio + sector heat (Story 07). Symbol -> sector label;
    # unmapped symbols fall into PortfolioHeatEngine.DEFAULT_SECTOR ("other").
    # Portfolio/sector R caps (max_portfolio_heat_R / max_sector_heat_R) live in
    # GlobalConfig.risk; the heat gates COMPUTE+CARRY this wave (enforcement is Story 06).
    "sector_assignments": {"BTC": "large_cap", "ETH": "large_cap"},
    # SPEC-009 S8/S9 executor lifecycle + failure-safe (Story 06).
    "stop_verify_timeout_sec": 5.0,   # seconds after fill to confirm the stop is live
    "breakeven_at_r": 1.0,            # move stop to breakeven when MFE reaches this R
    "max_consecutive_stop_hits": 5,   # anomalous stop-hit kill-switch threshold
    "stop_hit_window_sec": 300,       # sliding window for the stop-hit counter
    # M0.3 restart survival: rebuild the position book (incl. tranche ladder +
    # ratchet state) from hl:executor:positions on startup. Paper positions are
    # virtual — the published payload IS the position. Off = orphan open paper
    # positions on restart (pre-M0.3 behavior).
    "rehydrate_positions": True,
    # Anti-churn whipsaw guards (mean-reversion churn fix). Same-side re-fires are
    # ALWAYS suppressed (no knob). min_hold_sec blocks an opposite-side reversal
    # while a position is younger than the window. entry_cooldown_sec (0 = off)
    # blocks any re-entry for a symbol after its last exit. Neither gates protective
    # stop/target/flatten exits.
    "min_hold_sec": 30,
    "entry_cooldown_sec": 0,
    # Post-stop same-side cooldown (2026-07-02 -$300 drawdown fix): after a
    # GENUINE stop-out (rung-0 stop_hit), block the same symbol+side re-entry
    # for this window. Live observed 12-32s re-short-into-strength churn; 7-day
    # replay showed blocked re-entries net-negative at every window 5-60 min
    # (15 min: kept-R +3.34 -> +11.41). Profit-protective ratchet/breakeven/
    # runner-trail exits never arm it. 0 = off.
    "stop_cooldown_sec": 900,
    # Phase 3 Slice C manual intents: stop edits are tighten-only by default. A
    # widen needs this knob AND a non-halted system AND a passing daily-loss gate.
    "manual_stop_widen_allowed": False,
    # DoopieCash structural no-trade-zone veto (snag #50). Reads range_pct from the
    # OnlineFeatureEngine structural range (North Star M1), replacing the interim
    # Bollinger %B proxy. range_pct = (price − range_low) / (range_high − range_low);
    # None during warmup (< range_min_bars closed 1m bars) → fail-open.
    #
    # Three bands (all checked in order):
    #   1. Mid-range (side-agnostic, DoopieCash Level 3): veto when
    #      no_trade_zone_mid_low <= range_pct <= no_trade_zone_mid_high.
    #      Default [0.40, 0.60] = the middle 20% of the structural range.
    #      "beter geen trade dan een slechte trade" (Level 3 = no-trade zone).
    #   2. Long extended: veto a LONG when range_pct >= no_trade_zone_long_max.
    #      Default 0.70 = top 30% of the range ("chasing the top").
    #   3. Short extended: veto a SHORT when range_pct <= no_trade_zone_short_min.
    #      Default 0.30 = bottom 30% of the range ("chasing the bottom").
    #
    # Set mid_low > mid_high to effectively disable the mid-range gate alone.
    # Set enabled=False to disable all bands. Fail-open on missing range_pct.
    # See src/risk/hl_no_trade_zone.py.
    "no_trade_zone_enabled": True,
    "no_trade_zone_mid_low": 0.40,
    "no_trade_zone_mid_high": 0.60,
    "no_trade_zone_long_max": 0.70,
    "no_trade_zone_short_min": 0.30,
    # VOLATILE-regime gate (fill-analysis driven — see brief fix-hl-volatile-regime-veto).
    # veto   (default): hard-reject entries while regime == VOLATILE. Fill analysis of 27
    #         trades shows VOLATILE is the net loser (−0.86R, 7 trades) even at SPEC-009's
    #         half-size; the relative-vol spike misses the absolute ATR lockout.
    # reduce: allow entry but multiply size by volatile_size_mult (default 0.5) on top of
    #         SPEC-009's wider stop. Conservative choice if N=27 sample proves noisy.
    # off:    disabled. Fail-open: missing or stale regime key → gate does not fire.
    # Caveat: one −0.59R trade ≈ 70% of the VOLATILE bucket — confirm as trades accrue.
    "volatile_regime_mode": "veto",
    # Shadow A/B exit experiment (hl-shadow-exit-ab-test.md). Default on — the
    # experiment is passive bookkeeping only; it never places orders or affects
    # live PnL.  Disable to opt out of the experiment entirely.
    "shadow_exits_enabled": True,
    # The control arm's time stop, deliberately DECOUPLED from the live one. Live
    # disabled its time stop on 2026-07-30 (config/defaults.yaml); if the shadow
    # inherited that, both arms would run clockless and the experiment would have
    # no control to measure the removal against. 3600 pins the pre-2026-07-30
    # behaviour. Set 0 to run the shadow clockless too.
    "shadow_time_stop_sec": 3600.0,
    # Maker execution spike (fix-hl-maker-execution-spike.md). Post-only maker
    # entry path behind a config flag. Default TAKER_IOC preserves existing behavior.
    # Set order_intent="MAKER_POST_ONLY" to A/B test. Measurement: maker_fills_total
    # and maker_misses_total metrics tell fill rate. Do NOT flip default in this spike.
    "order_intent": "TAKER_IOC",
    "maker_fill_max_wait_sec": 30.0,
    "maker_fee_entry_bps": 1.5,
    "maker_fee_exit_bps": 1.5,
    # Edge-vs-cost entry gate (fix-hl-edge-vs-cost-gate.md; recalibrated by the
    # 2026-06-15 HL trade analysis §4/REC 1). Rejects signals whose planned TP1
    # distance does not clear round-trip cost by min_ratio.
    # Gate rule: tp1_bps < min_ratio × round_trip_bps → veto "edge_below_cost".
    #   - expected move is measured to **TP1** (first realized target), not the
    #     size-weighted ladder mean — most exits land at/below TP1, so the mean
    #     flattered sub-edge trades past the floor (see hl_edge_vs_cost.py).
    #   - round_trip_bps = 12.0 reflects TRUE round-trip cost (≈5 bps taker fee +
    #     ≈5-15 bps slippage), aligning with target_planner's 15-20 bps cost model
    #     (was 5.0 = fees-only). Floor = 2.0 × 12.0 = 24 bps on TP1.
    # Measured what-if over the 87 live trades of 2026-06-15: a stricter floor cut
    # the day's −$1.46 to −$0.42…−$0.72 by removing fee-bleed entries. It does NOT
    # by itself create edge (pair with the dynamic-confidence entry filter, REC 3).
    # Tune via scripts/replay_edge_gate.py; lower round_trip_bps for more frequency.
    # Fail-open on missing target_plan.
    "edge_vs_cost_enabled": True,
    "edge_vs_cost_min_ratio": 2.0,
    "edge_vs_cost_round_trip_bps": 12.0,
    # Runner-only Chandelier trail (2026-06-15 HL trade analysis REC 2). Once a
    # ratchet ladder's priced rungs are all filled, trail the surviving runner off
    # its favorable extreme (same k_trail as the legacy trail) each cycle instead of
    # riding the last ratcheted rung to the 1-hour time_stop. Priced-rung ratchet
    # behavior is unchanged; this only acts on the runner, AFTER the ladder is done —
    # it banks high-MFE spikes without choking the fat tail (a whole-position trail
    # would: shadow_trail killed the +9.48R banger to +0.94R). Runner-trail exits are
    # journaled exit_reason="runner_trail_stop". Off → legacy ride-to-time_stop.
    "runner_trail_enabled": True,
    # ── A1 HTF stop floor (Phase A1 — interval-aware stop params for live HTF) ─────
    # Widens min_atr_pct for each HTF interval so the stop floor is calibrated to
    # that bar's noise band, not the 1m 10-bps floor (which is absurdly tight on a
    # 4h bar whose range is typically >100 bps). k_atr is NOT overridden — k × ATR
    # already scales with interval because the snapshot's ATR is the bar's ATR.
    # SOLE owner of this table since HL PR-25 slice 3 (P5) — the backtest harness
    # resolves it from here via config.hl_runtime_defaults. It previously kept a
    # hand-copied "keep in sync" mirror that had already drifted to a 1h/1d subset,
    # so a 4h research run silently fell back to the 1m 10 bps floor.
    # Live 1m path: no bar_interval stamp → no overlay → byte-identical to pre-A1.
    "stop_params_by_interval": {
        "15m": {"min_atr_pct": 0.0020},   # 20 bps floor — 15m noise band
        "1h":  {"min_atr_pct": 0.0050},   # 50 bps floor — hourly noise band
        "4h":  {"min_atr_pct": 0.0100},   # 100 bps floor — 4h noise band
        "1d":  {"min_atr_pct": 0.0100},   # 100 bps floor — daily noise band (A3 GO candidates run here)
    },
    # ── A3 Per-interval strategy params (Phase A3 — live HTF deploy of GO candidates) ──
    # SOLE owner (HL PR-25 slice 3, P5): both the live TA config and the backtest
    # harness read this table through config.hl_runtime_defaults. No second copy.
    # GO candidates at 1d: hl_range_reversion (Sharpe 2.78 BTC / 2.40 ETH OOS) and
    # hl_v_reversal (Sharpe 1.87 BTC / 1.73 ETH OOS). NO-GO (hl_onderbreking) and
    # PRUNE (hl_abrupte_ontsnapping) stay at bar_interval="1m" — no rows for them here.
    #
    # hl_range_reversion at 1d: no param overrides beyond the stop floor above;
    #   the A2-validated defaults (long_max=0.20, short_min=0.80, imbalance_min=0.10,
    #   stop_buffer_bps=10.0) work at daily granularity. The stop hint geometry fix
    #   (A2) means the interval-aware ATR plan governs (100 bps floor > 10 bps buffer).
    # hl_v_reversal at 1d: bar sampling window updated to 1d (86_400_000ms default);
    #   confirmed via run_hl.py's v_reversal_bar_interval_ms knob.
    # hl_abrupte_ontsnapping at 1d: NOT a GO — but the backtest-tested rel_volume_min
    #   override is kept here for research consistency (mirrors backtest preset).
    "timeframe_params": {
        "1d": {
            "hl_abrupte_ontsnapping": {"rel_volume_min": 1.8},
        },
    },
    # ── M3 Deterministic allocator (North Star M3) ──────────────────────────────
    # allocator_enabled: False = floor-only rollout (all setups active, weight=1.0,
    #     family resolved from allocator_family_overrides or DEFAULT_FAMILIES).
    #     Set True to let HLAllocatorAgent publish allocation snapshots every
    #     allocator_interval_sec and have HLRiskAgent cache + consume them.
    # Enabled 2026-06-15 (paper): allocator now governs the 4 live setups by regime.
    "allocator_enabled": True,
    # allocator_interval_sec: how often the slow-loop allocator re-reads the
    #     journal and re-computes the per-setup WEIGHT TILT (expectancy moves
    #     slowly). Off the critical path (~300s default).
    "allocator_interval_sec": 300.0,
    # allocator_regime_poll_sec: how often the allocator polls each symbol's
    #     hl:regime:current:{sym} key and RE-EVALUATES THE ACTIVE-SET (the veto
    #     Risk enforces). WI-2 decouples this fast cadence from the slow weight
    #     tilt: a regime flip published by the 60s classifier reaches the Risk
    #     active-set veto within one poll (<=60s) instead of riding the 300s
    #     tilt loop. Active-set republish only fires when a symbol's regime LABEL
    #     changes (cheap: read + compute + one write).
    "allocator_regime_poll_sec": 60.0,
    # allocator_min_weight_share_of_equal: how far below an EQUAL SHARE a setup's
    #     normalized weight may fall before the allocator benches it instead of
    #     starving it. A fraction, not an absolute weight: with n candidates the
    #     effective floor is this × (1/n), so it scales with roster size. Default
    #     0.25 = "a setup is dropped once it is down to a quarter of its fair share".
    #     Consumed by m3-1/m3-2.
    #
    #     Renamed from allocator_min_weight_floor (2026-08-01), which held the same
    #     0.25 but compared it against the absolute normalized weight. That could
    #     only be correct at one roster size: it equalled a fair share exactly at
    #     n=4 (any down-tilt benched a setup rather than reducing it, defeating the
    #     expectancy tilt) and exceeded it at n>=5 (every candidate failed the floor
    #     and the empty-survivors fallback silently collapsed the book to ONE setup).
    #     The old name is deliberately not accepted as an alias — same value, different
    #     meaning, so a silent carry-over would be worse than a KeyError.
    "allocator_min_weight_share_of_equal": 0.25,
    # allocator_max_concurrent_strategies: maximum number of setups the allocator
    #     may mark active simultaneously, applied as a top-N-by-weight trim AFTER
    #     the starvation filter above. Consumed by m3-1 (active-set trim) + m3-2
    #     (concurrency floor). Reduce to force selection.
    #
    #     Slack at today's roster: allocator_regime_rules is 1-wide for TRENDING and
    #     RANGE and 2-wide for unknown, so the trim never binds. It becomes load-
    #     bearing when the 15m/1h book lands (Notion C4), which also raises this to 5.
    #     No longer coupled to the weight knob — that coupling (4 × 0.25 = 1.0) was
    #     the arithmetic that broke at n=5.
    "allocator_max_concurrent_strategies": 4,
    # allocator_max_family_heat_R: maximum total open R allowed for a single
    #     strategy family (e.g. "momentum"). Default 2.0 R. Consumed by m3-2.
    #     trend_continuation + breakout share "momentum" — two concurrent LONG
    #     setups count together against this cap.
    "allocator_max_family_heat_R": 2.0,
    # allocator_family_overrides: override DEFAULT_FAMILIES for specific setup IDs.
    #     Example: {"hl_breakout": "trend"} reclassifies breakout out of momentum.
    #     Empty = use DEFAULT_FAMILIES as-is. Consumed by resolve_families().
    "allocator_family_overrides": {},
    # allocator_regime_rules: deterministic floor table consumed by m3-1.
    #     Maps regime label → list of setup_ids that are active in that regime.
    #     Per-strategy regime validity comes from each plugin's StrategyMeta.valid_regimes:
    #     trend_continuation+breakout = TRENDING; mean_reversion = RANGE; v_reversal
    #     (APA snap-back) = TRENDING+VOLATILE.
    #     "VOLATILE": [] DELIBERATELY stays empty even though v_reversal declares VOLATILE
    #     valid: the standing volatile_regime_mode="veto" hard-rejects ALL entries in
    #     VOLATILE at the risk agent BEFORE this active-set gate is consulted, so listing
    #     v_reversal here would be dead config (active per allocator, vetoed per risk).
    #     COUPLING: when volatile_regime_mode is relaxed to "reduce"/"off" to let
    #     V-Reversal play volatile reversals, set "VOLATILE": ["hl_v_reversal"] in the
    #     SAME change to keep the two gates coherent.
    #     "unknown" is the cold-start / missing-key fallback — all four live setups
    #     are permitted so the bot keeps running.
    # ── Phase P — Prune live book (2026-06-23) ────────────────────────────────
    # hl_abrupte_ontsnapping PRUNED: net-negative after 12 bps at every interval
    #   (1m/15m/1h/1d). 1d N=1 (+$5); 1h BTC +$60/ETH +$25 marginal.
    # hl_onderbreking PRUNED: NO-GO A2 — 1d fails OOS (ETH −$61) + both 2022 proxies
    #   net-negative. 1h provisional (bull-window-only, no bear reachable).
    # Both retained in code (re-enable = add to strategies_enabled + regime_rules).
    # ──────────────────────────────────────────────────────────────────────────
    "allocator_regime_rules": {
        # hl_abrupte_ontsnapping PRUNED 2026-06-23; hl_onderbreking PRUNED 2026-06-23.
        # hl_trend_continuation PAUSED 2026-06-20.
        # hl_ewmac ADDED 2026-06-23 (B1 GO @ 1d, family "trend" — the systematic
        # bidirectional trend sleeve; supplies the short leg the structural book lacks).
        # ── WI-5 — hl_breakout DORMANT (2026-06-29) ──────────────────────────────
        # hl_breakout REMOVED from TRENDING (and "unknown"). NOT a fire-rate problem:
        # measured on 8000 BTC+ETH 5m bars (Binance, ~27d, 2026-06) its ATR-compression
        # gate (atr_5m/mean20 < 0.90) passes ~24-27% of ALL bars, and ~18-20% of
        # TRENDING bars (full strategy ~9-10% once the l2_imbalance direction gate is
        # applied) — it fires plenty. The defect is REGIME MISMATCH + NO NET EDGE: the
        # compression gate is a low-vol COIL detector that fires MORE in RANGING (~30%)
        # than in the TRENDING regime it is allocator-permitted in (~18-20%), and the
        # setup has never cleared the harness net of the ~12 bps fee floor. It is a 5m
        # setup (vs the validated HTF 1d book) — loosening compression_ratio to 0.95/1.0
        # would only RAISE the count of sub-fee-floor 5m trades, which the keystone
        # forbids. Keeping it allocator-active diluted the validated v_reversal+ewmac
        # TRENDING book with un-vetted signals. Code retained (src/strategy/breakout.py)
        # + still in run_hl strategies_enabled; re-enable ONLY on a recorded harness GO
        # by re-adding "hl_breakout" here.
        # ── hl_v_reversal PARKED (2026-07-16) ─────────────────────────────────────
        # Removed from TRENDING (and "unknown") in the SAME change that removed it from
        # run_hl strategies_enabled: dead at 1h under both target rules, 4h KEEP-3R
        # pocket adjudicated bull-window mirage, FAILED the 07-08 daily gate read.
        # Leaving it here after the TA park was the WI-5 trap inverted — the first
        # post-deploy heartbeat showed 46% of TRENDING weight parked on a strategy
        # that can never signal, starving the live sleeves. Code retained
        # (v_reversal.py); re-enable ONLY on a new pre-registered gate read by
        # re-adding it here + strategies_enabled. See DOC-004 [2026-07-16].
        "TRENDING": ["hl_ewmac"],
        # hl_range_reversion is a range-extreme fade — the validated RANGE fade. It now
        # serves RANGE alone: hl_mean_reversion was SUSPENDED 2026-07-14 (B3 — live PF 0.59,
        # net −$1,419, no 1d path; code retained for a meta-label SKIP re-entry).
        "RANGE":    ["hl_range_reversion"],
        # VOLATILE stays [] on purpose: volatile_regime_mode="veto" hard-rejects ALL entries
        # in VOLATILE at the risk agent BEFORE this allocator gate is consulted.
        "VOLATILE": [],
        # hl_abrupte_ontsnapping / hl_onderbreking removed (PRUNED 2026-06-23);
        # hl_breakout removed (DORMANT 2026-06-29, WI-5 — see TRENDING note above);
        # hl_mean_reversion removed (SUSPENDED 2026-07-14, B3 — the active bleeder);
        # hl_v_reversal removed (PARKED 2026-07-16 — see TRENDING note above).
        "unknown":  ["hl_range_reversion", "hl_ewmac"],  # hl_trend_continuation PAUSED 2026-06-20
    },
}
