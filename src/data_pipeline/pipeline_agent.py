"""Pipeline agent — fetches Polymarket and price data, writes Redis."""

import json
import logging
import time

from config.schema import GlobalConfig
from redis_layer.client import RedisClient
from redis_layer.keys import (
    market_odds,
    market_liquidity,
    price_feed,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

from agents.base import BaseAgent
from .polymarket_client import PolymarketClient
from .price_feed_client import PriceFeedClient

logger = logging.getLogger("polyscalper.data_pipeline.pipeline")


class PipelineAgent(BaseAgent):
    """Data acquisition pipeline: Polymarket odds/liquidity + WebSocket price feed."""

    AGENT_NAME = "pipeline_agent"

    def __init__(
        self,
        config: GlobalConfig,
        redis_client: RedisClient,
        polymarket_client: PolymarketClient | None = None,
        price_feed_client: PriceFeedClient | None = None,
    ) -> None:
        super().__init__(self.AGENT_NAME, config, redis_client)
        dp = config.data_pipeline
        self._poly = polymarket_client or PolymarketClient(base_url=dp.gamma_api_base_url)
        self._price_feed = price_feed_client or PriceFeedClient()
        self._price_history_max = dp.price_history_max_points
        self._market_ids = dp.market_ids or []

    def _initialize(self) -> None:
        """Start price feed WebSocket."""
        self._price_feed.start()

    def _cleanup(self) -> None:
        """Stop price feed WebSocket."""
        self._price_feed.stop()

    def run_cycle(self) -> None:
        """Fetch Polymarket + price, write Redis, update staleness."""
        stale_threshold = self.config.risk.stale_data_threshold_sec
        now = time.time()
        is_stale = False

        # 1. Fetch Polymarket data
        try:
            markets_data = self._poly.fetch_active_markets(
                limit=100,
                market_ids=self._market_ids if self._market_ids else None,
            )
        except Exception as e:
            logger.error("[Pipeline] Polymarket fetch failed: %s", e)
            is_stale = True
            markets_data = []

        # 2. Polymarket staleness: if we got data, use its timestamp
        poly_ts = now
        if markets_data:
            poly_ts = max(m.timestamp for m in markets_data)
        if now - poly_ts > stale_threshold and not is_stale:
            is_stale = True

        # 3. Price feed staleness
        price_pt = self._price_feed.get_latest()
        if price_pt:
            if now - price_pt.timestamp > stale_threshold:
                is_stale = True
            # Write price to Redis
            self._write_price(price_pt)
        else:
            is_stale = True

        # 4. Write market odds and liquidity
        for m in markets_data:
            self._write_market_odds(m)
            self._write_market_liquidity(m)

        # 5. Set staleness flag
        self.redis_ops.string_set(
            system_data_stale(),
            "1" if is_stale else "0",
        )
        if is_stale:
            logger.warning("[Pipeline] Data stale — trading halted")

    def _write_market_odds(self, m) -> None:
        """Write market:{id}:odds hash."""
        key = market_odds(m.market_id)
        mapping = {
            "best_bid": str(m.best_bid),
            "best_ask": str(m.best_ask),
            "mid": str(m.mid),
            "timestamp": str(m.timestamp),
        }
        self.redis_ops.hash_set(key, mapping)

    def _write_market_liquidity(self, m) -> None:
        """Write market:{id}:liquidity JSON string (LiquiditySnapshot-compatible)."""
        key = market_liquidity(m.market_id)
        payload = {
            "available_liquidity_usd": m.available_liquidity_usd,
            "mid_price": m.mid_price,
            "depth_bps": 0.0,
            "imbalance": m.imbalance,
            "depth_l2_breakdown": None,
        }
        self.redis_ops.string_set(key, json.dumps(payload))

    def _write_price(self, pt) -> None:
        """Write price:btc:1m sorted set entry and trim."""
        key = price_feed("btc", "1m")
        # Sorted set: score=timestamp, member=price string
        self.redis_ops.sorted_set_add(key, {str(pt.price): pt.timestamp})
        self.redis_ops.sorted_set_trim(key, self._price_history_max)
