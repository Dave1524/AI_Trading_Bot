"""Abrupte Ontsnapping — DoopieCash APA high-vol range-breakout + retest plugin.

Snag #48. North Star M1 second APA plugin. This strategy differs from hl_breakout
(ATR-compression → expansion) — it is a structural breakout of a **session range**
level that requires **high relative volume** on the break candle (the "abrupt"
qualifier) followed by a **retest of the broken level** for entry. The book's
trigger: an abrupt, impulsive move that clears the range boundary, then a measured
pullback to the broken level which then acts as support/resistance — "void retest".

Entry model (first-cut — breakout-retest continuation):
  1. Break: within the last ``lookback_bars`` a 1m bar's range_pct exceeded 1.0
     (close above range_high) — or fell below 0.0 (below range_low) — on HIGH
     volume (rel_volume_1m >= rel_volume_min). Record the break side + broken level.
  2. Retest: price pulls back within ``retest_band_bps`` of the broken level.
  3. Rejection confirm: l2_imbalance confirms the continuation side (>0 for LONG,
     <0 for SHORT).
  4. Entry in the break direction; stop_px just beyond the level (level − buffer for
     LONG; level + buffer for SHORT); targets=[] (risk agent's job).

Documented gaps (DoopieCash "De Abrupte Ontsnapping" — do NOT build now):
  - True structural S/R confluence (HTF key levels beyond session range).
  - Void-retest zone detection (exact bid–ask zone at the broken level).
  - Volume profile at the retest level.

Stateful: maintains a rolling deque of the most recent qualifying high-volume break
(side + broken level + bars-since-break). Returns None during warmup.
Mandatory volatility_lockout runs first.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from domain.types import Side
from strategy.base import BaseStrategy, ConditionStatus, Signal
from strategy.meta import StrategyMeta
from strategy.regime_classifier import REGIME_TRENDING, REGIME_VOLATILE
from strategy.regimes import RegimeFilter
from strategy.registry import register
from strategy.timeframe_params import resolve_timeframe_params
from strategy.vp_confluence import ARM_HVN, passes_vp_confluence

SETUP_ID = "hl_abrupte_ontsnapping"

_META = StrategyMeta(
    setup_id=SETUP_ID,
    display_name="Abrupte Ontsnapping (APA high-vol range break + retest)",
    family="apa",
    # APA: abrupt range break + retest. Works in trending and volatile tape where
    # structural levels matter. Family "apa" groups DoopieCash setups with v_reversal;
    # correlated via book method (structural-level entries), not regime or direction.
    valid_regimes=(REGIME_VOLATILE, REGIME_TRENDING),
    capital_pct=0.30,
    management_profile_key=SETUP_ID,
)

_BPS = 10_000.0  # 1 bps = price × 1 / 10_000


@dataclass
class _BreakRecord:
    """Rolling state: the most recent qualifying high-volume break."""

    side: Side          # LONG = up-break (above range_high); SHORT = down-break
    level: float        # the broken level price (range_high or range_low)
    bars_since: int     # bars elapsed since the break bar (aged each on_bar call)


@register(_META)
class AbrupteOntsnappingStrategy(BaseStrategy):
    """Abrupte Ontsnapping — APA high-vol range-break + retest.

    Config keys (all read via config.get(...) with defaults):
      rel_volume_min: 1.8          — rel_volume_1m must be >= this to qualify the break
      lookback_bars: 10            — how many bars a recorded break stays valid
      retest_band_bps: 15.0        — back-compat seed for retest_band_bps_floor (below)
      retest_band_bps_floor: 15.0  — lower bound on the retest band in bps (1m noise)
      k_retest: 0.25               — retest band = max(floor, k_retest × atr_pct_bps);
                                     auto-scales the band across 1m/1h/1d off ATR%
      level_buffer_bps: 10.0       — stop_px distance from the broken level (bps)
      imbalance_min: 0.05          — |l2_imbalance| must exceed this for direction gate
      confidence: 0.65             — fixed signal confidence
      default_size: 1.0            — placeholder size; position sizing is the risk agent's job
      spread_bps_lockout: 20.0     — passed through to RegimeFilter volatility_lockout
      vol_lockout_atr_bps: 100.0   — passed through to RegimeFilter volatility_lockout

    Params resolve through the timeframe overlay (``bar_interval`` +
    ``timeframe_params``) so a daily run can require higher relative volume; the
    live 1m path is a pure no-op fallback. The retest band is an ATR fraction,
    so it needs no per-interval constant — it widens with daily volatility.
    """

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        config = resolve_timeframe_params(config, SETUP_ID)
        self._regime = RegimeFilter(config)
        self._rel_volume_min: float = float(config.get("rel_volume_min", 1.8))
        self._lookback_bars: int = int(config.get("lookback_bars", 10))
        # ATR-fraction retest band: floor seeds from the legacy retest_band_bps so an
        # existing 1m config is unchanged when ATR is small (floor governs).
        self._retest_band_bps_floor: float = float(
            config.get("retest_band_bps_floor", config.get("retest_band_bps", 15.0))
        )
        self._k_retest: float = float(config.get("k_retest", 0.25))
        self._level_buffer_bps: float = float(config.get("level_buffer_bps", 10.0))
        self._imbalance_min: float = float(config.get("imbalance_min", 0.05))
        self._confidence: float = float(config.get("confidence", 0.65))
        self._default_size: float = float(config.get("default_size", 1.0))
        # VP confluence (flag-off): the broken level should flip to an HVN shelf —
        # DoopieCash "volume profile at the retest level". Fail-open when the shelf
        # is absent. See strategy/vp_confluence.py.
        self._vp_confluence_enabled: bool = bool(config.get("abrupte_vp_confluence", False))
        self._vp_band_floor_bps: float = float(config.get("vp_confluence_band_floor_bps", 20.0))
        self._vp_band_k: float = float(config.get("vp_confluence_band_k", 0.25))
        # Rolling break record — maxlen=1 (only the most recent qualifying break matters)
        self._break_record: _BreakRecord | None = None
        self._bar_count: int = 0  # total bars seen (for debugging / future use)

    def on_bar(self, features: dict) -> Signal | None:
        """Evaluate one feature snapshot; return a LONG/SHORT Signal or None.

        Order of checks (mandatory):
          1. volatility_lockout — always FIRST; True → None (does not touch state).
          2. Extract range_high, range_low, range_pct, rel_volume_1m — if any is None,
             the foundation is incomplete → return None (fail-safe; do NOT patch engine).
          3. Check for a new high-volume break → record if found (replaces prior record).
          4. Age (expire) any existing break record older than lookback_bars.
          5. Retest check: price within retest_band_bps of the broken level.
          6. l2_imbalance confirmation gate.
          7. Emit enriched Signal with stop_px, rationale, entry_conditions.
        """
        # 1. Mandatory volatility lockout — NEVER SKIP. Does not update break state.
        if self._regime.volatility_lockout(features):
            return None

        # 2. Foundation features — all required; None = incomplete feature engine snapshot.
        range_high = features.get("range_high")
        range_low = features.get("range_low")
        range_pct = features.get("range_pct")
        if range_high is None or range_low is None or range_pct is None:
            # HARD DEP: the structural-range-volume-features brief (Snag #47 dependency)
            # must populate these before this strategy can produce signals.
            return None

        rel_volume = features.get("rel_volume_1m")

        self._bar_count += 1

        # 3. Check for a new high-volume break this bar.
        #    range_pct > 1.0 → close above range_high (up-break).
        #    range_pct < 0.0 → close below range_low (down-break).
        if rel_volume is not None and rel_volume >= self._rel_volume_min:
            if range_pct > 1.0:
                # Up-break: record it (overwrite any prior record)
                self._break_record = _BreakRecord(
                    side=Side.LONG,
                    level=float(range_high),
                    bars_since=0,
                )
            elif range_pct < 0.0:
                # Down-break: record it
                self._break_record = _BreakRecord(
                    side=Side.SHORT,
                    level=float(range_low),
                    bars_since=0,
                )
        # Low-volume break or no break: do NOT record (AC4 — the high-vol qualifier
        # is mandatory; a drift across the level must not arm the strategy).

        # 4. Age and expire the break record.
        if self._break_record is not None:
            if self._break_record.bars_since >= self._lookback_bars:
                self._break_record = None  # expired — too old
            else:
                self._break_record = _BreakRecord(
                    side=self._break_record.side,
                    level=self._break_record.level,
                    bars_since=self._break_record.bars_since + 1,
                )

        # No armed break → no entry
        if self._break_record is None:
            return None

        # 5. Retest check: price must be within retest_band_bps of the broken level.
        mark_px = features.get("mark_px")
        if mark_px is None:
            mark_px = features.get("oracle_px")
        if mark_px is None:
            return None

        broken_level = self._break_record.level
        retest_band_bps = self._retest_band_bps(features, float(mark_px))
        band_distance = broken_level * retest_band_bps / _BPS
        distance_from_level = abs(float(mark_px) - broken_level)
        if distance_from_level > band_distance:
            return None  # price not in retest zone

        # 6. l2_imbalance confirmation — must align with break direction
        #    (skipped in price-action mode).
        side = self._break_record.side
        imbalance = features.get("l2_imbalance")
        if not self.imbalance_confirms(imbalance, side, self._imbalance_min):
            return None
        imbalance = 0.0 if imbalance is None else float(imbalance)

        # VP structural confluence (flag-off default) — "volume profile at the retest
        # level": the broken level should now be an HVN shelf. Suppress the retest
        # when a shelf is present but the level is not at it; fail-open when absent.
        if not passes_vp_confluence(
            features, side, broken_level,
            arm=ARM_HVN, enabled=self._vp_confluence_enabled,
            floor_bps=self._vp_band_floor_bps, k=self._vp_band_k,
        ):
            return None

        # 7. All conditions met — build enriched Signal.
        buffer_px = broken_level * self._level_buffer_bps / _BPS
        if side == Side.LONG:
            # Long: stop below the broken level (level acts as new support)
            stop_px = broken_level - buffer_px
        else:
            # Short: stop above the broken level (level acts as new resistance)
            stop_px = broken_level + buffer_px

        direction = "LONG" if side == Side.LONG else "SHORT"
        break_side_label = "up-break above range_high" if side == Side.LONG else "down-break below range_low"
        rationale = (
            f"Abrupte Ontsnapping {direction}: {break_side_label} "
            f"(level={broken_level:.4f}), retest within {retest_band_bps:.1f}bps, "
            f"l2_imbalance={imbalance:.3f} confirms"
        )

        imbalance_target = (
            self._imbalance_min if side == Side.LONG else -self._imbalance_min
        )
        entry_conditions = [
            ConditionStatus(
                name="high_vol_break_recorded",
                computed=float(self._break_record.bars_since),
                target=float(self._lookback_bars),
                met=True,
            ),
            ConditionStatus(
                name="retest_band_bps",
                computed=round(distance_from_level / (broken_level / _BPS), 4),
                target=retest_band_bps,
                met=True,
            ),
            ConditionStatus(
                name="l2_imbalance",
                computed=imbalance,
                target=imbalance_target,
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
                "broken_level": broken_level,
                "break_side": side.value,
                "bars_since_break": self._break_record.bars_since,
                "distance_from_level_bps": round(
                    distance_from_level / (broken_level / _BPS), 2
                ),
                "l2_imbalance": imbalance,
            },
            exchange_ts=features.get("updated_ts_ms", 0) or 0,
            entry_conditions=entry_conditions,
        )

    def _retest_band_bps(self, features: dict, price: float) -> float:
        """ATR-fraction retest band in bps: ``max(floor, k_retest × atr_pct)``.

        ``atr_pct`` (bps) = atr_1m / price × 10_000, the same definition the
        regime classifier uses. The band auto-scales across intervals — on a
        daily bar (large ATR%) it widens far past the 15 bps M1 floor, which is
        functionally impossible to retest at 1d. On warmup (no ATR / bad price)
        the floor governs, so the 1m path is unchanged.
        """
        atr_1m = features.get("atr_1m")
        if atr_1m is None or price <= 0:
            return self._retest_band_bps_floor
        atr_pct_bps = float(atr_1m) / price * _BPS
        return max(self._retest_band_bps_floor, self._k_retest * atr_pct_bps)
