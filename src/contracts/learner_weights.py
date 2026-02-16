"""Learner weights contract (SPEC-006). Redis hash shape for learner:weights:current."""

from dataclasses import dataclass

# Hash fields for learner:weights:current
WEIGHT_TA = "ta"
WEIGHT_NARRATIVE = "narrative"
WEIGHT_LEARNER = "learner"
WEIGHT_KEYS = (WEIGHT_TA, WEIGHT_NARRATIVE, WEIGHT_LEARNER)


@dataclass
class LearnerWeights:
    """Weights for signal fusion: ta, narrative, learner. Sum need not equal 1."""
    ta: float
    narrative: float
    learner: float

    def to_redis_hash(self) -> dict[str, str]:
        return {
            WEIGHT_TA: str(self.ta),
            WEIGHT_NARRATIVE: str(self.narrative),
            WEIGHT_LEARNER: str(self.learner),
        }

    @classmethod
    def from_redis_hash(cls, data: dict[str, str]) -> "LearnerWeights":
        return cls(
            ta=float(data.get(WEIGHT_TA, 1.0)),
            narrative=float(data.get(WEIGHT_NARRATIVE, 0.0)),
            learner=float(data.get(WEIGHT_LEARNER, 0.0)),
        )
