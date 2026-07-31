"""Research config = the live runtime defaults + typed, named assumption overlays.

The research half of P5 (HL PR-25 slice 3).  ``config/hl_runtime_defaults.py`` owns
what live resolves; this module owns the *only* sanctioned way research may deviate
from it, and records each deviation for the run manifest.

**Why an overlay registry rather than a preset dict.**  The pre-slice-3 preset
hand-restated a subset of the live values, which is how three divergences opened
without anyone choosing them:

- ``risk_per_trade_pct`` 0.005 vs live 0.01 — every research trade sized at half
  live's risk.  Net R is invariant under this (R normalises by stop distance),
  which is why it survived; ``net_pnl_usd`` and the promotion gate's Monte-Carlo
  ruin input are not invariant.
- no ``regime_adx_key`` / ``regime_atr_key`` — ``RegimeClassifier`` fell back to
  ``adx_1m``/``atr_1m``, so research classified regime on the 1m clock while live
  reads the 15m one (HL-PR-06/07).  Regime picks k_atr, so every stop moved.
- ``stop_params_by_interval`` copied as a 1h/1d subset of live's 15m/1h/4h/1d
  table — a 4h research run silently fell back to the 1m 10 bps floor.

A deviation now has to be authored as a ``ResearchOverlay`` with a reason, or it
cannot happen at all: anything not overlaid resolves from the live builder.

**Research-frame keys** (``bar_interval``, ``taker_fee_bps``, ``slippage_bps``,
``chandelier_period``, ``time_stop_bars``, ``exit_style``,
``require_microstructure_gates``) have no live counterpart — live has no notion of
replaying an interval or of a simulated fill's realised cost.  They are the sim's
own frame, not a divergence, and are documented in ``_research_frame``.  Two of
them are DERIVED from live rather than declared (``taker_fee_bps`` from
``taker_fee_entry_bps``; ``time_stop_bars`` via ``exits.time_stop`` — Snag #67),
so the frame cannot drift from what live enforces.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from config.hl_runtime_defaults import build_hl_runtime_defaults, material_runtime_keys
from config.schema import GlobalConfig
from exits.target_planner import HONEST_SLIPPAGE_BPS_PER_LEG
from exits.time_stop import resolve_time_stop_bars

# Realised per-leg cost charged on simulated fills. 2.5 fee + 3.5 slippage = the
# ~12 bps honest round trip CLAUDE.md names as the HL fee floor. The fee side is
# NOT restated — it resolves from live's taker_fee_entry_bps (see _research_frame);
# the slip side is the shared one owner in exits.target_planner, so the paper
# executor and this harness cannot price a fill's slippage differently.
_HONEST_SLIPPAGE_BPS_PER_LEG = HONEST_SLIPPAGE_BPS_PER_LEG
_DEFAULT_CHANDELIER_PERIOD = 3
# Every OHLC source stamps synthetic uniform timestamps 60_000 ms apart — one base
# Timeframe.M1 candle per source bar regardless of --interval (yahoo_source /
# hl_source). A strategy that samples one close per bar window buckets on
# ``updated_ts_ms // *_bar_interval_ms``, so its knob must equal that spacing or it
# under-samples: hl_ewmac's live 86_400_000 (1d) default over a 1m-spaced stream is
# a 1440x under-sample, and its 256-bar warmup was never reached (0 trades).
_SYNTHETIC_BAR_INTERVAL_MS = 60_000
_BAR_INTERVAL_MS_KNOBS = (
    "ewmac_bar_interval_ms",
    "carry_bar_interval_ms",
    "v_reversal_bar_interval_ms",
)


#: Reserved config key carrying the applied overlay records (name + reason + values).
#: Underscore-prefixed so it cannot collide with a live knob; inert to every consumer,
#: which reads specific keys via ``config.get``.
RESEARCH_OVERLAYS_CONFIG_KEY = "_research_overlays"


class UnknownOverlayError(ValueError):
    """Raised for an overlay name absent from ``RESEARCH_OVERLAYS``.

    Fail-closed: an unrecognised assumption must stop the run rather than resolve
    to "no deviation", which would record a manifest claiming parity the run did
    not have.
    """


@dataclass(frozen=True)
class ResearchOverlay:
    """One named, reasoned deviation from the live runtime defaults.

    ``reason`` is not decoration — it is persisted with the run, and it is what a
    later reader uses to judge whether a result transfers to live.
    """

    name: str
    reason: str
    values: Mapping[str, Any]

    def as_manifest_entry(self) -> dict[str, Any]:
        return {"name": self.name, "reason": self.reason, "values": dict(self.values)}


@dataclass(frozen=True)
class ResolvedResearchConfig:
    """The resolved research config plus the overlays that shaped it."""

    values: dict[str, Any]
    applied_overlays: tuple[ResearchOverlay, ...]

    def manifest_overlays(self) -> list[dict[str, Any]]:
        """Overlay records for ``BacktestRunManifest`` — what this run assumed."""
        return [overlay.as_manifest_entry() for overlay in self.applied_overlays]


RESEARCH_OVERLAYS: dict[str, ResearchOverlay] = {
    "ohlc_no_orderbook": ResearchOverlay(
        name="ohlc_no_orderbook",
        reason=(
            "OHLC sources (yahoo, hl candles) carry no order book, so l2_imbalance "
            "is absent and the live entry-confirmation gate cannot be evaluated. "
            "Running it would veto every signal; skipping it means research fires "
            "trades live's microstructure gate might have refused."
        ),
        values={"require_microstructure_gates": False},
    ),
    # There is deliberately NO "archive_recorded_l2" overlay. The archive replays a
    # RECORDED L2 book and OI stream, so its entry confirmation runs exactly as live
    # — that is parity, not a deviation, and the base already resolves the gate ON.
    # An overlay asserting require_microstructure_gates=True would override nothing
    # while recording an assumption the run never made; the deadness test rejects it.
    # That the archive HAS a real book is provenance (source_provenance), not config.
    "synthetic_bar_spacing": ResearchOverlay(
        name="synthetic_bar_spacing",
        reason=(
            "OHLC sources stamp uniform 60_000 ms timestamps regardless of the "
            "replayed interval, so each per-strategy bar-sampling window is pinned "
            "to that spacing — one source bar must advance a strategy's close "
            "sampler by exactly one bar. Live's real-time knobs (1d = 86_400_000) "
            "would under-sample by 1440x and never reach warmup."
        ),
        values={knob: _SYNTHETIC_BAR_INTERVAL_MS for knob in _BAR_INTERVAL_MS_KNOBS},
    ),
    "synthetic_regime_clock": ResearchOverlay(
        name="synthetic_regime_clock",
        reason=(
            "Live classifies regime off adx_15m/atr_15m (HL-PR-06/07). On an OHLC "
            "source that key does not mean 15 minutes: timestamps are synthetic and "
            "uniform, so the feature engine's 15m aggregate spans 15 SOURCE bars — 15 "
            "calendar days on a 1d replay. Reading it needs ~30 such bars to warm, "
            "leaving ~450 bars of a ~730-bar daily run in 'unknown' regime and firing "
            "nothing. The base clock (one aggregate per source bar) is the faithful "
            "analogue of live's HTF read. NOT applied to the archive preset, whose "
            "recorded 1m candles carry real timestamps and real 15m structure."
        ),
        values={"regime_adx_key": "adx_1m", "regime_atr_key": "atr_1m"},
    ),
    "optional_vetoes_off": ResearchOverlay(
        name="optional_vetoes_off",
        reason=(
            "The three optional entry vetoes (edge-vs-cost, no-trade-zone, "
            "VOLATILE) are held OFF so a run measures the strategy's own edge and "
            "any ON/OFF divergence is attributable to one gate at a time. A result "
            "produced under this overlay is NOT an as-deployed result."
        ),
        values={
            "edge_vs_cost_enabled": False,
            "no_trade_zone_enabled": False,
            "volatile_regime_mode": "off",
        },
    ),
    "zero_slippage_backcompat": ResearchOverlay(
        name="zero_slippage_backcompat",
        reason=(
            "Charges fees but no slippage, preserving comparability with pre-2026-07 "
            "Track-B runs. UNDERSTATES cost: it prices a round trip at ~5 bps against "
            "the ~12 bps floor CLAUDE.md names, so a result under this overlay cannot "
            "clear the promotion gate's net-of-12-bps requirement on its own."
        ),
        values={"slippage_bps": 0.0},
    ),
}


def _research_frame(bar_interval: str, live: Mapping[str, Any]) -> dict[str, Any]:
    """Sim-only knobs with no live counterpart — the replay's own frame.

    ``taker_fee_bps`` is derived from live's ``taker_fee_entry_bps`` rather than
    restated, so the fee model cannot drift; the remaining keys describe replaying
    recorded bars, which live does not do.
    """
    return {
        "bar_interval": str(bar_interval),
        "taker_fee_bps": float(live["taker_fee_entry_bps"]),
        "slippage_bps": _HONEST_SLIPPAGE_BPS_PER_LEG,
        "chandelier_period": _DEFAULT_CHANDELIER_PERIOD,
        # DERIVED from live, never declared (Snag #67): the harness runs whatever
        # horizon live enforces, expressed in bars of the strategy's clock.
        "time_stop_bars": resolve_time_stop_bars(live, context="live runtime config"),
        "exit_style": "ratchet",  # matches live stop management; "frozen" is the A/B
        "require_microstructure_gates": True,
    }


def research_frame_keys() -> frozenset[str]:
    """Keys the sim frame introduces — no live counterpart, so no parity claim."""
    return frozenset(
        _research_frame("1d", {"taker_fee_entry_bps": 0.0})
    ) | {RESEARCH_OVERLAYS_CONFIG_KEY}


SAME_AS_LIVE = "SAME_AS_LIVE"

#: How research treats every material live key: ``SAME_AS_LIVE``, or the name of the
#: overlay that overrides it.
#:
#: HAND-MAINTAINED ON PURPOSE. Deriving this from ``material_runtime_keys()`` — as the
#: first draft did — makes the completeness check ``material - dispositioned``, which
#: is empty by construction and passes for every possible input. A mutation adding a
#: new live key sailed straight through it. Only a literal a human edits can force the
#: ruling this contract exists to force: adding a material live key breaks
#: ``test_backtest_config_parity`` until someone decides, in this file, whether the
#: harness honours it, overrides it through a named overlay, or cannot honour it at
#: all (``_PROCESS_ONLY_KEYS`` in ``config.hl_runtime_defaults``).
RESEARCH_KEY_DISPOSITIONS: dict[str, str] = {
    "abrupte_vp_confluence": SAME_AS_LIVE,
    "adx_range_max": SAME_AS_LIVE,
    "adx_trend_min": SAME_AS_LIVE,
    "atr_window": SAME_AS_LIVE,
    "breakeven_at_r": SAME_AS_LIVE,
    "carry_bar_interval_ms": "synthetic_bar_spacing",
    "carry_hold_bars": SAME_AS_LIVE,
    "carry_round_trip_bps": SAME_AS_LIVE,
    "carry_stop_atr_mult": SAME_AS_LIVE,
    "compression_ratio": SAME_AS_LIVE,
    "confidence": SAME_AS_LIVE,
    "confidence_ceiling": SAME_AS_LIVE,
    "confidence_dynamic": SAME_AS_LIVE,
    "confidence_floor": SAME_AS_LIVE,
    "daily_loss_cap_pct": SAME_AS_LIVE,
    "default_size": SAME_AS_LIVE,
    "edge_vs_cost_enabled": "optional_vetoes_off",
    "edge_vs_cost_min_ratio": SAME_AS_LIVE,
    "edge_vs_cost_round_trip_bps": SAME_AS_LIVE,
    "entry_cooldown_sec": SAME_AS_LIVE,
    "ewmac_bar_interval_ms": "synthetic_bar_spacing",
    "ewmac_fast_span": SAME_AS_LIVE,
    "ewmac_forecast_threshold": SAME_AS_LIVE,
    "ewmac_slow_span": SAME_AS_LIVE,
    "ewmac_stop_atr_mult": SAME_AS_LIVE,
    "funding_r_threshold": SAME_AS_LIVE,
    "imbalance_min": SAME_AS_LIVE,
    "imbalance_threshold": SAME_AS_LIVE,
    "k_atr": SAME_AS_LIVE,
    "level_buffer_bps": SAME_AS_LIVE,
    "liq_buffer_mult": SAME_AS_LIVE,
    "lookback_bars": SAME_AS_LIVE,
    "maintenance_margin_rate": SAME_AS_LIVE,
    "maker_fee_entry_bps": SAME_AS_LIVE,
    "maker_fee_exit_bps": SAME_AS_LIVE,
    "maker_fill_max_wait_sec": SAME_AS_LIVE,
    "management_profiles": SAME_AS_LIVE,
    "max_leverage": SAME_AS_LIVE,
    "max_position_pct": SAME_AS_LIVE,
    "max_total_exposure_pct": SAME_AS_LIVE,
    "min_hold_sec": SAME_AS_LIVE,
    "min_stop_cost_mult": SAME_AS_LIVE,
    "no_trade_zone_enabled": "optional_vetoes_off",
    "no_trade_zone_long_max": SAME_AS_LIVE,
    "no_trade_zone_mid_high": SAME_AS_LIVE,
    "no_trade_zone_mid_low": SAME_AS_LIVE,
    "no_trade_zone_short_min": SAME_AS_LIVE,
    "onderbreking_impulse_candles": SAME_AS_LIVE,
    "onderbreking_interrupt_candles": SAME_AS_LIVE,
    "onderbreking_vp_confluence": SAME_AS_LIVE,
    "order_intent": SAME_AS_LIVE,
    "range_reversion_imbalance_min": SAME_AS_LIVE,
    "range_reversion_long_max": SAME_AS_LIVE,
    "range_reversion_short_min": SAME_AS_LIVE,
    "range_reversion_stop_buffer_bps": SAME_AS_LIVE,
    "regime_adx_key": "synthetic_regime_clock",
    "regime_atr_key": "synthetic_regime_clock",
    "regime_atr_min_samples": SAME_AS_LIVE,
    "regime_atr_window": SAME_AS_LIVE,
    "regime_volatile_exit_bars": SAME_AS_LIVE,
    "rel_volume_min": SAME_AS_LIVE,
    "retest_band_bps": SAME_AS_LIVE,
    "risk_pct": SAME_AS_LIVE,
    "risk_per_trade_pct": SAME_AS_LIVE,
    "runner_trail_enabled": SAME_AS_LIVE,
    "session_drawdown_pause_pct": SAME_AS_LIVE,
    "spread_bps_lockout": SAME_AS_LIVE,
    "spread_cap_bps": SAME_AS_LIVE,
    "stop_cooldown_sec": SAME_AS_LIVE,
    "stop_params_by_interval": SAME_AS_LIVE,
    "taker_fee_entry_bps": SAME_AS_LIVE,
    "taker_fee_exit_bps": SAME_AS_LIVE,
    "timeframe_params": SAME_AS_LIVE,
    "v_reversal_bar_interval_ms": "synthetic_bar_spacing",
    "v_reversal_confidence_ceiling": SAME_AS_LIVE,
    "v_reversal_confidence_floor": SAME_AS_LIVE,
    "v_reversal_descent_candles": SAME_AS_LIVE,
    "v_reversal_impulse_candles": SAME_AS_LIVE,
    "v_reversal_stop_buffer_bps": SAME_AS_LIVE,
    "v_reversal_vp_confluence": SAME_AS_LIVE,
    "vol_atr_percentile": SAME_AS_LIVE,
    "vol_cap_bps": SAME_AS_LIVE,
    "vol_lockout_atr_bps": SAME_AS_LIVE,
    "vol_rel_spike_mult": SAME_AS_LIVE,
    "volatile_regime_mode": "optional_vetoes_off",
    "vp_confluence_band_floor_bps": SAME_AS_LIVE,
    "vp_confluence_band_k": SAME_AS_LIVE,
    "z_threshold": SAME_AS_LIVE,
}


def research_key_dispositions() -> dict[str, str]:
    """The hand-maintained ruling for every material live key. See the constant."""
    return dict(RESEARCH_KEY_DISPOSITIONS)


def build_research_config(
    global_config: GlobalConfig,
    *,
    overlays: Sequence[str] = (),
    bar_interval: str = "1d",
) -> ResolvedResearchConfig:
    """Resolve the research config: live defaults, sim frame, then named overlays.

    Process-only live keys (agent cadences, circuit-breaker windows, allocator
    scheduling) are excluded — a replay has no websocket to disconnect and no
    operator to reset, and carrying them would only add noise to the config hash.
    """
    unknown = [name for name in overlays if name not in RESEARCH_OVERLAYS]
    if unknown:
        raise UnknownOverlayError(
            f"unknown research overlay(s): {', '.join(sorted(unknown))}. "
            f"Known: {', '.join(sorted(RESEARCH_OVERLAYS))}"
        )

    live = build_hl_runtime_defaults(global_config)
    material = material_runtime_keys(global_config)
    values = {key: value for key, value in live.items() if key in material}
    values.update(_research_frame(bar_interval, live))

    applied = tuple(RESEARCH_OVERLAYS[name] for name in overlays)
    for overlay in applied:
        values.update(overlay.values)

    # Written LAST so it describes what was actually applied, and so no overlay can
    # overwrite it. Carried inside the config dict rather than as a manifest column:
    # PipelineBacktester persists `config` whole into backtest_runs.config_json and
    # hashes it into config_sha256, so the names and reasons land in the manifest and
    # in the run's identity with no schema change. Values alone would leave a reader
    # able to see THAT a run deviated but never WHY it was allowed to.
    values[RESEARCH_OVERLAYS_CONFIG_KEY] = [
        overlay.as_manifest_entry() for overlay in applied
    ]
    return ResolvedResearchConfig(values=values, applied_overlays=applied)


# The two shipped presets, expressed as overlay sets rather than restated dicts.
OHLC_OVERLAYS: tuple[str, ...] = (
    "ohlc_no_orderbook",
    "synthetic_bar_spacing",
    "synthetic_regime_clock",
    "optional_vetoes_off",
    "zero_slippage_backcompat",
)
ARCHIVE_OVERLAYS: tuple[str, ...] = (
    "synthetic_bar_spacing",
    "optional_vetoes_off",
)
