"""SPEC-002: Technical Analyst Agent — indicators, contrarian, signal to Redis."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import pandas as pd

from config.schema import GlobalConfig
from contracts import CostModelInput, CostModelOutput, LiquidityCheckResult, LiquiditySnapshot
from contracts.enums import MarketState, OrderIntent
from contracts.hypothesis import HypothesisEvaluatorInput
from edge_model.cost import compute_cost
from hypotheses.evaluator import evaluate_hypotheses_from_config
from liquidity.checker import check_eligibility
from playbook.playbook import try_playbook_signal
from redis_layer.client import RedisClient
from redis_layer.keys import market_liquidity, market_odds, price_feed, signal_ta, system_data_stale
from redis_layer.operations import RedisOperations
from risk.trade_log_reader import get_trade_logs_since

from agents.base import BaseAgent
from .ta_contrarian import apply_contrarian_logic
from .ta_indicators import compute_all_indicators
from .ta_signal_builder import build_ta_signal

logger = logging.getLogger(__name__)


class TechnicalAnalystAgent(BaseAgent):
    """TA agent: read price/odds from Redis, compute indicators + contrarian, write signal:ta:{market_id}."""

    AGENT_NAME = "ta"

    def __init__(
        self,
        config: GlobalConfig,
        redis_client: RedisClient,
    ) -> None:
        super().__init__(self.AGENT_NAME, config, redis_client)
        self._ta_config = config.ta_agent
        self._market_ids: list[str] = []

    def _initialize(self) -> None:
        """Load TA config, validate indicator parameters, resolve market list."""
        self._market_ids = getattr(
            self.config.data_pipeline,
            "market_ids",
            [],
        ) or []
        if not self._market_ids:
            logger.warning("[TA] No market_ids in config; TA will no-op until markets are configured")
        # Validate indicator params
        p = self._ta_config
        if p.rsi_period < 2 or p.ema_fast_period < 1 or p.ema_slow_period < 1:
            raise ValueError("TA config: rsi_period/ema periods must be positive")

    def _cleanup(self) -> None:
        """Clean shutdown (no persistent state)."""
        pass

    def run_cycle(self) -> None:
        """One cycle: read price/odds, compute indicators (with latency fallback), build signals, write Redis."""
        # Check data staleness
        stale_key = system_data_stale()
        try:
            stale_val = self.redis_ops.string_get(stale_key)
        except Exception as e:
            logger.error("[TA] Redis read failed: %s", e)
            return
        if stale_val == "1":
            logger.warning("[TA] Data stale — skipping cycle")
            return

        # Read price series (primary feed) with timestamps for hypotheses + playbook
        price_key = price_feed(
            getattr(self._ta_config, "primary_price_feed", "btc"),
            getattr(self._ta_config, "price_interval", "1m"),
        )
        prices, timestamps = self._read_price_series(price_key, max_points=200)
        if prices is None or len(prices) < self._ta_config.rsi_period + 1:
            logger.warning("[TA] Insufficient price data; need at least %d points", self._ta_config.rsi_period + 1)
            return

        price_series = list(zip(timestamps or [], prices)) if (timestamps and prices) else []
        prices_series = pd.Series(prices)
        volumes_series: pd.Series | None = None  # Pipeline does not write volume; optional

        # Daily trade count for playbook G4
        start_of_day_ts = (int(time.time()) // 86400) * 86400
        daily_trades_today = len(get_trade_logs_since(self.redis_ops, float(start_of_day_ts)))

        # Latency guard: try full set first, then fallback if over budget
        budget_ms = getattr(self._ta_config, "max_latency_ms", 100)
        full_set = ["rsi", "ema_fast", "ema_slow", "volume_profile"]
        fallback_set = getattr(self._ta_config, "fallback_indicators", ["rsi"]) or ["rsi"]

        t0 = time.perf_counter()
        indicators = compute_all_indicators(prices_series, volumes_series, self._ta_config, full_set)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        if elapsed_ms > budget_ms:
            t0 = time.perf_counter()
            indicators = compute_all_indicators(prices_series, volumes_series, self._ta_config, fallback_set)
            elapsed_ms = (time.perf_counter() - t0) * 1000
            if elapsed_ms > budget_ms:
                logger.warning("[TA] Latency %.1fms still over budget %dms after fallback; emitting with fallback set", elapsed_ms, budget_ms)

        # Derive raw TA probability from RSI (0–100 -> YES prob: high RSI -> high YES prob for momentum)
        ta_probability = self._indicators_to_probability(indicators)

        for market_id in self._market_ids:
            try:
                self._run_cycle_for_market(
                    market_id,
                    indicators,
                    ta_probability,
                    prices_series,
                    price_series,
                    daily_trades_today,
                )
            except Exception as e:
                logger.exception("[TA] Error for market %s: %s", market_id, e)

    def _read_price_series(self, key: str, max_points: int = 200) -> tuple[list[float] | None, list[float] | None]:
        """Read last max_points from sorted set (score=timestamp, member=price). Returns (prices, timestamps) chronological."""
        try:
            # Newest first, then reverse for chronological
            raw = self.redis_ops.sorted_set_rev_range_by_rank(key, 0, max_points - 1, withscores=True)
        except Exception as e:
            logger.error("[TA] Failed to read price key %s: %s", key, e)
            return (None, None)
        if not raw:
            return (None, None)
        # raw is [(member, score), ...] newest first; reverse for oldest first
        raw = list(reversed(raw))
        prices = []
        timestamps = []
        for member, score in raw:
            try:
                prices.append(float(member))
                timestamps.append(float(score))
            except (TypeError, ValueError):
                continue
        return (prices, timestamps) if prices else (None, None)

    def _indicators_to_probability(self, indicators: dict[str, Any]) -> float:
        """Map RSI/EMA to a single YES probability in [0, 1]. Default 0.5 if no RSI."""
        rsi = indicators.get("rsi")
        if rsi is not None:
            # RSI 0 -> YES prob 0, RSI 100 -> YES prob 1 (simple linear)
            return rsi / 100.0
        ema_fast = indicators.get("ema_fast")
        ema_slow = indicators.get("ema_slow")
        if ema_fast is not None and ema_slow is not None and ema_slow > 0:
            # Upward momentum -> YES
            return min(1.0, max(0.0, 0.5 + (ema_fast - ema_slow) / (ema_slow * 2)))
        return 0.5

    def _run_cycle_for_market(
        self,
        market_id: str,
        indicators: dict[str, Any],
        ta_probability: float,
        prices_series: pd.Series,
        price_series: list[tuple[float, float]],
        daily_trades_today: int,
    ) -> None:
        """Read odds/liquidity for one market, run hypotheses + playbook or baseline TA, write signal to Redis."""
        odds_key = market_odds(market_id)
        liq_key = market_liquidity(market_id)
        try:
            odds_hash = self.redis_ops.hash_get(odds_key)
            liq_raw = self.redis_ops.string_get(liq_key)
        except Exception as e:
            logger.warning("[TA] Redis read failed for %s: %s", market_id, e)
            return
        if not odds_hash:
            logger.debug("[TA] No odds for market %s", market_id)
            return
        try:
            mid = float(odds_hash.get("mid", 0.5))
            best_bid = float(odds_hash.get("best_bid", 0))
            best_ask = float(odds_hash.get("best_ask", 1))
        except (TypeError, ValueError):
            logger.warning("[TA] Invalid odds hash for %s", market_id)
            return

        # Market state from EMA (same as ta_signal_builder)
        market_state = MarketState.RANGE
        if "ema_fast" in indicators and "ema_slow" in indicators:
            fast = indicators["ema_fast"]
            slow = indicators["ema_slow"]
            if fast > slow * 1.001:
                market_state = MarketState.TREND_UP
            elif fast < slow * 0.999:
                market_state = MarketState.TREND_DOWN

        # Contrarian
        adj_prob, conf_adj, contrarian_divergence = apply_contrarian_logic(
            ta_probability,
            mid,
            self._ta_config.divergence_threshold_pct,
            self._ta_config.contrarian_enabled,
        )
        base_confidence = 0.6
        confidence = max(0.0, min(1.0, base_confidence + conf_adj))
        tags_extra = ["contrarian_divergence"] if contrarian_divergence else []

        # Liquidity -> fill prob
        fill_prob = 0.0
        available_liquidity_usd = 0.0
        snapshot: LiquiditySnapshot | None = None
        if liq_raw:
            try:
                liq_data = json.loads(liq_raw)
                snapshot = LiquiditySnapshot.from_dict(liq_data)
                result: LiquidityCheckResult = check_eligibility(
                    snapshot,
                    order_size_usd=100.0,
                    liquidity_config=self.config.liquidity,
                    market_id=market_id,
                )
                fill_prob = 1.0 if result.allowed else 0.0
                available_liquidity_usd = snapshot.available_liquidity_usd
            except Exception as e:
                logger.debug("[TA] Liquidity check failed for %s: %s", market_id, e)

        imbalance = snapshot.imbalance if snapshot is not None else 0.5

        # Cost model
        order_size = min(100.0, available_liquidity_usd * 0.01) if available_liquidity_usd > 0 else 100.0
        cost_input = CostModelInput(
            book_depth_bps=abs(best_ask - best_bid) * 10_000 if (best_bid and best_ask) else 25.0,
            book_imbalance=imbalance,
            order_size=order_size,
            order_intent=OrderIntent.MAKER_LIMIT,
        )
        cost_output: CostModelOutput | None = None
        if snapshot and best_bid > 0 and best_ask > 0:
            cost_output = compute_cost(
                cost_input,
                best_bid,
                best_ask,
                snapshot.available_liquidity_usd,
                self.config.cost_model,
                self.config.liquidity,
            )

        # Playbook path: hypotheses -> try_playbook_signal
        hypothesis_input = HypothesisEvaluatorInput(
            market_id=market_id,
            market_state=market_state,
            mid_price=mid,
            best_bid=best_bid,
            best_ask=best_ask,
            imbalance=imbalance,
            price_series=price_series,
            liquidity_snapshot=snapshot,
        )
        hypothesis_results = evaluate_hypotheses_from_config(hypothesis_input, self.config)
        volume_series: list[float] | None = None  # Pipeline does not provide volume yet
        playbook_signal = try_playbook_signal(
            market_id=market_id,
            market_state=market_state,
            hypothesis_results=hypothesis_results,
            cost_output=cost_output,
            fill_prob=fill_prob,
            market_odds=mid,
            daily_trades_today=daily_trades_today,
            config=self.config,
            price_series=price_series if price_series else None,
            volume_series=volume_series,
            ta_probability=adj_prob,
            ta_confidence=confidence,
        )

        if playbook_signal is not None:
            signal = playbook_signal
        else:
            signal = build_ta_signal(
                market_id=market_id,
                indicators=indicators,
                market_odds=mid,
                probability=adj_prob,
                confidence=confidence,
                cost_output=cost_output,
                fill_prob=fill_prob,
                config=self._ta_config,
                tags_extra=tags_extra,
            )

        key = signal_ta(market_id)
        try:
            self.redis_ops.hash_set(key, signal.to_redis_hash())
        except Exception as e:
            logger.error("[TA] Redis write failed for %s: %s", market_id, e)
            raise
