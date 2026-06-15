"""HLAllocatorAgent — slow-loop portfolio allocator (M3.1).

Mirrors RegimeClassifierAgent (same scaffold: BaseAgent, HeartbeatPublisher,
SafeStateManager, RedisHealthGuard, SyncCycleLoop).  One job: read each
symbol's live regime, read per-strategy expectancy from the journal, call
compute_allocation, and publish AllocationConfig JSON to hl:allocator:current_config.

Cadence: allocator_interval_sec (default 300s — far off the critical path).
Staleness guard: if system:data_stale="1", skip and log; never raises.

When allocator_enabled=False (default):
  - Publishes a floor config (source="floor") so the key always reflects intent.
  - Does NOT read the journal.
  - Downstream consumers see floor defaults (all active, weight=1.0) — no behaviour change.
"""
from __future__ import annotations

import json
import logging
import time
from typing import TYPE_CHECKING

from agents.base import BaseAgent
from agents.concerns import (
    HeartbeatPublisher,
    RedisHealthGuard,
    SafeStateManager,
    SyncCycleLoop,
)
from agents.staleness_gate import is_data_fresh
from allocator.config import AllocationConfig
from allocator.deterministic import compute_allocation
from config.schema import GlobalConfig
from redis_layer.client import RedisClient
from redis_layer.keys import hl_allocator_config, regime_current
from storage import journal_repo
from venues.hyperliquid.config import HLConfig

if TYPE_CHECKING:
    from storage.database import DatabaseManager

logger = logging.getLogger("polyscalper.agents.hl_allocator")


class HLAllocatorAgent(BaseAgent):
    """Portfolio-scope regime → active-set + weights publisher.

    Reads all symbols' regime keys, computes the dominant regime, tilts weights
    by recent per-setup expectancy from the journal, and writes the result to
    hl:allocator:current_config every allocator_interval_sec seconds.

    Zero trades, zero risk changes — publish-only agent.
    """

    def __init__(
        self,
        config: GlobalConfig,
        hl_config: HLConfig,
        redis_client: RedisClient,
        risk_config: dict,
        db: "DatabaseManager",
    ) -> None:
        super().__init__("hl_allocator", config, redis_client)
        self._hl_config = hl_config
        self._risk_config = risk_config
        self._db = db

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
        self._sync_loop = SyncCycleLoop(
            agent_name=self.name,
            shutdown_event=self._shutdown_event,
            run_cycle=self.run_cycle,
            interval_sec_callable=self._get_cycle_interval_sec,
            safe_state=self._safe_state,
            redis_health=self._redis_health,
            running_callback=lambda: self._running,
            pause_resume_callbacks=(self._pause, self._resume),
        )

    # ------------------------------------------------------------------
    # Cadence
    # ------------------------------------------------------------------

    def _get_cycle_interval_sec(self) -> float:
        """300-second default — allocator re-evaluates every ~5 min."""
        return float(self._risk_config.get("allocator_interval_sec", 300.0))

    # ------------------------------------------------------------------
    # BaseAgent lifecycle
    # ------------------------------------------------------------------

    def _run_loop(self) -> None:
        self._sync_loop.run()

    def _initialize(self) -> None:
        logger.info(
            "[hl_allocator] Initialized — enabled=%s symbols=%s interval_sec=%s",
            self._risk_config.get("allocator_enabled", False),
            self._hl_config.symbols,
            self._get_cycle_interval_sec(),
        )
        self._heartbeat.start()

    def _cleanup(self) -> None:
        self._heartbeat.stop()

    # ------------------------------------------------------------------
    # Main cycle
    # ------------------------------------------------------------------

    def run_cycle(self) -> None:
        """One allocator tick: read regime + metrics → publish AllocationConfig."""
        if not is_data_fresh(self.redis_ops):
            logger.warning("[hl_allocator] Data stale — skipping cycle")
            return

        enabled: bool = bool(self._risk_config.get("allocator_enabled", False))
        ts_ms: int = int(time.time() * 1000)

        if not enabled:
            # Floor path: publish fail-safe defaults so the key always exists
            floor_cfg = AllocationConfig.floor()
            # Override ts_ms to be current and source to "floor"
            published = AllocationConfig(
                allocator_id=floor_cfg.allocator_id,
                ts_ms=ts_ms,
                source="floor",
                regime_by_symbol={},
                active={},
                weights={},
                families={},
            )
            self.redis_ops.string_set(hl_allocator_config(), published.to_json())
            logger.debug("[hl_allocator] Disabled — published floor config")
            return

        # Enabled path: read regime per symbol
        regime_by_symbol = self._read_all_regimes()

        # Read per-setup expectancy from journal (fast, direct DB call)
        metrics = self._read_journal_metrics()

        # Compute allocation
        cfg = compute_allocation(
            regime_by_symbol=regime_by_symbol,
            metrics=metrics,
            config=self._risk_config,
            ts_ms=ts_ms,
        )

        # Publish
        self.redis_ops.string_set(hl_allocator_config(), cfg.to_json())

        # Auditable INFO log: every cycle is a permanent record
        logger.info(
            "[hl_allocator] Published — regime_by_symbol=%s active=%s weights=%s",
            regime_by_symbol,
            {sid: v for sid, v in cfg.active.items() if v},
            {sid: round(w, 4) for sid, w in cfg.weights.items() if cfg.active.get(sid)},
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _read_all_regimes(self) -> dict[str, str]:
        """Read hl:regime:current:{symbol} for each symbol; skip on error/missing."""
        result: dict[str, str] = {}
        for symbol in self._hl_config.symbols:
            regime = self._read_regime(symbol)
            if regime:
                result[symbol] = regime
        return result

    def _read_regime(self, symbol: str) -> str | None:
        """Parse hl:regime:current:{symbol}; None when absent or unparseable.

        Mirrors HLRiskAgent._read_regime (src/agents/hl_risk_agent.py:570).
        """
        raw = self.redis_ops.string_get(regime_current(symbol))
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return data.get("regime")
        except (json.JSONDecodeError, TypeError):
            return None

    def _read_journal_metrics(self) -> dict[str, dict]:
        """Read per-setup expectancy from the trade journal.

        Returns dict[setup_id → {"avg_realized_R": float, "count": int}].
        Falls back to {} on any DB error (non-fatal — tilt will be neutral).
        Uses variant="live" to exclude shadow_trail arm, min_hold_sec=30 to
        exclude reversal churn (mirrors get_scorecard_rows convention).
        """
        try:
            rows = journal_repo.get_expectancy_by_setup(
                self._db,
                since_ts=None,
                min_hold_sec=30.0,
            )
            return {
                row["setup_id"]: {
                    "avg_realized_R": float(row.get("avg_realized_R") or 0.0),
                    "count": int(row.get("count") or 0),
                }
                for row in rows
                if row.get("setup_id")
            }
        except Exception:
            logger.warning(
                "[hl_allocator] Journal read failed — using neutral tilt", exc_info=True
            )
            return {}
