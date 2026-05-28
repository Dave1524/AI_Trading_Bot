"""SPEC-002: Technical Analyst Agent — indicators, contrarian, signal to Redis."""

from __future__ import annotations

import json
import logging
import math
import os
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
from redis_layer.keys import (
    market_liquidity,
    market_odds,
    pipeline_active_market_ids,
    price_feed,
    signal_ta,
    ta_calibration,
    system_data_stale,
)
from redis_layer.operations import RedisOperations
from risk.trade_log_reader import get_trade_logs_since

from agents.base import BaseAgent
from agents.concerns import (
    CycleLatencyRecorder,
    HeartbeatPublisher,
    LatencyGuard,
    RedisHealthGuard,
    SafeStateManager,
    SyncCycleLoop,
)
from observability.latency_writer import LatencyWriter
from storage.database import DatabaseManager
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
        self._markets_processed_this_cycle: int = 0
        self._signals_written_this_cycle: int = 0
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
        self._redis_health = RedisHealthGuard(
            agent_name=self.name,
            redis_client=self.redis_client,
            base_delay_sec=sys_cfg.redis_reconnect_base_delay_sec,
            max_delay_sec=sys_cfg.redis_reconnect_max_delay_sec,
        )
        self._latency_guard = LatencyGuard(
            agent_name=self.name,
            budget_ms=sys_cfg.critical_path_budget_ms,
        )
        self._cycle_recorder = CycleLatencyRecorder(
            redis_ops=self.redis_ops, agent_name=self.name
        )
        self._sync_loop = SyncCycleLoop(
            agent_name=self.name,
            shutdown_event=self._shutdown_event,
            run_cycle=self.run_cycle,
            interval_sec_callable=self._get_cycle_interval_sec,
            safe_state=self._safe_state,
            redis_health=self._redis_health,
            latency_guard=self._latency_guard,
            cycle_recorder=self._cycle_recorder,
            running_callback=lambda: self._running,
            pause_resume_callbacks=(self._pause, self._resume),
        )

    def _get_cycle_interval_sec(self) -> float:
        return float(self.config.system.cycle_interval_sec)

    def _initialize(self) -> None:
        """Load TA config, validate indicator parameters, resolve market list."""
        try:
            self._market_ids = getattr(
                self.config.data_pipeline,
                "market_ids",
                [],
            ) or []
            if not self._market_ids:
                logger.info(
                    "[TA] No market_ids in config; will use pipeline:active_market_ids when set (e.g. market_slug_contains)"
                )
            p = self._ta_config
            if p.rsi_period < 2 or p.ema_fast_period < 1 or p.ema_slow_period < 1:
                raise ValueError("TA config: rsi_period/ema periods must be positive")
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    def _run_loop(self) -> None:
        self._sync_loop.run()

    def _cleanup(self) -> None:
        """Clean shutdown (no persistent state)."""
        self._heartbeat.stop()

    def _get_active_market_ids_from_redis(self) -> list[str]:
        """When config market_ids is empty, use pipeline's published list (e.g. from market_slug_contains)."""
        try:
            raw = self.redis_ops.string_get(pipeline_active_market_ids())
            if raw:
                ids = json.loads(raw)
                return ids if isinstance(ids, list) else []
        except (json.JSONDecodeError, TypeError):
            pass
        return []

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

        cycle_market_ids = self._market_ids or self._get_active_market_ids_from_redis()
        if not cycle_market_ids:
            run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
            logger.warning(
                "event=no_markets agent=ta run_trace_id=%s",
                run_trace_id,
            )
            return

        self._markets_processed_this_cycle = 0
        self._signals_written_this_cycle = 0
        cycle_id = f"cycle_{int(time.time() * 1000)}"
        # Daily trade count for playbook G4
        start_of_day_ts = (int(time.time()) // 86400) * 86400
        daily_trades_today = len(get_trade_logs_since(self.redis_ops, float(start_of_day_ts)))

        # Cache indicators per asset to avoid recomputation for same-asset markets
        # tuple: (indicators, ta_probability, prices_series, price_series)
        asset_cache: dict[str, tuple[dict, float, pd.Series, list]] = {}

        # PR G: Cache HTF data per asset (bias score in [-1, 1]; 0.0 when disabled/missing)
        htf_bias_cache: dict[str, float] = {}
        htf_enabled = getattr(self._ta_config, "enable_higher_timeframe", False)
        htf_interval = getattr(self._ta_config, "higher_timeframe_interval", "1h")
        htf_max_points = getattr(self._ta_config, "htf_max_points", 100)

        with self.latency_writer.track_stage(
            cycle_id, "ta_agent", "signal_generation", metadata={"market_count": len(cycle_market_ids)}
        ):
            self._run_ta_cycle_loop(
                cycle_market_ids,
                daily_trades_today,
                asset_cache,
                htf_enabled,
                htf_interval,
                htf_max_points,
                htf_bias_cache,
            )
        run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
        logger.info(
            "event=ta_cycle_complete markets_processed=%d signals_written=%d run_trace_id=%s",
            self._markets_processed_this_cycle,
            self._signals_written_this_cycle,
            run_trace_id,
        )

    def _run_ta_cycle_loop(
        self,
        cycle_market_ids: list[str],
        daily_trades_today: int,
        asset_cache: dict,
        htf_enabled: bool,
        htf_interval: str,
        htf_max_points: int,
        htf_bias_cache: dict[str, float],
    ) -> None:
        for market_id in cycle_market_ids:
            self._markets_processed_this_cycle += 1
            try:
                # Determine asset for this market from Redis (written by pipeline)
                asset = self._get_market_asset(market_id)

                if asset not in asset_cache:
                    # Read price series for this asset
                    price_key = price_feed(
                        asset,
                        getattr(self._ta_config, "price_interval", "1m"),
                    )
                    prices, timestamps = self._read_price_series(price_key, max_points=200)
                    if prices is None or len(prices) < self._ta_config.rsi_period + 1:
                        logger.warning("[TA] Insufficient price data for %s; need at least %d points", asset, self._ta_config.rsi_period + 1)
                        continue

                    price_series = list(zip(timestamps or [], prices)) if (timestamps and prices) else []
                    prices_series = pd.Series(prices)
                    volumes_series: pd.Series | None = None

                    # Latency guard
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
                            logger.warning("[TA] Latency %.1fms still over budget %dms after fallback for %s", elapsed_ms, budget_ms, asset)

                    # PR G: Read HTF series and compute trend bias
                    htf_bias = 0.0
                    if htf_enabled and asset not in htf_bias_cache:
                        htf_key = price_feed(asset, htf_interval)
                        htf_prices, _ = self._read_price_series(htf_key, max_points=htf_max_points)
                        if htf_prices and len(htf_prices) >= 2:
                            htf_bias = self._compute_htf_trend_bias(htf_prices)
                            logger.debug("[TA] HTF bias for %s: %.3f (%d bars)", asset, htf_bias, len(htf_prices))
                        else:
                            logger.debug("[TA] HTF data insufficient for %s (%s bars available)", asset, len(htf_prices) if htf_prices else 0)
                        htf_bias_cache[asset] = htf_bias
                    elif asset in htf_bias_cache:
                        htf_bias = htf_bias_cache[asset]

                    ta_probability = self._indicators_to_probability(indicators, htf_bias=htf_bias)
                    asset_cache[asset] = (indicators, ta_probability, prices_series, price_series)

                indicators, ta_probability, prices_series, price_series = asset_cache[asset]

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

    def _get_market_asset(self, market_id: str) -> str:
        """Read asset symbol for a market from Redis, fallback to config primary_price_feed."""
        try:
            asset = self.redis_ops.string_get(f"market:{market_id}:asset")
            if asset:
                return asset
        except Exception:
            pass
        return getattr(self._ta_config, "primary_price_feed", "btc")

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

    def _compute_htf_trend_bias(self, prices: list[float]) -> float:
        """PR G: Compute higher timeframe trend bias as a signed score in [-1, 1].

        Uses EMA fast/slow ratio on the HTF closes. Returns tanh of the relative
        EMA spread, giving a smooth signed measure of trend direction and strength.
        Returns 0.0 when data is insufficient or the result would be degenerate.
        """
        fast_period = getattr(self._ta_config, "htf_ema_fast_period", 9)
        slow_period = getattr(self._ta_config, "htf_ema_slow_period", 21)
        EMA_REL_SCALE = 0.0015  # Same scale as 1m regime detection

        if len(prices) < max(fast_period, slow_period):
            return 0.0

        series = pd.Series(prices)
        ema_fast = float(series.ewm(span=fast_period, adjust=False).mean().iloc[-1])
        ema_slow = float(series.ewm(span=slow_period, adjust=False).mean().iloc[-1])

        if ema_slow == 0:
            return 0.0

        ema_rel = (ema_fast - ema_slow) / ema_slow
        return float(math.tanh(ema_rel / EMA_REL_SCALE))

    def _indicators_to_probability(self, indicators: dict[str, Any], htf_bias: float = 0.0) -> float:
        """Map RSI/EMA to a single YES probability in [0, 1]. RSI is a bounded modulator
        around 0.5, not a direct probability. Regime-conditional: in range, RSI acts
        mean-reverting (high RSI => less YES); in trend, RSI acts as momentum.
        Caps [0.42, 0.58] / [0.35, 0.65] are risk rails, not calibrated truth.

        Args:
            indicators: Dict of computed indicators (rsi, ema_fast, ema_slow).
            htf_bias: PR G — signed HTF trend score in [-1, 1]; 0.0 = no bias.
                      Contributes a small additive delta bounded by htf_bias_max_delta.
        """
        # --- Defaults / safety rails ---
        BASE = 0.50
        RSI_ONLY_MIN, RSI_ONLY_MAX = 0.42, 0.58
        MULTI_MIN, MULTI_MAX = 0.35, 0.65
        W_RSI_WEAK = 0.06
        W_RSI_STRONG = 0.08
        W_TREND = 0.05
        RSI_K = 12.0
        EMA_REL_SCALE = 0.0015

        rsi = indicators.get("rsi")
        ema_fast = indicators.get("ema_fast")
        ema_slow = indicators.get("ema_slow")

        if rsi is None and (ema_fast is None or ema_slow is None):
            return BASE

        # --- Regime / trend detection ---
        trend_dir = 0
        if ema_fast is not None and ema_slow is not None and ema_slow != 0:
            ema_rel = (ema_fast - ema_slow) / ema_slow
            trend_strength = abs(math.tanh(ema_rel / EMA_REL_SCALE))
            if trend_strength >= 0.25:
                trend_dir = 1 if ema_rel > 0 else (-1 if ema_rel < 0 else 0)

        # --- RSI contribution (bounded & regime-aware) ---
        delta = 0.0
        used_signals = 0

        if rsi is not None:
            rsi_score = math.tanh((float(rsi) - 50.0) / RSI_K)
            w_rsi = W_RSI_STRONG if trend_dir != 0 else W_RSI_WEAK
            if trend_dir != 0:
                rsi_effect = rsi_score * float(trend_dir)
            else:
                rsi_effect = -rsi_score  # Range: mean reversion
            delta += w_rsi * rsi_effect
            used_signals += 1

        # --- Trend (EMA) contribution ---
        if ema_fast is not None and ema_slow is not None and ema_slow != 0:
            ema_rel = (ema_fast - ema_slow) / ema_slow
            trend_score_signed = math.tanh(ema_rel / EMA_REL_SCALE)
            if abs(trend_score_signed) >= 0.25:
                delta += W_TREND * trend_score_signed
                used_signals += 1

        # --- PR-T: HTF direction gate (sideways filter + direction lock) ---
        htf_clamped = 0.0
        htf_gate_applied = False
        if htf_bias != 0.0:
            htf_max_delta = getattr(self._ta_config, "htf_bias_max_delta", 0.15)
            htf_sideways_thresh = getattr(self._ta_config, "htf_sideways_threshold", 0.30)
            htf_gate_thresh = getattr(self._ta_config, "htf_direction_gate_threshold", 0.60)
            htf_clamped = max(-1.0, min(1.0, htf_bias))

            if abs(htf_clamped) < htf_sideways_thresh:
                # Sideways market: HTF adds zero delta; probability stays near 0.50
                logger.info(
                    "event=htf_sideways_filter htf_bias=%.3f threshold=%.2f — no HTF shift applied",
                    htf_bias, htf_sideways_thresh,
                )
            else:
                delta += htf_max_delta * htf_clamped
                used_signals += 1
                htf_gate_applied = True

        # --- Compose + clamp ---
        p = BASE + delta

        # PR-T: Direction gate — neutralise signals that contradict strong HTF trend
        if htf_gate_applied:
            htf_gate_thresh = getattr(self._ta_config, "htf_direction_gate_threshold", 0.60)
            if htf_clamped > htf_gate_thresh and p <= 0.50:
                logger.info(
                    "event=htf_direction_gate_override htf_bias=%.3f p_before=%.4f → set p=0.50 (strong uptrend blocked NO signal)",
                    htf_bias, p,
                )
                p = 0.50
            elif htf_clamped < -htf_gate_thresh and p >= 0.50:
                logger.info(
                    "event=htf_direction_gate_override htf_bias=%.3f p_before=%.4f → set p=0.50 (strong downtrend blocked YES signal)",
                    htf_bias, p,
                )
                p = 0.50

        if used_signals <= 1:
            p = max(RSI_ONLY_MIN, min(RSI_ONLY_MAX, p))
        else:
            p = max(MULTI_MIN, min(MULTI_MAX, p))
        return max(0.0, min(1.0, p))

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
        # AC-M-01: apply per-market calibration before contrarian/playbook logic
        calibration_bucket, sample_count, ta_probability = self._apply_calibration(market_id, ta_probability)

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
            # Fallback path: when no playbook setup is active, optionally emit a
            # baseline TA signal built directly from indicators (RSI/EMA) so the
            # executor still has a candidate signal to evaluate.
            use_baseline = getattr(self._ta_config, "enable_ta_baseline_fallback", True)
            if use_baseline:
                # Additional gating: only emit baseline in trending regimes, not in RANGE.
                if market_state == MarketState.RANGE:
                    logger.info(
                        "event=signal_abstain reason=baseline_range_filter market_id=%s",
                        market_id,
                    )
                    return

                min_entry_odds_distance = getattr(self.config.playbook, "min_entry_odds_distance", 0.04)
                if abs(mid - 0.5) < min_entry_odds_distance:
                    logger.info(
                        "event=signal_abstain reason=baseline_mid_market market_id=%s market_odds=%.4f min_distance=%.4f",
                        market_id,
                        mid,
                        min_entry_odds_distance,
                    )
                    return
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
                logger.info(
                    "event=ta_baseline_fallback market_id=%s direction=%s prob=%.3f conf=%.3f",
                    market_id,
                    signal.direction,
                    signal.probability,
                    signal.confidence,
                )
            else:
                logger.info(
                    "event=signal_abstain reason=no_hypothesis_active market_id=%s",
                    market_id,
                )
                return  # no signal written to Redis

        key = signal_ta(market_id)
        try:
            signal_hash = signal.to_redis_hash()
            signal_hash["calibration_bucket"] = str(calibration_bucket)
            signal_hash["sample_count"] = str(sample_count)
            self.redis_ops.hash_set(key, signal_hash)
            self._signals_written_this_cycle += 1
        except Exception as e:
            logger.error("[TA] Redis write failed for %s: %s", market_id, e)
            raise

    def _apply_calibration(self, market_id: str, raw_prob: float) -> tuple[int, int, float]:
        """Blend raw TA probability with per-bucket observed win rate.

        Returns (bucket_idx, sample_count, final_prob). When disabled or data is
        insufficient (<10 samples), final_prob remains unchanged.
        """
        buckets = max(1, int(getattr(self._ta_config, "ta_calibration_buckets", 10)))
        idx = min(int(raw_prob * buckets), buckets - 1)
        if not getattr(self._ta_config, "ta_calibration_enabled", True):
            return (idx, 0, raw_prob)

        try:
            cal_data = self.redis_ops.hash_get(ta_calibration(market_id))
            total = int(cal_data.get(f"bucket_{idx}_total", "0") or "0")
            wins = int(cal_data.get(f"bucket_{idx}_wins", "0") or "0")
        except Exception:
            return (idx, 0, raw_prob)

        if total < 10:
            return (idx, total, raw_prob)

        calibrated_prob = wins / total if total > 0 else raw_prob
        final_prob = 0.7 * raw_prob + 0.3 * calibrated_prob
        return (idx, total, max(0.0, min(1.0, final_prob)))
