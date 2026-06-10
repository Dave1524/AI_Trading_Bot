"""Champion/challenger shadow evaluation of learner weights (Story 243).

Pure comparison functions (``comparison``, ``significance``) + a storage adapter
(``store``). The challenger runs in shadow on settled paper opportunities and is
promoted to champion only through the Story 242 provenance path when it wins
out-of-sample with statistical significance.
"""

from .comparison import WeightDecision, compare_pair, decide
from .shadow_sample import (
    COMPARISON_CHALLENGER_BETTER,
    COMPARISON_CHAMPION_BETTER,
    COMPARISON_TIE,
    ShadowSample,
)
from .significance import (
    ACTION_AWAIT,
    ACTION_DISCARD,
    ACTION_PROMOTE,
    PromotionDecision,
    evaluate_promotion,
    paired_sign_test,
)
from .store import (
    ENTRY_PROMOTION,
    ENTRY_REJECTION,
    ENTRY_SAMPLE,
    ActiveChallenger,
    ChallengerStore,
)

__all__ = [
    "WeightDecision",
    "compare_pair",
    "decide",
    "ShadowSample",
    "COMPARISON_CHALLENGER_BETTER",
    "COMPARISON_CHAMPION_BETTER",
    "COMPARISON_TIE",
    "PromotionDecision",
    "evaluate_promotion",
    "paired_sign_test",
    "ACTION_PROMOTE",
    "ACTION_DISCARD",
    "ACTION_AWAIT",
    "ActiveChallenger",
    "ChallengerStore",
    "ENTRY_SAMPLE",
    "ENTRY_PROMOTION",
    "ENTRY_REJECTION",
]
