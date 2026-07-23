"""De Onderbreking — DoopieCash APA trend-interruption continuation plugin.

Snag #49. North Star M1 third APA plugin. DoopieCash "De Onderbreking" (the
Interruption): a smooth directional move that STUTTERS mid-way — a brief counter-
move (an "inverted-V" peak in an uptrend; a small "V" trough in a downtrend) —
and then RESUMES in the original direction.

The trade is the RESUMPTION: enter at the apex of the interruption, continuing the
trend. This is a pullback-continuation pattern, DISTINCT from hl_trend_continuation
(raw momentum) in that the trigger is the *stutter-then-resume* shape, not steady
momentum. Pure momentum with no stutter must NOT fire (AC #5 — the interruption
is the discriminating, mandatory feature).

Entry model (first-cut — close-series stutter-resume shape):
  1. Trend context: is_trend(features) (ADX) AND EMA alignment (ema9_5m vs
     ema21_5m) in the move direction — long when ema9 > ema21.
  2. Smooth impulse: >= impulse_candles consecutive closes in the trend direction
     (consecutive_in_direction, the same primitive v_reversal uses).
  3. Interruption (stutter): interrupt_candles consecutive counter-move closes
     forming the inverted-V peak (uptrend) or V trough (downtrend).
  4. Resumption: the latest close turns back in the trend direction.
  5. l2_imbalance confirms the trend side.
  6. Entry in the trend direction; stop_px just beyond the interruption extreme
     (the inverted-V / V is the invalidation level).

Documented gaps vs the DoopieCash book:
  - Multi-timeframe (4h/15m) context confluence: OnlineFeatureEngine exposes 5m/15m
    TA but no 4h — structural HTF level gate is a later enhancement.
  - Structural S/R level confluence (key levels beyond EMA). Note as an enhancement.

Stateful: maintains a rolling close series (deque); returns None during warmup.
Mandatory volatility_lockout runs first. TRENDING-only (continuation strategy).
"""

from __future__ import annotations

from collections import deque

from domain.types import Side
from strategy.base import BaseStrategy, ConditionStatus, Signal
from strategy.conditions import (
    Condition,
    ConditionOp,
    consecutive_in_direction,
)
from strategy.meta import StrategyMeta
from strategy.regime_classifier import REGIME_TRENDING
from strategy.regimes import RegimeFilter
from strategy.registry import register
from strategy.vp_confluence import ARM_HVN, passes_vp_confluence

SETUP_ID = "hl_onderbreking"

_META = StrategyMeta(
    setup_id=SETUP_ID,
    display_name="Onderbreking (APA trend interruption)",
    family="apa",
    # Trend-interruption continuation: fires only in trending tape where the
    # structure (impulse → stutter → resumption) is meaningful. NOT VOLATILE —
    # this needs a clear directional impulse; choppy/volatile tape invalidates
    # the stutter shape. Family "apa" groups DoopieCash setups with v_reversal
    # and abrupte_ontsnapping; M3.2 family-heat cap is the backstop for
    # correlated risk with hl_trend_continuation.
    valid_regimes=(REGIME_TRENDING,),
    capital_pct=0.30,
    management_profile_key=SETUP_ID,
)


@register(_META)
class OnderbrekingStrategy(BaseStrategy):
    """De Onderbreking — APA trend-interruption continuation.

    Config keys (with defaults):
      onderbreking_impulse_candles: 3   — consecutive closes in trend direction before stutter
      onderbreking_interrupt_candles: 2 — consecutive counter-move closes (the stutter)
      imbalance_min: 0.05               — |l2_imbalance| for direction gate
      confidence: 0.65                  — fixed signal confidence
      default_size: 1.0                 — placeholder size; sizing is risk agent's job
      spread_bps_lockout: 20.0          — passed through to RegimeFilter
      vol_lockout_atr_bps: 100.0        — passed through to RegimeFilter
    """

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self._regime = RegimeFilter(config)
        self._impulse_candles: int = int(config.get("onderbreking_impulse_candles", 3))
        self._interrupt_candles: int = int(config.get("onderbreking_interrupt_candles", 2))
        self._imbalance_min: float = float(config.get("imbalance_min", 0.05))
        self._confidence: float = float(config.get("confidence", 0.65))
        self._default_size: float = float(config.get("default_size", 1.0))
        # Rolling close series: enough to hold impulse + interrupt + resumption + margin.
        maxlen = self._impulse_candles + self._interrupt_candles + 3
        self._closes: deque[float] = deque(maxlen=maxlen)
        # ADX threshold inherited from RegimeFilter config (reuse same key)
        self._adx_trend_min: float = float(config.get("adx_trend_min", 25.0))
        # VP confluence (flag-off): the interruption extreme should bounce off an HVN
        # shelf — the "structural S/R confluence (key levels beyond EMA)" gap. Fail-open
        # when the shelf is absent. See strategy/vp_confluence.py.
        self._vp_confluence_enabled: bool = bool(config.get("onderbreking_vp_confluence", False))
        self._vp_band_floor_bps: float = float(config.get("vp_confluence_band_floor_bps", 20.0))
        self._vp_band_k: float = float(config.get("vp_confluence_band_k", 0.25))

    def on_bar(self, features: dict) -> Signal | None:
        """Evaluate one snapshot; return a LONG/SHORT Onderbreking signal or None.

        Order of checks (mandatory):
          1. volatility_lockout — always first.
          2. Accumulate the close (mark_px, fallback oracle_px); warmup guard.
          3. Trend context: is_trend (ADX) + EMA9 vs EMA21 alignment.
          4. Detect the stutter-resume shape in the closes:
             a. >= impulse_candles consecutive closes in trend direction.
             b. interrupt_candles consecutive counter-move closes.
             c. Resumption: the latest close is back in the trend direction.
          5. L2 imbalance confirms direction.
          6. Emit enriched Signal with stop_px beyond the interruption extreme.
        """
        # 1. Mandatory volatility lockout — never skip.
        if self._regime.volatility_lockout(features):
            return None

        # 2. Accumulate close; warmup guard.
        close = features.get("mark_px")
        if close is None:
            close = features.get("oracle_px")
        if close is None:
            return None
        try:
            close_f = float(close)
        except (TypeError, ValueError):
            return None
        self._closes.append(close_f)

        # Need at least: impulse_candles + interrupt_candles + 1 (resumption) bars
        min_needed = self._impulse_candles + self._interrupt_candles + 1
        if len(self._closes) < min_needed:
            return None

        closes = list(self._closes)

        # 3. Trend context.
        # 3a. ADX gate (is_trend).
        adx = features.get("adx_1m")
        if adx is None:
            return None
        try:
            adx_f = float(adx)
        except (TypeError, ValueError):
            return None
        if adx_f < self._adx_trend_min:
            return None

        # 3b. EMA alignment — detect direction from ema9 vs ema21.
        # Use Condition vocabulary (do NOT hand-roll comparisons).
        ema9_gt_ema21 = Condition(
            left="ema9_5m", op=ConditionOp.GT, right_feature="ema21_5m"
        )
        ema9_lt_ema21 = Condition(
            left="ema9_5m", op=ConditionOp.LT, right_feature="ema21_5m"
        )
        trend_up = ema9_gt_ema21.evaluate(features, [])
        trend_down = ema9_lt_ema21.evaluate(features, [])

        if not trend_up and not trend_down:
            # Either ema9 == ema21 or missing — no clear trend direction
            return None

        side = Side.LONG if trend_up else Side.SHORT

        # 4. Stutter-resume shape detection.
        detected_side, interrupt_extreme = self._detect_stutter_resume(closes, side)
        if detected_side is None:
            return None

        # 5. L2 imbalance confirms direction (skipped in price-action mode).
        imbalance = features.get("l2_imbalance")
        if not self.imbalance_confirms(imbalance, side, self._imbalance_min):
            return None
        if imbalance is None:
            imbalance_f = 0.0
        else:
            try:
                imbalance_f = float(imbalance)
            except (TypeError, ValueError):
                return None

        # VP structural confluence (flag-off default) — "structural S/R confluence
        # beyond EMA": the interruption extreme should bounce off an HVN shelf.
        # Suppress when a shelf is present but the extreme is not at it; fail-open
        # when absent.
        if not passes_vp_confluence(
            features, side, interrupt_extreme,
            arm=ARM_HVN, enabled=self._vp_confluence_enabled,
            floor_bps=self._vp_band_floor_bps, k=self._vp_band_k,
        ):
            return None

        # 6. Build enriched Signal.
        # stop_px: just beyond the interruption extreme.
        #   LONG: stop below the interruption low (the stutter's lowest point).
        #   SHORT: stop above the interruption high (the stutter's highest point).
        # Use a 1-pip buffer based on the interruption extreme magnitude (0.05% = 5 bps).
        buffer = abs(interrupt_extreme) * 5.0 / 10_000.0
        if side == Side.LONG:
            stop_px = interrupt_extreme - buffer
        else:
            stop_px = interrupt_extreme + buffer

        direction = "LONG" if side == Side.LONG else "SHORT"
        rationale = (
            f"De Onderbreking {direction}: {self._impulse_candles}-bar impulse "
            f"→ {self._interrupt_candles}-bar stutter → resumption "
            f"(interrupt_extreme={interrupt_extreme:.4f}), "
            f"l2_imbalance={imbalance_f:.3f} confirms"
        )

        entry_conditions = [
            ConditionStatus(
                name="is_trend_adx",
                computed=adx_f,
                target=self._adx_trend_min,
                met=True,
            ),
            ConditionStatus(
                name="ema_aligned",
                computed=float(features.get("ema9_5m") or 0.0),
                target=float(features.get("ema21_5m") or 0.0),
                met=True,
            ),
            ConditionStatus(
                name="impulse_candles",
                computed=float(self._impulse_candles),
                target=float(self._impulse_candles),
                met=True,
            ),
            ConditionStatus(
                name="interrupt_candles",
                computed=float(self._interrupt_candles),
                target=float(self._interrupt_candles),
                met=True,
            ),
            ConditionStatus(
                name="l2_imbalance",
                computed=imbalance_f,
                target=self._imbalance_min if side == Side.LONG else -self._imbalance_min,
                met=True,
            ),
        ]

        return Signal(
            symbol=features.get("symbol", ""),
            side=side,
            size=self._default_size,
            confidence=self._confidence,
            setup_id=SETUP_ID,
            management_profile=self.management_profile_for(SETUP_ID),
            stop_px=stop_px,
            targets=[],  # risk agent's target planner handles this
            rationale=rationale,
            metadata={
                "impulse_candles": self._impulse_candles,
                "interrupt_candles": self._interrupt_candles,
                "interrupt_extreme": interrupt_extreme,
                "stop_px": stop_px,
                "l2_imbalance": imbalance_f,
                "adx": adx_f,
                "ema9_5m": features.get("ema9_5m"),
                "ema21_5m": features.get("ema21_5m"),
            },
            exchange_ts=features.get("updated_ts_ms", 0) or 0,
            entry_conditions=entry_conditions,
        )

    def _detect_stutter_resume(
        self,
        closes: list[float],
        trend_side: Side,
    ) -> tuple[Side | None, float]:
        """Detect the impulse → stutter → resumption pattern.

        Returns (side, interrupt_extreme) on match; (None, 0.0) otherwise.

        The pattern (for LONG/uptrend):
          - The most recent close (closes[-1]) steps back UP (resumption).
          - Before that, interrupt_candles consecutive closes step DOWN (stutter).
          - Before that, >= impulse_candles consecutive closes step UP (impulse).
          - interrupt_extreme = the lowest close of the stutter segment.

        For SHORT/downtrend: mirror (DOWN impulse → UP stutter → DOWN resumption).
        interrupt_extreme = the highest close of the stutter segment.

        The stutter segment is [closes[-1-interrupt_candles : -1]].
        The resumption is closes[-1] vs closes[-2] (the last stutter bar).
        The impulse segment ends just before the stutter starts.

        AC #5 enforcement: we check that the interrupt segment is STRICTLY
        counter-trend (all steps in the opposite direction) so that a pure impulse
        run (no counter-move) does NOT match — the stutter IS the mandatory feature.
        """
        n_int = self._interrupt_candles
        n_imp = self._impulse_candles

        # Minimum required: n_imp closes for impulse + n_int closes for stutter
        # + 1 close for resumption = n_imp + n_int + 1 total.
        # closes already has that minimum (warmup guard above).

        # Segment indices (in the closes list):
        #   impulse:      closes[0 : n_imp + 1]     (oldest n_imp+1 prices)
        #   stutter:      closes[-(n_int + 1) : -1]  (n_int+1 prices, ends before resumption)
        #   resumption:   closes[-1]

        # For LONG (uptrend):
        if trend_side == Side.LONG:
            impulse_direction = "up"
            stutter_direction = "down"
        else:
            impulse_direction = "down"
            stutter_direction = "up"

        # --- Resumption check ---
        # The most recent step must be in the trend direction.
        last_close = closes[-1]
        prev_close = closes[-2]  # last bar of the stutter
        if trend_side == Side.LONG:
            if not (last_close > prev_close):
                return None, 0.0
        else:
            if not (last_close < prev_close):
                return None, 0.0

        # --- Stutter segment check ---
        # The interrupt segment includes the PIVOT (the last impulse bar / the top
        # of the stutter in an uptrend) PLUS the interrupt_candles bars going against
        # the trend. That is n_int + 1 prices total → n_int steps counter-trend.
        # stutter segment: closes[-(n_int + 2) : -1] — n_int+1 prices, n_int steps.
        stutter_seg = closes[-(n_int + 2):-1]
        if len(stutter_seg) < n_int + 1:
            return None, 0.0

        # All steps in stutter must be counter-trend AND strictly monotonic.
        # This enforces AC #5: if there is NO counter-move (all steps in trend
        # direction) the stutter segment fails and we return None.
        if stutter_direction == "down":
            stutter_ok = all(b < a for a, b in zip(stutter_seg, stutter_seg[1:]))
            interrupt_extreme = min(stutter_seg)
        else:
            stutter_ok = all(b > a for a, b in zip(stutter_seg, stutter_seg[1:]))
            interrupt_extreme = max(stutter_seg)

        if not stutter_ok:
            return None, 0.0

        # --- Impulse check ---
        # The impulse segment ends AT the stutter pivot (the last bar before the
        # first counter-move bar). The stutter segment starts at index -(n_int+2)
        # (the pivot), so the impulse is everything up to and INCLUDING the pivot:
        # closes[:-(n_int+1)] — this includes the pivot itself as the last element.
        # Example: n_int=2, closes=[101,102,103,104,103.5,103,104.5]
        #   impulse_seg = closes[:-3] = [101,102,103,104]  (pivot=104 included) ✓
        impulse_seg = closes[:-(n_int + 1)]

        if not consecutive_in_direction(impulse_seg, direction=impulse_direction, min_count=n_imp):
            return None, 0.0

        return trend_side, float(interrupt_extreme)
