"""Tests for HL-PR-09: Risk Engine Hard Gates + Kill Switch + Circuit Breakers."""

import json
import time
from unittest.mock import patch

import fakeredis
import pytest

from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from redis_layer.keys import hl_kill_switch, hl_kill_switch_reason, hl_circuit_breaker_state
from risk.hl_limits import RiskDecision, HLRiskLimits
from risk.hl_kill_switch import HLKillSwitch
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_sizing import Signal, compute_size


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def fake_server():
    return fakeredis.FakeServer()


@pytest.fixture
def redis_ops(fake_server):
    from config.schema import RedisConfig
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=fake_server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


@pytest.fixture
def redis_ops2(fake_server):
    """Second RedisOperations instance on the same fakeredis server (simulates restart)."""
    from config.schema import RedisConfig
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=fake_server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


# ---------------------------------------------------------------------------
# HLRiskLimits tests
# ---------------------------------------------------------------------------

class TestHLRiskLimits:
    def setup_method(self):
        self.config = {
            "daily_loss_cap_pct": 0.03,
            "max_position_pct": 0.05,
            "max_total_exposure_pct": 0.20,
        }
        self.limits = HLRiskLimits(self.config)
        self.capital = 10_000.0

    # daily_loss cap: 0.03 * 10_000 = 300 USD
    @pytest.mark.parametrize(
        ("pnl_offset_from_cap", "capital", "approved", "reason"),
        [
            (0.01, 10_000.0, True, None),                # loss 0.01 inside the cap → approved
            (0.0, 10_000.0, False, "daily_loss_cap"),    # exactly at cap → vetoed
            (-1.0, 10_000.0, False, "daily_loss_cap"),   # one dollar past cap → vetoed
        ],
        ids=["below_cap", "at_cap", "above_cap"],
    )
    def test_check_daily_loss(self, pnl_offset_from_cap, capital, approved, reason):
        cap_usd = 0.03 * capital
        pnl_usd = -(cap_usd - pnl_offset_from_cap)
        result = self.limits.check_daily_loss(pnl_usd, capital)
        assert result.approved is approved
        if reason is not None:
            assert result.reason == reason

    def test_check_daily_loss_zero_capital(self):
        result = self.limits.check_daily_loss(-999.0, 0.0)
        assert result.approved is True
        assert result.reason == "no_capital"

    # position_size cap: 0.05 * 10_000 = 500 USD; at cap is allowed (not strictly greater)
    @pytest.mark.parametrize(
        ("offset_from_cap", "approved", "reason"),
        [
            (-0.01, True, None),                  # within cap
            (0.0, True, None),                    # exactly at cap → still allowed
            (0.01, False, "position_too_large"),  # one cent over → vetoed
        ],
        ids=["within_cap", "at_cap", "exceeds_cap"],
    )
    def test_check_position_size(self, offset_from_cap, approved, reason):
        max_usd = 0.05 * self.capital
        result = self.limits.check_position_size(max_usd + offset_from_cap, self.capital)
        assert result.approved is approved
        if reason is not None:
            assert result.reason == reason

    def test_exposure_within_cap(self):
        # 1000 open + 500 new = 1500, cap = 20% of 10000 = 2000
        result = self.limits.check_exposure([1000.0], 500.0, self.capital)
        assert result.approved is True

    def test_exposure_exceeds_cap(self):
        # 1500 open + 600 new = 2100 > 2000
        result = self.limits.check_exposure([1500.0], 600.0, self.capital)
        assert result.approved is False
        assert result.reason == "exposure_exceeded"

    def test_gate_never_raises(self):
        """All methods return RiskDecision even on bad inputs (not exceptions)."""
        result = self.limits.check_daily_loss(float("nan"), float("inf"))
        assert isinstance(result, RiskDecision)

        result = self.limits.check_position_size(-1.0, -1.0)
        assert isinstance(result, RiskDecision)

        result = self.limits.check_exposure(None, 0.0, self.capital)  # type: ignore
        assert isinstance(result, RiskDecision)

    def test_default_config(self):
        """HLRiskLimits works with empty config (uses defaults)."""
        limits = HLRiskLimits({})
        result = limits.check_daily_loss(-1_000_000.0, 1_000.0)
        # default cap is 3% of 1000 = 30; -1M is way below that
        assert result.approved is False


# ---------------------------------------------------------------------------
# HLKillSwitch tests
# ---------------------------------------------------------------------------

class TestHLKillSwitch:
    def test_inactive_by_default(self, redis_ops):
        ks = HLKillSwitch(redis_ops)
        assert ks.is_active() is False

    def test_activate(self, redis_ops):
        ks = HLKillSwitch(redis_ops)
        ks.activate("test_reason")
        assert ks.is_active() is True
        assert ks.get_reason() == "test_reason"

    def test_persists_across_instances(self, redis_ops, redis_ops2):
        ks1 = HLKillSwitch(redis_ops)
        ks1.activate("crash")

        ks2 = HLKillSwitch(redis_ops2)
        assert ks2.is_active() is True
        assert ks2.get_reason() == "crash"

    def test_deactivate(self, redis_ops):
        ks = HLKillSwitch(redis_ops)
        ks.activate("emergency")
        ks.deactivate()
        assert ks.is_active() is False
        assert ks.get_reason() is None

    def test_get_reason_when_inactive(self, redis_ops):
        ks = HLKillSwitch(redis_ops)
        assert ks.get_reason() is None

    def test_deactivate_idempotent(self, redis_ops):
        ks = HLKillSwitch(redis_ops)
        ks.deactivate()  # no error even if never activated
        assert ks.is_active() is False


# ---------------------------------------------------------------------------
# HLCircuitBreaker tests
# ---------------------------------------------------------------------------

class TestHLCircuitBreaker:
    def _make_cb(self, redis_ops, **config_overrides):
        config = {
            "cooldown_sec": 300,
            "max_consecutive_rejects": 5,
            "max_slippage_breaches_in_window": 3,
            "slippage_window": 10,
            "max_ws_disconnects_in_window": 3,
            "ws_disconnect_window_sec": 60,
        }
        config.update(config_overrides)
        return HLCircuitBreaker(redis_ops, config)

    def test_not_tripped_initially(self, redis_ops):
        cb = self._make_cb(redis_ops)
        assert cb.is_tripped() is False

    def test_trips_on_5_consecutive_rejects(self, redis_ops):
        cb = self._make_cb(redis_ops)
        for i in range(4):
            cb.record_reject()
            assert cb.is_tripped() is False, f"Should not be tripped after {i+1} rejects"
        cb.record_reject()  # 5th
        assert cb.is_tripped() is True

    def test_reset_on_successful_order(self, redis_ops):
        cb = self._make_cb(redis_ops)
        for _ in range(3):
            cb.record_reject()
        cb.record_successful_order()
        # Now need 5 fresh rejects to trip
        for i in range(4):
            cb.record_reject()
            assert cb.is_tripped() is False
        cb.record_reject()  # 5th
        assert cb.is_tripped() is True

    def test_record_flatten_does_not_trip_breaker(self, redis_ops):
        # SPEC-009 S9.3: a protective flatten is NOT a reject — many flattens never trip.
        cb = self._make_cb(redis_ops)
        for _ in range(10):
            cb.record_flatten()
        assert cb.is_tripped() is False

    def test_record_flatten_does_not_reset_consecutive_rejects(self, redis_ops):
        # A flatten must not mask an in-progress reject streak (no counter interference).
        cb = self._make_cb(redis_ops)
        for _ in range(4):
            cb.record_reject()
        cb.record_flatten()
        cb.record_reject()  # 5th reject still trips
        assert cb.is_tripped() is True

    def test_trips_on_3_slippage_in_10(self, redis_ops):
        cb = self._make_cb(redis_ops)
        cb.record_slippage_breach(True)
        cb.record_slippage_breach(True)
        assert cb.is_tripped() is False
        cb.record_slippage_breach(True)  # 3rd breach
        assert cb.is_tripped() is True

    def test_slippage_window_rolls(self, redis_ops):
        cb = self._make_cb(redis_ops)
        # Fill window: 8 non-breaches then 2 breaches → [F,F,F,F,F,F,F,F,T,T] = 2 breaches
        for _ in range(8):
            cb.record_slippage_breach(False)
        cb.record_slippage_breach(True)
        cb.record_slippage_breach(True)
        assert cb.is_tripped() is False
        # Add one more breach → window rolls to [F,F,F,F,F,F,F,T,T,T] = 3 breaches → tripped
        cb.record_slippage_breach(True)
        assert cb.is_tripped() is True

    def test_trips_on_3_ws_disconnects_in_60s(self, redis_ops):
        now = time.time()
        cb = self._make_cb(redis_ops)
        with patch("risk.hl_circuit_breakers.time") as mock_time:
            mock_time.time.return_value = now
            cb.record_ws_disconnect()
            cb.record_ws_disconnect()
            assert cb.is_tripped() is False
            cb.record_ws_disconnect()  # 3rd in window
            assert cb.is_tripped() is True

    def test_ws_disconnect_expires(self, redis_ops):
        now = time.time()
        cb = self._make_cb(redis_ops)
        with patch("risk.hl_circuit_breakers.time") as mock_time:
            # Record 3 disconnects: first two are >60s in the past
            mock_time.time.return_value = now - 61
            cb.record_ws_disconnect()
            cb.record_ws_disconnect()
            # Third is fresh
            mock_time.time.return_value = now
            cb.record_ws_disconnect()
            # Only 1 disconnect in window → not tripped
            assert cb.is_tripped() is False

    def test_auto_reset_after_cooldown(self, redis_ops):
        now = time.time()
        cb = self._make_cb(redis_ops, cooldown_sec=300)
        with patch("risk.hl_circuit_breakers.time") as mock_time:
            mock_time.time.return_value = now
            # Trip it
            for _ in range(5):
                cb.record_reject()
            assert cb.is_tripped() is True
            # Advance past cooldown
            mock_time.time.return_value = now + 301
            assert cb.is_tripped() is False

    def test_still_tripped_before_cooldown(self, redis_ops):
        now = time.time()
        cb = self._make_cb(redis_ops, cooldown_sec=300)
        with patch("risk.hl_circuit_breakers.time") as mock_time:
            mock_time.time.return_value = now
            for _ in range(5):
                cb.record_reject()
            assert cb.is_tripped() is True
            # Advance but not past cooldown
            mock_time.time.return_value = now + 299
            assert cb.is_tripped() is True

    def test_force_reset(self, redis_ops):
        cb = self._make_cb(redis_ops)
        for _ in range(5):
            cb.record_reject()
        assert cb.is_tripped() is True
        cb.reset()
        assert cb.is_tripped() is False

    def test_never_raises(self, redis_ops):
        """Circuit breaker methods return safely even under unexpected conditions."""
        cb = self._make_cb(redis_ops)
        # These should not raise
        cb.record_reject()
        cb.record_slippage_breach(True)
        cb.record_ws_disconnect()
        result = cb.is_tripped()
        assert isinstance(result, bool)
        cb.reset()


# ---------------------------------------------------------------------------
# compute_size tests
# ---------------------------------------------------------------------------

class _MockSignal:
    def __init__(self, price: float):
        self.price = price


class TestComputeSize:
    @pytest.mark.parametrize(
        ("price", "atr"),
        [
            (50_000.0, None),    # None ATR during warmup
            (50_000.0, 0.0),     # zero ATR
            (0.0, 0.02),         # zero price
            (50_000.0, -0.01),   # negative ATR
        ],
        ids=["none_atr", "zero_atr", "zero_price", "negative_atr"],
    )
    def test_returns_zero_for_invalid_inputs(self, price, atr):
        sig = _MockSignal(price)
        assert compute_size(sig, 10_000.0, atr, {}) == 0.0

    def test_normal(self):
        # (0.01 * 10000) / (2.0 * 0.02 * 50000) = 100 / 2000 = 0.05
        sig = _MockSignal(50_000.0)
        config = {"risk_pct": 0.01, "k_atr": 2.0, "max_position_pct": 0.05}
        result = compute_size(sig, 10_000.0, 0.02, config)
        assert abs(result - 0.05) < 1e-9

    def test_capped(self):
        # Very small ATR → very large raw_size → hits the position cap
        # raw = (0.01 * 10000) / (2.0 * 0.000001 * 50000) = 100 / 0.1 = 1000.0
        # cap = 10000 * 0.05 = 500.0 → result should be capped at 500.0
        sig = _MockSignal(50_000.0)
        config = {"risk_pct": 0.01, "k_atr": 2.0, "max_position_pct": 0.05}
        result = compute_size(sig, 10_000.0, 0.000001, config)
        cap = 10_000.0 * 0.05
        assert result == cap

    def test_default_config(self):
        sig = _MockSignal(50_000.0)
        result = compute_size(sig, 10_000.0, 0.02, {})
        assert isinstance(result, float)
        assert result > 0.0


# ---------------------------------------------------------------------------
# Redis key tests
# ---------------------------------------------------------------------------

def test_hl_risk_keys():
    assert hl_kill_switch() == "hl:kill_switch"
    assert hl_kill_switch_reason() == "hl:kill_switch:reason"
    assert hl_circuit_breaker_state() == "hl:circuit_breaker:state"
