"""
Canary / live production monitoring test for paper trading.

Requires the full Docker stack (real Redis, real agents).
NOT run by `make test` — invoke explicitly:

    PYTHONPATH=src pytest tests/e2e/test_paper_trading_canary.py -v -s \
        --log-cli-level=INFO

What this validates:
  - Full entry → settlement cycle completes with real Redis
  - Trade logs contain non-trivial, real-odds-based P&L
  - Exit reason codes are set (not left blank)
  - No positions are left orphaned after settlement
  - Decision trail is captured and written to logs/paper_canary_<ts>.json
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pytest
import redis as redis_lib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from config import load_config
from config.schema import RedisConfig
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from redis_layer.keys import (
    market_odds, paper_position, executor_last_trade,
    signal_ta, risk_portfolio, system_data_stale,
    learner_weights_current,
)
from contracts import (
    StrategySignal, MarketState, InvalidationRules, OrderIntent,
    RiskPortfolioState, LearnerWeights,
)
from agents.executor_agent import ExecutorAgent


# ── fixtures ───────────────────────────────────────────────────────────────

REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
CANARY_MARKET_IDS = ["canary-btc-yes-5min", "canary-eth-no-5min", "canary-sol-yes-5min"]
LOG_DIR = Path(__file__).parent.parent.parent / "logs"


@pytest.fixture(scope="module")
def live_raw_redis():
    """Connect to the real Redis (Docker stack must be running)."""
    r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
    try:
        r.ping()
    except Exception:
        pytest.skip("Real Redis not available — start the Docker stack first")
    return r


@pytest.fixture(scope="module")
def live_redis(live_raw_redis):
    """RedisClient wrapping the real Redis connection."""
    config = RedisConfig()
    client = RedisClient(config)
    client._client = live_raw_redis
    client._connected = True
    return client


@pytest.fixture(scope="module")
def live_redis_ops(live_redis):
    return RedisOperations(live_redis)


@pytest.fixture(scope="module")
def canary_config():
    cfg = load_config()
    cfg.executor.paper_mode = True
    cfg.data_pipeline.market_ids = CANARY_MARKET_IDS
    return cfg


RUN_START_TS: float = 0.0  # set by canary_cleanup; used to filter trade logs


@pytest.fixture(scope="module", autouse=True)
def canary_cleanup(live_raw_redis):
    """Wipe all canary Redis state before the test module runs, ensuring reruns start clean."""
    global RUN_START_TS
    for market_id in CANARY_MARKET_IDS:
        live_raw_redis.delete(paper_position(market_id))
        live_raw_redis.delete(signal_ta(market_id))
        live_raw_redis.delete(executor_last_trade(market_id))
        # Remove any accumulated trade logs from previous runs
        cursor = 0
        while True:
            cursor, keys = live_raw_redis.scan(cursor, match=f"trade:log:{market_id}:*", count=100)
            for k in keys:
                live_raw_redis.delete(k)
            if cursor == 0:
                break
    RUN_START_TS = time.time()
    yield


@pytest.fixture(scope="module")
def canary_agent(live_redis, canary_config, canary_cleanup):
    agent = ExecutorAgent(config=canary_config, redis_client=live_redis)
    agent._initialize()
    return agent


# ── seed helpers ───────────────────────────────────────────────────────────

def _seed_market_canary(
    redis_ops: RedisOperations,
    market_id: str,
    mid: float,
    direction: str = "YES",
    confidence: float = 0.70,
) -> None:
    """Seed a market with realistic signal and risk data for the canary run."""
    redis_ops.string_set(system_data_stale(), "0")

    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="canary_wyckoff",
        direction=direction,
        probability=mid,
        confidence=confidence,
        expected_edge_bps=150.0,
        expected_cost_bps=5.0,
        ev_after_costs_bps=100.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(
            price_below=round(mid - 0.06, 4) if direction == "YES" else None,
            price_above=round(mid + 0.06, 4) if direction == "NO" else None,
            time_expiry_sec=600,
        ),
        order_intent=OrderIntent.TAKER_MARKET,
        tags=["canary"],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())

    risk = RiskPortfolioState(
        status="approved", max_size_pct=1.0, reason="canary_ok", timestamp=time.time()
    )
    redis_ops.hash_set(risk_portfolio(), risk.to_redis_hash())

    weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), weights.to_redis_hash())

    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(round(mid - 0.01, 4)),
        "best_ask": str(round(mid + 0.01, 4)),
        "mid": str(mid),
        "timestamp": str(time.time()),
    })


def _collect_trade_logs(
    raw_redis: redis_lib.Redis,
    market_ids: list[str],
    since_ts: float = 0.0,
) -> list[dict]:
    """Collect settled trade logs from Redis written at or after since_ts."""
    logs = []
    for market_id in market_ids:
        keys = []
        cursor = 0
        while True:
            cursor, batch = raw_redis.scan(cursor, match=f"trade:log:{market_id}:*", count=100)
            keys.extend(batch)
            if cursor == 0:
                break
        for k in keys:
            # Key format: trade:log:{market_id}:{ts_ms}
            parts = k.split(":")
            if since_ts > 0 and len(parts) >= 4:
                try:
                    if int(parts[-1]) / 1000.0 < since_ts:
                        continue
                except (ValueError, IndexError):
                    pass
            data = raw_redis.hgetall(k)
            if data:
                logs.append(data)
    return logs


def _build_report(cycles: list[dict], trade_logs: list[dict]) -> dict:
    """Build the structured monitoring report."""
    exit_breakdown: dict[str, int] = defaultdict(int)
    outcome_breakdown: dict[str, int] = defaultdict(int)
    pnl_values = []

    for log in trade_logs:
        exit_breakdown[log.get("exit_reason_code", "unknown")] += 1
        outcome_breakdown[log.get("outcome", "unknown")] += 1
        pnl = log.get("pnl_pct")
        if pnl is not None:
            try:
                pnl_values.append(float(pnl))
            except (ValueError, TypeError):
                pass

    total = len(trade_logs)
    wins = outcome_breakdown.get("win", 0)
    return {
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "markets": CANARY_MARKET_IDS,
        "cycles_run": len(cycles),
        "total_settled": total,
        "win_rate": round(wins / total, 4) if total else None,
        "avg_pnl_pct": round(sum(pnl_values) / len(pnl_values), 6) if pnl_values else None,
        "min_pnl_pct": round(min(pnl_values), 6) if pnl_values else None,
        "max_pnl_pct": round(max(pnl_values), 6) if pnl_values else None,
        "exit_reason_breakdown": dict(exit_breakdown),
        "outcome_breakdown": dict(outcome_breakdown),
        "cycles": cycles,
        "trade_logs": trade_logs,
    }


# ── canary tests ───────────────────────────────────────────────────────────

@pytest.mark.canary
class TestPaperTradingCanary:
    """Full end-to-end paper trading canary. Runs against real Docker Redis."""

    def test_entry_cycle_stores_position_in_real_redis(
        self, canary_agent, live_redis_ops, live_raw_redis
    ):
        """Cycle N: executor stores a paper position in real Redis for each market."""
        entry_odds = {
            "canary-btc-yes-5min": 0.58,
            "canary-eth-no-5min": 0.42,
            "canary-sol-yes-5min": 0.65,
        }

        for market_id in CANARY_MARKET_IDS:
            _seed_market_canary(
                live_redis_ops, market_id,
                mid=entry_odds[market_id],
                direction="YES" if "yes" in market_id else "NO",
            )
            live_raw_redis.delete(executor_last_trade(market_id))

        canary_agent.run_cycle()

        for market_id in CANARY_MARKET_IDS:
            assert live_raw_redis.exists(paper_position(market_id)), \
                f"No paper position opened for {market_id}"

        print(f"\n  [canary] Entry cycle: {len(CANARY_MARKET_IDS)} positions opened in real Redis")

    def test_settlement_cycle_writes_real_trade_logs(
        self, canary_agent, live_redis_ops, live_raw_redis
    ):
        """Cycle N+1: executor settles positions and writes real trade logs."""
        # Move odds to simulate favourable market movement (all trades WIN)
        settlement_odds = {
            "canary-btc-yes-5min": 0.63,   # YES: moved up → WIN
            "canary-eth-no-5min": 0.37,    # NO:  moved down → WIN
            "canary-sol-yes-5min": 0.70,   # YES: moved up → WIN
        }

        for market_id in CANARY_MARKET_IDS:
            _seed_market_canary(
                live_redis_ops, market_id,
                mid=settlement_odds[market_id],
                direction="YES" if "yes" in market_id else "NO",
            )
            # Clear cycle guard so settlement cycle can run
            live_raw_redis.delete(executor_last_trade(market_id))

        canary_agent.run_cycle()

        logs = _collect_trade_logs(live_raw_redis, CANARY_MARKET_IDS, since_ts=RUN_START_TS)
        assert len(logs) == len(CANARY_MARKET_IDS), \
            f"Expected {len(CANARY_MARKET_IDS)} trade logs, got {len(logs)}"

        print(f"\n  [canary] Settlement cycle: {len(logs)} trade logs written")
        for log in logs:
            pnl = float(log.get("pnl_pct", 0)) * 100
            print(
                f"    {log.get('market_id')}  "
                f"outcome={log.get('outcome')}  "
                f"pnl={pnl:+.3f}%  "
                f"exit={log.get('exit_reason_code')}"
            )

    def test_trade_logs_contain_real_non_trivial_pnl(self, live_raw_redis):
        """P&L must not be the old flat ±0.0001 value — must reflect real odds movement."""
        logs = _collect_trade_logs(live_raw_redis, CANARY_MARKET_IDS, since_ts=RUN_START_TS)
        for log in logs:
            pnl = float(log.get("pnl_pct", 0))
            assert abs(pnl) != 0.0001, \
                f"Flat P&L detected in {log.get('market_id')} — old fake outcome still in use"
            assert pnl != 0.0, \
                f"Zero P&L in {log.get('market_id')} — settlement may not have run"

    def test_trade_logs_have_exit_reason_codes(self, live_raw_redis):
        """Every settled trade must have a valid ExitReasonCode (lowercase)."""
        valid_codes = {"filled_tp", "filled_sl", "time_stop", "invalidation"}
        logs = _collect_trade_logs(live_raw_redis, CANARY_MARKET_IDS, since_ts=RUN_START_TS)
        for log in logs:
            code = log.get("exit_reason_code")
            assert code in valid_codes, \
                f"Invalid exit_reason_code '{code}' in trade log for {log.get('market_id')}"

    def test_no_orphaned_positions_after_settlement(
        self, canary_agent, live_raw_redis, live_redis_ops
    ):
        """After a drain cycle (no signals), no paper:position:* keys remain.

        The previous settlement cycle also opens round-2 positions (correct
        behaviour — new signal + new odds → new entry).  We clear the TA
        signals and run one final drain cycle so those round-2 positions are
        settled and no positions are left in Redis.
        """
        # Remove all TA signals so no new entries are placed during drain cycle
        for market_id in CANARY_MARKET_IDS:
            live_raw_redis.delete(signal_ta(market_id))

        # Drain cycle — settles round-2 positions without opening new ones
        canary_agent.run_cycle()

        for market_id in CANARY_MARKET_IDS:
            assert not live_raw_redis.exists(paper_position(market_id)), \
                f"Orphaned position found for {market_id} after drain cycle"

    def test_generate_monitoring_report(self, live_raw_redis, live_redis_ops):
        """Generate and save the full structured monitoring report to logs/."""
        logs = _collect_trade_logs(live_raw_redis, CANARY_MARKET_IDS, since_ts=RUN_START_TS)
        cycles = [
            {"cycle": "entry",      "note": "positions opened with real entry odds"},
            {"cycle": "settlement", "note": "positions settled against updated market odds"},
        ]
        report = _build_report(cycles, logs)

        LOG_DIR.mkdir(exist_ok=True)
        ts = datetime.now(tz=timezone.utc).strftime("%Y%m%d_%H%M%S")
        report_path = LOG_DIR / f"paper_canary_{ts}.json"
        report_path.write_text(json.dumps(report, indent=2))

        print(f"\n  [canary] Monitoring report saved to {report_path}")
        print(f"  win_rate={report['win_rate']}  avg_pnl={report['avg_pnl_pct']}")
        print(f"  exit_breakdown={report['exit_reason_breakdown']}")

        assert report["total_settled"] > 0
        assert json.loads(report_path.read_text())["total_settled"] > 0
