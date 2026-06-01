"""E2E scenario: Strategist override raises min_confidence_threshold → Executor honors it.

SCENARIO [polymarket/Strategist -> Executor config propagation]
    StrategistAgent.run_cycle() applies a validated decision raising
    risk.min_confidence_threshold from 0.58 to 0.65 (within ADJUSTABLE_BOUNDS) by
    writing strategist:overrides = {"risk.min_confidence_threshold": "0.65"} to Redis
    (src/strategist/param_applier.py::apply_decisions, src/strategist/guardrails.py:19).
    On the next executor cycle the executor must merge that override into the config it
    uses for fusion, so a TA signal whose fused confidence falls strictly between the
    original 0.58 and the override 0.65 — which WOULD have traded at 0.58 — abstains.

SCENARIO-EXPECTED (the propagation contract the catalog gap describes):
    strategist:overrides is set to {"risk.min_confidence_threshold": "0.65"}.
    ExecutorAgent must call apply_overrides(self.config, self.redis_ops) at cycle start
    and use the returned config for min_conf, so fuse_signal() receives 0.65 and abstains
    on a 0.62-confidence signal. executor:decisions must contain a skip_market entry for
    that market attributable to the override, and NO trade:log:* / trade:pending may be
    written. With NO override present, the same 0.62 signal must instead trade — proving
    the abstain is caused by the override, not by the signal itself.

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    The executor ALREADY satisfies this contract — the catalog gap_note ("apply_overrides
    is never imported anywhere outside its own module; executor_agent.py has no call to
    it") is STALE. src/agents/executor_agent.py:29 imports apply_overrides and
    _run_signal_processing_phase (executor_agent.py:456) calls
    `config = apply_overrides(self.config, self.redis_ops)` then reads
    `min_conf = config.risk.min_confidence_threshold` (executor_agent.py:457). fuse_signal
    abstains when `fused_confidence <= min_confidence_threshold` (src/executor/fusion.py:56,
    note the `<=`), so confidence 0.62 passes at 0.58 (0.62<=0.58 is False) and abstains at
    0.65 (0.62<=0.65 is True). The abstain is recorded on executor:decisions with
    decision="skip_market" reason="signal_abstain" (src/executor/market_processor.py:263);
    the catalog's expected reason "low_confidence" does NOT exist in source — the real
    observable reason is "signal_abstain", which is what this test asserts.

    Because current code is correct, these are straightforward GREEN assertions (per the
    pipeline_crash_stale_ttl playbook: no xfail is used when source already satisfies the
    contract). The override-vs-no-override contrast is the regression guard that locks in
    propagation — if a future refactor reverts to the constructor-time config, the override
    case will fire a trade and this test goes red.

Track boundary respected: imports only from contracts / config / redis_layer / agents /
executor — never venues, never domain.
"""

import json
import time

from contracts import (
    InvalidationRules,
    LearnerWeights,
    MarketState,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
)
from redis_layer.keys import (
    executor_decisions,
    learner_weights_current,
    market_odds,
    pipeline_active_market_ids,
    risk_portfolio,
    signal_ta,
    strategist_overrides,
    system_data_stale,
    trade_pending,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent

MARKET_ID = "m1"

# Fused confidence chosen to sit strictly between the default 0.58 and the 0.65 override.
# fuse_signal abstains on `confidence <= threshold` (fusion.py:56):
#   0.62 <= 0.58  -> False  => trades at the default threshold
#   0.62 <= 0.65  -> True   => abstains under the override
SIGNAL_CONFIDENCE = 0.62
DEFAULT_MIN_CONF = 0.58
OVERRIDE_MIN_CONF = 0.65


def _seed_tradeable_signal(redis_ops: RedisOperations, market_id: str = MARKET_ID) -> None:
    """Seed everything an Executor needs to fire ONE paper trade for `market_id`.

    Mirrors tests/e2e/test_full_pipeline.py::_seed_pipeline: fresh staleness gate, a
    high-EV TA signal (ev_after_costs_bps=300 clears the defaults.yaml 200bps consumption
    buffer so the only gate that can stop the trade is fusion confidence), an approved
    risk portfolio, cold-start learner weights and fresh odds. The single variable across
    the two test cases is whether strategist:overrides is present.
    """
    redis_ops.string_set(system_data_stale(), "0")
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([market_id]))

    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=SIGNAL_CONFIDENCE,
        expected_edge_bps=350.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=300.0,  # > defaults.yaml min_edge_buffer_bps (200) -> passes consumption
        expected_fill_prob=1.0,
        time_horizon_sec=300,
        invalidations=InvalidationRules(price_below=0.45, price_above=0.75, time_expiry_sec=600),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=["wyckoff_spring"],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())

    risk_state = RiskPortfolioState(
        status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time()
    )
    redis_ops.hash_set(risk_portfolio(), risk_state.to_redis_hash())

    weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), weights.to_redis_hash())

    mid = 0.65
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(mid - 0.01),
        "best_ask": str(mid + 0.01),
        "mid": str(mid),
        "timestamp": str(time.time()),
    })


def _skip_market_decisions(redis_ops: RedisOperations, market_id: str, reason: str) -> list:
    """All executor:decisions skip_market entries for `market_id` with the given reason."""
    return [
        fields
        for _id, fields in redis_ops.stream_range(executor_decisions())
        if fields.get("decision") == "skip_market"
        and fields.get("reason") == reason
        and fields.get("market_id") == market_id
    ]


def _trade_decisions(redis_ops: RedisOperations, market_id: str) -> list:
    """All executor:decisions trade entries for `market_id`."""
    return [
        fields
        for _id, fields in redis_ops.stream_range(executor_decisions())
        if fields.get("decision") == "trade" and fields.get("market_id") == market_id
    ]


class TestStrategistOverridePropagation:
    """Strategist min_confidence_threshold override must drive the executor cycle."""

    def test_override_set_then_executor_abstains_and_writes_no_trade(
        self, redis_client, default_config, redis_ops
    ):
        """Override 0.65 written -> executor abstains on the 0.62 signal; no trade fires.

        Drives the REAL run_cycle() entrypoint (lifecycle + staleness gates -> risk load
        -> _run_signal_processing_phase -> apply_overrides) and asserts on OBSERVABLE
        Redis state: a skip_market/signal_abstain decision for the market, and the absence
        of any trade:log:* / trade:pending — the coverage the catalog gap_note flags as
        missing (existing unit test only checks the internal skipped_abstain counter).
        """
        default_config.data_pipeline.market_ids = [MARKET_ID]
        _seed_tradeable_signal(redis_ops)

        # Strategist wrote a validated, in-bounds override (param_applier.apply_decisions
        # serializes new_value as a string, hence "0.65" not 0.65).
        redis_ops.string_set(
            strategist_overrides(),
            json.dumps({"risk.min_confidence_threshold": str(OVERRIDE_MIN_CONF)}),
        )

        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.redis_ops = redis_ops  # bind agent to the seeded fake server (exemplar pattern)
        agent.run_cycle()

        # The override key is exactly what the strategist contract specifies.
        assert json.loads(redis_ops.string_get(strategist_overrides())) == {
            "risk.min_confidence_threshold": str(OVERRIDE_MIN_CONF)
        }

        # Observable abstain on the decisions stream, attributable to this market.
        abstains = _skip_market_decisions(redis_ops, MARKET_ID, "signal_abstain")
        assert len(abstains) >= 1, (
            "Executor must record a skip_market/signal_abstain decision when the strategist "
            "override raises min_confidence_threshold above the fused confidence"
        )
        # The recorded min_conf must be the OVERRIDE value, proving apply_overrides ran
        # and fed 0.65 (not the constructor-time 0.58) into fuse_signal.
        assert abstains[0].get("min_conf") == str(OVERRIDE_MIN_CONF)
        assert abstains[0].get("confidence") == str(SIGNAL_CONFIDENCE)

        # No trade: neither a paper-position pending snapshot nor a trade decision nor a log.
        assert _trade_decisions(redis_ops, MARKET_ID) == []
        assert redis_ops.exists(trade_pending(MARKET_ID)) is False
        assert redis_ops.keys_scan("trade:log:*", count=50) == []

    def test_no_override_same_signal_trades(
        self, redis_client, default_config, redis_ops
    ):
        """Control: with NO override, the identical 0.62 signal trades at the 0.58 default.

        This is the regression guard. It proves the abstain in the test above is caused by
        the propagated override (0.65) and not by the signal itself — if propagation ever
        regresses to the constructor-time config, BOTH cases would trade and the override
        test goes red.
        """
        default_config.data_pipeline.market_ids = [MARKET_ID]
        _seed_tradeable_signal(redis_ops)
        # Deliberately no strategist:overrides key -> apply_overrides returns config as-is.
        assert redis_ops.string_get(strategist_overrides()) is None

        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.redis_ops = redis_ops
        agent.run_cycle()

        # At the 0.58 default, 0.62 clears fusion -> a paper trade is opened.
        trades = _trade_decisions(redis_ops, MARKET_ID)
        assert len(trades) == 1, (
            "Without an override, a 0.62-confidence signal must trade at the 0.58 default "
            "min_confidence_threshold"
        )
        assert trades[0].get("confidence") == str(SIGNAL_CONFIDENCE)
        assert trades[0].get("direction") == "YES"

        # Observable position state: the pending snapshot exists and no abstain was recorded.
        assert redis_ops.exists(trade_pending(MARKET_ID)) is True
        assert _skip_market_decisions(redis_ops, MARKET_ID, "signal_abstain") == []
