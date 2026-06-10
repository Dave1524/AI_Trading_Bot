"""Drift/regime gate on learner adaptation (Story 244).

A pure guard evaluated before any weight mutation. It can pause learning (keep
current weights) or signal a revert (restore the previous weight set through the
Story 242 path) when a regime shift or input drift breaches a configured
threshold. It is fail-safe: a regime payload that is present but malformed always
pauses.

This gate decides ONLY whether learning may adapt. It never touches deterministic
risk caps, the daily-loss cap, the drawdown circuit breaker, ``system:data_stale``,
or kill switches — those run outside the learning loop and are never learnable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

STATUS_OK = "ok"
STATUS_PAUSE = "pause"
STATUS_REVERT = "revert"

REASON_STABLE = "stable"
REASON_DISABLED = "gate_disabled"
REASON_MALFORMED = "regime_payload_malformed"
REASON_LOW_CONFIDENCE = "low_regime_confidence"
REASON_REGIME_SHIFT = "regime_shift"
REASON_DRIFT = "drift_breach"


@dataclass
class GateState:
    status: str
    reason: str
    regime: str | None
    drift_score: float
    action: str
    ref_regime: str | None = None
    ref_atr_pct: float | None = None
    ts: float = 0.0

    @property
    def is_blocking(self) -> bool:
        return self.status in (STATUS_PAUSE, STATUS_REVERT)

    def to_json(self) -> str:
        return json.dumps(
            {
                "status": self.status,
                "reason": self.reason,
                "regime": self.regime,
                "drift_score": self.drift_score,
                "action": self.action,
                "ref_regime": self.ref_regime,
                "ref_atr_pct": self.ref_atr_pct,
                "ts": self.ts,
            }
        )

    @classmethod
    def from_json(cls, raw: str) -> "GateState":
        data = json.loads(raw)
        return cls(
            status=str(data.get("status", STATUS_OK)),
            reason=str(data.get("reason", REASON_STABLE)),
            regime=data.get("regime"),
            drift_score=float(data.get("drift_score", 0.0)),
            action=str(data.get("action", STATUS_PAUSE)),
            ref_regime=data.get("ref_regime"),
            ref_atr_pct=data.get("ref_atr_pct"),
            ts=float(data.get("ts", 0.0)),
        )


@dataclass(frozen=True)
class _RegimePayload:
    present: bool
    malformed: bool
    regime: str | None
    atr_pct: float | None
    confidence: float | None


def _parse_regime(raw: str | None) -> _RegimePayload:
    """Distinguish absent (legacy / classifier off) from present-but-malformed.

    Absent key -> proceed on the aggregate path (regime=None). Present but
    unparseable or missing the regime field -> malformed -> fail safe.
    """
    if raw is None:
        return _RegimePayload(False, False, None, None, None)
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return _RegimePayload(True, True, None, None, None)
    if not isinstance(data, dict) or not data.get("regime"):
        return _RegimePayload(True, True, None, None, None)
    return _RegimePayload(
        present=True,
        malformed=False,
        regime=str(data["regime"]),
        atr_pct=_opt_float(data.get("atr_pct")),
        confidence=_opt_float(data.get("confidence")),
    )


def _opt_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def evaluate_gate(
    raw_regime: str | None,
    reference: GateState | None,
    config: Any,
) -> GateState:
    """Decide whether learner adaptation may proceed, pause, or revert."""
    learning = config.learning
    action = str(getattr(learning, "gate_action", STATUS_PAUSE)).lower()
    if action not in (STATUS_PAUSE, STATUS_REVERT):
        action = STATUS_PAUSE
    ref_regime = reference.ref_regime if reference else None
    ref_atr_pct = reference.ref_atr_pct if reference else None

    if not getattr(learning, "gate_enabled", True):
        payload = _parse_regime(raw_regime)
        return GateState(STATUS_OK, REASON_DISABLED, payload.regime, 0.0, action, ref_regime, ref_atr_pct)

    payload = _parse_regime(raw_regime)

    def blocked(reason: str, drift: float = 0.0) -> GateState:
        # Hold the previous reference on a blocked cycle so a persistent bad
        # regime keeps blocking instead of silently re-anchoring.
        return GateState(action, reason, payload.regime, drift, action, ref_regime, ref_atr_pct)

    if payload.malformed:
        # Always pause (never revert) on garbage — holding weights is the safest action.
        return GateState(STATUS_PAUSE, REASON_MALFORMED, None, 0.0, action, ref_regime, ref_atr_pct)

    min_conf = float(getattr(learning, "gate_min_regime_confidence", 0.0) or 0.0)
    if min_conf > 0.0 and payload.confidence is not None and payload.confidence < min_conf:
        return blocked(REASON_LOW_CONFIDENCE)

    if (
        bool(getattr(learning, "gate_pause_on_regime_change", False))
        and ref_regime is not None
        and payload.regime is not None
        and payload.regime != ref_regime
    ):
        return blocked(REASON_REGIME_SHIFT)

    drift_threshold = float(getattr(learning, "gate_drift_atr_pct_threshold", 0.0) or 0.0)
    if (
        drift_threshold > 0.0
        and payload.regime is not None
        and payload.regime == ref_regime
        and ref_atr_pct is not None
        and payload.atr_pct is not None
    ):
        drift_score = abs(payload.atr_pct - ref_atr_pct)
        if drift_score > drift_threshold:
            return blocked(REASON_DRIFT, drift=drift_score)

    # Stable: advance the reference to the current regime/atr for the next cycle.
    return GateState(
        STATUS_OK,
        REASON_STABLE,
        payload.regime,
        0.0,
        action,
        ref_regime=payload.regime if payload.regime is not None else ref_regime,
        ref_atr_pct=payload.atr_pct if payload.atr_pct is not None else ref_atr_pct,
    )
