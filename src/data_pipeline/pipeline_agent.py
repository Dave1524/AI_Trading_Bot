"""Pipeline agent — fetches Polymarket and price data, writes Redis."""

import json
import logging
import os
import time

from config.schema import GlobalConfig
from redis_layer.client import RedisClient
from redis_layer.keys import (
    market_odds,
    market_liquidity,
    pipeline_active_market_ids,
    pipeline_lifecycle,
    price_feed,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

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
from .clob_ws_client import ClobWsClient
from .polymarket_client import PolymarketClient
from .price_feed_client import MultiAssetPriceFeedClient, PriceFeedClient
from .market_lifecycle import MarketLifecycle, LifecycleState, STOP_ORDERS_SEC

logger = logging.getLogger("polyscalper.data_pipeline.pipeline")


class PipelineAgent(BaseAgent):
    """Data acquisition pipeline: Polymarket odds/liquidity + WebSocket price feed."""

    AGENT_NAME = "data_pipeline"

    def __init__(
        self,
        config: GlobalConfig,
        redis_client: RedisClient,
        polymarket_client: PolymarketClient | None = None,
        price_feed_client: PriceFeedClient | MultiAssetPriceFeedClient | None = None,
        clob_ws_client: ClobWsClient | None = None,
    ) -> None:
        super().__init__(self.AGENT_NAME, config, redis_client)
        dp = config.data_pipeline
        self._poly = polymarket_client or PolymarketClient(base_url=dp.gamma_api_base_url)
        clob_ws_enabled = getattr(dp, "clob_ws_enabled", True)
        if clob_ws_enabled and clob_ws_client is None:
            self._clob_ws = ClobWsClient(
                url=getattr(dp, "clob_ws_url", "wss://ws-subscriptions-clob.polymarket.com/ws/market"),
            )
        elif clob_ws_client is not None:
            self._clob_ws = clob_ws_client
        else:
            self._clob_ws = None
        self._last_subscribed_token_ids: set[str] = set()
        # Support both legacy single-asset and new multi-asset price feed
        if price_feed_client is not None:
            if isinstance(price_feed_client, MultiAssetPriceFeedClient):
                self._multi_price_feed = price_feed_client
            else:
                # Wrap legacy single PriceFeedClient — inject it directly as btc feed
                self._multi_price_feed = MultiAssetPriceFeedClient({"btc": price_feed_client.url})
                # Replace the auto-created client with the actual instance (preserves state)
                self._multi_price_feed._clients["btc"] = price_feed_client
        else:
            price_feeds = getattr(dp, "price_feeds", None)
            self._multi_price_feed = MultiAssetPriceFeedClient(price_feeds)
        # Keep legacy _price_feed for backward compat in tests
        self._price_feed = self._multi_price_feed.get_client("btc") or PriceFeedClient()
        self._price_history_max = dp.price_history_max_points
        self._market_ids = dp.market_ids or []
        # PR G: Higher timeframe price feeds (1h) — separate WS stream per asset
        ta_cfg = getattr(config, "ta_agent", None)
        self._htf_enabled = getattr(ta_cfg, "enable_higher_timeframe", False)
        self._htf_interval = getattr(ta_cfg, "higher_timeframe_interval", "1h")
        if self._htf_enabled:
            htf_feeds = getattr(dp, "htf_price_feeds", None) or {}
            self._htf_price_feed: MultiAssetPriceFeedClient | None = MultiAssetPriceFeedClient(htf_feeds) if htf_feeds else None
        else:
            self._htf_price_feed = None
        # One lifecycle per asset for independent management
        self._lifecycles: dict[str, MarketLifecycle] = {}
        # Legacy single lifecycle reference (used by tests / lifecycle write)
        self._lifecycle = MarketLifecycle()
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
            agent_name=self.name, budget_ms=sys_cfg.critical_path_budget_ms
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

    def _run_loop(self) -> None:
        self._sync_loop.run()

    def _initialize(self) -> None:
        """Start all price feed WebSockets and CLOB WebSocket."""
        try:
            self._multi_price_feed.start()
            if self._htf_price_feed is not None:
                self._htf_price_feed.start()
            if self._clob_ws is not None:
                self._clob_ws.start()
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    def _cleanup(self) -> None:
        """Stop all price feed WebSockets and CLOB WebSocket."""
        self._heartbeat.stop()
        self._multi_price_feed.stop()
        if self._htf_price_feed is not None:
            self._htf_price_feed.stop()
        if self._clob_ws is not None:
            self._clob_ws.stop()

    def run_cycle(self) -> None:
        """Fetch Polymarket + price, write Redis, update staleness."""
        cycle_id = f"cycle_{int(time.time() * 1000)}"
        stale_threshold = self.config.risk.stale_data_threshold_sec
        now = time.time()
        is_stale = False

        # 1. Fetch Polymarket data (ingest)
        with self.latency_writer.track_stage(cycle_id, "pipeline_agent", "ingest"):
            try:
                slug_contains = getattr(
                    self.config.data_pipeline, "market_slug_contains", None
                ) or []
                market_ids_override = self._market_ids if self._market_ids else None

                if market_ids_override:
                    markets_data = self._poly.fetch_active_markets(
                        market_ids=market_ids_override,
                    )
                else:
                    # Gamma /events with closed=false returns future markets first; the
                    # current live 5-min window is often excluded. Fetch current live
                    # by slug first, then merge with general /events fetch.
                    current_live: list = []
                    updown_prefixes = [
                        s for s in slug_contains
                        if s and "-updown-5m" in s.lower()
                    ]
                    if updown_prefixes:
                        try:
                            current_live = self._poly.fetch_current_live_markets(
                                slug_prefixes=updown_prefixes,
                                window_sec=300,
                            )
                        except Exception as e:
                            logger.debug(
                                "[Pipeline] fetch_current_live failed (non-critical): %s",
                                e,
                            )

                    if current_live:
                        # Use only current+next 5-min windows; from_events returns future
                        # markets (22h+) which would show as "next" instead of 9:40-9:45.
                        markets_data = current_live
                    else:
                        from_events = self._poly.fetch_active_markets(
                            limit=100,
                            market_ids=None,
                            slug_contains=slug_contains if slug_contains else None,
                        )
                        markets_data = from_events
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

        # 3. Multi-asset price feeds + CLOB + write odds (preprocessing)
        with self.latency_writer.track_stage(cycle_id, "pipeline_agent", "preprocessing"):
            self._run_pipeline_preprocessing(now, stale_threshold, markets_data)

        # 4b. Publish active market IDs (publish)
        with self.latency_writer.track_stage(cycle_id, "pipeline_agent", "publish"):
            self._run_pipeline_publish(markets_data, now, is_stale)

    def _run_pipeline_preprocessing(self, now: float, stale_threshold: float, markets_data: list) -> None:
        for asset in self._multi_price_feed.assets:
            price_pt = self._multi_price_feed.get_latest(asset)
            if price_pt:
                if now - price_pt.timestamp > stale_threshold:
                    logger.warning("[Pipeline] Price feed %s stale (age: %.1fs)", asset, now - price_pt.timestamp)
                self._write_price_for_asset(price_pt, asset)
            else:
                logger.debug("[Pipeline] Price feed %s not available (non-critical)", asset)

        # 3b. PR G: Higher timeframe feeds (1h) — write to price:{asset}:1h
        if self._htf_price_feed is not None:
            for asset in self._htf_price_feed.assets:
                htf_pt = self._htf_price_feed.get_latest(asset)
                if htf_pt:
                    self._write_htf_price_for_asset(htf_pt, asset)
                else:
                    logger.debug("[Pipeline] HTF feed %s not available yet (non-critical)", asset)

        # 4. Write market odds, liquidity, and asset mapping
        # CLOB WebSocket only — no REST fallback; live odds from WS. Skip CLOB for enable_order_book=False.
        CLOB_MAX_SPREAD = 0.5  # Reject CLOB if spread > 50¢ (e.g. bid 0.01, ask 0.99)
        current_token_ids = {
            m.token_id for m in markets_data
            if getattr(m, "token_id", None)
            and getattr(m, "enable_order_book", True)
        }
        if self._clob_ws is not None:
            to_sub = list(current_token_ids - self._last_subscribed_token_ids)
            to_unsub = list(self._last_subscribed_token_ids - current_token_ids)
            if to_sub:
                self._clob_ws.subscribe(to_sub)
            if to_unsub:
                self._clob_ws.unsubscribe(to_unsub)
            self._last_subscribed_token_ids = current_token_ids.copy()
        for m in markets_data:
            clob = None
            if getattr(m, "enable_order_book", True) and getattr(m, "token_id", None) and self._clob_ws is not None:
                clob = self._clob_ws.get_odds(m.token_id)
            use_clob = clob and (clob.best_ask - clob.best_bid) <= CLOB_MAX_SPREAD
            if use_clob:
                m.best_bid = clob.best_bid
                m.best_ask = clob.best_ask
                m.mid = clob.mid
                m.mid_price = clob.mid
                m.timestamp = clob.timestamp
            elif clob:
                logger.debug(
                    "[Pipeline] CLOB spread too wide (%.2f) for %s, using Gamma",
                    clob.best_ask - clob.best_bid,
                    m.market_id[:16],
                )
            else:
                logger.debug("[Pipeline] No CLOB from WS for %s, using Gamma", m.market_id[:16])
            self._write_market_odds(m)
            self._write_market_liquidity(m)
            if m.asset:
                self.redis_ops.string_set(f"market:{m.market_id}:asset", m.asset)

    def _run_pipeline_publish(self, markets_data: list, now: float, is_stale: bool) -> None:
        # 4b. Publish active market IDs so TA/Risk/Executor can use them when config market_ids is empty
        active_ids = [m.market_id for m in markets_data]
        self.redis_ops.string_set(
            pipeline_active_market_ids(),
            json.dumps(active_ids),
        )

        # 4c. Per-asset lifecycle activation — pick soonest-upcoming market per asset when WAITING
        by_asset: dict[str, list] = {}
        for m in markets_data:
            asset = m.asset or "btc"
            by_asset.setdefault(asset, []).append(m)
        for asset, ms in by_asset.items():
            if asset not in self._lifecycles:
                self._lifecycles[asset] = MarketLifecycle()
            lc = self._lifecycles[asset]
            if lc.state != LifecycleState.WAITING:
                continue
            future = [
                (m.resolution_time or (now + 300), m)
                for m in ms
                if m.resolution_time is None or m.resolution_time > now + STOP_ORDERS_SEC
            ]
            if not future:
                future = [
                    (m.resolution_time or (now + 300), m)
                    for m in ms
                    if m.resolution_time is not None and m.resolution_time > now
                ]
            if future:
                future.sort(key=lambda x: x[0])
                resolution, m = future[0]
                lc.activate_market(m.market_id, resolution)
        # Legacy single lifecycle: activate the soonest-upcoming market when in WAITING (avoids stale "resolves in past")
        if self._lifecycle.state == LifecycleState.WAITING and markets_data:
            future = [
                (m.resolution_time or (now + 300), m)
                for m in markets_data
                if m.resolution_time is None or m.resolution_time > now + STOP_ORDERS_SEC
            ]
            # Fallback: if no market >30s out (e.g. timezone/timing edge), activate soonest that hasn't resolved
            if not future:
                fallback = [
                    (m.resolution_time or (now + 300), m)
                    for m in markets_data
                    if m.resolution_time is not None and m.resolution_time > now
                ]
                if fallback:
                    fallback.sort(key=lambda x: x[0])
                    resolution, m = fallback[0]
                    logger.warning(
                        "[Pipeline] Lifecycle WAITING fallback: no market >30s out; activating %s (resolves in %.0fs)",
                        m.market_id[:16], resolution - now,
                    )
                    self._lifecycle.activate_market(m.market_id, resolution)
            elif future:
                future.sort(key=lambda x: x[0])
                resolution, m = future[0]
                self._lifecycle.activate_market(m.market_id, resolution)

        # 5. Set staleness flag and TTL so crashed pipeline does not block agents forever
        self.redis_ops.string_set(
            system_data_stale(),
            "1" if is_stale else "0",
        )
        ttl_sec = int(self.config.risk.stale_data_threshold_sec * 3)
        self.redis_ops.set_ttl(system_data_stale(), ttl_sec)
        if is_stale:
            logger.warning("[Pipeline] Data stale — trading halted")
        run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
        logger.info(
            "event=pipeline_cycle_complete markets_found=%d stale=%s run_trace_id=%s",
            len(markets_data), is_stale, run_trace_id,
        )

        # 6. Lifecycle tick — per-asset + legacy
        for asset, lc in self._lifecycles.items():
            lc.tick()
        self._lifecycle.tick()
        try:
            self.redis_ops.string_set(pipeline_lifecycle(), self._lifecycle.data.to_json())
        except Exception as e:
            logger.debug("[Pipeline] Lifecycle write failed: %s", e)

    def _write_market_odds(self, m) -> None:
        """Write market:{id}:odds hash (includes slug for dashboard aggregation)."""
        key = market_odds(m.market_id)
        mapping = {
            "best_bid": str(m.best_bid),
            "best_ask": str(m.best_ask),
            "mid": str(m.mid),
            "timestamp": str(m.timestamp),
        }
        if getattr(m, "slug", None):
            mapping["slug"] = str(m.slug)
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
        """Write price:btc:1m sorted set entry and trim (legacy)."""
        self._write_price_for_asset(pt, "btc")

    def _write_price_for_asset(self, pt, asset: str) -> None:
        """Write price:{asset}:1m sorted set entry and trim."""
        key = price_feed(asset, "1m")
        # Sorted set: score=timestamp, member=price string
        self.redis_ops.sorted_set_add(key, {str(pt.price): pt.timestamp})
        self.redis_ops.sorted_set_trim(key, self._price_history_max)

    def _write_htf_price_for_asset(self, pt, asset: str) -> None:
        """PR G: Write price:{asset}:{htf_interval} sorted set entry and trim.

        Uses a smaller max_points since 1h bars accumulate ~100 per week.
        """
        key = price_feed(asset, self._htf_interval)
        self.redis_ops.sorted_set_add(key, {str(pt.price): pt.timestamp})
        # HTF series needs far fewer points than 1m (100 bars = ~100 hours)
        self.redis_ops.sorted_set_trim(key, 500)
