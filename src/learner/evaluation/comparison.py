"""Pure pair scoring for champion/challenger shadow evaluation (Story 243).

Reuses the real executor fusion (``executor.fusion.fuse_signal``) to derive each
weight set's decision + confidence on an opportunity, then labels the pair by
realized win/loss agreement. No side effects, no Redis, no order placement — the
challenger never reaches the executor.

Pair scoring rule: a side's realized contribution on an opportunity is the
realized ``pnl_pct`` if that side would have traded, else 0. The pair is
``challenger_better`` when the challenger's realized score exceeds the champion's,
``champion_better`` when the reverse, otherwise ``tie``. Discordant pairs (one
side trades, the other abstains) are what the significance test consumes.
"""

from __future__ import annotations

from dataclasses import dataclass

from contracts import LearnerWeights, NarrativeSignal, StrategySignal
from executor.fusion import fuse_signal
from learner.evaluation.shadow_sample import (
    COMPARISON_CHALLENGER_BETTER,
    COMPARISON_CHAMPION_BETTER,
    COMPARISON_TIE,
)


@dataclass(frozen=True)
class WeightDecision:
    """What a weight set would have decided on one opportunity."""

    decision: bool  # would participate (place the trade)
    confidence: float
    direction: str | None


def decide(
    weights: LearnerWeights,
    ta_signal: StrategySignal | None,
    narrative_signal: NarrativeSignal | None,
    min_confidence_threshold: float,
) -> WeightDecision:
    """Decision + confidence for a weight set on a live signal, via real fusion."""
    fused = fuse_signal(ta_signal, narrative_signal, weights, min_confidence_threshold)
    return WeightDecision(
        decision=fused.direction is not None,
        confidence=fused.confidence,
        direction=fused.direction,
    )


def _realized_score(decision: bool, pnl_pct: float) -> float:
    return pnl_pct if decision else 0.0


def compare_pair(
    champion: WeightDecision,
    challenger: WeightDecision,
    pnl_pct: float,
) -> str:
    """Label a pair by realized win/loss agreement (challenger vs champion)."""
    champion_score = _realized_score(champion.decision, pnl_pct)
    challenger_score = _realized_score(challenger.decision, pnl_pct)
    if challenger_score > champion_score:
        return COMPARISON_CHALLENGER_BETTER
    if champion_score > challenger_score:
        return COMPARISON_CHAMPION_BETTER
    return COMPARISON_TIE
