"""Storage adapter for champion/challenger shadow evaluation (Story 243).

Redis holds the live state — the active challenger (``learner:challenger:current``)
and an evaluations ledger (``learner:challenger:evaluations``). SQLite, when
available, is the queryable durable source of truth for samples and decisions.

Sample recording is idempotent on ``(challenger_id, opportunity_id)`` via both the
in-payload sampled-id set and the SQLite UNIQUE constraint, so re-running a learner
cycle never double-counts an opportunity or double-promotes a challenger.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from contracts import LearnerWeights
from learner.evaluation.shadow_sample import ShadowSample
from learner.evaluation.significance import PromotionDecision
from redis_layer.keys import (
    learner_challenger_current,
    learner_challenger_evaluations,
)
from redis_layer.operations import RedisOperations

logger = logging.getLogger("polyscalper.learner.challenger_store")

ENTRY_SAMPLE = "sample"
ENTRY_PROMOTION = "promotion"
ENTRY_REJECTION = "rejection"

_INSERT_SAMPLE = """
INSERT OR IGNORE INTO challenger_shadow_samples (
    challenger_id, opportunity_id, market_id, regime, setup_id, ts, champion_id,
    champion_decision, champion_confidence, challenger_decision, challenger_confidence,
    outcome, pnl_pct, comparison, created_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_INSERT_DECISION = """
INSERT INTO challenger_decisions (
    challenger_id, regime, entry_type, action, reason, promote, n_samples, n_discordant,
    challenger_wins, champion_wins, ties, p_value, alpha, champion_mean_pnl,
    challenger_mean_pnl, window_first_ts, window_last_ts, ts, created_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


@dataclass
class ActiveChallenger:
    """The staged challenger currently under shadow evaluation."""

    challenger_id: str
    weights: LearnerWeights
    champion_weights: LearnerWeights
    regime: str | None
    staged_after_ts: float
    staged_after_trade_id: str | None
    staged_at: float
    champion_id: str = "champion"
    provenance: dict[str, Any] = field(default_factory=dict)
    sampled_opportunity_ids: set[str] = field(default_factory=set)

    def to_json(self) -> str:
        return json.dumps(
            {
                "challenger_id": self.challenger_id,
                "weights": self.weights.to_redis_hash(),
                "champion_weights": self.champion_weights.to_redis_hash(),
                "regime": self.regime,
                "staged_after_ts": self.staged_after_ts,
                "staged_after_trade_id": self.staged_after_trade_id,
                "staged_at": self.staged_at,
                "champion_id": self.champion_id,
                "provenance": self.provenance,
                "sampled_opportunity_ids": sorted(self.sampled_opportunity_ids),
            }
        )

    @classmethod
    def from_json(cls, raw: str) -> "ActiveChallenger":
        data = json.loads(raw)
        return cls(
            challenger_id=str(data["challenger_id"]),
            weights=LearnerWeights.from_redis_hash(data.get("weights", {})),
            champion_weights=LearnerWeights.from_redis_hash(data.get("champion_weights", {})),
            regime=data.get("regime"),
            staged_after_ts=float(data.get("staged_after_ts", 0.0)),
            staged_after_trade_id=data.get("staged_after_trade_id"),
            staged_at=float(data.get("staged_at", 0.0)),
            champion_id=str(data.get("champion_id", "champion")),
            provenance=data.get("provenance", {}) or {},
            sampled_opportunity_ids=set(data.get("sampled_opportunity_ids", []) or []),
        )


class ChallengerStore:
    """Persistence for the active challenger, shadow samples, and decisions."""

    def __init__(
        self,
        redis_ops: RedisOperations,
        storage_db: Any | None = None,
        max_evaluations: int = 500,
    ) -> None:
        self._redis = redis_ops
        self._db = storage_db
        self._max_evaluations = max_evaluations

    # --- active challenger ------------------------------------------------

    def stage_challenger(self, challenger: ActiveChallenger) -> None:
        self._redis.string_set(learner_challenger_current(), challenger.to_json())

    def get_active_challenger(self) -> ActiveChallenger | None:
        raw = self._redis.string_get(learner_challenger_current())
        if not raw:
            return None
        try:
            return ActiveChallenger.from_json(raw)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.warning("[challenger] Could not parse active challenger: %s", e)
            return None

    def clear_challenger(self) -> None:
        self._redis.delete(learner_challenger_current())

    # --- samples ----------------------------------------------------------

    def record_sample(self, challenger: ActiveChallenger, sample: ShadowSample, now: float) -> bool:
        """Persist a paired sample idempotently. Returns True if newly recorded."""
        if sample.opportunity_id in challenger.sampled_opportunity_ids:
            return False
        challenger.sampled_opportunity_ids.add(sample.opportunity_id)
        self.stage_challenger(challenger)
        self._append_evaluation({"type": ENTRY_SAMPLE, **sample.to_dict()})
        self._insert_sample_sqlite(sample, now)
        return True

    def get_samples(self, challenger_id: str) -> list[ShadowSample]:
        sqlite_samples = self._get_samples_sqlite(challenger_id)
        if sqlite_samples is not None:
            return sqlite_samples
        return self._get_samples_redis(challenger_id)

    # --- decisions --------------------------------------------------------

    def record_decision(
        self, decision: PromotionDecision, entry_type: str, now: float
    ) -> None:
        self._append_evaluation(
            {"type": entry_type, **decision.to_dict()}
        )
        self._insert_decision_sqlite(decision, entry_type, now)

    # --- redis helpers ----------------------------------------------------

    def _append_evaluation(self, entry: dict[str, Any]) -> None:
        try:
            self._redis.list_push(learner_challenger_evaluations(), json.dumps(entry))
            self._redis.list_trim(
                learner_challenger_evaluations(), -self._max_evaluations, -1
            )
        except Exception as e:  # never let evidence logging break the learner loop
            logger.warning("[challenger] evaluations append failed: %s", e)

    def _get_samples_redis(self, challenger_id: str) -> list[ShadowSample]:
        samples: list[ShadowSample] = []
        try:
            raw_entries = self._redis.list_range(learner_challenger_evaluations(), 0, -1)
        except Exception as e:
            logger.warning("[challenger] evaluations read failed: %s", e)
            return samples
        for raw in raw_entries:
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if data.get("type") != ENTRY_SAMPLE or data.get("challenger_id") != challenger_id:
                continue
            samples.append(ShadowSample.from_dict(data))
        return samples

    # --- sqlite helpers ---------------------------------------------------

    def _insert_sample_sqlite(self, sample: ShadowSample, now: float) -> None:
        if self._db is None:
            return
        try:
            self._db.execute(
                _INSERT_SAMPLE,
                (
                    sample.challenger_id,
                    sample.opportunity_id,
                    sample.market_id,
                    sample.regime,
                    sample.setup_id,
                    sample.ts,
                    sample.champion_id,
                    int(sample.champion_decision),
                    sample.champion_confidence,
                    int(sample.challenger_decision),
                    sample.challenger_confidence,
                    sample.outcome,
                    sample.pnl_pct,
                    sample.comparison,
                    now,
                ),
            )
            self._db.commit()
        except Exception as e:
            logger.warning("[challenger] sample sqlite insert failed: %s", e)

    def _get_samples_sqlite(self, challenger_id: str) -> list[ShadowSample] | None:
        if self._db is None:
            return None
        try:
            rows = self._db.execute(
                "SELECT * FROM challenger_shadow_samples WHERE challenger_id = ? ORDER BY ts ASC",
                (challenger_id,),
            ).fetchall()
        except Exception as e:
            logger.warning("[challenger] sample sqlite read failed: %s", e)
            return None
        return [
            ShadowSample(
                opportunity_id=row["opportunity_id"],
                market_id=row["market_id"] or "",
                regime=row["regime"],
                setup_id=row["setup_id"] or "unknown",
                ts=row["ts"],
                champion_id=row["champion_id"] or "",
                challenger_id=row["challenger_id"],
                champion_decision=bool(row["champion_decision"]),
                champion_confidence=row["champion_confidence"] or 0.0,
                challenger_decision=bool(row["challenger_decision"]),
                challenger_confidence=row["challenger_confidence"] or 0.0,
                outcome=row["outcome"] or "",
                pnl_pct=row["pnl_pct"] or 0.0,
                comparison=row["comparison"],
            )
            for row in rows
        ]

    def _insert_decision_sqlite(
        self, decision: PromotionDecision, entry_type: str, now: float
    ) -> None:
        if self._db is None:
            return
        try:
            self._db.execute(
                _INSERT_DECISION,
                (
                    decision.challenger_id,
                    decision.regime,
                    entry_type,
                    decision.action,
                    decision.reason,
                    int(decision.promote),
                    decision.n_samples,
                    decision.n_discordant,
                    decision.challenger_wins,
                    decision.champion_wins,
                    decision.ties,
                    decision.p_value,
                    decision.alpha,
                    decision.champion_mean_pnl,
                    decision.challenger_mean_pnl,
                    decision.window_first_ts,
                    decision.window_last_ts,
                    now,
                    now,
                ),
            )
            self._db.commit()
        except Exception as e:
            logger.warning("[challenger] decision sqlite insert failed: %s", e)
