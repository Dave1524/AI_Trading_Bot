"""Default HL strategy-config dict — the TA agent's knob surface.

Extracted verbatim from ``scripts/run_hl.py::_DEFAULT_STRATEGY_CONFIG`` (HL PR-25
slice 3, P5).  It lived in a script, so library code — notably the backtest config
adapter — could not read it without importing an entry point, and the harness
instead fell through to each strategy class's own ``config.get(...)`` fallbacks.
That is train-serve skew by construction: the values live and research use are
only equal for as long as nobody tunes one of them.

Sibling of ``risk/hl_default_risk_config.py`` and ``strategy/hl_default_regime_config.py``;
composed into one resolved dict by ``config/hl_runtime_defaults.py``.  ``run_hl.py``
imports this module — never the reverse.
"""

from __future__ import annotations

from typing import Any

from exits.default_management_profiles import DEFAULT_MANAGEMENT_PROFILES

DEFAULT_HL_STRATEGY_CONFIG: dict[str, Any] = {
    # M1: enabled strategies list — registry-driven; append a setup_id here to add
    # a strategy without any kernel change. Matches the registered @register setup_ids.
    "strategies_enabled": [
        # ── ARCHIVED — 1m book RETIRED 2026-07-31 (C1, Net-Edge Reset) ────────────
        # hl_trend_continuation (PAUSED 2026-06-20, net-negative bleeder) and
        # hl_mean_reversion (SUSPENDED 2026-07-14 — B3, the active bleeder: live PF
        # 0.59, net −$1,419, $1,269 fees on −$151 gross; no 1d path, own
        # vol_cap_bps=100 vetoes all daily bars) are RETIRED, not merely paused: a
        # 1-minute clock's honest ~12 bps round-trip cost is ~0.6R of the risk unit
        # — arithmetic, not tuning, per the C1 root-cause map. This is now
        # structural, pinned by tests/unit/test_hl_fee_floor_guard.py (parametrized
        # over the whole roster, derived from this dict + allocator_regime_rules at
        # collection time — a re-entry attempt now also has to clear
        # fee_floor_stop_mult in hl_default_risk_config.py, not just this list).
        # Code retained (trend.py / mean_reversion.py) — RESEARCH-001's meta-label
        # SKIP re-entry and the historical harness replay still reference it.
        # ──────────────────────────────────────────────────────────────────────────
        # hl_abrupte_ontsnapping PRUNED 2026-06-23 (Phase P — net-neg at every interval).
        # hl_onderbreking PRUNED 2026-06-23 (Phase P — NO-GO A2: fails OOS + bear at 1d).
        # hl_breakout REMOVED 2026-07-14 (B8a — dead config: allocator-inactive everywhere
        #   since WI-5 2026-06-29, so it only spent TA compute on always-vetoed signals).
        # Re-add a setup_id here + in allocator_regime_rules to restore it.
        "hl_range_reversion",
        # hl_v_reversal PARKED 2026-07-16 (target-geometry + 1h screens: dead at 1h under
        #   both target rules — PF ≤ 1.1, control net-negative on BTC; the 4h KEEP-3R pocket
        #   adjudicated as bull-window runner mirage (PF 4.2 @ N=13 → ~1.0 @ N=71–111); already
        #   FAILED the 07-08 daily gate read. Plugin retained (v_reversal.py); re-entry requires
        #   a new pre-registered read. See DOC-004 [2026-07-16].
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
    # HL-PR-06: strategy regime self-gates (is_trend/is_range) read the 15m ADX too, so
    # the strategy gates stay coherent with the classifier/allocator (no two-clock split).
    "regime_adx_key": "adx_15m",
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
    # Volume-profile structural confluence (APA plugins) — the DoopieCash "structural
    # level / clean void" confirmation each APA plugin documents as its missing piece.
    # Each gates its invalidation level against a volume node published by
    # features/volume_profile.py: v_reversal → LVN "void"; abrupte_ontsnapping and
    # onderbreking → HVN shelf. ALL FLAG-OFF by default = byte-identical to today.
    # These plugins are dormant (net-negative gate reads: abrupte/onderbreking PRUNED
    # 2026-06-23, v_reversal PARKED 2026-07-16) — flip a flag to A/B on the backtest
    # harness whether the confluence filter (removing entries with no structural
    # backing) flips them net-positive before any re-enable. Fail-open when the node
    # is absent (the LVN "void" is None on most profiles — Snag #65). Band is
    # ATR-scaled (max(floor, k × atr_pct)) so it widens correctly at 1d. See
    # strategy/vp_confluence.py.
    "v_reversal_vp_confluence": False,
    "abrupte_vp_confluence": False,
    "onderbreking_vp_confluence": False,
    "vp_confluence_band_floor_bps": 20.0,
    "vp_confluence_band_k": 0.25,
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
    # Derived from the single canonical source (src/exits/default_management_profiles.py),
    # shared with the backtest harness so live and research can't drift apart — see
    # that module's docstring for the DoopieCash mapping rationale.
    "management_profiles": DEFAULT_MANAGEMENT_PROFILES,
}
