"""WI-7 — TA regime-awareness: soft pre-filter using hl:allocator:current_config.

Three scenarios:
(a) setup inactive for symbol → TA suppresses it + increments counter
(b) allocator config absent → TA emits (fail-open, never silent)
(c) setup active for symbol → published normally
"""

from __future__ import annotations

import json
import time
from unittest.mock import MagicMock

import fakeredis
import pytest

from allocator.config import AllocationConfig
from agents.hl_ta_agent import HLTAAgent
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_allocator_config,
    hl_features,
    hl_monitoring_metrics,
    hl_signals,
    system_data_stale,
)
from redis_layer.operations import RedisOperations
from strategy.base import Signal
from venues.hyperliquid.config import HLConfig


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _redis() -> tuple[RedisClient, RedisOperations]:
    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


def _hl_config(symbols: list[str] | None = None) -> HLConfig:
    return HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=symbols or ["BTC"],
    )


def _strategy_config() -> dict:
    return {
        "imbalance_min": 0.10,
        "confidence": 0.65,
        "default_size": 1.0,
        "adx_trend_min": 25.0,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
        "z_threshold": 1.5,
        "vol_cap_bps": 100.0,
        "compression_ratio": 0.70,
        "atr_window": 20,
        "spread_cap_bps": 15.0,
        "imbalance_threshold": 0.05,
        "adx_range_max": 20.0,
        "pre_trade_min_fields": 5,
        "pre_trade_blocking": False,
    }


def _features(ts_ms: int = 1000) -> dict:
    return {
        "updated_ts_ms": ts_ms,
        "mark_px": 50000.0,
        "oracle_px": 50000.0,
        "spread_bps": 5.0,
        "atr_1m": 100.0,
        "atr_5m": 200.0,
    }


def _allocation_json(active_by_symbol: dict[str, dict[str, bool]]) -> str:
    """Build a valid AllocationConfig JSON with the given per-symbol active map."""
    cfg = AllocationConfig(
        allocator_id="test-alloc-1",
        ts_ms=int(time.time() * 1000),
        source="deterministic",
        regime_by_symbol={"BTC": "RANGING"},
        active={"hl_range_reversion": True, "hl_trend_continuation": True},
        weights={"hl_range_reversion": 1.0, "hl_trend_continuation": 1.0},
        families={"hl_range_reversion": "range", "hl_trend_continuation": "trend"},
        active_by_symbol=active_by_symbol,
    )
    return cfg.to_json()


def _mock_strategy(setup_id: str, confidence: float = 0.9) -> MagicMock:
    """Return a mock strategy that always fires a signal with the given setup_id.

    NOTE: We do NOT set a real StrategyMeta on the mock — _strategy_interval()
    checks isinstance(meta, StrategyMeta) and returns "1m" by default when that
    check fails (the MagicMock auto-attribute path). So the mock is always
    treated as a 1m-interval strategy, which is what we want.
    """
    sig = Signal(
        symbol="BTC",
        side=Side.LONG,
        size=1.0,
        confidence=confidence,
        setup_id=setup_id,
        exchange_ts=int(time.time() * 1000),
    )
    mock = MagicMock()
    mock.on_bar.return_value = sig
    # Do NOT set mock.meta — the MagicMock auto-attribute fails isinstance(meta,
    # StrategyMeta), so _strategy_interval() returns "1m" (the 1m-strategy path).
    return mock


# ---------------------------------------------------------------------------
# (a) setup INACTIVE for symbol → suppressed + counter incremented
# ---------------------------------------------------------------------------


class TestTARegimeSuppression:
    def test_inactive_setup_is_not_published(self):
        """WI-7(a): when allocator marks setup inactive for symbol, TA must not publish it."""
        client, ops = _redis()
        global_config = load_config()
        agent = HLTAAgent(global_config, _hl_config(["BTC"]), client, _strategy_config())
        agent._initialize()

        # Allocator marks hl_range_reversion inactive for BTC
        alloc_json = _allocation_json({"BTC": {"hl_range_reversion": False}})
        ops.string_set(hl_allocator_config(), alloc_json, ttl=None)

        # Strategy fires a signal for the inactive setup
        agent._strategies["BTC"] = [_mock_strategy("hl_range_reversion")]
        ops.string_set(hl_features("BTC"), json.dumps(_features(ts_ms=10_000)), ttl=None)

        agent.run_cycle()

        # Nothing published to the signal stream
        assert ops.stream_len(hl_signals("BTC")) == 0, (
            "Expected TA to self-suppress the inactive setup; signal should NOT be in stream"
        )

    def test_inactive_setup_increments_suppressed_counter(self):
        """WI-7(a): suppressing an inactive setup must increment ta_self_suppressed_total."""
        client, ops = _redis()
        global_config = load_config()
        agent = HLTAAgent(global_config, _hl_config(["BTC"]), client, _strategy_config())
        agent._initialize()

        # Allocator marks hl_trend_continuation inactive for BTC
        alloc_json = _allocation_json({"BTC": {"hl_trend_continuation": False}})
        ops.string_set(hl_allocator_config(), alloc_json, ttl=None)

        agent._strategies["BTC"] = [_mock_strategy("hl_trend_continuation")]
        ops.string_set(hl_features("BTC"), json.dumps(_features(ts_ms=20_000)), ttl=None)

        agent.run_cycle()

        metrics = ops.hash_get(hl_monitoring_metrics())
        counter = int(metrics.get("ta_self_suppressed_total", 0))
        assert counter >= 1, (
            f"Expected ta_self_suppressed_total >= 1 in hl:monitoring:metrics; got {counter}"
        )


# ---------------------------------------------------------------------------
# (b) allocator config ABSENT → fail-open, TA still emits (no deadlock)
# ---------------------------------------------------------------------------


class TestTAFailOpen:
    def test_missing_allocator_config_emits_signal(self):
        """WI-7(b): when hl:allocator:current_config is absent, TA must NOT go silent."""
        client, ops = _redis()
        global_config = load_config()
        agent = HLTAAgent(global_config, _hl_config(["BTC"]), client, _strategy_config())
        agent._initialize()

        # Deliberately do NOT write hl:allocator:current_config
        agent._strategies["BTC"] = [_mock_strategy("hl_range_reversion")]
        ops.string_set(hl_features("BTC"), json.dumps(_features(ts_ms=30_000)), ttl=None)

        agent.run_cycle()

        entries = ops.stream_range(hl_signals("BTC"))
        assert len(entries) == 1, (
            "Fail-open: TA must still emit when allocator config is absent"
        )

    def test_unparseable_allocator_config_emits_signal(self):
        """WI-7(b): malformed JSON in hl:allocator:current_config triggers fail-open."""
        client, ops = _redis()
        global_config = load_config()
        agent = HLTAAgent(global_config, _hl_config(["BTC"]), client, _strategy_config())
        agent._initialize()

        # Corrupt JSON in the allocator config key
        ops.string_set(hl_allocator_config(), "NOT_VALID_JSON{{{", ttl=None)

        agent._strategies["BTC"] = [_mock_strategy("hl_range_reversion")]
        ops.string_set(hl_features("BTC"), json.dumps(_features(ts_ms=40_000)), ttl=None)

        agent.run_cycle()

        entries = ops.stream_range(hl_signals("BTC"))
        assert len(entries) == 1, (
            "Fail-open: TA must still emit when allocator config is unparseable"
        )

    def test_floor_config_emits_signal(self):
        """WI-7(b): floor config (is_active → True for everything) → TA emits normally."""
        client, ops = _redis()
        global_config = load_config()
        agent = HLTAAgent(global_config, _hl_config(["BTC"]), client, _strategy_config())
        agent._initialize()

        # Write a floor config (source="floor", empty dicts → is_active=True always)
        ops.string_set(hl_allocator_config(), AllocationConfig.floor().to_json(), ttl=None)

        agent._strategies["BTC"] = [_mock_strategy("hl_range_reversion")]
        ops.string_set(hl_features("BTC"), json.dumps(_features(ts_ms=50_000)), ttl=None)

        agent.run_cycle()

        entries = ops.stream_range(hl_signals("BTC"))
        assert len(entries) == 1, (
            "Fail-open: TA must emit when allocator config is floor"
        )


# ---------------------------------------------------------------------------
# (c) setup ACTIVE for symbol → published normally
# ---------------------------------------------------------------------------


class TestTAActiveSetupPublished:
    def test_active_setup_is_published(self):
        """WI-7(c): when allocator marks setup active for symbol, TA publishes it."""
        client, ops = _redis()
        global_config = load_config()
        agent = HLTAAgent(global_config, _hl_config(["BTC"]), client, _strategy_config())
        agent._initialize()

        # Allocator marks hl_range_reversion active for BTC
        alloc_json = _allocation_json({"BTC": {"hl_range_reversion": True}})
        ops.string_set(hl_allocator_config(), alloc_json, ttl=None)

        agent._strategies["BTC"] = [_mock_strategy("hl_range_reversion")]
        ops.string_set(hl_features("BTC"), json.dumps(_features(ts_ms=60_000)), ttl=None)

        agent.run_cycle()

        entries = ops.stream_range(hl_signals("BTC"))
        assert len(entries) == 1, "Expected the active setup's signal to be published"
        _, fields = entries[0]
        assert fields.get("setup_id") == "hl_range_reversion"

    def test_mixed_setups_only_active_one_published(self):
        """WI-7(c): with two strategies, only the active one's signal reaches the stream."""
        client, ops = _redis()
        global_config = load_config()
        agent = HLTAAgent(global_config, _hl_config(["BTC"]), client, _strategy_config())
        agent._initialize()

        # BTC: range_reversion=ACTIVE, trend_continuation=INACTIVE
        alloc_json = _allocation_json(
            {"BTC": {"hl_range_reversion": True, "hl_trend_continuation": False}}
        )
        ops.string_set(hl_allocator_config(), alloc_json, ttl=None)

        # Both strategies fire; inactive one should be pre-filtered
        agent._strategies["BTC"] = [
            _mock_strategy("hl_range_reversion", confidence=0.85),
            _mock_strategy("hl_trend_continuation", confidence=0.95),  # higher confidence but inactive
        ]
        ops.string_set(hl_features("BTC"), json.dumps(_features(ts_ms=70_000)), ttl=None)

        agent.run_cycle()

        entries = ops.stream_range(hl_signals("BTC"))
        assert len(entries) == 1
        _, fields = entries[0]
        assert fields.get("setup_id") == "hl_range_reversion", (
            "Inactive setup must not win even if it has higher confidence"
        )
