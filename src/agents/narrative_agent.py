"""Narrative Detection agent (SPEC-005).

Async-only agent — runs on its own timer loop (30-60s), NOT tied to the 5-min
decision cycle. Never on the critical path (Data -> TA -> Risk -> Executor).

Reads market context from Redis, calls OpenRouter for LLM sentiment,
writes directional bias to signal:narrative:{market_id}.

Default fusion weight = 0 — Executor ignores until validated.
"""

import json
import logging
import time

from agents.base import BaseAgent
from agents.concerns import HeartbeatPublisher, SafeStateManager
from config.schema import GlobalConfig, NarrativeAgentConfig
from observability.latency_writer import LatencyWriter
from storage.database import DatabaseManager
from contracts.narrative_signal import BIAS_NEUTRAL, SOURCE_FALLBACK, NarrativeSignal
from narrative.rag import analyze_with_tools
from narrative.sentiment import analyze_sentiment
from narrative.social_search import StubSocialSearch, SocialSearchInterface
from narrative.signal_writer import write_narrative_signal
from openrouter.wrapper import OpenRouterWrapper
from redis_layer.client import RedisClient
from redis_layer.keys import (
    learner_health,
    learner_weights_history,
    market_liquidity,
    market_odds,
    pipeline_active_market_ids,
    system_metrics_llm_cost_per_decision,
)
from utils.time import now_timestamp

logger = logging.getLogger("polyscalper.agent.narrative")


class NarrativeDetectionAgent(BaseAgent):
    """Async narrative/sentiment detection agent.

    Lifecycle: extends BaseAgent but overrides _run_loop to use its own
    timer interval (narrative_agent.loop_interval_sec) instead of the
    system cycle_interval_sec (5 min). This is intentional: narrative
    runs more frequently but is never on the critical path.
    """

    def __init__(
        self,
        config: GlobalConfig,
        redis_client: RedisClient,
        openrouter_wrapper: OpenRouterWrapper | None = None,
        social_search: SocialSearchInterface | None = None,
    ) -> None:
        super().__init__(name="narrative", config=config, redis_client=redis_client)
        self._narrative_config: NarrativeAgentConfig = config.narrative_agent
        self._wrapper = openrouter_wrapper
        self._social_search = social_search or StubSocialSearch()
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

    def _initialize(self) -> None:
        """Create OpenRouter wrapper if not injected (testability)."""
        try:
            if self._wrapper is None:
                # Story 227: pass the agent's Redis handle so wrapper.complete can
                # emit one system:metrics:llm_calls record per narrative decision.
                self._wrapper = OpenRouterWrapper(self.config, redis_ops=self.redis_ops)
            if not self._narrative_config.enabled:
                logger.info("[narrative] Agent disabled via config; will skip all cycles")
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    def _cleanup(self) -> None:
        """Stop heartbeat; no other resources to release."""
        self._heartbeat.stop()

    def _get_active_market_ids_from_redis(self) -> list[str]:
        """When config market_ids is empty, use pipeline's published list."""
        try:
            raw = self.redis_ops.string_get(pipeline_active_market_ids())
            if raw:
                ids = json.loads(raw)
                return ids if isinstance(ids, list) else []
        except (json.JSONDecodeError, TypeError):
            pass
        return []

    def run_cycle(self) -> None:
        """Execute one narrative analysis cycle across all configured markets.

        Per-market errors are caught and logged — agent never crashes (FR-05, edge case #3).
        """
        if not self._narrative_config.enabled:
            return
        if not self._is_narrative_activated():
            return

        market_ids = self.config.data_pipeline.market_ids or self._get_active_market_ids_from_redis()
        if not market_ids:
            logger.debug("[narrative] No market_ids or pipeline list; skipping cycle")
            return

        cycle_id = f"cycle_{int(time.time() * 1000)}"
        for mid in market_ids:
            try:
                self._analyze_market(cycle_id, mid)
            except Exception as e:
                logger.error("[narrative] Error analyzing market %s: %s", mid, e)

    def _is_narrative_activated(self) -> bool:
        """Gate narrative execution by learner trade count and history activation."""
        threshold = int(getattr(self._narrative_config, "narrative_min_trades_for_activation", 5))
        try:
            history = self.redis_ops.list_range(learner_weights_history(), 0, -1)
            narrative_ever_active = any(
                json.loads(entry).get("narrative", 0) > 0
                for entry in history
                if entry
            )
            if narrative_ever_active:
                threshold = max(5, threshold // 2)
        except Exception:
            pass

        try:
            raw = self.redis_ops.string_get(learner_health())
            if not raw:
                return True
            health = json.loads(raw)
            # AGT-01: prefer resolved_trade_count (advances every learner cycle from
            # trade #1, so the gate can open at trade 5). Fall back to
            # last_update_trade_count for health written by an older learner that
            # predates this field — never more restrictive than before.
            trade_count = int(
                health.get("resolved_trade_count", health.get("last_update_trade_count", 0))
            )
            return trade_count >= threshold
        except Exception:
            # Fail-open: unreadable health should not silently disable narrative analysis.
            return True

    def _analyze_market(self, cycle_id: str, market_id: str) -> None:
        """Analyze a single market: build context, call LLM, write signal.

        Branches on ``rag_enabled`` (AGT-08): the bounded ``analyze_with_tools``
        tool-use loop when set (default), else the single-shot ``analyze_sentiment``.
        ``_build_market_context`` is the ONE shared context source — passed as
        ``context_reader`` so the prompt and the ``get_market_context`` tool agree.
        """
        cost_usd = 0.0
        if self._narrative_config.rag_enabled:
            with self.latency_writer.track_stage(cycle_id, "narrative_agent", "sentiment_analysis"):
                signal, cost_usd = analyze_with_tools(
                    market_id,
                    wrapper=self._wrapper,
                    config=self._narrative_config,
                    social_search=self._social_search,
                    context_reader=self._build_market_context,
                )
            self._write_cost_per_decision(market_id, cost_usd, signal)
        else:
            context = self._build_market_context(market_id)
            with self.latency_writer.track_stage(cycle_id, "narrative_agent", "sentiment_analysis"):
                signal = analyze_sentiment(
                    market_id=market_id,
                    market_context=context,
                    wrapper=self._wrapper,
                    config=self._narrative_config,
                )

        with self.latency_writer.track_stage(cycle_id, "narrative_agent", "weight_update"):
            write_narrative_signal(
                redis_ops=self.redis_ops,
                signal=signal,
                ttl_sec=self._narrative_config.signal_ttl_sec,
            )

    def _write_cost_per_decision(
        self, market_id: str, cost_usd: float, signal: NarrativeSignal
    ) -> None:
        """Best-effort write to ``system:metrics:llm_cost_per_decision`` (hash).

        Failure-isolated (Story 227 pattern): swallow every exception so the
        narrative path is NEVER broken by instrumentation. NEVER raises, NEVER
        changes ``_analyze_market``'s control flow. ``cumulative_usd`` is a
        read-modify-write (HINCRBY is integer-only); ``decisions`` increments via
        ``hash_increment``.
        """
        try:
            key = system_metrics_llm_cost_per_decision()
            prior = 0.0
            try:
                prior = float(self.redis_ops.hash_get_field(key, "cumulative_usd") or 0.0)
            except (TypeError, ValueError):
                prior = 0.0
            self.redis_ops.hash_set(key, {
                "last_cost_usd": f"{cost_usd:.6f}",
                "last_market_id": market_id,
                "cumulative_usd": f"{prior + cost_usd:.6f}",
                "ts": repr(now_timestamp()),
            })
            self.redis_ops.hash_increment(key, "decisions", 1)
        except Exception as exc:  # noqa: BLE001 — instrumentation must not break narrative
            logger.warning("cost_per_decision write failed (swallowed): %s", exc)

    def _build_market_context(self, market_id: str) -> dict:
        """Read minimal market context from Redis for LLM prompt."""
        context: dict = {}

        # Read current odds
        try:
            odds_data = self.redis_ops.hash_get(market_odds(market_id))
            if odds_data:
                context["odds"] = odds_data.get("yes_price", "unknown")
        except Exception as e:
            logger.debug("[narrative] Could not read odds for %s: %s", market_id, e)

        # Read liquidity
        try:
            liq_raw = self.redis_ops.string_get(market_liquidity(market_id))
            if liq_raw:
                liq_data = json.loads(liq_raw)
                context["liquidity_usd"] = liq_data.get("available_liquidity_usd", "unknown")
        except Exception as e:
            logger.debug("[narrative] Could not read liquidity for %s: %s", market_id, e)

        # Price trend placeholder — TA agent writes detailed signals;
        # narrative just needs a rough sense
        context.setdefault("odds", "unknown")
        context.setdefault("liquidity_usd", "unknown")
        context["price_trend"] = "unknown"

        return context

    def _run_loop(self) -> None:
        """Narrative's own timer loop — loop_interval_sec (default 30s).

        Async by design — never on the critical path. Uses a minimal Redis-ping
        gate to pause when Redis is unreachable and resume on reconnect.
        """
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
                logger.error("[narrative] Cycle error: %s", e)
                self._safe_state.enter(f"cycle_error: {e}")
                break

            elapsed = time.time() - cycle_start
            remaining = self._narrative_config.loop_interval_sec - elapsed
            if remaining > 0:
                self._shutdown_event.wait(timeout=remaining)

    def _wait_for_redis_reconnect(self) -> None:
        base_delay = self.config.system.redis_reconnect_base_delay_sec
        max_delay = self.config.system.redis_reconnect_max_delay_sec
        while not self._shutdown_event.is_set():
            if self.redis_client.reconnect(base_delay, max_delay):
                return
