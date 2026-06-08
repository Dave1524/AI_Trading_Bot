"""OpenRouter wrapper — main API: complete(task_type, messages, ...) -> (content, cost, from_fallback)."""

import logging
import time
from collections.abc import Callable
from typing import Any, TypeVar

import requests

from alerting.sender import LogAlertSender
from config.schema import GlobalConfig, LLMConfig
from experiments.arm import assign_arm
from experiments.llm_call_log import record_llm_call
from openrouter.client import OpenRouterClient
from openrouter.feature_map import feature_for_task_type
from openrouter.routing import get_model_for_task_type
from openrouter.spend_tracker import DailySpendTracker
from redis_layer.operations import RedisOperations

logger = logging.getLogger("polyscalper.openrouter")

_MAX_RETRIES = 5
_ALERT_MIN_SEC = 5 * 60  # 5 minutes

_PayloadT = TypeVar("_PayloadT")


class OpenRouterWrapper:
    """Main entry point for OpenRouter LLM calls.

    Callers use complete() for regime_detection, sentiment, reflection.
    Returns (content, cost_usd, from_fallback). When from_fallback=True,
    content may be None; cost_usd=0; caller sets LLM weight 0.
    """

    def __init__(
        self,
        config: GlobalConfig,
        redis_ops: RedisOperations | None = None,
    ) -> None:
        self._config = config
        self._llm_config: LLMConfig = config.llm
        self._client = OpenRouterClient(self._llm_config)
        self._spend_tracker = DailySpendTracker(self._llm_config)
        self._first_failure_ts: float | None = None
        self._alert_emitted = False
        self._alert_sender = LogAlertSender()
        # Optional Redis handle for Story 227 llm_calls emission. None => no-op
        # (every existing construction site and all existing tests are unaffected).
        self._redis_ops = redis_ops

    def complete(
        self,
        task_type: str,
        messages: list[dict[str, Any]],
        max_tokens: int = 1024,
        temperature: float = 0.3,
        *,
        decision_id: str | None = None,
        feature: str | None = None,
    ) -> tuple[str | None, float, bool]:
        """Run chat completion for the given task type.

        Returns:
            (content, cost_usd, from_fallback)
            When from_fallback=True: content may be None; cost_usd=0.

        Story 227 (additive): when ``decision_id`` is provided, one record is
        emitted to ``system:metrics:llm_calls`` on both the successful and the
        cap-reached paths. ``experiment_feature`` defaults to ``task_type``.
        Emission is failure-isolated — it NEVER changes the return contract (LSP).
        """
        # Resolve which per-feature budget this task_type spends from (Story 226).
        budget_feature = feature_for_task_type(task_type)
        # The experiment feature taxonomy is independent of the budget taxonomy.
        experiment_feature = feature if feature is not None else task_type

        # Cap check before call — gated on this feature's budget only.
        if self._spend_tracker.is_at_cap(budget_feature):
            logger.warning(
                "LLM daily cap reached for feature=%s; returning fallback", budget_feature
            )
            self._emit_llm_call(decision_id, experiment_feature, 0.0)
            return None, 0.0, True

        model_id = get_model_for_task_type(task_type, self._llm_config)

        def _call() -> tuple[str, float]:
            content, cost_usd = self._client.complete(
                model_id=model_id,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            logger.info(
                "OpenRouter complete: task=%s feature=%s model=%s cost=%.6f",
                task_type,
                budget_feature,
                model_id,
                cost_usd,
            )
            return content, cost_usd

        payload, cost_usd, from_fallback = self._run_with_retries(_call, budget_feature)
        if not from_fallback:
            self._emit_llm_call(decision_id, experiment_feature, cost_usd)
        return payload, cost_usd, from_fallback

    def complete_with_tools(
        self,
        task_type: str,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        tool_choice: str = "auto",
        max_tokens: int = 1024,
        temperature: float = 0.3,
        decision_id: str | None = None,
        feature: str | None = None,
    ) -> tuple[dict | None, float, bool]:
        """Run a tool-calling chat completion for the given task type.

        Mirrors complete(): resolves budget_feature = feature_for_task_type(task_type);
        per-feature is_at_cap() short-circuits to (None, 0.0, True) with NO HTTP call;
        identical retry/backoff; spend_tracker.add(cost, budget_feature) on success;
        Story 227 _emit_llm_call on success and cap paths. Returns the assistant
        message dict (with tool_calls when present) instead of a content string;
        from_fallback=True (message None) on cap / timeout / non-retryable error.
        """
        budget_feature = feature_for_task_type(task_type)
        experiment_feature = feature if feature is not None else task_type

        if self._spend_tracker.is_at_cap(budget_feature):
            logger.warning(
                "LLM daily cap reached for feature=%s; returning fallback", budget_feature
            )
            self._emit_llm_call(decision_id, experiment_feature, 0.0)
            return None, 0.0, True

        model_id = get_model_for_task_type(task_type, self._llm_config)

        def _call() -> tuple[dict[str, Any], float]:
            msg, cost_usd = self._client.complete_with_tools(
                model_id=model_id,
                messages=messages,
                tools=tools,
                tool_choice=tool_choice,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            logger.info(
                "OpenRouter complete_with_tools: task=%s feature=%s model=%s cost=%.6f",
                task_type,
                budget_feature,
                model_id,
                cost_usd,
            )
            return msg, cost_usd

        payload, cost_usd, from_fallback = self._run_with_retries(_call, budget_feature)
        if not from_fallback:
            self._emit_llm_call(decision_id, experiment_feature, cost_usd)
        return payload, cost_usd, from_fallback

    def _run_with_retries(
        self,
        call: Callable[[], tuple[_PayloadT, float]],
        budget_feature: str,
    ) -> tuple[_PayloadT | None, float, bool]:
        """Shared retry/backoff skeleton for complete() / complete_with_tools().

        Records the call's cost against ``budget_feature`` and resets failure state
        on success. On terminal failure returns (None, 0.0, True). The per-feature
        cap-check and _emit_llm_call stay in each public method so the per-feature
        semantics remain explicit. Control flow is identical to the pre-extraction
        complete() loop (Timeout → no retry; 4xx-except-429 → no retry; 5xx/429/
        unexpected → backoff then fallback; ValueError → no retry).
        """
        base_delay = self._llm_config.backoff_base_sec
        max_delay = self._llm_config.backoff_max_sec

        for attempt in range(_MAX_RETRIES):
            try:
                payload, cost_usd = call()
                self._spend_tracker.add(cost_usd, budget_feature)
                self._reset_failure_state()
                return payload, cost_usd, False
            except requests.Timeout as e:
                logger.warning("OpenRouter timeout (attempt %d): %s", attempt + 1, e)
                self._record_failure()
                return None, 0.0, True
            except requests.HTTPError as e:
                status = getattr(e.response, "status_code", None) if e.response else None
                logger.warning(
                    "OpenRouter HTTP error (attempt %d): status=%s %s",
                    attempt + 1,
                    status,
                    e,
                )
                self._record_failure()
                if status and 400 <= status < 500 and status != 429:
                    # 4xx (except 429) — no retry
                    return None, 0.0, True
                if attempt < _MAX_RETRIES - 1:
                    delay = min(base_delay * (2**attempt), max_delay)
                    time.sleep(delay)
                else:
                    return None, 0.0, True
            except ValueError as e:
                logger.error("OpenRouter config error: %s", e)
                return None, 0.0, True
            except Exception as e:
                logger.exception("OpenRouter unexpected error: %s", e)
                self._record_failure()
                if attempt < _MAX_RETRIES - 1:
                    delay = min(base_delay * (2**attempt), max_delay)
                    time.sleep(delay)
                else:
                    return None, 0.0, True

        return None, 0.0, True

    def _emit_llm_call(
        self, decision_id: str | None, feature: str, cost_usd: float
    ) -> None:
        """Emit one system:metrics:llm_calls record (Story 227).

        No-op when there is no Redis handle or no decision_id (preserves every
        existing caller). The resolved arm comes from the experiments config.
        record_llm_call already swallows Redis errors, but the arm resolution +
        call are wrapped here too so emission can NEVER change complete()'s
        return contract (LSP).
        """
        if self._redis_ops is None or decision_id is None:
            return
        try:
            arm = assign_arm(decision_id, feature, self._config.experiments)
            record_llm_call(
                self._redis_ops,
                feature=feature,
                cost_usd=cost_usd,
                decision_id=decision_id,
                arm=arm,
            )
        except Exception as exc:  # noqa: BLE001 — instrumentation must not break the LLM path
            logger.warning("llm_calls emission failed (swallowed): %s", exc)

    def _record_failure(self) -> None:
        now = time.time()
        if self._first_failure_ts is None:
            self._first_failure_ts = now
        elif now - self._first_failure_ts >= _ALERT_MIN_SEC and not self._alert_emitted:
            self._alert_emitted = True
            self._alert_sender.send(
                "openrouter_unreachable",
                "OpenRouter unreachable for > 5 min; LLM weight 0; rule-based fallback in use",
            )

    def _reset_failure_state(self) -> None:
        self._first_failure_ts = None
        self._alert_emitted = False
