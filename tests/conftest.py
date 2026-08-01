"""Shared test fixtures for PolyScalper AI."""

import os
import sys
import pytest
import fakeredis

# Ensure src is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from contracts import (
    MarketState, OrderIntent, TradeOutcome, AgentStatus,
    CostModelInput, CostModelOutput,
    LiquiditySnapshot, LiquidityConfig,
    StrategySignal, InvalidationRules,
    TradeLog,
    NarrativeSignal,
    BIAS_YES, BIAS_NEUTRAL, SOURCE_LLM, SOURCE_FALLBACK,
)
from config.schema import GlobalConfig, RedisConfig
from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations


@pytest.fixture(autouse=True, scope="session")
def _block_real_websockets():
    """Fail-fast guard: no test may open a REAL WebSocket connection.

    GitHub's US-hosted runners get HTTP 451 (geo-block) from Binance, so a test
    that opens a live ``wss://stream.binance.com`` price feed leaks a reconnect
    thread that floods the logs and starves the runner — which then tips flaky
    wall-clock tests (e.g. test_hl_latency) over their budget. See DOC-009
    [2026-07-14]. Every WS caller (price feed, CLOB WS, HL ws_client) reaches
    ``websockets.connect`` at call time, so one patch covers all of them.

    Any unmocked connect raises loudly, making the network access impossible
    rather than merely discouraged. Tests that exercise WS code patch
    ``websockets.connect`` themselves; those patches stack on top of this one and
    win within their own scope.
    """
    from unittest.mock import patch

    def _blocked(*args, **kwargs):
        target = args[0] if args else (kwargs.get("uri") or kwargs.get("url") or "?")
        raise RuntimeError(
            f"Real WebSocket connection blocked in tests: {target}. "
            "Inject a stub or patch websockets.connect in the test."
        )

    with patch("websockets.connect", side_effect=_blocked):
        yield


@pytest.fixture(autouse=True)
def _no_live_ws_threads():
    """No test may spawn a live exchange-WebSocket background thread.

    ``PriceFeedClient`` (Binance, thread ``price-feed-ws``) and ``ClobWsClient``
    (Polymarket, thread ``clob-ws``) each start a daemon thread from ``_run_loop``
    that calls ``websockets.connect``. A test that starts one via an agent's
    ``_initialize()`` and doesn't ``stop()`` it leaks that thread; on geo-blocked
    CI (US runners) the loop 451-floods and starves the runner, flaking wall-clock
    timing tests (DOC-009 2026-07-14). The ``_block_real_websockets`` guard stops
    the *connection*, but the thread still spins on the error and 451-floods once
    the session-level patch lifts at teardown.

    The stubbed ``_run_loop`` parks on the client's own ``_stop`` event instead of
    connecting: the thread stays alive after ``start()`` (so start/stop lifecycle
    tests still pass) and exits the instant ``stop()`` sets the event — but it
    opens no socket and burns no CPU. A leaked one just parks harmlessly. Tests
    that exercise the loop patch ``_run_loop`` on their own instance; that stacks
    on top of this class-level patch. Belt (this) + braces (``_block_real_websockets``).
    """
    from unittest.mock import patch

    from data_pipeline.price_feed_client import PriceFeedClient
    from data_pipeline.clob_ws_client import ClobWsClient

    def _park(self) -> None:
        self._stop.wait()

    with patch.object(PriceFeedClient, "_run_loop", _park), \
         patch.object(ClobWsClient, "_run_loop", _park):
        yield


@pytest.fixture(autouse=True)
def _bypass_jwt(request):
    """Override ``jwt_required`` on ``main.app`` so route tests need no auth token.

    ONE owner for the whole test tree. It used to be copied verbatim into
    ``tests/unit/conftest.py`` and ``tests/integration/conftest.py`` — and when
    the dashboard routes gained ``Depends(jwt_required)``, two of the three test
    trees were updated and ``tests/e2e/`` was not. Five ``test_dashboard.py``
    tests have asserted ``401 == 200`` ever since, unnoticed, because no gate
    collected ``tests/e2e/`` (DOC-010 Snag #70, audit 2026-08-01 F-class). A
    third copy would drift the same way; the fix is that there is nowhere left
    to forget.

    Skipped for ``test_dashboard_auth.py``, which exercises the real JWT flow on
    its own FastAPI app instance. The ``try/except`` keeps this a no-op where
    ``dashboard_api`` cannot be imported.
    """
    if "test_dashboard_auth" in request.fspath.basename:
        yield
        return

    try:
        from dashboard_api.auth import jwt_required
        from dashboard_api.main import app

        app.dependency_overrides[jwt_required] = lambda: {"sub": "test"}
        yield
        app.dependency_overrides.pop(jwt_required, None)
    except Exception:
        yield


@pytest.fixture
def fake_redis_server():
    """Create a fakeredis server (shared across client instances in a test)."""
    return fakeredis.FakeServer()


@pytest.fixture
def fake_redis(fake_redis_server):
    """Provide a fakeredis client with decode_responses=True."""
    return fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)


@pytest.fixture
def redis_client(fake_redis_server):
    """Provide a RedisClient backed by fakeredis."""
    config = RedisConfig()
    client = RedisClient(config)
    # Override internals to use fakeredis
    client._client = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    client._connected = True
    return client


@pytest.fixture
def redis_ops(redis_client):
    """Provide RedisOperations backed by fakeredis."""
    return RedisOperations(redis_client)


@pytest.fixture(scope="session")
def _base_config():
    """Load config once per session (avoids repeated YAML file reads)."""
    return load_config()


@pytest.fixture
def default_config(_base_config):
    """Per-test deepcopy of config so mutations don't bleed between tests."""
    import copy
    return copy.deepcopy(_base_config)


@pytest.fixture
def sample_strategy_signal():
    """A valid StrategySignal for testing."""
    return StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=0.70,
        expected_edge_bps=300.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=250.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(
            price_below=0.45,
            price_above=0.75,
            time_expiry_sec=600,
        ),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=["wyckoff_spring", "range_bound"],
    )


@pytest.fixture
def sample_trade_log():
    """A valid TradeLog for testing."""
    return TradeLog(
        market_id="market_abc_123",
        direction="YES",
        size=10.0,
        outcome=TradeOutcome.WIN,
        pnl_pct=0.02,
        timestamp_placed=1700000000.0,
        expected_cost_bps=50.0,
        realized_cost_bps=45.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=1700000005.0,
    )


@pytest.fixture
def sample_cost_model_input():
    return CostModelInput(
        book_depth_bps=25.0,
        book_imbalance=0.55,
        order_size=100.0,
        order_intent=OrderIntent.TAKER_MARKET,
    )


@pytest.fixture
def sample_cost_model_output():
    return CostModelOutput(
        spread_bps=10.0,
        fee_bps=5.0,
        slippage_bps=8.0,
        impact_bps=3.0,
        gas_usd=0.50,
        gas_bps=2.0,
        expected_cost_bps=28.0,
    )


@pytest.fixture
def sample_liquidity_snapshot():
    return LiquiditySnapshot(
        mid_price=0.55,
        available_liquidity_usd=12000.0,
        depth_bps=50.0,
        imbalance=0.6,
    )


@pytest.fixture
def sample_trade_logs_24h(sample_trade_log):
    """Trade logs for 24h window (daily loss / drawdown)."""
    import time
    now = time.time()
    logs = []
    for i in range(3):
        log = TradeLog(
            market_id=f"m{i}",
            direction="YES",
            size=10.0,
            outcome=TradeOutcome.WIN if i % 2 == 0 else TradeOutcome.LOSS,
            pnl_pct=0.01 if i % 2 == 0 else -0.005,
            timestamp_placed=now - 3600 * (3 - i),
            expected_cost_bps=50.0,
            realized_cost_bps=50.0,
            order_intent=OrderIntent.MAKER_LIMIT,
            filled=True,
            timestamp_fill=now - 3600 * (3 - i),
        )
        logs.append(log)
    return logs


@pytest.fixture
def sample_trade_logs_15min():
    """Trade logs for 15 min window (consecutive loss cooldown)."""
    import time
    now = time.time()
    return [
        TradeLog(
            market_id=f"m{i}",
            direction="YES",
            size=10.0,
            outcome=TradeOutcome.LOSS,
            pnl_pct=-0.01,
            timestamp_placed=now - (5 - i) * 60,
            expected_cost_bps=50.0,
            realized_cost_bps=50.0,
            order_intent=OrderIntent.MAKER_LIMIT,
            filled=True,
            timestamp_fill=now - (5 - i) * 60,
        )
        for i in range(5)
    ]


@pytest.fixture
def risk_portfolio_key():
    from redis_layer.keys import risk_portfolio
    return risk_portfolio()


@pytest.fixture
def sample_narrative_signal():
    """A valid NarrativeSignal for testing."""
    return NarrativeSignal(
        market_id="market_abc_123",
        bias=BIAS_YES,
        confidence=0.72,
        timestamp=1700000000.0,
        source=SOURCE_LLM,
        from_fallback=False,
        summary="BIAS:YES CONFIDENCE:0.72",
    )


@pytest.fixture
def sample_narrative_signal_fallback():
    """A fallback NarrativeSignal for testing."""
    return NarrativeSignal(
        market_id="market_abc_123",
        bias=BIAS_NEUTRAL,
        confidence=0.0,
        timestamp=1700000000.0,
        source=SOURCE_FALLBACK,
        from_fallback=True,
        summary="openrouter_fallback",
    )
