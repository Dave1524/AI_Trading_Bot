"""Funding Carry — collect perp funding on the paid side (HTF re-basing epic B2).

The second canonical fee-surviving systematic-futures edge (carry, after trend /
EWMAC). On a perp you can hold the side that is *paid* funding and the edge accrues
hourly with essentially no per-trade churn, so the 12 bps round-trip cost amortises
over a long hold. The whole go/no-go for carry is the cost-clearing gate: only enter
when the expected accrued carry over the expected hold clears the round-trip cost —
the edge is small per unit time, so a too-short hold or a too-thin rate is net-negative.

Signal model:
  1. Read the predicted next funding rate from the snapshot (the B2 feed surfaces
     ``predicted_funding_rate``; falls back to the spot ``funding_rate``).
  2. Hold the side that is PAID: funding positive ⇒ longs pay shorts ⇒ SHORT collects;
     funding negative ⇒ shorts pay longs ⇒ LONG collects.
  3. Cost-clearing gate: expected accrued carry over ``carry_hold_bars`` bars
     (``|rate| × hold_hours / funding_interval_hours``) must exceed
     ``carry_round_trip_bps`` (the 12 bps honest cost). Below it ⇒ no signal.
  4. Slow cadence (snag #47): one evaluation per ``carry_bar_interval_ms`` window.

Stop hint: an interval-aware ATR stop hint (the risk agent's floor widens it).
Funding accrues regardless of the price path; the stop only caps the price-risk tail.

Needs the B2 funding feed (Part 1) live: absent predicted funding the strategy is
silent (failure-safe). ``family="carry"`` — a near-orthogonal return source to the
structural + trend books.

VALIDATION (B2 gate — DOC-004): harness-validated net-of-12bps multi-regime GO
(accrued carry > round-trip cost over realistic holds) BEFORE it is bound live.
Until then it is registered-but-dormant: ``bar_interval="1m"`` and NOT in any live
``strategies_enabled`` / ``allocator_regime_rules`` list. Flip to its slow interval
and enable only on a recorded GO verdict.
"""

from __future__ import annotations

from domain.types import Side
from strategy.base import BaseStrategy, ConditionStatus, Signal
from strategy.meta import StrategyMeta
from strategy.regime_classifier import REGIME_RANGE, REGIME_TRENDING
from strategy.regimes import RegimeFilter
from strategy.registry import register

SETUP_ID = "hl_funding_carry"

_BPS = 10_000.0
# The snapshot funding rate is the per-8h HL rate (domain/events.py, SPEC-009 S5.1).
_FUNDING_INTERVAL_HOURS = 8.0

_META = StrategyMeta(
    setup_id=SETUP_ID,
    display_name="Funding Carry (hold the paid side)",
    family="carry",
    # Carry is near-orthogonal to price regime; the allocator tag is advisory, the
    # strategy's own guard is the cost-clearing gate. RANGE + TRENDING both admit it.
    valid_regimes=(REGIME_RANGE, REGIME_TRENDING),
    capital_pct=0.30,
    management_profile_key=SETUP_ID,
    # B2 — registered-but-DORMANT pending the harness GO/NO-GO verdict (DOC-004).
    # 1m keeps the live 1m path byte-identical and the allocator never admits it
    # until the verdict + a slow interval are recorded. Carry needs a slow horizon
    # (funding accrues hourly) — the GO interval will be 1d / multi-day, not 1m.
    bar_interval="1m",
)


@register(_META)
class FundingCarryStrategy(BaseStrategy):
    """Funding-carry strategy: hold the paid side, gated by carry-vs-cost.

    Config keys (read via config.get with defaults):
      carry_hold_bars:        7      — expected hold in bars (carry accrual horizon)
      carry_round_trip_bps:   12.0   — honest round-trip cost the carry must clear
      carry_stop_atr_mult:    3.0    — ATR multiple for the (wide) stop hint
      carry_bar_interval_ms:  86400000 — bar window for slow-cadence sampling (#47); 1d
      confidence:             0.65   — confidence floor
      default_size:           1.0    — placeholder size; sizing is the risk agent's job
      spread_bps_lockout:     20.0   — passed through to RegimeFilter
      vol_lockout_atr_bps:    100.0  — passed through to RegimeFilter
    """

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self._regime = RegimeFilter(config)
        self._hold_bars: int = int(config.get("carry_hold_bars", 7))
        self._round_trip_bps: float = float(config.get("carry_round_trip_bps", 12.0))
        self._stop_atr_mult: float = float(config.get("carry_stop_atr_mult", 3.0))
        self._confidence: float = float(config.get("confidence", 0.65))
        self._default_size: float = float(config.get("default_size", 1.0))
        # Slow cadence (snag #47): one evaluation per bar window, never per WS tick.
        self._bar_interval_ms: int = int(config.get("carry_bar_interval_ms", 86_400_000))
        self._last_bar_bucket: int | None = None

    def on_bar(self, features: dict) -> Signal | None:
        """Evaluate one snapshot; return a carry LONG/SHORT signal or None.

        Order of checks (mandatory):
          1. volatility_lockout — always FIRST; True → None (does not touch state).
          2. Slow-cadence gate (snag #47): one evaluation per bar window.
          3. Read predicted funding; absent ⇒ silent (failure-safe).
          4. Side = the PAID side from the funding sign.
          5. Cost-clearing gate: expected accrued carry over the hold > round-trip cost.
          6. Emit an enriched Signal with an interval-aware ATR stop hint.
        """
        # 1. Mandatory volatility lockout — NEVER SKIP. Does not update any state.
        if self._regime.volatility_lockout(features):
            return None

        # 2. Slow cadence: one evaluation per bar window.
        if not self._is_new_bar(features):
            return None

        # 3. Predicted funding (B2 feed), falling back to the spot rate.
        rate = features.get("predicted_funding_rate")
        if rate is None:
            rate = features.get("funding_rate")
        if rate is None:
            return None  # feed not live yet → silent (failure-safe)
        try:
            rate = float(rate)
        except (TypeError, ValueError):
            return None
        if rate == 0.0:
            return None

        # 4. Hold the PAID side. rate>0 ⇒ longs pay shorts ⇒ SHORT collects.
        side = Side.SHORT if rate > 0.0 else Side.LONG

        # 5. Cost-clearing gate. Expected accrued carry over the hold (as a fraction
        #    of notional) vs the round-trip cost. The carry is symmetric in |rate|.
        expected_carry_frac = self._expected_carry_frac(rate)
        round_trip_frac = self._round_trip_bps / _BPS
        if expected_carry_frac < round_trip_frac:
            return None  # carry does not clear cost over the expected hold

        # 6. Build the enriched Signal with an interval-aware ATR stop hint.
        close = self._mark(features)
        atr = self._atr(features)
        stop_px = self._stop_px(side, close, atr)

        entry_conditions = [
            ConditionStatus(
                name="carry_vs_cost",
                computed=expected_carry_frac * _BPS,
                target=self._round_trip_bps,
                met=True,
            ),
        ]

        direction = "LONG" if side == Side.LONG else "SHORT"
        rationale = (
            f"Funding carry {direction}: rate={rate:+.6f}/8h, "
            f"expected carry over {self._hold_bars} bars="
            f"{expected_carry_frac * _BPS:.1f}bps > cost {self._round_trip_bps:.1f}bps"
        )

        return Signal(
            symbol=features.get("symbol", ""),
            side=side,
            size=self._default_size,
            confidence=self._confidence,
            setup_id=SETUP_ID,
            management_profile=self.management_profile_for(SETUP_ID),
            stop_px=stop_px,
            rationale=rationale,
            metadata={
                "funding_rate": rate,
                "expected_carry_bps": expected_carry_frac * _BPS,
                "round_trip_bps": self._round_trip_bps,
                "stop_px": stop_px,
            },
            exchange_ts=features.get("updated_ts_ms", 0) or 0,
            entry_conditions=entry_conditions,
        )

    # ------------------------------------------------------------------
    # Carry accrual + slow cadence
    # ------------------------------------------------------------------

    def _expected_carry_frac(self, rate: float) -> float:
        """Expected accrued carry over the hold as a fraction of notional.

        ``|rate|`` is per ``funding_interval_hours``; the hold spans
        ``hold_bars × bar_hours``. Carry frac = |rate| × hold_hours / interval_hours.
        """
        bar_hours = self._bar_interval_ms / (1000.0 * 3600.0)
        hold_hours = self._hold_bars * bar_hours
        return abs(rate) * (hold_hours / _FUNDING_INTERVAL_HOURS)

    def _is_new_bar(self, features: dict) -> bool:
        """True once per bar window (snag #47: never per WS tick / intra-bar)."""
        ts = features.get("updated_ts_ms")
        if not ts:
            return False
        bucket = int(ts) // self._bar_interval_ms
        if self._last_bar_bucket is not None and bucket <= self._last_bar_bucket:
            return False
        self._last_bar_bucket = bucket
        return True

    # ------------------------------------------------------------------
    # Price + stop helpers
    # ------------------------------------------------------------------

    def _mark(self, features: dict) -> float | None:
        close = features.get("mark_px")
        if close is None:
            close = features.get("oracle_px")
        return float(close) if close is not None else None

    def _atr(self, features: dict) -> float | None:
        atr = features.get("atr")
        if atr is None:
            atr = features.get("atr_1m")
        return float(atr) if atr is not None else None

    def _stop_px(self, side: Side, close: float | None, atr: float | None) -> float | None:
        """Interval-aware ATR stop hint. None when price/ATR absent (the risk
        agent's interval-aware plan decides — fail-safe)."""
        if close is None or atr is None or atr <= 0.0:
            return None
        distance = self._stop_atr_mult * atr
        return close - distance if side == Side.LONG else close + distance
