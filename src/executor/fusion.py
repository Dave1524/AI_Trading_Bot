"""Signal fusion: weighted TA + optional Narrative; abstain if confidence below threshold."""

from dataclasses import dataclass

from contracts import BIAS_NEUTRAL, LearnerWeights, NarrativeSignal, StrategySignal


@dataclass
class FusedSignal:
    """Result of fusing TA and optional Narrative with learner weights."""

    direction: str | None  # YES | NO or None (abstain)
    confidence: float
    probability: float


def fuse_signal(
    ta_signal: StrategySignal | None,
    narrative_signal: NarrativeSignal | None,
    weights: LearnerWeights,
    min_confidence_threshold: float = 0.58,
) -> FusedSignal:
    """Fuse TA and optional Narrative signals with learner weights; one decision per market.

    - No TA signal -> abstain (direction=None).
    - When Narrative weight > 0: use Narrative only when TA and Narrative agree (same direction)
      or Narrative is NEUTRAL; otherwise treat narrative weight as 0 (DOC-001: do not allow
      LLM to bypass rule-based checks).
    - Fused confidence = weighted average of TA and Narrative confidence when both present
      and Narrative passes verification; otherwise TA confidence only.
    - If fused confidence <= min_confidence_threshold -> abstain.
    - Direction and probability come from TA signal when not abstaining.
    """
    if ta_signal is None:
        return FusedSignal(direction=None, confidence=0.0, probability=0.0)

    w_ta = weights.ta
    w_nar = weights.narrative
    ta_conf = ta_signal.confidence
    ta_prob = ta_signal.probability
    ta_direction = ta_signal.direction

    use_narrative = False
    if narrative_signal is not None and w_nar > 0:
        nar_bias = narrative_signal.bias
        if nar_bias == BIAS_NEUTRAL or nar_bias == ta_direction:
            use_narrative = True

    if use_narrative:
        nar_conf = narrative_signal.confidence
        total_w = w_ta + w_nar
        fused_confidence = (ta_conf * w_ta + nar_conf * w_nar) / total_w
    else:
        fused_confidence = ta_conf

    if fused_confidence <= min_confidence_threshold:
        return FusedSignal(direction=None, confidence=fused_confidence, probability=ta_prob)

    return FusedSignal(direction=ta_direction, confidence=fused_confidence, probability=ta_prob)
