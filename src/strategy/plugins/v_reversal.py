"""V-Reversal — DoopieCash APA sharp-reversal scalp (North Star M1, first book plugin).

The first strategy authored *as a registered plugin*: it adds itself to the
registry via ``@register`` and is enabled by config alone, with no kernel change.

Pattern (DoopieCash Ch 9 — the V-shape reversal, book ch. "De V-Vorm"): an abrupt
move prints a sharp V (inverted V for shorts); the trade is the snap-back out of
the point of the V. We express the book's confirmation checklist with the M1
condition vocabulary:

  1. Sharp V          — a descent (longs) of ``descent_candles`` falling closes
                        into a trough that flips to a rising impulse out of it.
  3. Trend alignment  — EMA(9) vs EMA(21): long only when ema9 > ema21.
  4. >= N candles in the impulse direction out of the V — ``consecutive_in_direction``,
                        the "enough power" proof (>=3 by default).
  + L2 imbalance confirms direction, mirroring the baseline strategies' gate.

Confirmations 2 (a clean void / retest zone) and 5 (HTF level confluence) need
structural levels the OnlineFeatureEngine does not yet expose; they are documented
gaps left for a later feature, not silently dropped. The impulse-strength check is
the interim proxy for "enough power off the void".

Stateful: maintains a rolling series of **bar closes** — one sample per bar
window, not per WS tick (snag #47) — and returns None during warmup. Mandatory
``volatility_lockout`` runs first. Emits an enriched Signal (rationale set;
management profile resolved from config).
"""

from __future__ import annotations

from collections import deque

from domain.types import Side
from strategy.base import BaseStrategy, Signal
from strategy.conditions import (
    Condition,
    ConditionOp,
    consecutive_in_direction,
    trailing_run_length,
)
from strategy.confidence import blend_confidence, excess_strength
from strategy.meta import StrategyMeta
from strategy.regime_classifier import REGIME_TRENDING, REGIME_VOLATILE
from strategy.regimes import RegimeFilter
from strategy.registry import register
from strategy.vp_confluence import ARM_LVN, passes_vp_confluence

SETUP_ID = "hl_v_reversal"

_META = StrategyMeta(
    setup_id=SETUP_ID,
    display_name="V-Reversal (APA sharp reversal)",
    family="apa",
    # APA is a counter-trend snap-back; it works in trending and volatile tape,
    # not dead ranges. (Regime gating is advisory metadata for the allocator;
    # the strategy's own guard is the volatility lockout + the V structure.)
    valid_regimes=(REGIME_TRENDING, REGIME_VOLATILE),
    capital_pct=0.30,
    management_profile_key=SETUP_ID,
    # A3 — GO @ 1d (A2 verdict: Sharpe 1.87/BTC, 1.73/ETH OOS, 1.23 in 2022 bear proxy).
    # Evaluated once per daily bar close; 1m path byte-identical for remaining strategies.
    # Low N (BTC=30, ETH=22) — confirm edge in paper soak before scaling capital.
    bar_interval="1d",
)


@register(_META)
class VReversalStrategy(BaseStrategy):
    """V-Reversal sharp-reversal scalp.

    Config keys (with defaults):
      v_reversal_impulse_candles: 3   — rising/falling closes required out of the V (#4)
      v_reversal_descent_candles: 3   — opposite-direction closes into the V (the wall)
      v_reversal_bar_interval_ms: 60000 — bar window for close sampling (#47); 60s = M1
      imbalance_min: 0.05             — |l2_imbalance| for direction confirmation
      confidence: 0.62                — fixed signal confidence
      default_size: 1.0               — placeholder size; sizing is the risk agent's job
      spread_bps_lockout: 20.0        — passed through to RegimeFilter
      vol_lockout_atr_bps: 100.0      — passed through to RegimeFilter
    """

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self._regime = RegimeFilter(config)
        self._impulse_candles: int = int(config.get("v_reversal_impulse_candles", 3))
        self._descent_candles: int = int(config.get("v_reversal_descent_candles", 3))
        self._imbalance_min: float = float(config.get("imbalance_min", 0.05))
        self._confidence: float = float(config.get("confidence", 0.62))
        self._default_size: float = float(config.get("default_size", 1.0))
        # REC 3 (2026-06-15): dynamic confidence (un-stub). A confirmed V-Reversal is
        # a higher-quality structural entry than a trend-into-chop, so it uses a
        # higher floor than trend_continuation — a valid V out-ranks a marginal trend
        # on the TA agent's confidence arbitration, promoting M1 with no new selection
        # code. The variable part is impulse-run strength + |imbalance|.
        self._confidence_dynamic: bool = bool(config.get("confidence_dynamic", True))
        self._confidence_floor: float = float(config.get("v_reversal_confidence_floor", 0.66))
        self._confidence_ceiling: float = float(config.get("v_reversal_confidence_ceiling", 0.98))
        # Rolling close series: enough to hold the descent + the impulse + a margin.
        maxlen = self._descent_candles + self._impulse_candles + 2
        self._closes: deque[float] = deque(maxlen=maxlen)
        # Snag #47: sample ONE close per bar, not per WS tick. Live mark_px sits
        # flat at integer-dollar granularity across sub-second ticks, which defeats
        # _detect_v's strict monotonicity. Bars are delimited by updated_ts_ms
        # floored to this window. Default 60_000 = 1m (unit-test + 1m-cadence safe);
        # set v_reversal_bar_interval_ms=86_400_000 (1d) in run_hl.py to match
        # meta.bar_interval="1d" (A3: done — see _DEFAULT_STRATEGY_CONFIG).
        self._bar_interval_ms: int = int(config.get("v_reversal_bar_interval_ms", 60_000))
        self._last_bar_bucket: int | None = None
        # Phase 1 (HL structural-R): emit the V-trough as a structural stop_px hint
        # (mirrors onderbreking/abrupte_ontsnapping). The trough close is the exact
        # invalidation of the snap-back; place the stop a small bps buffer beyond it
        # in the loss direction. The risk agent's apply_stop_hint still validates
        # side + the min_atr_pct floor (a trough inside the floor is rejected).
        self._stop_buffer_bps: float = float(config.get("v_reversal_stop_buffer_bps", 5.0))
        # VP confluence (flag-off): DoopieCash confirmation #2 — the "clean void".
        # The V-trough must sit at an LVN when one is present; fail-open when it is
        # absent (the common case; Snag #65). See strategy/vp_confluence.py.
        self._vp_confluence_enabled: bool = bool(config.get("v_reversal_vp_confluence", False))
        self._vp_band_floor_bps: float = float(config.get("vp_confluence_band_floor_bps", 20.0))
        self._vp_band_k: float = float(config.get("vp_confluence_band_k", 0.25))

    def on_bar(self, features: dict) -> Signal | None:
        """Evaluate one snapshot; return a LONG/SHORT V-Reversal signal or None.

        Order of checks (mandatory):
          1. volatility_lockout — always first.
          2. Accumulate one close per bar window (mark_px, fallback oracle_px) —
             never per tick (snag #47); warmup guard.
          3. Detect the V (descent → trough → impulse) in either direction.
          4. Trend alignment (EMA9 vs EMA21) for the impulse direction.
          5. L2 imbalance confirms direction.
        """
        # 1. Mandatory volatility lockout — never skip.
        if self._regime.volatility_lockout(features):
            return None

        # 2. Accumulate one close per bar (snag #47 — never per tick); warmup guard.
        self._accumulate_bar_close(features)
        if len(self._closes) < self._descent_candles + self._impulse_candles + 1:
            return None

        closes = list(self._closes)

        # 3. Detect the V in either direction (impulse out of the trough/peak).
        side = self._detect_v(closes)
        if side is None:
            return None

        # 4. Trend alignment via the condition vocabulary (#3).
        if not self._trend_aligned(features, side):
            return None

        # 5. L2 imbalance confirms direction (skipped in price-action mode).
        imbalance = features.get("l2_imbalance")
        if not self.imbalance_confirms(imbalance, side, self._imbalance_min):
            return None
        imbalance = 0.0 if imbalance is None else imbalance

        # Structural stop hint: the V trough/peak close ± a bps buffer in the loss
        # direction (Phase 1). LONG stops below the trough; SHORT above the peak.
        trough_px = self._trough_close(closes)
        stop_px = self._stop_px(trough_px, side)

        # VP structural confluence (flag-off default) — DoopieCash confirmation #2:
        # suppress a V that did not snap out of an LVN "void" when one is present;
        # fail-open when the void is absent (the common case; Snag #65).
        if not passes_vp_confluence(
            features, side, trough_px,
            arm=ARM_LVN, enabled=self._vp_confluence_enabled,
            floor_bps=self._vp_band_floor_bps, k=self._vp_band_k,
        ):
            return None

        return Signal(
            symbol=features.get("symbol", ""),
            side=side,
            size=self._default_size,
            confidence=self._signal_confidence(closes, side, imbalance),
            setup_id=SETUP_ID,
            management_profile=self.management_profile_for(SETUP_ID),
            stop_px=stop_px,
            rationale=self._rationale(side),
            metadata={
                "impulse_candles": self._impulse_candles,
                "descent_candles": self._descent_candles,
                "v_trough_px": trough_px,
                "stop_px": stop_px,
                "l2_imbalance": imbalance,
                "ema9_5m": features.get("ema9_5m"),
                "ema21_5m": features.get("ema21_5m"),
            },
            exchange_ts=features.get("updated_ts_ms", 0) or 0,
        )

    def _accumulate_bar_close(self, features: dict) -> None:
        """Append the close of each new bar window; ignore intra-bar ticks.

        Snag #47: sub-second mark_px repeats at integer-dollar granularity defeat
        _detect_v's strict monotonicity. Sampling the first tick of each bar
        window restores the per-bar rhythm DoopieCash's V-Vorm is defined on.
        """
        bucket = self._bar_bucket(features)
        if bucket is None:
            return
        # Sample only when a strictly later bar opens — a same or earlier bucket
        # (intra-bar tick, or a backward wall-clock/NTP step) must not re-sample.
        if self._last_bar_bucket is not None and bucket <= self._last_bar_bucket:
            return
        close = features.get("mark_px")
        if close is None:
            close = features.get("oracle_px")
        if close is None:
            return
        self._last_bar_bucket = bucket
        self._closes.append(float(close))

    def _bar_bucket(self, features: dict) -> int | None:
        """Bar-window index for this snapshot (updated_ts_ms // interval), or None
        when the snapshot carries no usable timestamp."""
        ts = features.get("updated_ts_ms")
        if not ts:
            return None
        return int(ts) // self._bar_interval_ms

    def _signal_confidence(self, closes: list[float], side: Side, imbalance: float) -> float:
        """Confidence from impulse-run strength + |imbalance|, in the V-Reversal band
        (a higher floor than trend_continuation — a confirmed V is higher quality).
        Fixed stub when confidence_dynamic is off."""
        if not self._confidence_dynamic:
            return self._confidence
        direction = "up" if side == Side.LONG else "down"
        run_len = trailing_run_length(closes, direction=direction)
        return blend_confidence(
            [
                excess_strength(run_len, self._impulse_candles, span=self._impulse_candles),
                excess_strength(abs(imbalance), self._imbalance_min, span=self._imbalance_min * 4.0),
            ],
            floor=self._confidence_floor,
            ceiling=self._confidence_ceiling,
        )

    def _detect_v(self, closes: list[float]) -> Side | None:
        """Return LONG for a V (down→up), SHORT for an inverted V (up→down), else None.

        The trailing ``impulse_candles`` steps must run in the impulse direction
        (#4, the snap-back out of the point), and the ``descent_candles`` steps
        ending at the trough/peak must run the opposite way (the wall into the V).
        """
        impulse = self._impulse_candles
        descent = self._descent_candles
        # The trough/peak is `impulse` closes back from the latest bar.
        trough_idx = len(closes) - impulse - 1
        if trough_idx < descent:
            return None
        wall = closes[trough_idx - descent: trough_idx + 1]  # descent+1 points

        if consecutive_in_direction(closes, direction="up", min_count=impulse):
            if _monotonic(wall, direction="down"):
                return Side.LONG
        if consecutive_in_direction(closes, direction="down", min_count=impulse):
            if _monotonic(wall, direction="up"):
                return Side.SHORT
        return None

    def _trough_close(self, closes: list[float]) -> float:
        """The V trough/peak close — ``closes[trough_idx]``, the exact structural
        invalidation of the snap-back (same index ``_detect_v`` keys off)."""
        trough_idx = len(closes) - self._impulse_candles - 1
        return float(closes[trough_idx])

    def _stop_px(self, trough_px: float, side: Side) -> float:
        """Place the stop ``stop_buffer_bps`` beyond the trough/peak in the loss
        direction: below the trough for a LONG, above the peak for a SHORT."""
        buffer = trough_px * self._stop_buffer_bps / 10_000.0
        return trough_px - buffer if side == Side.LONG else trough_px + buffer

    def _trend_aligned(self, features: dict, side: Side) -> bool:
        """APA confirmation #3 via a feature-vs-feature Condition: EMA9 vs EMA21."""
        if side == Side.LONG:
            cond = Condition(left="ema9_5m", op=ConditionOp.GT, right_feature="ema21_5m")
        else:
            cond = Condition(left="ema9_5m", op=ConditionOp.LT, right_feature="ema21_5m")
        return cond.evaluate(features, [])

    def _rationale(self, side: Side) -> str:
        shape = "V" if side == Side.LONG else "inverted-V"
        return (
            f"V-Reversal {side.value}: {shape} snap-back, "
            f">={self._impulse_candles} impulse candles, trend-aligned"
        )


def _monotonic(values: list[float], *, direction: str) -> bool:
    """True when ``values`` strictly steps the given direction across every pair."""
    if len(values) < 2:
        return False
    if direction == "down":
        return all(b < a for a, b in zip(values, values[1:]))
    return all(b > a for a, b in zip(values, values[1:]))
