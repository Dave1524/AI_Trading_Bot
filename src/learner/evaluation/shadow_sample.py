"""Paired champion/challenger shadow sample (Story 243).

One settled out-of-sample opportunity scored under both the active champion
weights and the staged challenger weights, with the realized outcome and a
pair-level win/loss-agreement label. Pure data — no Redis or SQLite concerns.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

COMPARISON_CHALLENGER_BETTER = "challenger_better"
COMPARISON_CHAMPION_BETTER = "champion_better"
COMPARISON_TIE = "tie"
VALID_COMPARISONS = (
    COMPARISON_CHALLENGER_BETTER,
    COMPARISON_CHAMPION_BETTER,
    COMPARISON_TIE,
)


@dataclass(frozen=True)
class ShadowSample:
    """A single paired observation for champion-vs-challenger evaluation.

    opportunity_id is the trade id (``trade:log:{trade_id}``) so a re-run can
    deduplicate against already-recorded opportunities.
    """

    opportunity_id: str
    market_id: str
    regime: str | None
    setup_id: str
    ts: float
    champion_id: str
    challenger_id: str
    champion_decision: bool
    champion_confidence: float
    challenger_decision: bool
    challenger_confidence: float
    outcome: str
    pnl_pct: float
    comparison: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ShadowSample":
        return cls(
            opportunity_id=str(data["opportunity_id"]),
            market_id=str(data.get("market_id", "")),
            regime=data.get("regime"),
            setup_id=str(data.get("setup_id", "unknown")),
            ts=float(data.get("ts", 0.0)),
            champion_id=str(data.get("champion_id", "")),
            challenger_id=str(data.get("challenger_id", "")),
            champion_decision=_as_bool(data.get("champion_decision", False)),
            champion_confidence=float(data.get("champion_confidence", 0.0)),
            challenger_decision=_as_bool(data.get("challenger_decision", False)),
            challenger_confidence=float(data.get("challenger_confidence", 0.0)),
            outcome=str(data.get("outcome", "")),
            pnl_pct=float(data.get("pnl_pct", 0.0)),
            comparison=str(data.get("comparison", COMPARISON_TIE)),
        )


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return bool(value)
