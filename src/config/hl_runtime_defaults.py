"""The one HL runtime-default builder — pure, side-effect-free (HL PR-25 slice 3, P5).

Live and research both resolve their config from here.  Before this module the HL
runtime defaults lived in four places with no single reader: the risk dict
(``risk/hl_default_risk_config.py``), two dicts inline in ``scripts/run_hl.py``
(strategy + regime, unreachable from library code), and the YAML-backed
``hyperliquid.exits.*`` sub-dicts.  The backtest preset hand-restated a subset of
those values and fell through to each pure function's own fallbacks for the rest —
so live/research parity held only by coincidence, and three real divergences had
already opened (sizing risk fraction, regime clock, interval stop floors).

**Composition, not a new dict.**  Every value below comes from its existing
canonical home; this module owns only the merge order and the HL-isolated sizing
fallbacks it adopted from ``HLRiskAgent`` (which now imports them from here, so
there is still exactly one owner).  Adding a default value *here* rather than in a
source module would recreate the duplication this exists to remove.

**Purity.**  ``build_hl_runtime_defaults`` is a function of its ``GlobalConfig``
argument alone — no ``load_config()``, no filesystem, env, clock, or git read.  A
config builder that reads ambient state cannot be pinned by a test: the test
inverts under mutation and silently corrupts the pass (see CLAUDE.md § Verification).
"""

from __future__ import annotations

from typing import Any

from config.schema import GlobalConfig
from exits.target_planner import TAKER_FEE_BPS_PER_LEG
from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG
from strategy.hl_default_regime_config import DEFAULT_HL_REGIME_CONFIG
from strategy.hl_default_strategy_config import DEFAULT_HL_STRATEGY_CONFIG

# HL-isolated sizing fallbacks — used when defaults.yaml omits hyperliquid.exits.sizing.
# Moved here from HLRiskAgent (which now imports them) so live and research cannot
# resolve a different fallback. NOT the shared risk.* knobs: the loader validator caps
# those at <=1x leverage and Polymarket reads them too.
DEFAULT_HL_RISK_PER_TRADE_PCT = 0.01  # fraction of capital lost if the stop is hit
DEFAULT_HL_MAX_LEVERAGE = 3.0  # per-trade notional cap as a MULTIPLE of capital

# Live keys that exist in the composed defaults but describe the running process
# rather than a simulated trade: agent cadences, circuit-breaker windows, kill-switch
# thresholds, allocator scheduling, restart behaviour. A replay has no websocket to
# disconnect and no operator to reset, so these have no research counterpart. Listed
# explicitly (not pattern-matched) so a new key lands in the material set by default
# and fails the disposition check until someone rules on it.
_PROCESS_ONLY_KEYS: frozenset[str] = frozenset(
    {
        "cooldown_sec",
        "max_consecutive_rejects",
        "max_slippage_breaches_in_window",
        "slippage_window",
        "max_ws_disconnects_in_window",
        "ws_disconnect_window_sec",
        "position_size_anomaly_multiplier",
        "position_size_anomaly_window",
        "stop_verify_timeout_sec",
        "max_consecutive_stop_hits",
        "stop_hit_window_sec",
        "rehydrate_positions",
        "manual_stop_widen_allowed",
        "shadow_exits_enabled",
        "shadow_time_stop_sec",
        "allocator_enabled",
        "allocator_interval_sec",
        "allocator_regime_poll_sec",
        "allocator_min_weight_share_of_equal",
        "allocator_max_concurrent_strategies",
        "allocator_max_family_heat_R",
        "allocator_family_overrides",
        "allocator_regime_rules",
        "regime_source",
        "regime_binance_interval",
        "pre_trade_min_fields",
        "pre_trade_blocking",
        "sector_assignments",
        "strategies_enabled",
        # fee_floor_stop_mult (Net-Edge Reset C1, 2026-07-31): the roster-admission
        # guard knob. Unlike min_stop_cost_mult (SAME_AS_LIVE — read by the live
        # AND research stop-plan arithmetic in exits.stop_engine), this key is read
        # ONLY by the offline guard src/strategy/fee_floor.py, invoked by
        # tests/unit/test_hl_fee_floor_guard.py. No live trade path and no backtest
        # simulation ever reads it, so a replay has nothing to honour — same
        # disposition shape as the other process-only keys above, for a design-time
        # reason rather than a running-process reason.
        "fee_floor_stop_mult",
    }
)


def hl_risk_config() -> dict[str, Any]:
    """The live risk-agent / executor config dict — byte-identical to pre-slice-3."""
    return dict(DEFAULT_HL_RISK_CONFIG)


def hl_strategy_config() -> dict[str, Any]:
    """The live TA-agent config dict — byte-identical to pre-slice-3.

    ``timeframe_params`` is injected from the risk config rather than restated: it
    was duplicated verbatim in both dicts, and ``resolve_timeframe_params`` reads it
    off the STRATEGY dict (``strategy/plugins/abrupte_ontsnapping.py``), so the key
    must still be present here. One owner, same resolved value.
    """
    return {
        **DEFAULT_HL_STRATEGY_CONFIG,
        "timeframe_params": DEFAULT_HL_RISK_CONFIG["timeframe_params"],
    }


def hl_regime_config() -> dict[str, Any]:
    """The live regime-classifier config dict — byte-identical to pre-slice-3."""
    return dict(DEFAULT_HL_REGIME_CONFIG)


def hl_target_planner_config(global_config: GlobalConfig) -> dict[str, Any]:
    """The live target-planner sub-dict, with its cost model resolved.

    ``defaults.yaml`` mirrors ``target_planner``'s own per-leg fee rather than
    defining a second one, so an absent YAML block must still resolve to the same
    number the planner would use internally — otherwise the research cost model
    would silently depend on whether YAML happened to be loaded.
    """
    planner = global_config.hyperliquid.target_planner_config()
    planner.setdefault("taker_fee_entry_bps", TAKER_FEE_BPS_PER_LEG)
    planner.setdefault("taker_fee_exit_bps", TAKER_FEE_BPS_PER_LEG)
    return planner


def hl_sizing_config(global_config: GlobalConfig) -> dict[str, Any]:
    """The live stop-derived-sizing sub-dict (``hyperliquid.exits.sizing`` + fallbacks).

    Mirrors ``HLRiskAgent._sizing_config`` minus the per-signal ``reduce_size`` flag,
    which is trade state rather than config.
    """
    sizing = global_config.hyperliquid.sizing_config()
    sizing.setdefault("risk_per_trade_pct", DEFAULT_HL_RISK_PER_TRADE_PCT)
    sizing.setdefault("max_leverage", DEFAULT_HL_MAX_LEVERAGE)
    return sizing


def build_hl_runtime_defaults(global_config: GlobalConfig) -> dict[str, Any]:
    """Compose every HL runtime default into one flat, resolved config dict.

    Merge order is least- to most-specific; the YAML-backed ``exits.*`` sub-dicts win
    last because an operator editing ``defaults.yaml`` must be able to override a
    code default. Colliding keys across the risk/strategy/regime dicts hold identical
    values today (``adx_trend_min``, ``adx_range_max``, ``spread_bps_lockout``,
    ``vol_lockout_atr_bps``, ``regime_adx_key``); ``test_backtest_config_parity``
    pins that they stay identical rather than trusting the merge order to hide a split.
    """
    return {
        **hl_risk_config(),
        **hl_regime_config(),
        **hl_strategy_config(),
        **global_config.hyperliquid.stop_engine_config(),
        **hl_sizing_config(global_config),
        **hl_target_planner_config(global_config),
    }


def material_runtime_keys(global_config: GlobalConfig | None = None) -> frozenset[str]:
    """Live keys a replay can meaningfully honour — the parity contract's universe.

    Derived from the composed defaults minus ``_PROCESS_ONLY_KEYS``, deliberately NOT
    a hand-listed subset: a newly added live key is material by default, so it fails
    the backtest-disposition check until someone rules on it explicitly. That is the
    only mechanism here that catches a divergence which does not yet exist.
    """
    resolved = build_hl_runtime_defaults(global_config or GlobalConfig())
    return frozenset(resolved) - _PROCESS_ONLY_KEYS
