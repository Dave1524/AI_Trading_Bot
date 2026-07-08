"""EWMAC — exponentially-weighted moving-average crossover trend (HTF re-basing epic B1).

The canonical fee-surviving systematic-futures trend edge: a normalized
fast-minus-slow EWMA crossover, scaled by recent volatility, long when the fast
EWMA leads and short when it lags. Naturally higher-timeframe (a few entries per
multi-day trend, not dozens of scalps), naturally cheap per unit of gross move,
and **bidirectional** — it supplies the short leg the structural book lacks.

Signal model:
  1. Sample ONE close per bar window (snag #47 — never per WS tick): live mark_px
     sits flat at integer-dollar granularity across sub-second ticks, which would
     bias the EWMAs. The bar window is ``updated_ts_ms // ewmac_bar_interval_ms``.
  2. Maintain two streaming EWMAs (fast/slow) off those closes.
  3. Forecast = (ema_fast - ema_slow) / vol_scale, where vol_scale is the recent
     volatility (ATR, falling back to a price fraction). Dividing by vol makes the
     raw crossover gap comparable across regimes and symbols (Carver's vol-scaled
     forecast): the SAME dollar gap in a high-ATR window yields a SMALLER forecast
     than in a low-ATR window.
  4. LONG when forecast >= +forecast_threshold; SHORT when forecast <= -threshold;
     otherwise no signal (chop / interleaving EWMAs produce a sub-threshold
     forecast → no whipsaw fire).

Stop hint: an interval-aware ATR stop a ``ewmac_stop_atr_mult`` × ATR below entry
(LONG) / above entry (SHORT). The risk agent's apply_stop_hint + the interval-aware
``min_atr_pct`` floor (16e4ffc) validate and widen it; once EWMAC is *triggered* on
its HTF bar the exit/fee stack is already correct (A1's point) — no new exit code.

Pure price → needs nothing new beyond A1. Reads ``atr`` (HTF generic snapshot key,
falling back to ``atr_1m`` for the 1m / backtest path) and ``mark_px`` (→ oracle_px).
Stateful: rolling EWMA state, silent during warmup, never raises.

Family: ``trend``. Valid regimes: TRENDING (the forecast sign gives the bidirectional
leg). Registered as a plugin (zero kernel change to add it).

VALIDATION (B1 gate — PASSED; see DOC-004 "[2026-06-23] — HTF re-basing Phase B1 —
EWMAC" for the verdict table): harness-validated net-of-12bps multi-regime **GO @
``bar_interval="1d"``, speed pair 64/256** — the only pair positive on the decisive
1d-2022 bear proxy on BOTH symbols (BTC +$236 / Sharpe +0.79; ETH OOS +$287 / +0.98).
SHIPPED and LIVE-ENABLED since 2026-06-23: in ``strategies_enabled`` (``run_hl.py``)
and the TRENDING/unknown ``allocator_regime_rules``, allocator-governed. Any change
to EWMAC behaviour or config (speed pair, threshold, interval, regime rules) is a NEW
strategy/edge brief and must re-clear the harness net of 12 bps — incl. the 1d-2022
bear proxy on both symbols — before live enablement; the B1 pass does not lapse to it.
"""

from __future__ import annotations

from domain.types import Side
from strategy.base import BaseStrategy, ConditionStatus, Signal
from strategy.meta import StrategyMeta
from strategy.regime_classifier import REGIME_TRENDING
from strategy.regimes import RegimeFilter
from strategy.registry import register

SETUP_ID = "hl_ewmac"


class _EWMA:
    """Minimal streaming EWMA: alpha = 2/(span+1), seeded at the first close.

    Self-contained (no features.ta dependency) so the strategy layer stays
    decoupled from the feature engine — mirrors v_reversal keeping its own
    rolling state. ``value`` is None until at least one close has been seen.
    """

    def __init__(self, span: int) -> None:
        self._alpha = 2.0 / (span + 1)
        self.value: float | None = None

    def update(self, close: float) -> float:
        if self.value is None:
            self.value = close
        else:
            self.value += self._alpha * (close - self.value)
        return self.value

_META = StrategyMeta(
    setup_id=SETUP_ID,
    display_name="EWMAC (vol-scaled EWMA crossover trend)",
    family="trend",
    # Systematic trend: the forecast sign is bidirectional, so it works wherever a
    # trend exists. TRENDING is the advisory allocator tag; the strategy's own guard
    # is the volatility lockout + the vol-scaled forecast threshold.
    valid_regimes=(REGIME_TRENDING,),
    capital_pct=0.30,
    management_profile_key=SETUP_ID,
    # B1 — GO @ 1d (harness verdict, net-of-12bps, slow 64/256 speed pair):
    #   BTC bear proxy (2021-06→2023-01): +$236, Sharpe +0.79 (the decisive test)
    #   ETH bear proxy (OOS):             +$287, Sharpe +0.98
    #   ETH full (OOS, 2017-2024):        +$826, Sharpe +0.78
    #   BTC full (2015-2024):             +$4200, Sharpe 3.88 (bull-flattered — judged
    #     on the bear proxy + ETH OOS per the A2 protocol, not the inflated BTC bull).
    # 64/256 is the ONLY speed pair non-negative in the bear proxy on BOTH symbols;
    # 16/64 and 48/192 are bear-negative. See DOC-004. Evaluated once per daily bar
    # close; 1m path byte-identical for remaining strategies. Paper-soak before scaling.
    bar_interval="1d",
)


@register(_META)
class EWMACStrategy(BaseStrategy):
    """EWMAC vol-scaled EWMA-crossover trend strategy.

    Config keys (all read via config.get(...) with defaults):
      ewmac_fast_span:        64     — fast EWMA span (bars); B1 GO pair = 64/256
      ewmac_slow_span:        256    — slow EWMA span (bars)
      ewmac_forecast_threshold: 0.50 — |forecast| must clear this to fire
      ewmac_stop_atr_mult:    2.0    — ATR multiple for the stop-hint distance
      ewmac_bar_interval_ms:  86400000 — bar window for close sampling (#47); 1d.
                                       (60_000 = 1m for unit tests / a 1m binding.)
      confidence:             0.65   — confidence floor (dynamic scales above it)
      confidence_dynamic:     True   — scale confidence by forecast strength
      confidence_ceiling:     0.92
      default_size:           1.0    — placeholder size; sizing is the risk agent's job
      spread_bps_lockout:     20.0   — passed through to RegimeFilter
      vol_lockout_atr_bps:    100.0  — passed through to RegimeFilter
    """

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self._regime = RegimeFilter(config)
        self._fast_span: int = int(config.get("ewmac_fast_span", 64))
        self._slow_span: int = int(config.get("ewmac_slow_span", 256))
        self._threshold: float = float(config.get("ewmac_forecast_threshold", 0.50))
        self._stop_atr_mult: float = float(config.get("ewmac_stop_atr_mult", 2.0))
        self._confidence: float = float(config.get("confidence", 0.65))
        self._confidence_dynamic: bool = bool(config.get("confidence_dynamic", True))
        self._confidence_ceiling: float = float(config.get("confidence_ceiling", 0.92))
        self._default_size: float = float(config.get("default_size", 1.0))
        # Streaming EWMAs over bar closes, each seeded at the first close (no warmup
        # ramp distortion). Self-contained so the strategy layer stays decoupled.
        self._ema_fast = _EWMA(self._fast_span)
        self._ema_slow = _EWMA(self._slow_span)
        # Snag #47: one close per bar window, never per WS tick. Default 1d (the
        # GO interval); unit tests / a 1m binding pass 60_000.
        self._bar_interval_ms: int = int(config.get("ewmac_bar_interval_ms", 86_400_000))
        self._last_bar_bucket: int | None = None
        # Count sampled bars so warmup is silent until the slow EWMA is meaningful.
        self._bars_seen: int = 0

    def seed_rolling_state(self, bars: list[tuple[int, float]]) -> None:
        """Warm EWMA state from historical bar closes (A3 startup warmup).

        Replays (open_ts_ms, close) pairs through the same snag-#47 bucket
        dedup used by on_bar so the EWMA cursor and _bars_seen are correct
        when the first live bar arrives. No signal is emitted.
        """
        for open_ts_ms, close in sorted(bars):
            bucket = open_ts_ms // self._bar_interval_ms
            if self._last_bar_bucket is not None and bucket <= self._last_bar_bucket:
                continue
            self._last_bar_bucket = bucket
            self._ema_fast.update(close)
            self._ema_slow.update(close)
            self._bars_seen += 1

    def on_bar(self, features: dict) -> Signal | None:
        """Evaluate one snapshot; return a LONG/SHORT EWMAC signal or None.

        Order of checks (mandatory):
          1. volatility_lockout — always FIRST; True → None (does not touch state).
          2. Sample one close per bar window (snag #47); warmup guard until the slow
             EWMA spans enough bars.
          3. Vol-scaled forecast = (ema_fast - ema_slow) / vol_scale.
          4. Threshold gate: |forecast| >= threshold classifies side, else None.
          5. Emit an enriched Signal with an interval-aware ATR stop hint.
        """
        # 1. Mandatory volatility lockout — NEVER SKIP. Does not update any state.
        if self._regime.volatility_lockout(features):
            return None

        # 2. Sample one close per bar window (never per tick); warmup guard.
        close = self._accumulate_bar_close(features)
        if close is None:
            return None
        # Warmup: until the slow EWMA has spanned at least slow_span bars, the
        # crossover is not yet meaningful. Silent (no signal, no error).
        if self._bars_seen < self._slow_span:
            return None

        ema_fast = self._ema_fast.value
        ema_slow = self._ema_slow.value
        if ema_fast is None or ema_slow is None:
            return None

        # 3. Vol-scaled forecast. vol_scale: prefer the HTF/1m ATR; fall back to a
        #    price fraction so a missing ATR never divides by zero / errors.
        vol_scale = self._vol_scale(features, close)
        if vol_scale <= 0.0:
            return None
        forecast = (ema_fast - ema_slow) / vol_scale

        # 4. Threshold gate → side.
        if forecast >= self._threshold:
            side = Side.LONG
        elif forecast <= -self._threshold:
            side = Side.SHORT
        else:
            return None  # chop / interleaving EWMAs → no whipsaw fire

        # 5. Build the enriched Signal with an interval-aware ATR stop hint.
        atr = self._atr(features)
        stop_px = self._stop_px(side, close, atr)

        entry_conditions = [
            ConditionStatus(
                name="ewmac_forecast",
                computed=forecast,
                target=self._threshold if side == Side.LONG else -self._threshold,
                met=True,
            ),
        ]

        direction = "LONG" if side == Side.LONG else "SHORT"
        rationale = (
            f"EWMAC {direction}: forecast={forecast:+.3f} "
            f"(fast {self._fast_span} {'>' if side == Side.LONG else '<'} slow {self._slow_span}, "
            f"vol-scaled), |f|>={self._threshold:.2f}"
            + (f", stop={stop_px:.4f}" if stop_px is not None else "")
        )

        return Signal(
            symbol=features.get("symbol", ""),
            side=side,
            size=self._default_size,
            confidence=self._signal_confidence(forecast),
            setup_id=SETUP_ID,
            management_profile=self.management_profile_for(SETUP_ID),
            stop_px=stop_px,
            rationale=rationale,
            metadata={
                "forecast": forecast,
                "ema_fast": ema_fast,
                "ema_slow": ema_slow,
                "vol_scale": vol_scale,
                "stop_px": stop_px,
            },
            exchange_ts=features.get("updated_ts_ms", 0) or 0,
            entry_conditions=entry_conditions,
        )

    # ------------------------------------------------------------------
    # Bar-close accumulation (snag #47) + EWMA advance
    # ------------------------------------------------------------------

    def _accumulate_bar_close(self, features: dict) -> float | None:
        """Append one close per bar window to both EWMAs; return that close, else None.

        Snag #47: sample the first tick of each bar window (updated_ts_ms floored to
        the interval), never every WS tick. A same/earlier bucket (intra-bar tick or
        a backward clock step) is ignored.
        """
        bucket = self._bar_bucket(features)
        if bucket is None:
            return None
        if self._last_bar_bucket is not None and bucket <= self._last_bar_bucket:
            return None
        close = features.get("mark_px")
        if close is None:
            close = features.get("oracle_px")
        if close is None:
            return None
        self._last_bar_bucket = bucket
        close = float(close)
        self._ema_fast.update(close)
        self._ema_slow.update(close)
        self._bars_seen += 1
        return close

    def _bar_bucket(self, features: dict) -> int | None:
        """Bar-window index for this snapshot (updated_ts_ms // interval), or None."""
        ts = features.get("updated_ts_ms")
        if not ts:
            return None
        return int(ts) // self._bar_interval_ms

    # ------------------------------------------------------------------
    # Volatility scaling + stop
    # ------------------------------------------------------------------

    def _atr(self, features: dict) -> float | None:
        """ATR for the bound interval: the HTF generic ``atr`` key, falling back to
        ``atr_1m`` (the 1m / backtest snapshot key). None when neither is present."""
        atr = features.get("atr")
        if atr is None:
            atr = features.get("atr_1m")
        return float(atr) if atr is not None else None

    def _vol_scale(self, features: dict, close: float) -> float:
        """Volatility scale for the forecast denominator.

        Prefer ATR (the natural per-bar volatility). When ATR is absent (warmup),
        fall back to a 1% price fraction so the forecast is still comparable and the
        division never errors. Always strictly positive on a valid close.
        """
        atr = self._atr(features)
        if atr is not None and atr > 0.0:
            return atr
        return abs(close) * 0.01

    def _stop_px(self, side: Side, close: float, atr: float | None) -> float | None:
        """Interval-aware ATR stop hint: ``stop_atr_mult`` × ATR beyond entry in the
        loss direction. None when ATR is absent (let the risk agent's planner decide —
        fail-safe, the interval-aware ATR plan still applies)."""
        if atr is None or atr <= 0.0:
            return None
        distance = self._stop_atr_mult * atr
        return close - distance if side == Side.LONG else close + distance

    def _signal_confidence(self, forecast: float) -> float:
        """Confidence scaled by forecast strength above the threshold, in
        ``[confidence, confidence_ceiling]``. Fixed floor when dynamic is off."""
        if not self._confidence_dynamic:
            return self._confidence
        span = max(self._threshold, 1e-9)
        excess = (abs(forecast) - self._threshold) / span
        excess = 0.0 if excess < 0.0 else (1.0 if excess > 1.0 else excess)
        return self._confidence + (self._confidence_ceiling - self._confidence) * excess
