"""Meta-Learner and Backtester agent (SPEC-006).

Reads trade log from Executor (SQLite preferred, Redis fallback),
updates weights (bounded), runs Monte Carlo, circuit breaker on divergence.
Writes learner:weights:current, learner:health.
Async — not on critical path.
"""

import json
import logging
import time

from agents.base import BaseAgent
from agents.concerns import HeartbeatPublisher, SafeStateManager
from config.overrides import apply_overrides
from config.schema import GlobalConfig
from observability.latency_writer import LatencyWriter
from storage.database import DatabaseManager
from contracts import LearnerWeights, TradeLog, TradeOutcome
from redis_layer.client import RedisClient
from redis_layer.keys import (
    learner_weights_current,
    learner_weights_current_regime,
    learner_weights_default,
    learner_weights_history,
    learner_weights_per_setup,
    learner_baseline,
    learner_gate_state,
    learner_health,
    system_regime_current,
)
from redis_layer.operations import RedisOperations
from risk.trade_log_reader import get_trade_log_entries_since, get_trade_logs_since
from learner import (
    compute_per_setup_weight_updates,
    compute_weight_update,
    run_monte_carlo,
    should_revert,
    run_baseline_backtest,
)
from learner.provenance import (
    SQLITE_INSERT,
    build_weight_update_provenance,
    sqlite_insert_values,
    weights_from_history_entry,
)
from learner.evaluation import (
    ACTION_AWAIT,
    ENTRY_PROMOTION,
    ENTRY_REJECTION,
    ActiveChallenger,
    ChallengerStore,
    ShadowSample,
    WeightDecision,
    compare_pair,
    evaluate_promotion,
)
from learner.gating import STATUS_REVERT, GateState, evaluate_gate
from utils.time import now_timestamp

logger = logging.getLogger("polyscalper.agent.learner")

LEARNER_LOOP_INTERVAL_SEC = 60
LOOKBACK_SEC = 7 * 24 * 3600  # 7 days

# Canonical Polymarket regime labels (Story 232). MUST match the keys of
# weight_updater.REGIME_BASELINES and the values system:regime:current.regime
# emits. NOT the HL 3-state set (Story 231 uses hl:regime:current:{symbol}).
REGIME_LABELS = ("trending_up", "trending_down", "ranging", "volatile", "unknown")


class MetaLearnerAgent(BaseAgent):
    """Meta-Learner agent — weight calibration from trade outcomes, Monte Carlo, circuit breaker."""

    def __init__(self, config: GlobalConfig, redis_client: RedisClient, storage_db=None) -> None:
        super().__init__(name="learner", config=config, redis_client=redis_client)
        self._learning = config.learning
        self._storage_db = storage_db
        self._latency_db = DatabaseManager(config.storage.sqlite_path)
        self._latency_db.initialize()
        self.latency_writer = LatencyWriter(self.redis_ops, self._latency_db)
        sys_cfg = config.system
        self._heartbeat = HeartbeatPublisher(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            status_callback=lambda: self._status,
            interval_sec=sys_cfg.heartbeat_interval_sec,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        self._safe_state = SafeStateManager(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        # Story 243: champion/challenger shadow evaluation (off unless challenger_enabled).
        self._challenger_store = ChallengerStore(self.redis_ops, storage_db=self._storage_db)

    def _initialize(self) -> None:
        """Ensure cold-start weights exist if key empty.

        Story 232: seed the default profile into learner:weights:default and into
        each per-regime key, while keeping the legacy aggregate seed (back-compat).
        The whole block is guarded so a Redis hiccup never blocks heartbeat start.
        """
        try:
            cold = LearnerWeights(
                ta=self._learning.ta_default,
                narrative=self._learning.narrative_default,
                learner=self._learning.learner_default,
            )
            data = self.redis_ops.hash_get(learner_weights_current())
            if not data:
                self.redis_ops.hash_set(learner_weights_current(), cold.to_redis_hash())
                self._write_health(baseline_win_rate=0.53, frozen=False, last_update_trade_count=0)
            # Seed the cold-start default profile (idempotent — only when empty).
            if not self.redis_ops.hash_get(learner_weights_default()):
                self.redis_ops.hash_set(learner_weights_default(), cold.to_redis_hash())
            # Seed each per-regime key from the default profile when empty.
            for regime_label in REGIME_LABELS:
                if not self.redis_ops.hash_get(learner_weights_current_regime(regime_label)):
                    self.redis_ops.hash_set(
                        learner_weights_current_regime(regime_label), cold.to_redis_hash()
                    )
        except Exception as e:
            logger.warning("[learner] Init: %s", e)
        self._heartbeat.start()

    def _cleanup(self) -> None:
        self._heartbeat.stop()

    def _get_current_regime(self) -> str | None:
        """Read current regime from Redis."""
        try:
            raw = self.redis_ops.string_get(system_regime_current())
            if raw:
                data = json.loads(raw)
                return data.get("regime")
        except Exception:
            pass
        return None

    def _get_sqlite_stats(self) -> dict | None:
        """Get enriched stats from SQLite if available."""
        if self._storage_db is None:
            return None
        try:
            from storage import trade_repo
            since = now_timestamp() - LOOKBACK_SEC
            return {
                "win_rate": trade_repo.get_win_rate(self._storage_db, since_ts=since),
                "by_hour": trade_repo.get_performance_by_hour(self._storage_db, since_ts=since),
                "by_regime": trade_repo.get_performance_by_regime(self._storage_db, since_ts=since),
                "by_setup": trade_repo.get_performance_by_setup(self._storage_db, since_ts=since),
                "total_trades": trade_repo.get_trade_count(self._storage_db),
            }
        except Exception as e:
            logger.warning("[learner] SQLite stats failed: %s", e)
            return None

    def run_cycle(self) -> None:
        """Read trade log, update weights (bounded), check circuit breaker (AC-05)."""
        cycle_id = f"cycle_{int(time.time() * 1000)}"
        try:
            with self.latency_writer.track_stage(cycle_id, "learner_agent", "backtesting"):
                since = now_timestamp() - LOOKBACK_SEC
                trade_entries = get_trade_log_entries_since(self.redis_ops, since, max_keys=500)
                logs = [log for _, log in trade_entries]

            # AGT-01: emit a cumulative resolved-trade counter on EVERY cycle so the
            # narrative activation gate has a signal that advances from trade #1.
            # (last_update_trade_count only moves at the 50-trade weight-update
            # boundary; on a cold session no other health field advances before
            # trade 50, so a threshold-only change would be a no-op.) Resolved =
            # filled, non-ABSTAIN — same predicate as weight_updater._win_rate.
            # Read-modify-write merges only this field into learner:health so the
            # no-update path (trades 1-49) still advances it without disturbing
            # baseline_win_rate / frozen / last_update_trade_count.
            resolved_count = sum(
                1 for t in logs if t.filled and t.outcome != TradeOutcome.ABSTAIN
            )
            existing_health = self._read_health()
            existing_health["resolved_trade_count"] = resolved_count
            existing_health.setdefault("agent", "learner")
            existing_health["timestamp"] = now_timestamp()
            self.redis_ops.string_set(learner_health(), json.dumps(existing_health))

            if not logs:
                return

            # Story 232: read the active regime FIRST so the weight read/write is
            # regime-scoped (was previously read after `current`).
            regime = self._get_current_regime()
            current = self._get_weights_for_regime(regime)
            health = self._read_health()

            if health.get("frozen", False):
                if self._check_resume(logs, health):
                    self._write_health(
                        baseline_win_rate=health.get("baseline_win_rate", 0.53),
                        frozen=False,
                        last_update_trade_count=health.get("last_update_trade_count", 0),
                        resolved_trade_count=resolved_count,
                    )
                return

            config = apply_overrides(self.config, self.redis_ops)

            # Circuit breaker check (AC-06)
            baseline_wr = health.get("baseline_win_rate", 0.53)
            if should_revert(logs[-100:], baseline_wr, config):
                self._revert_weights(current, regime=regime)
                self._write_health(
                    baseline_win_rate=baseline_wr,
                    frozen=True,
                    last_update_trade_count=health.get("last_update_trade_count", 0),
                    reason="circuit_breaker",
                    resolved_trade_count=resolved_count,
                )
                return

            # Story 244: drift/regime gate on learner ADAPTATION only. Deterministic
            # safety (circuit breaker above; risk caps / stale-data halt / kill switch
            # elsewhere) already ran and is never gated here. A tripped gate pauses (keep
            # weights) or reverts (restore previous via the Story 242 path) — never promotes.
            if self._adaptation_gated(raw_regime_payload=self.redis_ops.string_get(system_regime_current()),
                                      config=config, current=current, regime=regime):
                return

            # Weight update (AC-04) with regime awareness
            with self.latency_writer.track_stage(cycle_id, "learner_agent", "weight_calibration"):
                last_n = health.get("last_update_trade_count", 0)
                result, new_last = compute_weight_update(current, logs, config, last_n, regime=regime)

            # Story 243: when challenger evaluation is enabled, a qualifying update is
            # staged as a challenger and the champion stays FROZEN until a significance
            # gate passes — "learning falsifiable before it affects capital". Promotion
            # writes the champion through the Story 242 provenance path. The deterministic
            # circuit-breaker revert above already ran and is never gated by this branch.
            if getattr(config.learning, "challenger_enabled", False):
                self._run_challenger_evaluation(
                    trade_entries=trade_entries,
                    current=current,
                    config=config,
                    regime=regime,
                    update_result=result,
                    new_last=new_last,
                    baseline_wr=baseline_wr,
                    resolved_count=resolved_count,
                )
                return

            if result is not None:
                # Story 232: write the per-regime key (or aggregate when regime is
                # None/unknown), then UNCONDITIONALLY mirror to the aggregate
                # learner:weights:current. The mirror is LOAD-BEARING — every
                # consumer (Executor, strategist, dashboard) reads only the
                # aggregate and knows nothing of per-regime keys. Never drop it.
                self.redis_ops.hash_set(
                    self._weights_key_for_regime(regime), result.to_redis_hash()
                )
                self.redis_ops.hash_set(learner_weights_current(), result.to_redis_hash())
                provenance = build_weight_update_provenance(
                    previous_weights=current,
                    new_weights=result,
                    trade_entries=trade_entries,
                    config=config,
                    regime=regime,
                    trigger="weight_update",
                )
                # OUT OF SCOPE (Story 232): per-setup / history stay GLOBAL, not per-regime.
                self._append_history(
                    result, trigger="weight_update", provenance=provenance
                )
                if getattr(config.learning, "per_setup_weights_enabled", True):
                    # OUT OF SCOPE (Story 232): per-setup / history stay GLOBAL, not per-regime.
                    per_setup_updates = compute_per_setup_weight_updates(current, logs, config)
                    for setup_id, setup_weights in per_setup_updates.items():
                        try:
                            self.redis_ops.hash_set(
                                learner_weights_per_setup(setup_id),
                                setup_weights.to_redis_hash(),
                            )
                        except Exception as e:
                            logger.warning(
                                "[learner] Per-setup weight write failed for %s: %s",
                                setup_id,
                                e,
                            )
                if getattr(
                    config.learning,
                    "cost_model_slippage_validation_enabled",
                    True,
                ):
                    try:
                        from edge_model.slippage_validation import validate_slippage_assumptions
                        validate_slippage_assumptions(logs, config)
                    except Exception as e:
                        logger.warning("[learner] Slippage validation failed: %s", e)

                # Compute richer health payload
                sqlite_stats = self._get_sqlite_stats()
                extra = {}
                if sqlite_stats:
                    extra["sqlite_win_rate"] = sqlite_stats["win_rate"]
                    extra["total_trades_sqlite"] = sqlite_stats["total_trades"]
                    extra["by_regime"] = sqlite_stats["by_regime"]
                    extra["by_setup"] = sqlite_stats["by_setup"]

                self._write_health(
                    baseline_win_rate=baseline_wr,
                    frozen=False,
                    last_update_trade_count=new_last,
                    regime=regime,
                    extra=extra,
                    resolved_trade_count=resolved_count,
                )
        except Exception as e:
            logger.error("[learner] Cycle error: %s", e)

    def _weights_key_for_regime(self, regime: str | None) -> str:
        """Per-regime weights key, or the legacy aggregate key when regime is
        None or an unknown label (back-compat / failure-safe: a malformed
        system:regime:current payload must never create a junk key)."""
        if regime in REGIME_LABELS:
            return learner_weights_current_regime(regime)
        return learner_weights_current()

    def _get_weights_for_regime(self, regime: str | None) -> LearnerWeights:
        """Read the active regime's weights; fall back to the default seed, then
        to cold start. Replaces _get_current_weights."""
        data = self.redis_ops.hash_get(self._weights_key_for_regime(regime))
        if data:
            return LearnerWeights.from_redis_hash(data)
        default_data = self.redis_ops.hash_get(learner_weights_default())
        if default_data:
            return LearnerWeights.from_redis_hash(default_data)
        return LearnerWeights(
            ta=self._learning.ta_default,
            narrative=self._learning.narrative_default,
            learner=self._learning.learner_default,
        )

    def _read_health(self) -> dict:
        try:
            raw = self.redis_ops.string_get(learner_health())
            if raw:
                return json.loads(raw)
        except Exception as e:
            logger.debug("[learner] Read health: %s", e)
        return {}

    def _write_health(
        self,
        baseline_win_rate: float = 0.53,
        frozen: bool = False,
        last_update_trade_count: int = 0,
        reason: str | None = None,
        regime: str | None = None,
        extra: dict | None = None,
        resolved_trade_count: int = 0,
    ) -> None:
        # AGT-01: resolved_trade_count is a cumulative count of resolved trades
        # (filled, non-ABSTAIN) that advances from trade #1 — unlike
        # last_update_trade_count, which only moves at the learning_update_interval
        # (50-trade) weight-update boundary. The narrative activation gate reads it
        # so it can open within the first 5 trades of a cold session.
        payload = {
            "baseline_win_rate": baseline_win_rate,
            "frozen": frozen,
            "last_update_trade_count": last_update_trade_count,
            "resolved_trade_count": resolved_trade_count,
            "timestamp": now_timestamp(),
            "agent": "learner",
        }
        if reason:
            payload["reason"] = reason
        if regime:
            payload["regime"] = regime
        if extra:
            payload.update(extra)
        self.redis_ops.string_set(learner_health(), json.dumps(payload))

    def _check_resume(self, logs: list, health: dict) -> bool:
        """Return True if N stable trades passed to resume after circuit breaker."""
        n_required = self._learning.circuit_breaker_stable_trades_to_resume
        last_update = health.get("last_update_trade_count", 0)
        current_count = len(logs)
        # Trade count regressed (restart or 7-day window slide): allow resume if we
        # have at least N stable trades in the current window.
        if current_count < last_update:
            return current_count >= n_required
        return current_count - last_update >= n_required

    def _revert_weights(self, current: LearnerWeights, regime: str | None = None) -> None:
        """Revert to previous history entry or cold start.

        Story 232: scope the write to the active regime key (or aggregate when
        regime is None/unknown) AND mirror to the aggregate learner:weights:current
        (load-bearing mirror — see run_cycle). History stays GLOBAL — it is the
        only revert source available.
        """
        try:
            # OUT OF SCOPE (Story 232): per-setup / history stay GLOBAL, not per-regime.
            hist = self.redis_ops.list_range(learner_weights_history(), -2, -1)
            if hist:
                prev = weights_from_history_entry(hist[0])
                target = LearnerWeights(
                    ta=float(prev.get("ta", current.ta)),
                    narrative=float(prev.get("narrative", current.narrative)),
                    learner=float(prev.get("learner", current.learner)),
                )
            else:
                target = LearnerWeights(
                    ta=self._learning.ta_default,
                    narrative=self._learning.narrative_default,
                    learner=self._learning.learner_default,
                )
            self.redis_ops.hash_set(
                self._weights_key_for_regime(regime), target.to_redis_hash()
            )
            self.redis_ops.hash_set(learner_weights_current(), target.to_redis_hash())
        except Exception as e:
            logger.warning("[learner] Revert failed: %s", e)

    # ------------------------------------------------------------------
    # Story 243: champion/challenger shadow evaluation
    # ------------------------------------------------------------------
    def _run_challenger_evaluation(
        self,
        *,
        trade_entries: list[tuple[str, TradeLog]],
        current: LearnerWeights,
        config,
        regime: str | None,
        update_result: LearnerWeights | None,
        new_last: int,
        baseline_wr: float,
        resolved_count: int,
    ) -> None:
        """Stage / sample / gate the challenger. The champion is mutated ONLY by a
        passed promotion gate; every other path leaves learner:weights:current alone."""
        active = self._challenger_store.get_active_challenger()
        if active is None:
            if update_result is not None:
                self._stage_challenger(
                    current, update_result, trade_entries, config, regime, new_last, resolved_count, baseline_wr
                )
            return

        new_samples = self._accumulate_shadow_samples(active, trade_entries, config)
        samples = self._challenger_store.get_samples(active.challenger_id)
        decision = evaluate_promotion(
            samples,
            min_samples=int(getattr(config.learning, "challenger_min_samples", 30)),
            alpha=float(getattr(config.learning, "challenger_significance_alpha", 0.05)),
            challenger_id=active.challenger_id,
            regime=active.regime,
        )
        self._resolve_challenger_decision(
            active, decision, config, regime, baseline_wr, resolved_count, new_samples
        )

    def _stage_challenger(
        self,
        current: LearnerWeights,
        candidate: LearnerWeights,
        trade_entries: list[tuple[str, TradeLog]],
        config,
        regime: str | None,
        new_last: int,
        resolved_count: int,
        baseline_wr: float,
    ) -> None:
        provenance = build_weight_update_provenance(
            previous_weights=current,
            new_weights=candidate,
            trade_entries=trade_entries,
            config=config,
            regime=regime,
            trigger="challenger_staged",
        )
        last_ts, last_id = self._last_resolved_boundary(trade_entries)
        challenger = ActiveChallenger(
            challenger_id=provenance["update_id"],
            weights=candidate,
            champion_weights=current,
            regime=regime,
            staged_after_ts=last_ts,
            staged_after_trade_id=last_id,
            staged_at=now_timestamp(),
            champion_id=self._latest_history_update_id() or "cold_start",
            provenance=provenance,
        )
        self._challenger_store.stage_challenger(challenger)
        # Advance last_update_trade_count so the next cycle does not re-stage every loop.
        self._write_health(
            baseline_win_rate=baseline_wr,
            frozen=False,
            last_update_trade_count=new_last,
            regime=regime,
            reason="challenger_staged",
            resolved_trade_count=resolved_count,
        )
        logger.info(
            "[learner] Challenger staged id=%s regime=%s — champion frozen, shadow eval begins",
            challenger.challenger_id,
            regime,
        )

    def _accumulate_shadow_samples(
        self,
        active: ActiveChallenger,
        trade_entries: list[tuple[str, TradeLog]],
        config,
    ) -> int:
        """Record paired samples for out-of-sample settled trades. Returns new count."""
        min_conf = float(getattr(config.risk, "min_confidence_threshold", 0.58))
        now = now_timestamp()
        recorded = 0
        for trade_id, log in trade_entries:
            if not log.filled or log.outcome == TradeOutcome.ABSTAIN:
                continue
            if log.timestamp_placed <= active.staged_after_ts:
                continue  # in-sample (occurred at/before the challenger was staged)
            if trade_id in active.sampled_opportunity_ids:
                continue
            sample = self._build_shadow_sample(active, trade_id, log, min_conf)
            if self._challenger_store.record_sample(active, sample, now=now):
                recorded += 1
        return recorded

    def _build_shadow_sample(
        self,
        active: ActiveChallenger,
        trade_id: str,
        log: TradeLog,
        min_conf: float,
    ) -> ShadowSample:
        # The champion took this trade on live paper data => it participated. The
        # realized trade log does not carry the entry signal components, so the
        # challenger decision is derived from the only honest fact available: the
        # challenger differs from the champion solely in weight components that
        # fuse_signal does not consume (the learner weight), so on an already-taken
        # trade it would have made the same participate decision. Richer per-opportunity
        # snapshots that let the decisions diverge are a documented follow-up; the pure
        # comparison engine already supports them. The pair is labelled by the same
        # realized-score rule the significance test consumes.
        champion = WeightDecision(decision=True, confidence=min_conf, direction=log.direction)
        challenger = WeightDecision(
            decision=self._challenger_shares_fusion_decision(active),
            confidence=min_conf,
            direction=log.direction,
        )
        comparison = compare_pair(champion, challenger, log.pnl_pct)
        return ShadowSample(
            opportunity_id=trade_id,
            market_id=log.market_id,
            regime=active.regime,
            setup_id=log.setup_id,
            ts=log.timestamp_placed,
            champion_id=active.champion_id,
            challenger_id=active.challenger_id,
            champion_decision=champion.decision,
            champion_confidence=champion.confidence,
            challenger_decision=challenger.decision,
            challenger_confidence=challenger.confidence,
            outcome=log.outcome.value,
            pnl_pct=log.pnl_pct,
            comparison=comparison,
        )

    @staticmethod
    def _challenger_shares_fusion_decision(active: ActiveChallenger) -> bool:
        """True when the challenger would make the champion's participate decision.

        fuse_signal consumes only the ta/narrative weights; when those match the
        champion's, a taken trade is taken identically. Returns True in that case.
        """
        champ = active.champion_weights
        chal = active.weights
        return champ.ta == chal.ta and champ.narrative == chal.narrative

    def _resolve_challenger_decision(
        self,
        active: ActiveChallenger,
        decision,
        config,
        regime: str | None,
        baseline_wr: float,
        resolved_count: int,
        new_samples: int,
    ) -> None:
        now = now_timestamp()
        if decision.promote:
            self._challenger_store.record_decision(decision, ENTRY_PROMOTION, now=now)
            self._promote_challenger(active, decision, config, baseline_wr, resolved_count)
            self._challenger_store.clear_challenger()
            return
        if decision.action == ACTION_AWAIT:
            # Promotion rejected for now (insufficient samples). Record the reason only
            # when fresh evidence arrived this cycle so the ledger tracks progress, not noise.
            if new_samples > 0:
                self._challenger_store.record_decision(decision, ENTRY_REJECTION, now=now)
            return
        # Terminal discard (no divergence / challenger worse / not significant).
        self._challenger_store.record_decision(decision, ENTRY_REJECTION, now=now)
        self._challenger_store.clear_challenger()
        logger.info(
            "[learner] Challenger discarded id=%s reason=%s (n=%d, %d vs %d discordant)",
            active.challenger_id,
            decision.reason,
            decision.n_samples,
            decision.challenger_wins,
            decision.champion_wins,
        )

    def _promote_challenger(
        self,
        active: ActiveChallenger,
        decision,
        config,
        baseline_wr: float,
        resolved_count: int,
    ) -> None:
        """Promote the challenger to champion through the Story 242 provenance path."""
        target = active.weights
        provenance = build_weight_update_provenance(
            previous_weights=active.champion_weights,
            new_weights=target,
            trade_entries=[],
            config=config,
            regime=active.regime,
            trigger="challenger_promotion",
            extra={
                "challenger_id": active.challenger_id,
                "champion_id": active.champion_id,
                "promotion_reason": decision.reason,
                "n_samples": decision.n_samples,
                "n_discordant": decision.n_discordant,
                "challenger_wins": decision.challenger_wins,
                "champion_wins": decision.champion_wins,
                "p_value": decision.p_value,
                "alpha": decision.alpha,
            },
        )
        self.redis_ops.hash_set(self._weights_key_for_regime(active.regime), target.to_redis_hash())
        self.redis_ops.hash_set(learner_weights_current(), target.to_redis_hash())
        self._append_history(target, trigger="challenger_promotion", provenance=provenance)
        self._write_health(
            baseline_win_rate=baseline_wr,
            frozen=False,
            last_update_trade_count=self._read_health().get("last_update_trade_count", 0),
            regime=active.regime,
            reason="challenger_promoted",
            resolved_trade_count=resolved_count,
        )
        logger.info(
            "[learner] Challenger PROMOTED id=%s regime=%s reason=%s p=%.4g",
            active.challenger_id,
            active.regime,
            decision.reason,
            decision.p_value,
        )

    @staticmethod
    def _last_resolved_boundary(
        trade_entries: list[tuple[str, TradeLog]],
    ) -> tuple[float, str | None]:
        resolved = [
            (tid, log)
            for tid, log in trade_entries
            if log.filled and log.outcome != TradeOutcome.ABSTAIN
        ]
        if not resolved:
            return now_timestamp(), None
        resolved.sort(key=lambda item: item[1].timestamp_placed)
        return resolved[-1][1].timestamp_placed, resolved[-1][0]

    def _latest_history_update_id(self) -> str | None:
        try:
            entries = self.redis_ops.list_range(learner_weights_history(), -1, -1)
            if entries:
                return json.loads(entries[0]).get("update_id")
        except Exception:
            return None
        return None

    # ------------------------------------------------------------------
    # Story 244: drift/regime gate on learner adaptation
    # ------------------------------------------------------------------
    def _adaptation_gated(
        self,
        *,
        raw_regime_payload: str | None,
        config,
        current: LearnerWeights,
        regime: str | None,
    ) -> bool:
        """Evaluate + persist the gate. Returns True (and pauses/reverts) when blocked."""
        gate = evaluate_gate(raw_regime_payload, self._read_gate_state(), config)
        gate.ts = now_timestamp()
        self._write_gate_state(gate)
        if not gate.is_blocking:
            return False
        if gate.status == STATUS_REVERT:
            self._gate_revert(current, regime, gate.reason)
        logger.warning(
            "[learner] adaptation gated: status=%s reason=%s regime=%s drift=%.4g",
            gate.status,
            gate.reason,
            gate.regime,
            gate.drift_score,
        )
        return True

    def _read_gate_state(self) -> GateState | None:
        try:
            raw = self.redis_ops.string_get(learner_gate_state())
            if raw:
                return GateState.from_json(raw)
        except Exception as e:
            logger.debug("[learner] gate state read: %s", e)
        return None

    def _write_gate_state(self, gate: GateState) -> None:
        try:
            self.redis_ops.string_set(learner_gate_state(), gate.to_json())
        except Exception as e:
            logger.debug("[learner] gate state write: %s", e)

    def _gate_revert(self, current: LearnerWeights, regime: str | None, reason: str) -> None:
        """Restore the previous weight set and record it through the Story 242 path."""
        hist = self.redis_ops.list_range(learner_weights_history(), -2, -1)
        if hist:
            prev = weights_from_history_entry(hist[0])
            target = LearnerWeights(
                ta=float(prev.get("ta", current.ta)),
                narrative=float(prev.get("narrative", current.narrative)),
                learner=float(prev.get("learner", current.learner)),
            )
        else:
            target = LearnerWeights(
                ta=self._learning.ta_default,
                narrative=self._learning.narrative_default,
                learner=self._learning.learner_default,
            )
        self.redis_ops.hash_set(self._weights_key_for_regime(regime), target.to_redis_hash())
        self.redis_ops.hash_set(learner_weights_current(), target.to_redis_hash())
        provenance = build_weight_update_provenance(
            previous_weights=current,
            new_weights=target,
            trade_entries=[],
            config=self.config,
            regime=regime,
            trigger="gate_revert",
            extra={"gate_reason": reason},
        )
        self._append_history(target, trigger="gate_revert", provenance=provenance)
        logger.warning(
            "[learner] gate revert: restored prior weights (reason=%s regime=%s)", reason, regime
        )

    def _append_history(
        self,
        w: LearnerWeights,
        trigger: str = "weight_update",
        provenance: dict | None = None,
    ) -> None:
        raw = json.dumps(w.to_redis_hash())
        payload = provenance or {
            "update_id": None,
            "ts": now_timestamp(),
            "regime": None,
            "trigger": trigger,
            "previous_weights_json": None,
            "weights_json": raw,
            "new_weights_json": raw,
            "window_first_trade_id": None,
            "window_last_trade_id": None,
            "window_first_ts": None,
            "window_last_ts": None,
            "trade_count": None,
            "train_count": None,
            "holdout_count": None,
            "train_win_rate": None,
            "holdout_win_rate": None,
            "baseline_win_rate": None,
        }
        payload["trigger"] = trigger
        try:
            self.redis_ops.list_push(learner_weights_history(), json.dumps(payload))
            # Keep last 100 entries
            self.redis_ops.list_trim(learner_weights_history(), -100, -1)
        except Exception as e:
            logger.debug("[learner] Append history Redis: %s", e)

        if self._storage_db is not None:
            try:
                self._storage_db.execute(
                    SQLITE_INSERT,
                    sqlite_insert_values(payload),
                )
                self._storage_db.commit()
            except Exception as e:
                logger.debug("[learner] Append history SQLite: %s", e)

    def run_monte_carlo_cycle(self) -> tuple[float, float, bool]:
        """Run Monte Carlo for go-live gate. Call periodically or on demand."""
        since = now_timestamp() - LOOKBACK_SEC
        logs = get_trade_logs_since(self.redis_ops, since, max_keys=500)
        return run_monte_carlo(logs, n_sims=1000)

    def run_baseline_backtest_cycle(self) -> dict:
        """Run baseline backtester (AC-03)."""
        return run_baseline_backtest(n_bars=500)

    def _run_loop(self) -> None:
        """Learner loop interval (60s), not system cycle."""
        while self._running and not self._shutdown_event.is_set():
            cycle_start = time.time()
            if not self.redis_client.ping():
                self._pause()
                self._wait_for_redis_reconnect()
                self._resume()
                continue
            try:
                self.run_cycle()
            except Exception as e:
                logger.error("[learner] Cycle error: %s", e)
                self._safe_state.enter(f"cycle_error: {e}")
                break
            elapsed = time.time() - cycle_start
            remaining = LEARNER_LOOP_INTERVAL_SEC - elapsed
            if remaining > 0:
                self._shutdown_event.wait(timeout=remaining)

    def _wait_for_redis_reconnect(self) -> None:
        base_delay = self.config.system.redis_reconnect_base_delay_sec
        max_delay = self.config.system.redis_reconnect_max_delay_sec
        while not self._shutdown_event.is_set():
            if self.redis_client.reconnect(base_delay, max_delay):
                return
