"""Strategist Agent — LLM-powered autonomous governor.

Runs every 30 min (Sonnet, ~$0.015/call) + every 6 hours major review (Opus).
If OpenRouter fails, skip (no changes applied).
"""

import logging
import time

from agents.base import BaseAgent
from agents.concerns import HeartbeatPublisher, SafeStateManager
from config.schema import GlobalConfig
from openrouter.routing import get_model_for_task_type
from redis_layer.client import RedisClient
from strategist.context_builder import build_strategist_context
from strategist.decision_parser import parse_decisions
from strategist.guardrails import validate_decisions
from strategist.param_applier import apply_decisions
from strategist.prompt_template import build_system_prompt, build_user_prompt

logger = logging.getLogger("polyscalper.agent.strategist")

STRATEGIST_INTERVAL_SEC = 30 * 60  # 30 minutes
MAJOR_REVIEW_INTERVAL_SEC = 6 * 3600  # 6 hours


class StrategistAgent(BaseAgent):
    """Strategist agent — analyzes performance and adjusts parameters via LLM."""

    AGENT_NAME = "strategist"

    def __init__(
        self,
        config: GlobalConfig,
        redis_client: RedisClient,
        storage_db=None,
        openrouter_wrapper=None,
    ) -> None:
        super().__init__(self.AGENT_NAME, config, redis_client)
        self._storage_db = storage_db
        self._openrouter = openrouter_wrapper
        self._last_major_review: float = 0.0
        self._strategist_config = getattr(config, "strategist", None)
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

    def _initialize(self) -> None:
        if self._openrouter is None:
            logger.info("[Strategist] No OpenRouter wrapper — will skip LLM calls")
        self._heartbeat.start()

    def _cleanup(self) -> None:
        self._heartbeat.stop()

    def run_cycle(self) -> None:
        """Run strategist review cycle."""
        now = time.time()
        is_major = (now - self._last_major_review) >= MAJOR_REVIEW_INTERVAL_SEC

        review_type = "major" if is_major else "regular"
        task_type = "strategy_major_review" if is_major else "strategy_review"

        try:
            context = build_strategist_context(
                self.redis_ops, storage_db=self._storage_db
            )

            system_prompt = build_system_prompt()
            user_prompt = build_user_prompt(context)

            if self._openrouter is None:
                logger.debug("[Strategist] No LLM available, skipping")
                return

            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]
            content, cost_usd, from_fallback = self._openrouter.complete(
                task_type=task_type,
                messages=messages,
            )

            # Failure-safe: on LLM fallback, apply no overrides (mirrors the no-LLM path).
            if from_fallback or content is None:
                logger.warning(
                    "[Strategist] LLM fallback (from_fallback=%s); no overrides applied",
                    from_fallback,
                )
                return

            decisions = parse_decisions(content)
            valid = validate_decisions(decisions)
            applied = apply_decisions(valid, self.redis_ops, storage_db=self._storage_db)

            self._write_audit_trail(
                task_type=task_type,
                review_type=review_type,
                cost_usd=cost_usd,
                prompt_summary=user_prompt,
                response_raw=content,
                valid=valid,
            )

            if is_major:
                self._last_major_review = now

            logger.info(
                "[Strategist] %s review: %d decisions parsed, %d valid, %d applied",
                review_type, len(decisions), len(valid), applied,
            )

        except Exception as e:
            logger.error("[Strategist] Cycle error: %s", e)

    def _write_audit_trail(
        self,
        *,
        task_type: str,
        review_type: str,
        cost_usd: float,
        prompt_summary: str,
        response_raw: str,
        valid: list,
    ) -> None:
        """Persist the strategist decision to SQLite (best-effort; never raises).

        ``OpenRouterWrapper.complete()`` returns only (content, cost, fallback), so
        token counts are unavailable and the model is resolved from routing config.
        """
        if self._storage_db is None:
            return
        try:
            from storage.strategist_repo import insert_strategist_decision

            insert_strategist_decision(
                self._storage_db,
                model=get_model_for_task_type(task_type, self.config.llm),
                prompt_tokens=0,
                completion_tokens=0,
                cost_usd=cost_usd,
                prompt_summary=prompt_summary[:500],
                response_raw=response_raw[:2000],
                decisions=[
                    {
                        "parameter_path": d.parameter_path,
                        "old_value": d.old_value,
                        "new_value": d.new_value,
                        "reason": d.reason,
                    }
                    for d in valid
                ],
                review_type=review_type,
            )
        except Exception as e:
            logger.warning("[Strategist] SQLite audit failed: %s", e)

    def _run_loop(self) -> None:
        """Strategist loop interval (30 min), not system cycle."""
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
                logger.error("[Strategist] Cycle error: %s", e)
                self._safe_state.enter(f"cycle_error: {e}")
                break
            elapsed = time.time() - cycle_start
            remaining = STRATEGIST_INTERVAL_SEC - elapsed
            if remaining > 0:
                self._shutdown_event.wait(timeout=remaining)

    def _wait_for_redis_reconnect(self) -> None:
        base_delay = self.config.system.redis_reconnect_base_delay_sec
        max_delay = self.config.system.redis_reconnect_max_delay_sec
        while not self._shutdown_event.is_set():
            if self.redis_client.reconnect(base_delay, max_delay):
                return
