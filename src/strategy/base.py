"""Base strategy interface and Signal dataclass for Hyperliquid strategies.

All strategies implement BaseStrategy.on_bar(features) -> Signal | None.
publish_signal() writes an emitted Signal to the Redis Stream hl:signals:{symbol}.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field

from domain.types import Side
from exits.management_profile import ManagementProfile, resolve_management_profile
from redis_layer.keys import hl_signals
from redis_layer.operations import RedisOperations


@dataclass
class ConditionStatus:
    """One entry-condition leaf evaluated by a strategy at the current bar (M2.3).

    Fields (all plain scalars — JSON-serializable, never raise):
        name:     condition identifier (e.g. "is_trend", "l2_imbalance", "compression")
        computed: the value the strategy observed (None during warmup)
        target:   the threshold it was compared against — MUST be the live strategy
                  instance attribute (e.g. self._imbalance_min), NOT a literal, so the
                  diagnostic reflects config changes. None when no scalar threshold.
        met:      whether this leaf passed. On a FIRED signal every leaf is True; this
                  view becomes a near-miss tool once the all-None follow-up lands.
    """

    name: str
    computed: float | None
    target: float | None
    met: bool


@dataclass
class Signal:
    """Trading signal emitted by a strategy.

    Fields:
        symbol:      Exchange asset symbol (e.g. "BTC")
        side:        LONG or SHORT
        size:        Placeholder order size in contracts (position sizing in HL-PR-09)
        confidence:  Strategy confidence in [0, 1]
        setup_id:    Strategy identifier (e.g. "hl_trend_continuation")
        metadata:    Diagnostic key/value pairs for logging
        exchange_ts: Snapshot timestamp in ms (from features["updated_ts_ms"])
        price:       Reference price (mark/oracle) at signal emission; None until enriched by the pipeline.
        management_profile: The strategy's declared exit behaviour (M0.5) —
                     stop style + TP split. None = legacy engine default.
        entry_conditions: Per-condition diagnostic (M2.3) — one ConditionStatus per
                     leaf the strategy evaluated (regime gate + entry checks). Built
                     from local vars in on_bar() (no extra feature reads). None when a
                     strategy emits none — publish_signal then omits the stream field.
        stop_px:     Trade-intent stop-price hint (M1) — the strategy's invalidation
                     price; None = let the risk agent's stop planner decide.
        targets:     Trade-intent take-profit price hints (M1), nearest-first;
                     empty = let the risk agent's target planner decide.
        rationale:   Short human-readable reason for the signal (M1); "" = none.
    """

    symbol: str
    side: Side
    size: float
    confidence: float
    setup_id: str
    metadata: dict = field(default_factory=dict)
    exchange_ts: int = 0
    price: float | None = None
    management_profile: ManagementProfile | None = None
    entry_conditions: list[ConditionStatus] | None = None
    stop_px: float | None = None
    targets: list[float] = field(default_factory=list)
    rationale: str = ""


class BaseStrategy(ABC):
    """Abstract base for all HL trading strategies.

    Subclasses implement on_bar(features) -> Signal | None.
    All strategy logic must:
      1. Check RegimeFilter.volatility_lockout() FIRST — mandatory, never skip.
      2. Check appropriate regime gate (is_trend / is_range).
      3. Evaluate entry conditions.
      4. Return Signal on match, None otherwise (never raise).
    """

    def __init__(self, config: dict) -> None:
        self.config = config
        # Price-action toggle (backtest Phase 1): when False, the microstructure
        # confirmation gates (l2_imbalance + spread/ATR volatility lockout) are
        # skipped so OHLC-only data with no order book can still emit signals.
        # Default True preserves the live path byte-for-byte.
        self._require_microstructure_gates: bool = bool(
            config.get("require_microstructure_gates", True)
        )

    def imbalance_confirms(
        self, imbalance: float | None, side: Side, imbalance_min: float
    ) -> bool:
        """Whether ``l2_imbalance`` confirms ``side`` — the shared microstructure gate.

        Live default (``require_microstructure_gates=True``): a None imbalance
        fails and the directional threshold applies. This is byte-identical to
        each strategy's prior inline ``imbalance is None`` / ``<= min`` /
        ``>= -min`` check (LONG confirms only on ``imbalance > min``; SHORT only
        on ``imbalance < -min``).

        Price-action mode (``False``): the confirmation is skipped (always
        passes), because OHLC-only sources expose no order book — see the
        backtest harness Phase 1 brief.
        """
        if not self._require_microstructure_gates:
            return True
        if imbalance is None:
            return False
        if side == Side.LONG:
            return imbalance > imbalance_min
        return imbalance < -imbalance_min

    def management_profile_for(self, setup_id: str) -> ManagementProfile | None:
        """The strategy's declared exit profile (M0.5) from config's
        ``management_profiles`` dict; None = legacy engine default."""
        return resolve_management_profile(self.config, setup_id)

    def seed_rolling_state(self, bars: list[tuple[int, float]]) -> None:
        """Warm a strategy's rolling state from historical bar closes.

        Called by the TA agent at init with HTF backfill data so stateful
        strategies (e.g. EWMAC) reach their warmup bar count immediately rather
        than accruing bars live over months. No signal is emitted here.

        Default is a no-op; stateful subclasses override.

        Args:
            bars: (open_ts_ms, close) pairs from the closed-candle sorted set,
                  in any order (implementations sort internally).
        """

    @abstractmethod
    def on_bar(self, features: dict) -> Signal | None:
        """Evaluate a feature snapshot and return a Signal or None.

        Args:
            features: Snapshot dict from OnlineFeatureEngine.get_snapshot().
                      All FEATURE_NAMES keys are present; values may be None during warmup.

        Returns:
            Signal if entry conditions and regime gate are met, else None.
        """


def _encode_entry_conditions(conditions: list[ConditionStatus]) -> str | None:
    """JSON-encode diagnostic entry conditions, or None if they will not serialize.

    On the <1s critical path: a non-serializable value (e.g. a numpy scalar) must
    never block signal publication, so an encoding error drops the diagnostic field.
    """
    try:
        return json.dumps([asdict(c) for c in conditions])
    except (TypeError, ValueError):
        return None


def publish_signal(redis_ops: RedisOperations, signal: Signal) -> None:
    """Publish a Signal to the Redis Stream hl:signals:{symbol}.

    Fields written (all as str for Redis Stream compatibility):
      exchange_ts, setup_id, side, confidence, symbol, price
      [+ management_profile as JSON, only when the strategy declared one (M0.5)]
      [+ entry_conditions as JSON, only when the strategy emitted any (M2.3)]

    Critical-path safety (M2.3): the entry_conditions field is one json.dumps of a
    small list of plain-scalar dicts — no I/O and no Redis read. Encoding is wrapped
    failure-safe (a non-serializable value drops the diagnostic, never raises / blocks
    the signal). The field is omitted when absent/empty, so the legacy field set is
    byte-identical and downstream consumers (HLSignalSource, risk agent) ignore it.
      [+ stop_px / targets (JSON array) / rationale (M1), each only when set]

    The M1 trade-intent fields are ADDITIVE: when a strategy leaves them unset the
    wire payload is byte-for-byte today's, so the existing HLSignalSource parser is
    unchanged. Consumers that want them opt in by reading the extra fields.
    """
    fields = {
        "exchange_ts": str(signal.exchange_ts),
        "setup_id": signal.setup_id,
        "side": signal.side.value,
        "confidence": str(signal.confidence),
        "symbol": signal.symbol,
        "price": str(signal.price or 0.0),
    }
    if signal.management_profile is not None:
        fields["management_profile"] = signal.management_profile.to_json()
    if signal.entry_conditions:
        encoded = _encode_entry_conditions(signal.entry_conditions)
        if encoded is not None:
            fields["entry_conditions"] = encoded
    if signal.stop_px is not None:
        fields["stop_px"] = str(signal.stop_px)
    if signal.targets:
        fields["targets"] = json.dumps(signal.targets)
    if signal.rationale:
        fields["rationale"] = signal.rationale
    redis_ops.stream_add(hl_signals(signal.symbol), fields, maxlen=1000)
