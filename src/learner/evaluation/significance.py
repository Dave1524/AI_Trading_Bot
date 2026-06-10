"""Paired significance test + promotion gate for champion/challenger (Story 243).

A one-sided paired sign test (exact binomial) over the discordant shadow pairs —
pairs where exactly one of champion/challenger would have traded. Promotion
requires all of:

1. at least ``min_samples`` paired out-of-sample observations,
2. more challenger-better than champion-better discordant pairs,
3. that edge significant at ``alpha``.

PnL/R is recorded as evidence only — never the promotion criterion. The gate is
deliberately conservative: insufficient samples await more evidence; a challenger
that never diverges or fails significance is discarded and logged.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

from learner.evaluation.shadow_sample import (
    COMPARISON_CHALLENGER_BETTER,
    COMPARISON_CHAMPION_BETTER,
    ShadowSample,
)

ACTION_PROMOTE = "promote"
ACTION_DISCARD = "discard"
ACTION_AWAIT = "await_more_samples"

REASON_INSUFFICIENT = "insufficient_samples"
REASON_NO_DISCORDANT = "no_discordant_pairs"
REASON_NOT_SIGNIFICANT = "not_significant"
REASON_CHALLENGER_WORSE = "challenger_worse"
REASON_SIGNIFICANT = "significant_outperformance"


def _binom_sf_ge(k: int, n: int, p: float = 0.5) -> float:
    """P(X >= k) for X ~ Binomial(n, p). Exact; n is the (small) discordant count."""
    if n <= 0:
        return 1.0
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    return sum(
        math.comb(n, i) * (p**i) * ((1.0 - p) ** (n - i)) for i in range(k, n + 1)
    )


def paired_sign_test(challenger_wins: int, champion_wins: int) -> float:
    """One-sided p-value that the challenger beats the champion on discordant pairs.

    H0: a discordant pair is equally likely to favor either side (p=0.5). Returns
    P(X >= challenger_wins) under Binomial(n_discordant, 0.5).
    """
    n = challenger_wins + champion_wins
    return _binom_sf_ge(challenger_wins, n, 0.5)


@dataclass
class PromotionDecision:
    promote: bool
    action: str
    reason: str
    n_samples: int
    n_discordant: int
    challenger_wins: int
    champion_wins: int
    ties: int
    p_value: float
    alpha: float
    champion_mean_pnl: float
    challenger_mean_pnl: float
    challenger_id: str = ""
    regime: str | None = None
    window_first_ts: float | None = None
    window_last_ts: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _mean_pnl(samples: list[ShadowSample], *, side: str) -> float:
    participating = [
        s.pnl_pct
        for s in samples
        if (s.challenger_decision if side == "challenger" else s.champion_decision)
    ]
    if not participating:
        return 0.0
    return sum(participating) / len(participating)


def evaluate_promotion(
    samples: list[ShadowSample],
    *,
    min_samples: int,
    alpha: float,
    challenger_id: str = "",
    regime: str | None = None,
) -> PromotionDecision:
    """Decide whether to promote, discard, or await more evidence for a challenger."""
    n = len(samples)
    challenger_wins = sum(1 for s in samples if s.comparison == COMPARISON_CHALLENGER_BETTER)
    champion_wins = sum(1 for s in samples if s.comparison == COMPARISON_CHAMPION_BETTER)
    ties = n - challenger_wins - champion_wins
    n_discordant = challenger_wins + champion_wins
    p_value = paired_sign_test(challenger_wins, champion_wins)
    timestamps = [s.ts for s in samples]

    decision = PromotionDecision(
        promote=False,
        action=ACTION_AWAIT,
        reason=REASON_INSUFFICIENT,
        n_samples=n,
        n_discordant=n_discordant,
        challenger_wins=challenger_wins,
        champion_wins=champion_wins,
        ties=ties,
        p_value=p_value,
        alpha=alpha,
        champion_mean_pnl=_mean_pnl(samples, side="champion"),
        challenger_mean_pnl=_mean_pnl(samples, side="challenger"),
        challenger_id=challenger_id,
        regime=regime,
        window_first_ts=min(timestamps) if timestamps else None,
        window_last_ts=max(timestamps) if timestamps else None,
    )

    if n < min_samples:
        return decision  # await more samples; promotion rejected for now
    if n_discordant == 0:
        decision.action = ACTION_DISCARD
        decision.reason = REASON_NO_DISCORDANT
        return decision
    if challenger_wins <= champion_wins:
        decision.action = ACTION_DISCARD
        decision.reason = REASON_CHALLENGER_WORSE
        return decision
    if p_value < alpha:
        decision.promote = True
        decision.action = ACTION_PROMOTE
        decision.reason = REASON_SIGNIFICANT
        return decision
    decision.action = ACTION_DISCARD
    decision.reason = REASON_NOT_SIGNIFICANT
    return decision
