"""Range Reversion — structural range-extreme fade to mid (Phase 2, structural-R program).

DoopieCash §5.2: "longs enter below the no-trade zone, as close to the range line
as possible." The no-trade-zone veto (snag #50) leaves the good extremes open —
LONG when range_pct < 0.40 (near support), SHORT when range_pct > 0.60 (near
resistance) — but no live strategy systematically enters there. This plugin fills
that gap.

Entry model:
  1. Range extreme:     LONG when range_pct <= range_reversion_long_max (0.20);
                        SHORT when range_pct >= range_reversion_short_min (0.80).
  2. Falling-knife gate: l2_imbalance confirms the fade direction (strict > imbalance_min
                        for LONG; strict < -imbalance_min for SHORT). Missing l2_imbalance
                        → None (no confirmation possible, fail-safe).
  3. Warmup guard:      range_pct / range_low / range_high are None until the feature
                        engine has closed range_min_bars 1m bars → return None.
  4. Volatility lockout: mandatory RegimeFilter.volatility_lockout, checked first.

Stop & target hints (Phase-1 structural-R convention):
  stop_px = Level-2 beyond the extreme in the loss direction:
      LONG:  range_low  * (1 - stop_buffer_bps / 10_000)
      SHORT: range_high * (1 + stop_buffer_bps / 10_000)
  targets[0] = range_mid (the planner's TP1 structural path; risk agent validates).

The risk agent's apply_stop_hint validates side + min_atr_pct floor: a too-tight
hint is rejected and the ATR plan stands (structure can only WIDEN the stop, never
tighten it). This is enforced downstream, not here.

Family: reversion (shares the 2.0R family heat cap with hl_mean_reversion).
Valid regimes: RANGE only (via StrategyMeta.valid_regimes). Admitted cold-start via
the allocator's regime_rules["unknown"] fallback — see registration site 4.

Self-veto proof (coupling with hl_no_trade_zone defaults):
  LONG fires at range_pct <= 0.20; veto allows LONG when range_pct < 0.40.
  SHORT fires at range_pct >= 0.80; veto allows SHORT when range_pct > 0.60.
  No overlap → no self-veto. See test_coupling_guard_* tests.

Documented gap (DoopieCash "afwijzing" / rejection wick): a bar that pierces below
range_low intrabar but closes inside the range is a stronger confirmation. That needs
intrabar high/low vs close which the snapshot does not expose per-bar today. Left as
a follow-up exactly like abrupte_ontsnapping's "void-retest zone" gap.
"""

from __future__ import annotations

from domain.types import Side
from strategy.base import BaseStrategy, ConditionStatus, Signal
from strategy.meta import StrategyMeta
from strategy.regime_classifier import REGIME_RANGE
from strategy.regimes import RegimeFilter
from strategy.registry import register

SETUP_ID = "hl_range_reversion"

_BPS = 10_000.0  # 1 bps = price × 1 / 10_000

_META = StrategyMeta(
    setup_id=SETUP_ID,
    display_name="Range Reversion (extreme fade to mid)",
    family="reversion",
    # RANGE-extreme fade: enter support/resistance extremes and target range_mid.
    # The allocator's regime_rules["unknown"] fallback (cold start) admits it
    # without listing RANGE here — see registration site 4 in run_hl.py.
    valid_regimes=(REGIME_RANGE,),
    capital_pct=0.30,
    management_profile_key=SETUP_ID,
    # A3 — GO @ 1d (A2 verdict: Sharpe 2.78/BTC, 2.40/ETH OOS, flat in 2022 bear proxy).
    # Evaluated once per daily bar close; 1m path byte-identical for remaining strategies.
    bar_interval="1d",
)


@register(_META)
class RangeReversionStrategy(BaseStrategy):
    """Range Reversion — structural range-extreme fade to mid.

    Config keys (all read via config.get(...) with defaults):
      range_reversion_long_max:        0.20  — range_pct <= this triggers LONG
      range_reversion_short_min:       0.80  — range_pct >= this triggers SHORT
      range_reversion_imbalance_min:   0.10  — l2_imbalance must be strictly beyond
                                               this in the fade direction (strict > / <)
      range_reversion_stop_buffer_bps: 10.0  — bps buffer beyond the range extreme
                                               (range_low/range_high) for stop_px
      confidence:                      0.65  — fixed signal confidence
      default_size:                    1.0   — placeholder size; risk agent's job
      spread_bps_lockout:              20.0  — passed to RegimeFilter
      vol_lockout_atr_bps:             100.0 — passed to RegimeFilter
    """

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self._regime = RegimeFilter(config)
        self._long_max: float = float(config.get("range_reversion_long_max", 0.20))
        self._short_min: float = float(config.get("range_reversion_short_min", 0.80))
        self._imbalance_min: float = float(config.get("range_reversion_imbalance_min", 0.10))
        self._stop_buffer_bps: float = float(config.get("range_reversion_stop_buffer_bps", 10.0))
        self._confidence: float = float(config.get("confidence", 0.65))
        self._default_size: float = float(config.get("default_size", 1.0))
        # B8c: the falling-knife (l2_imbalance) gate confirms a fade with a single
        # instantaneous sample. At the live 1d interval that once-per-bar sample
        # degenerates into a permanent veto in a trending book, and the backtest
        # that validated this strategy's edge ran with the gate OFF. So the gate is
        # ACTIVE only at 1m; other intervals skip it. Resolved from the meta by
        # default, overridable via config (tests / a future re-base).
        self._bar_interval: str = str(config.get("bar_interval", _META.bar_interval))
        self._falling_knife_gate_active: bool = self._bar_interval == "1m"

    def on_bar(self, features: dict) -> Signal | None:
        """Evaluate one feature snapshot; return a LONG/SHORT Range Reversion signal or None.

        Order of checks (mandatory):
          1. volatility_lockout — always FIRST; True → None (does not touch state).
          2. Warmup guard: range_pct / range_low / range_high absent → None (fail-safe).
          3. Entry band: range_pct <= long_max → LONG candidate;
                         range_pct >= short_min → SHORT candidate; else None.
          4. Falling-knife gate: l2_imbalance must confirm the fade direction (strict).
          5. Emit enriched Signal with stop_px, targets, rationale, entry_conditions.
        """
        # 1. Mandatory volatility lockout — NEVER SKIP. Does not update any state.
        if self._regime.volatility_lockout(features):
            return None

        # 2. Warmup guard: structural range features absent until range_min_bars filled.
        range_pct = features.get("range_pct")
        if range_pct is None:
            return None

        range_low = features.get("range_low")
        range_high = features.get("range_high")
        if range_low is None or range_high is None:
            return None

        # 3. Entry band: classify side or bail.
        range_pct = float(range_pct)
        range_low = float(range_low)
        range_high = float(range_high)

        if range_pct <= self._long_max:
            side = Side.LONG
        elif range_pct >= self._short_min:
            side = Side.SHORT
        else:
            return None  # price not at a structural extreme

        # 4. Falling-knife gate (1m only — B8c): l2_imbalance must be strictly beyond
        #    imbalance_min in the fade direction (buyers stepping in for LONG; sellers
        #    for SHORT). Skipped in price-action mode (no order book) AND at HTF, where
        #    the once-per-bar l2_imbalance sample degenerates into a permanent veto in
        #    a trending book — the harness that validated the edge ran this gate OFF, so
        #    at 1d selection falls to structure + the future meta-veto.
        imbalance = features.get("l2_imbalance")
        if self._falling_knife_gate_active and not self.imbalance_confirms(
            imbalance, side, self._imbalance_min
        ):
            return None
        imbalance = 0.0 if imbalance is None else float(imbalance)

        # 5. Build enriched Signal.

        # Entry-anchored mark for the stop geometry (HTF side-correctness, A2).
        # At daily bars the session range adapts slower than the day's move, so
        # mark_px can sit BEYOND the recorded extreme (price pierced range_high
        # for a SHORT / range_low for a LONG). Anchoring the stop to the extreme
        # alone then lands it on the WRONG side of entry → apply_stop_hint rejects
        # it (side-violation warning) and falls back to the ATR plan. We anchor to
        # whichever of {structural extreme, entry} is further in the loss
        # direction so the hint is always side-correct.
        entry_px_raw = features.get("mark_px")
        if entry_px_raw is None:
            entry_px_raw = features.get("oracle_px")
        entry_px = float(entry_px_raw) if entry_px_raw is not None else None

        # Stop: Level-2 beyond the extreme in the loss direction.
        # LONG:  min(range_low, entry)  * (1 - buf/10000) — below support/entry
        # SHORT: max(range_high, entry) * (1 + buf/10000) — above resistance/entry
        # Mirrors _structure_stop_px in stop_engine.py and _stop_px in v_reversal.py.
        stop_px = self._stop_px(side, range_low, range_high, entry_px)

        # First target: range_mid — the reachable structural milestone.
        # The risk agent's apply_targets_hint validates it clears net_target floor.
        range_mid_raw = features.get("range_mid")
        if range_mid_raw is None:
            # Fallback: compute from the levels we already have (degenerate guard).
            range_mid_raw = (range_low + range_high) / 2.0
        range_mid = float(range_mid_raw)
        targets: list[float] = [range_mid]

        # Entry conditions for M2.3 diagnostics (mirroring abrupte_ontsnapping).
        entry_conditions = [
            ConditionStatus(
                name="range_pct_extreme",
                computed=range_pct,
                target=self._long_max if side == Side.LONG else self._short_min,
                met=True,
            ),
        ]
        # l2_imbalance is only a met entry condition when it actually gated entry (1m).
        # At HTF the gate is inert (B8c), so it is not listed as a satisfied condition.
        if self._falling_knife_gate_active:
            imbalance_target = self._imbalance_min if side == Side.LONG else -self._imbalance_min
            entry_conditions.append(
                ConditionStatus(
                    name="l2_imbalance",
                    computed=imbalance,
                    target=imbalance_target,
                    met=True,
                )
            )

        direction = "LONG" if side == Side.LONG else "SHORT"
        anchor = f"range_low={range_low:.4f}" if side == Side.LONG else f"range_high={range_high:.4f}"
        confirm_txt = (
            f"l2_imbalance={imbalance:.3f} confirms, " if self._falling_knife_gate_active else ""
        )
        rationale = (
            f"Range Reversion {direction}: range_pct={range_pct:.3f} at extreme "
            f"({anchor}), {confirm_txt}stop={stop_px:.4f}, target(mid)={range_mid:.4f}"
        )

        mark_px = features.get("mark_px")
        if mark_px is None:
            mark_px = features.get("oracle_px")

        return Signal(
            symbol=features.get("symbol", ""),
            side=side,
            size=self._default_size,
            confidence=self._confidence,
            setup_id=SETUP_ID,
            management_profile=self.management_profile_for(SETUP_ID),
            stop_px=stop_px,
            targets=targets,
            rationale=rationale,
            metadata={
                "range_pct": range_pct,
                "range_low": range_low,
                "range_high": range_high,
                "range_mid": range_mid,
                "stop_px": stop_px,
                "l2_imbalance": imbalance,
            },
            exchange_ts=features.get("updated_ts_ms", 0) or 0,
            entry_conditions=entry_conditions,
        )

    def _stop_px(
        self,
        side: Side,
        range_low: float,
        range_high: float,
        entry_px: float | None = None,
    ) -> float:
        """Level-2 stop: a stop_buffer_bps buffer beyond the range extreme.

        Side-correct + interval-aware (A2): the anchor is the side-relevant
        structural level OR the entry price, whichever is further in the loss
        direction. At HTF the entry (mark_px) can pierce past the recorded
        extreme; anchoring to the further point keeps the stop on the correct
        side of entry so apply_stop_hint accepts it instead of falling back to
        the ATR planner. With ``entry_px=None`` (no mark) it degrades to the
        pre-A2 extreme-only geometry — the live 1m path where mark sits inside
        the range is byte-identical.

        Mirrors _structure_stop_px(level, side, buffer_pct) in stop_engine.py and
        _stop_px(trough_px, side) in v_reversal.py.

        LONG:  min(range_low, entry)  * (1 - buffer_bps / 10_000) — below support/entry
        SHORT: max(range_high, entry) * (1 + buffer_bps / 10_000) — above resistance/entry
        """
        buf = self._stop_buffer_bps / _BPS
        if side == Side.LONG:
            anchor = range_low if entry_px is None else min(range_low, entry_px)
            return anchor * (1.0 - buf)
        anchor = range_high if entry_px is None else max(range_high, entry_px)
        return anchor * (1.0 + buf)
