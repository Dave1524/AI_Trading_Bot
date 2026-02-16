"""STRAT-004: Unit tests for liquidity checker, slippage tracker, and per-market config.

Covers:
- AC-01: Market with $4k liquidity → not eligible
- AC-02: Position cap at 1% of liquidity → $150 capped to $100
- AC-03: Slippage breach → 25% threshold increase + alert
- AC-04: Impact >0.5% → trade rejected
- AC-05: Per-market config → thinner markets get stricter settings
- Phase 2 gate checks 3, 4, 5
"""

import pytest

from contracts import LiquiditySnapshot, LiquidityCheckResult, SlippageRecord
from contracts.liquidity import LiquidityConfig
from liquidity.checker import (
    check_eligibility,
    cap_position_size,
    estimate_impact_pct,
    _get_effective_config,
)
from liquidity.slippage_tracker import SlippageTracker


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def default_liq_config():
    return LiquidityConfig()


@pytest.fixture
def good_snapshot():
    """Market with $10k liquidity — passes min check."""
    return LiquiditySnapshot(
        mid_price=0.55,
        available_liquidity_usd=10_000.0,
        depth_bps=50.0,
        imbalance=0.6,
    )


@pytest.fixture
def thin_snapshot():
    """Market with $4k liquidity — fails min check."""
    return LiquiditySnapshot(
        mid_price=0.50,
        available_liquidity_usd=4_000.0,
        depth_bps=30.0,
        imbalance=0.5,
    )


# ---------------------------------------------------------------------------
# AC-01: Min liquidity check (FR-01) — Phase 2 gate check 3, 4
# ---------------------------------------------------------------------------

class TestMinLiquidity:
    def test_market_below_5k_rejected(self, thin_snapshot, default_liq_config):
        """AC-01: Market with $4,000 available liquidity is not eligible."""
        result = check_eligibility(thin_snapshot, 50.0, default_liq_config)
        assert not result.allowed
        assert "insufficient liquidity" in result.reason

    def test_market_exactly_5k_passes(self, default_liq_config):
        """Edge: exactly $5k should pass (not strictly less than)."""
        snap = LiquiditySnapshot(mid_price=0.5, available_liquidity_usd=5000.0, depth_bps=40.0, imbalance=0.5)
        result = check_eligibility(snap, 10.0, default_liq_config)
        assert result.allowed

    def test_market_above_5k_passes(self, good_snapshot, default_liq_config):
        result = check_eligibility(good_snapshot, 50.0, default_liq_config)
        assert result.allowed

    def test_zero_liquidity_rejected(self, default_liq_config):
        snap = LiquiditySnapshot(mid_price=0.5, available_liquidity_usd=0.0, depth_bps=0.0, imbalance=0.0)
        result = check_eligibility(snap, 50.0, default_liq_config)
        assert not result.allowed

    def test_missing_mid_price_rejected(self, default_liq_config):
        """Edge case §6.6: mid price unavailable → treat as zero liquidity."""
        snap = LiquiditySnapshot(mid_price=0.0, available_liquidity_usd=10000.0, depth_bps=50.0, imbalance=0.5)
        result = check_eligibility(snap, 50.0, default_liq_config)
        assert not result.allowed
        assert "mid price" in result.reason


# ---------------------------------------------------------------------------
# AC-02: Position cap (FR-02)
# ---------------------------------------------------------------------------

class TestPositionCap:
    def test_position_capped_at_1pct(self, good_snapshot, default_liq_config):
        """AC-02: $10k liquidity, 1% cap = $100. Request $150 → capped to $100."""
        result = check_eligibility(good_snapshot, 150.0, default_liq_config)
        assert result.allowed
        assert result.capped_size == pytest.approx(100.0)

    def test_position_within_cap_unchanged(self, good_snapshot, default_liq_config):
        """Request $50 (within 1% of $10k = $100) → size unchanged."""
        result = check_eligibility(good_snapshot, 50.0, default_liq_config)
        assert result.allowed
        assert result.capped_size == pytest.approx(50.0)

    def test_cap_position_size_function(self):
        assert cap_position_size(200.0, 10_000.0, 0.01) == pytest.approx(100.0)
        assert cap_position_size(50.0, 10_000.0, 0.01) == pytest.approx(50.0)
        assert cap_position_size(100.0, 10_000.0, 0.01) == pytest.approx(100.0)


# ---------------------------------------------------------------------------
# AC-03: Slippage breach → 25% threshold increase (FR-03, FR-04)
# ---------------------------------------------------------------------------

class TestSlippageTracker:
    def test_no_breach_below_threshold(self):
        tracker = SlippageTracker(window_size=50, alert_pct=0.01, min_sample=20)
        for i in range(50):
            rec = SlippageRecord.from_prices(f"t{i}", 0.55, 0.5545)  # ~0.9% slippage
            breached = tracker.record("mkt1", rec)
        assert not breached
        assert tracker.average_slippage("mkt1") < 0.01

    def test_breach_triggers_alert(self):
        """AC-03: Average slippage 1.2% over 50 trades → breach triggered."""
        tracker = SlippageTracker(window_size=50, alert_pct=0.01, min_sample=20)
        breached_any = False
        for i in range(50):
            rec = SlippageRecord.from_prices(f"t{i}", 0.55, 0.5566)  # ~1.2% slippage
            if tracker.record("mkt1", rec):
                breached_any = True
        assert breached_any
        assert tracker.average_slippage("mkt1") > 0.01

    def test_threshold_increases_on_breach(self):
        """AC-03: After breach, min liquidity $5000 → $6250 (single fire)."""
        tracker = SlippageTracker(window_size=50, alert_pct=0.01, breach_multiplier=1.25, min_sample=20)
        for i in range(50):
            rec = SlippageRecord.from_prices(f"t{i}", 0.55, 0.5570)  # ~1.27% slippage
            tracker.record("mkt1", rec)

        # Breach fires once when crossing threshold (at min_sample), not on every record
        assert tracker.breach_count("mkt1") == 1
        eff_min = tracker.effective_min_liquidity("mkt1", 5000.0)
        assert eff_min == pytest.approx(6250.0)

    def test_multiple_breaches_compound(self):
        """Two breaches: $5000 -> $6250 -> $7812.50.

        Breach fires once per crossing. To get a second breach, avg must drop
        below threshold (resetting active flag), then rise above again.
        """
        tracker = SlippageTracker(window_size=5, alert_pct=0.01, breach_multiplier=1.25, min_sample=3)
        # First window — breach (high slippage)
        for i in range(5):
            rec = SlippageRecord.from_prices(f"a{i}", 0.55, 0.5570)  # ~1.27%
            tracker.record("mkt1", rec)
        assert tracker.breach_count("mkt1") == 1

        # Push avg below threshold to reset (low slippage fills window)
        for i in range(5):
            rec = SlippageRecord.from_prices(f"b{i}", 0.55, 0.5502)  # ~0.04%
            tracker.record("mkt1", rec)
        assert tracker.breach_count("mkt1") == 1  # still 1, no new breach

        # Second window of high slippage — triggers second breach
        for i in range(5):
            rec = SlippageRecord.from_prices(f"c{i}", 0.55, 0.5580)  # ~1.45%
            tracker.record("mkt1", rec)
        assert tracker.breach_count("mkt1") == 2

        eff_min = tracker.effective_min_liquidity("mkt1", 5000.0)
        assert eff_min == pytest.approx(5000.0 * 1.25 * 1.25)

    def test_no_breach_until_min_sample(self):
        """Edge case §6.4: fewer than min_sample trades → no breach."""
        tracker = SlippageTracker(window_size=50, alert_pct=0.01, min_sample=20)
        for i in range(19):
            rec = SlippageRecord.from_prices(f"t{i}", 0.55, 0.60)  # ~9% slippage
            breached = tracker.record("mkt1", rec)
        assert not breached
        assert tracker.breach_count("mkt1") == 0

    def test_slippage_record_from_prices(self):
        rec = SlippageRecord.from_prices("t1", 0.55, 0.5555)
        assert rec.slippage_pct == pytest.approx(0.01, abs=0.001)

    def test_slippage_record_zero_expected(self):
        rec = SlippageRecord.from_prices("t1", 0.0, 0.5)
        assert rec.slippage_pct == 0.0

    def test_reset_market(self):
        tracker = SlippageTracker()
        rec = SlippageRecord.from_prices("t1", 0.55, 0.56)
        tracker.record("mkt1", rec)
        assert tracker.trade_count("mkt1") == 1
        tracker.reset("mkt1")
        assert tracker.trade_count("mkt1") == 0

    def test_reset_all(self):
        tracker = SlippageTracker()
        tracker.record("mkt1", SlippageRecord.from_prices("t1", 0.55, 0.56))
        tracker.record("mkt2", SlippageRecord.from_prices("t2", 0.55, 0.56))
        tracker.reset()
        assert tracker.trade_count("mkt1") == 0
        assert tracker.trade_count("mkt2") == 0


# ---------------------------------------------------------------------------
# AC-04: Impact rejection (FR-05) — Phase 2 gate check 5
# ---------------------------------------------------------------------------

class TestImpactRejection:
    def test_impact_above_half_pct_rejected(self):
        """AC-04: 0.6% impact → trade rejected.

        With default 1% position cap, max impact = cap/(2*liq) = 0.005 (boundary).
        Use higher position cap (5%) so capped size produces impact > 0.5%.
        $250 / (2 * $5000) = 0.025 > 0.005 → rejected.
        """
        config = LiquidityConfig(max_position_pct_of_liquidity=0.05)
        snap = LiquiditySnapshot(mid_price=0.5, available_liquidity_usd=5000.0, depth_bps=40.0, imbalance=0.5)
        result = check_eligibility(snap, 300.0, config)
        assert not result.allowed
        assert "impact" in result.reason

    def test_impact_at_boundary_passes(self, default_liq_config):
        """Impact exactly at 0.5% (not strictly >) should pass."""
        # order_size / (2 * liq) = 0.005 exactly
        # $50 / (2 * $5000) = 0.005
        snap = LiquiditySnapshot(mid_price=0.5, available_liquidity_usd=5000.0, depth_bps=40.0, imbalance=0.5)
        result = check_eligibility(snap, 50.0, default_liq_config)
        assert result.allowed

    def test_impact_well_below_threshold(self, good_snapshot, default_liq_config):
        """Small order on liquid market → passes."""
        result = check_eligibility(good_snapshot, 10.0, default_liq_config)
        assert result.allowed

    def test_estimate_impact_pct_no_liquidity(self):
        assert estimate_impact_pct(100.0, 0.0) == 1.0

    def test_estimate_impact_pct_normal(self):
        # $100 / (2 * $10000) = 0.005
        assert estimate_impact_pct(100.0, 10_000.0) == pytest.approx(0.005)


# ---------------------------------------------------------------------------
# AC-05: Per-market config overrides (FR-06)
# ---------------------------------------------------------------------------

class TestPerMarketConfig:
    def test_thinner_market_stricter_config(self, default_liq_config):
        """AC-05: Per-market override with higher min_liquidity for thin market."""
        overrides = {
            "thin_market_xyz": {
                "min_liquidity_usd": 10_000.0,
                "max_position_pct_of_liquidity": 0.005,  # 0.5% cap
            }
        }
        snap = LiquiditySnapshot(mid_price=0.5, available_liquidity_usd=8000.0, depth_bps=30.0, imbalance=0.5)
        result = check_eligibility(snap, 20.0, default_liq_config, market_overrides=overrides, market_id="thin_market_xyz")
        assert not result.allowed
        assert "insufficient liquidity" in result.reason

    def test_override_position_cap(self, default_liq_config):
        """Per-market 0.5% cap on $20k liquidity = $100 cap."""
        overrides = {
            "mkt1": {"max_position_pct_of_liquidity": 0.005}
        }
        snap = LiquiditySnapshot(mid_price=0.5, available_liquidity_usd=20_000.0, depth_bps=60.0, imbalance=0.5)
        result = check_eligibility(snap, 200.0, default_liq_config, market_overrides=overrides, market_id="mkt1")
        assert result.allowed
        assert result.capped_size == pytest.approx(100.0)

    def test_no_override_uses_global(self, good_snapshot, default_liq_config):
        """Without per-market override, global config applies."""
        result = check_eligibility(good_snapshot, 50.0, default_liq_config, market_overrides={}, market_id="mkt1")
        assert result.allowed
        assert result.capped_size == pytest.approx(50.0)

    def test_get_effective_config_merge(self, default_liq_config):
        overrides = {"mkt1": {"min_liquidity_usd": 8000.0}}
        eff = _get_effective_config(default_liq_config, overrides, "mkt1")
        assert eff["min_liquidity_usd"] == 8000.0
        assert eff["max_position_pct_of_liquidity"] == 0.01  # global default

    def test_get_effective_config_unknown_market(self, default_liq_config):
        overrides = {"mkt1": {"min_liquidity_usd": 8000.0}}
        eff = _get_effective_config(default_liq_config, overrides, "mkt_other")
        assert eff["min_liquidity_usd"] == 5000.0  # global default, no override


# ---------------------------------------------------------------------------
# Integration: slippage tracker + checker effective min_liquidity
# ---------------------------------------------------------------------------

class TestSlippageCheckerIntegration:
    def test_breach_raises_effective_threshold(self):
        """After slippage breach, effective min_liquidity increases, rejecting previously-OK market."""
        tracker = SlippageTracker(window_size=50, alert_pct=0.01, min_sample=20)
        config = LiquidityConfig()

        # Market with $5500 — passes at base $5000
        snap = LiquiditySnapshot(mid_price=0.5, available_liquidity_usd=5500.0, depth_bps=40.0, imbalance=0.5)
        result = check_eligibility(snap, 10.0, config)
        assert result.allowed

        # Trigger breach with 50 high-slippage trades (fires once at trade 20)
        for i in range(50):
            rec = SlippageRecord.from_prices(f"t{i}", 0.55, 0.5580)  # ~1.45% slippage
            tracker.record("mkt1", rec)

        assert tracker.breach_count("mkt1") == 1
        eff_min = tracker.effective_min_liquidity("mkt1", config.min_liquidity_usd)
        assert eff_min == pytest.approx(6250.0)

        # Use a config with the raised threshold
        raised_config = LiquidityConfig(min_liquidity_usd=eff_min)
        result2 = check_eligibility(snap, 10.0, raised_config)
        assert not result2.allowed
        assert "insufficient liquidity" in result2.reason
