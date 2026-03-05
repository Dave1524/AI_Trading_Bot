"""Unit tests for playbook (STRAT-002): Spring, Upthrust, BOS+Retest, gating, tie-break, range, volume."""

import pytest

from config.loader import load_config
from contracts import CostModelOutput, HypothesisResult, StrategySignal
from contracts.enums import MarketState, OrderIntent
from playbook.playbook import try_playbook_signal
from playbook.range import is_at_range_boundary, range_support_resistance
from playbook.volume import apply_volume_confidence_modifier, volume_ma


# --- Fixtures ---


@pytest.fixture
def default_config():
    return load_config()


@pytest.fixture
def cost_output():
    return CostModelOutput(
        spread_bps=20.0,
        fee_bps=0.0,
        slippage_bps=5.0,
        impact_bps=3.0,
        gas_usd=0.01,
        gas_bps=2.0,
        expected_cost_bps=30.0,
    )


def _spring_result(active: bool = True, reclaim_ratio: float = 0.7):
    return HypothesisResult(
        hypothesis_id="wyckoff_spring",
        active=active,
        features={"sweep_depth_bps": 25.0, "reclaim_ratio": reclaim_ratio, "bar_count": 10.0},
        setup_id="wyckoff_spring",
    )


def _upthrust_result(active: bool = True, reclaim_ratio: float = 0.65):
    return HypothesisResult(
        hypothesis_id="upthrust",
        active=active,
        features={"sweep_depth_bps": 20.0, "reclaim_ratio": reclaim_ratio, "bar_count": 10.0},
        setup_id="upthrust",
    )


def _bos_result(active: bool = True, break_direction: float = 1.0):
    return HypothesisResult(
        hypothesis_id="bos_retest",
        active=active,
        features={
            "break_magnitude_bps": 30.0,
            "retest_ratio": 0.6,
            "bar_count": 15.0,
            "break_direction": break_direction,
        },
        setup_id="bos_retest",
    )


# --- Wyckoff Spring ---


class TestPlaybookWyckoffSpring:
    def test_spring_produces_valid_signal(self, default_config, cost_output):
        results = [_spring_result(active=True)]
        signal = try_playbook_signal(
            market_id="m1",
            market_state=MarketState.RANGE,
            hypothesis_results=results,
            cost_output=cost_output,
            fill_prob=0.9,
            market_odds=0.40,
            daily_trades_today=0,
            config=default_config,
            price_series=[(1700000000 + i, 95000.0 + i * 2) for i in range(20)],
        )
        assert signal is not None
        assert signal.direction == "YES"
        assert signal.setup_id == "wyckoff_spring"
        assert "wyckoff_spring" in signal.tags
        assert signal.invalidations.price_below is not None
        assert signal.invalidations.time_expiry_sec > 0
        assert signal.invalidations.time_in_trade_exit_sec > 0
        assert signal.ev_after_costs_bps == signal.expected_edge_bps - signal.expected_cost_bps

    def test_spring_inactive_returns_none(self, default_config, cost_output):
        results = [_spring_result(active=False)]
        signal = try_playbook_signal(
            market_id="m1",
            market_state=MarketState.RANGE,
            hypothesis_results=results,
            cost_output=cost_output,
            fill_prob=0.9,
            market_odds=0.5,
            daily_trades_today=0,
            config=default_config,
        )
        assert signal is None


# --- Upthrust ---


class TestPlaybookUpthrust:
    def test_upthrust_produces_valid_signal(self, default_config, cost_output):
        results = [_upthrust_result(active=True)]
        signal = try_playbook_signal(
            market_id="m1",
            market_state=MarketState.RANGE,
            hypothesis_results=results,
            cost_output=cost_output,
            fill_prob=0.85,
            market_odds=0.44,
            daily_trades_today=0,
            config=default_config,
            price_series=[(1700000000 + i, 96000.0 - i * 2) for i in range(20)],
        )
        assert signal is not None
        assert signal.direction == "NO"
        assert signal.setup_id == "upthrust"
        assert "upthrust" in signal.tags
        assert signal.invalidations.price_above is not None
        assert signal.invalidations.time_expiry_sec > 0
        assert signal.invalidations.time_in_trade_exit_sec > 0

    def test_upthrust_inactive_returns_none(self, default_config, cost_output):
        results = [_upthrust_result(active=False)]
        signal = try_playbook_signal(
            market_id="m1",
            market_state=MarketState.RANGE,
            hypothesis_results=results,
            cost_output=cost_output,
            fill_prob=0.9,
            market_odds=0.5,
            daily_trades_today=0,
            config=default_config,
        )
        assert signal is None


# --- BOS+Retest ---


class TestPlaybookBosRetest:
    def test_bos_retest_produces_valid_signal_yes(self, default_config, cost_output):
        results = [_bos_result(active=True, break_direction=1.0)]
        signal = try_playbook_signal(
            market_id="m1",
            market_state=MarketState.TREND_UP,
            hypothesis_results=results,
            cost_output=cost_output,
            fill_prob=0.88,
            market_odds=0.60,
            daily_trades_today=0,
            config=default_config,
        )
        assert signal is not None
        assert signal.direction == "YES"
        assert signal.setup_id == "bos_retest"
        assert "bos_retest" in signal.tags
        assert signal.invalidations.time_expiry_sec > 0
        assert signal.invalidations.time_in_trade_exit_sec > 0
        assert signal.time_horizon_sec > 0
        assert signal.order_intent == OrderIntent.MAKER_LIMIT

    def test_bos_retest_produces_direction_no(self, default_config, cost_output):
        results = [_bos_result(active=True, break_direction=0.0)]
        signal = try_playbook_signal(
            market_id="m1",
            market_state=MarketState.TREND_DOWN,
            hypothesis_results=results,
            cost_output=cost_output,
            fill_prob=0.85,
            market_odds=0.45,
            daily_trades_today=0,
            config=default_config,
        )
        assert signal is not None
        assert signal.direction == "NO"


# --- Gating ---


class TestPlaybookGating:
    def test_market_state_none_returns_none(self, default_config, cost_output):
        signal = try_playbook_signal(
            market_id="m1",
            market_state=None,
            hypothesis_results=[_spring_result(active=True)],
            cost_output=cost_output,
            fill_prob=0.9,
            market_odds=0.5,
            daily_trades_today=0,
            config=default_config,
        )
        assert signal is None

    def test_daily_trades_at_cap_returns_none(self, default_config, cost_output):
        default_config.playbook.daily_trade_cap = 2
        signal = try_playbook_signal(
            market_id="m1",
            market_state=MarketState.RANGE,
            hypothesis_results=[_spring_result(active=True)],
            cost_output=cost_output,
            fill_prob=0.9,
            market_odds=0.5,
            daily_trades_today=2,
            config=default_config,
            price_series=[(1700000000 + i, 95000.0) for i in range(20)],
        )
        assert signal is None

    def test_no_active_playbook_pattern_returns_none(self, default_config, cost_output):
        results = [
            _spring_result(active=False),
            _upthrust_result(active=False),
            _bos_result(active=False),
        ]
        signal = try_playbook_signal(
            market_id="m1",
            market_state=MarketState.RANGE,
            hypothesis_results=results,
            cost_output=cost_output,
            fill_prob=0.9,
            market_odds=0.5,
            daily_trades_today=0,
            config=default_config,
        )
        assert signal is None


# --- Tie-break ---


class TestPlaybookTieBreak:
    def test_multiple_active_single_signal_priority_order(self, default_config, cost_output):
        results = [
            _spring_result(active=True, reclaim_ratio=0.6),
            _upthrust_result(active=True, reclaim_ratio=0.6),
        ]
        signal = try_playbook_signal(
            market_id="m1",
            market_state=MarketState.RANGE,
            hypothesis_results=results,
            cost_output=cost_output,
            fill_prob=0.9,
            market_odds=0.40,
            daily_trades_today=0,
            config=default_config,
            price_series=[(1700000000 + i, 95000.0 + i) for i in range(20)],
        )
        assert signal is not None
        # setup_priority_order is [wyckoff_spring, upthrust, bos_retest]; equal confidence -> first wins
        assert signal.setup_id == "wyckoff_spring"


# --- Range (AC-07) ---


class TestPlaybookRange:
    def test_mid_range_no_range_setup_fires(self, default_config, cost_output):
        # Price series with current price in the middle (not at support/resistance)
        # support ~ min, resistance ~ max; current at 95500, support 95400, resistance 95600
        # boundary_tolerance 0.002 -> 95400*0.998=95209, 95600*1.002=95811; 95500 not at boundary
        price_series = [(1700000000 + i, 95400.0 + (i * 10)) for i in range(20)]  # 95400..95590
        support, resistance = range_support_resistance(price_series, 5)
        assert support is not None and resistance is not None
        current = price_series[-1][1]
        at_bound = is_at_range_boundary(current, support, resistance, 0.002)
        # 95590 vs support 95400, resistance 95590 -> current == resistance, so at_bound True
        # Make a series where current is clearly mid-range: e.g. support 94k, resistance 96k, current 95k
        price_series_mid = [(1700000000 + i, 94000.0 + i * 100) for i in range(20)]  # 94000 to 95100
        support, resistance = range_support_resistance(price_series_mid, 5)
        current = price_series_mid[-1][1]  # 95100
        at_bound = is_at_range_boundary(current, support, resistance, 0.002)
        # 95100: distance to 94000 = 1100, 1100/94000 = 0.0117 > 0.002; to 95100 (resistance) = 0
        # So at_bound could be True if 95100 is resistance. Let's use a clearer case: support=100, resistance=200, current=150. 150/100=1.5, 150 not near 100 (50/100=50% > 0.2%), not near 200 (50/200=25% > 0.2%). So at_bound False.
        support, resistance = 100.0, 200.0
        assert is_at_range_boundary(150.0, support, resistance, 0.002) is False
        assert is_at_range_boundary(100.1, support, resistance, 0.002) is True   # 0.1% from support
        assert is_at_range_boundary(199.7, support, resistance, 0.002) is True   # 0.15% from resistance

    def test_mid_range_spring_upthrust_not_emitted(self, default_config, cost_output):
        # Price series where last price is mid-range (not within 0.2% of support or resistance)
        price_series = [
            (1700000000, 94000.0),
            (1700000001, 94200.0),
            (1700000002, 95000.0),
            (1700000003, 95800.0),
            (1700000004, 95000.0),  # current mid-range: 95000 vs support 94000, resistance 95800
        ]
        support, res = range_support_resistance(price_series, 5)
        current = price_series[-1][1]
        at_b = is_at_range_boundary(current, support, res, 0.002)
        assert at_b is False
        results = [_spring_result(active=True)]
        signal = try_playbook_signal(
            market_id="m1",
            market_state=MarketState.RANGE,
            hypothesis_results=results,
            cost_output=cost_output,
            fill_prob=0.9,
            market_odds=0.5,
            daily_trades_today=0,
            config=default_config,
            price_series=price_series,
        )
        assert signal is None


# --- Volume (FR-17) ---


class TestPlaybookVolume:
    def test_low_volume_penalty_reduces_confidence(self):
        confidence = 0.8
        volume_series = [100.0] * 19 + [50.0]  # last bar 50, MA(20)=97.5; 50 < 1.0*97.5
        out = apply_volume_confidence_modifier(
            confidence,
            volume_series,
            volume_ma_multiplier=1.0,
            volume_ma_bars=20,
            low_volume_penalty=0.7,
            missing_volume_no_penalty=True,
        )
        assert out < confidence
        assert out == pytest.approx(0.8 * 0.7, rel=1e-2)

    def test_volume_missing_no_penalty(self):
        confidence = 0.8
        out = apply_volume_confidence_modifier(
            confidence,
            None,
            volume_ma_multiplier=1.0,
            volume_ma_bars=20,
            low_volume_penalty=0.7,
            missing_volume_no_penalty=True,
        )
        assert out == confidence

    def test_volume_ma_insufficient_data_returns_none(self):
        assert volume_ma([1.0, 2.0], 5) is None
        assert volume_ma([], 10) is None
