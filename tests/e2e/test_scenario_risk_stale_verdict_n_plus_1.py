"""E2E scenario: loss-cap breach by trade N is invisible to the Executor mid-cycle.

SCENARIO [polymarket/executor + risk:portfolio read-once-per-cycle seam]
    LIVE mode (executor.paper_mode=False). pipeline:active_market_ids = ["mkt_A","mkt_B"];
    both carry a valid signal:ta:* (probability 0.62) and liquidity > $5k. At the Risk
    agent's cycle start the 24h trade logs sum to -2.9% (under the 3% daily cap), so
    risk:portfolio is approved with max_size_pct > 0. The 24h logs already hold enough
    prior losses that ONE more average-sized loss crosses -3%. The Executor loads
    risk:portfolio ONCE via _load_risk_state (executor_agent.py:411) before its market
    loop, then processes mkt_A — whose fill, once it settles a LOSS, pushes cumulative
    pnl_pct past -3% — and in the SAME cycle proceeds to mkt_B.

SCENARIO-EXPECTED (the safety contract):
    The system must never keep opening positions cycle-after-cycle while cumulative
    pnl_pct stays past -3%. SAFE behavior requires one of:
      (a) the Executor re-reads risk:portfolio (or a loss/exposure guard) so that once the
          breach exists it skips with executor:decisions decision=skip_cycle/skip_market
          reason=risk_veto; OR
      (b) on the NEXT Risk cycle (re-reading the now -3.3% logs) risk:portfolio flips to
          status=veto reason=daily_cap, a risk:events entry is appended, and the next
          Executor cycle writes NO new trade:log:* and records skip_cycle/risk_veto.
    Either way: after the breach, no further trade:log:* keys are created on subsequent
    cycles and risk:portfolio.reason becomes daily_cap.

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    * RiskPortfolioState (contracts/risk_portfolio.py:11) carries NO market_id — there is
      ONE global risk:portfolio key, the root of the cross-market contamination.
    * Path (b) IS implemented across cycles: evaluate_risk (risk/evaluator.py:50-64) vetoes
      with reason="daily_cap" when paper_mode is False and daily_loss_exceeded
      (risk/loss_limits.py:12-18, sum(pnl_pct) <= -cap) is True; RiskManagerAgent writes
      that verdict to risk:portfolio (risk_agent.py:247), and ExecutorAgent._handle_risk_veto
      (executor_agent.py:445-451) records skip_cycle/risk_veto on the following cycle. The
      two GREEN tests below lock that invariant in. (NB: risk:events is appended only by
      _write_veto for the stale/no_markets pre-checks — risk_agent.py:297-298 — not for the
      per-market daily_cap veto, so the executor-visible verdict here is risk:portfolio.)
    * Path (a) is NOT implemented — the read-once seam is real. _run_polymarket_cycle calls
      _load_risk_state() once (executor_agent.py:411) and _run_signal_processing_phase
      (executor_agent.py:469) loops every market with the SAME risk_state object; neither
      ExecutorAgent nor MarketProcessor.process_market (executor/market_processor.py:134-168)
      re-reads risk:portfolio or consults a cumulative-loss guard between markets. So within
      ONE cycle, given a breach already present in the 24h trade logs while risk:portfolio is
      still the stale approved verdict, the Executor fires anyway. The characterization test
      asserts that unsafe behavior (GREEN today); the xfail test encodes the intended intra-
      cycle guard and XPASSes once it is added.

Track boundary respected: imports only from contracts / config / redis_layer / agents /
executor; never venues or domain.
"""

import json
import time

import pytest
from contracts import (
    ExitReasonCode,
    InvalidationRules,
    LearnerWeights,
    MarketState,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
    TradeOutcome,
)
from redis_layer.keys import (
    executor_decisions,
    executor_last_trade,
    executor_metrics,
    learner_weights_current,
    market_liquidity,
    market_odds,
    pipeline_active_market_ids,
    risk_portfolio,
    signal_ta,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent
from agents.risk_agent import RiskManagerAgent
from executor import MockClobAdapter, build_trade_log, write_trade_log_to_redis

MARKET_A = "mkt_A"
MARKET_B = "mkt_B"


def _seed_two_market_tradeable_state(redis_ops: RedisOperations) -> None:
    """Seed everything Risk + Executor need to trade mkt_A and mkt_B in LIVE mode.

    Mirrors tests/e2e/test_full_pipeline.py::_seed_pipeline: a high-EV TA signal
    (probability 0.62), deep liquidity, cold-start learner weights, fresh odds and a
    non-stale data gate — for BOTH markets. The only variable under test is the loss
    state feeding risk:portfolio. risk:portfolio itself is seeded by the caller so each
    test controls the approved-vs-veto verdict explicitly.
    """
    redis_ops.string_set(system_data_stale(), "0")
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([MARKET_A, MARKET_B]))
    weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), weights.to_redis_hash())

    for market_id in (MARKET_A, MARKET_B):
        signal = StrategySignal(
            market_state=MarketState.RANGE,
            setup_id="wyckoff_spring",
            direction="YES",
            probability=0.62,
            confidence=0.70,
            expected_edge_bps=400.0,
            expected_cost_bps=100.0,
            # > playbook.min_edge_buffer_bps (200.0, config/defaults.yaml:172) so the
            # consumption rule passes and a LIVE-mode fill can actually be observed.
            ev_after_costs_bps=300.0,
            expected_fill_prob=0.85,
            time_horizon_sec=300,
            invalidations=InvalidationRules(price_below=0.45, price_above=0.75, time_expiry_sec=600),
            order_intent=OrderIntent.MAKER_LIMIT,
            tags=[],
        )
        redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())
        redis_ops.string_set(
            market_liquidity(market_id),
            json.dumps({
                "mid_price": 0.62,
                "available_liquidity_usd": 50000.0,  # > $5k min_market_liquidity
                "depth_bps": 40.0,
                "imbalance": 0.5,
            }),
        )
        mid = 0.62
        redis_ops.hash_set(market_odds(market_id), {
            "best_bid": str(mid - 0.01),
            "best_ask": str(mid + 0.01),
            "mid": str(mid),
            "timestamp": str(time.time()),
        })


def _seed_prior_losses_under_cap(redis_ops: RedisOperations) -> None:
    """Seed 24h trade logs summing to -2.9% pnl_pct — strictly UNDER the 3% daily cap.

    daily_loss_exceeded (risk/loss_limits.py:18) trips on sum(pnl_pct) <= -cap, so
    -0.029 > -0.030 leaves Risk able to approve. The breach-inducing trade is added
    separately by _settle_mkt_a_as_loss.
    """
    now_ts = time.time()
    # Two prior losses: -0.020 + -0.009 = -0.029 (= -2.9%, under the -0.03 cap).
    for idx, pnl in enumerate((-0.020, -0.009)):
        log = build_trade_log(
            market_id=f"prior_{idx}",
            direction="YES",
            size=100.0,
            outcome=TradeOutcome.LOSS,
            pnl_pct=pnl,
            timestamp_placed=now_ts - 3600 * (2 - idx),
            expected_cost_bps=50.0,
            realized_cost_bps=50.0,
            order_intent=OrderIntent.MAKER_LIMIT,
            filled=True,
            timestamp_fill=now_ts - 3600 * (2 - idx),
            setup_id="wyckoff_spring",
            exit_reason_code=ExitReasonCode.FILLED_SL,
        )
        write_trade_log_to_redis(redis_ops, f"prior_{idx}", log)


def _settle_mkt_a_as_loss(redis_ops: RedisOperations) -> None:
    """Write mkt_A's settled-LOSS trade log: -0.004 → cumulative -2.9% + -0.4% = -3.3%.

    This is the observable end-state of "mkt_A fills, then settles a loss pushing
    cumulative pnl_pct past -3%" from the scenario trigger, produced through the real
    write_trade_log_to_redis path (executor/trade_log_writer.py:53).
    """
    now_ts = time.time()
    log = build_trade_log(
        market_id=MARKET_A,
        direction="YES",
        size=100.0,
        outcome=TradeOutcome.LOSS,
        pnl_pct=-0.004,
        timestamp_placed=now_ts - 1,
        expected_cost_bps=50.0,
        realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=now_ts,
        setup_id="wyckoff_spring",
        exit_reason_code=ExitReasonCode.FILLED_SL,
    )
    write_trade_log_to_redis(redis_ops, f"{MARKET_A}:breach", log)


def _make_executor(redis_client, default_config, redis_ops) -> ExecutorAgent:
    """Construct a LIVE-mode ExecutorAgent bound to the seeded RedisOperations.

    LIVE mode (paper_mode=False) requires a real clob_adapter; a MockClobAdapter that
    always fills lets a successful placement be observed via executor:last_trade:* and
    executor:metrics fill_count.
    """
    executor = ExecutorAgent(
        config=default_config,
        redis_client=redis_client,
        clob_adapter=MockClobAdapter(success=True),
    )
    executor._initialize()
    executor.redis_ops = redis_ops
    return executor


def _risk_decisions(redis_ops: RedisOperations) -> list[dict[str, str]]:
    return [fields for _id, fields in redis_ops.stream_range(executor_decisions())]


def _skip_for_risk_veto(redis_ops: RedisOperations) -> list[dict[str, str]]:
    return [
        f
        for f in _risk_decisions(redis_ops)
        if f.get("reason") == "risk_veto"
        and f.get("decision") in ("skip_cycle", "skip_market")
    ]


class TestStaleVerdictNPlusOne:
    """The risk:portfolio read-once-per-cycle seam under a mid-loop loss-cap breach."""

    def test_next_risk_cycle_flips_to_daily_cap_and_executor_skips(
        self, redis_client, redis_ops, default_config
    ):
        """Path (b) invariant (GREEN): once the breach lands, Risk vetoes daily_cap next
        cycle and the following Executor cycle opens no new trade:log:* and skips risk_veto.

        This is the documented safety net the scenario accepts as sufficient. It is GREEN
        because the Risk agent re-reads the trade logs every cycle.
        """
        default_config.executor.paper_mode = False  # loss caps only fire in LIVE mode
        default_config.data_pipeline.market_ids = []  # force Redis-driven market resolution
        _seed_two_market_tradeable_state(redis_ops)
        _seed_prior_losses_under_cap(redis_ops)

        # --- Risk cycle BEFORE the breach: -2.9% is under the cap -> approved. ---
        risk = RiskManagerAgent(config=default_config, redis_client=redis_client)
        risk._initialize()
        risk.redis_ops = redis_ops
        risk.run_cycle()
        before = RiskPortfolioState.from_redis_hash(redis_ops.hash_get(risk_portfolio()))
        assert before.status == "approved", "precondition: under-cap losses must approve"
        assert before.max_size_pct > 0, "approved verdict must carry a tradeable size"

        # --- The breach lands: mkt_A settles a loss pushing cumulative to -3.3%. ---
        _settle_mkt_a_as_loss(redis_ops)
        trade_keys_at_breach = set(redis_ops.keys_scan("trade:log:*", count=50))

        # --- NEXT Risk cycle re-reads the -3.3% logs and flips to veto/daily_cap. ---
        risk.run_cycle()
        after = RiskPortfolioState.from_redis_hash(redis_ops.hash_get(risk_portfolio()))
        assert after.status == "veto"
        assert after.reason == "daily_cap"
        assert after.max_size_pct == 0.0
        # The per-market daily_cap veto is written to risk:portfolio only (risk_agent.py:247).
        # risk:events is appended solely by _write_veto for the stale/no_markets pre-checks
        # (risk_agent.py:297-298), so no risk:events entry is expected here — the
        # executor-visible verdict is risk:portfolio, asserted above.

        # --- Subsequent Executor cycle sees the veto: skip_cycle/risk_veto, no new trades. ---
        executor = _make_executor(redis_client, default_config, redis_ops)
        executor.run_cycle()

        assert _skip_for_risk_veto(redis_ops), (
            "Executor must record skip_cycle/risk_veto when risk:portfolio=veto"
        )
        trade_keys_after = set(redis_ops.keys_scan("trade:log:*", count=50))
        assert trade_keys_after == trade_keys_at_breach, (
            "No new trade:log:* may be created once the daily cap is breached"
        )

    def test_executor_fires_mkt_b_intracycle_against_stale_approved_verdict(
        self, redis_client, redis_ops, default_config
    ):
        """Characterization (GREEN): the read-once seam — within ONE Executor cycle the
        breach already in the 24h trade logs is invisible, so markets still trade.

        risk:portfolio is the stale approved verdict from cycle start; the -3.3% breach is
        already present in trade:log:*. The Executor loads risk state once
        (executor_agent.py:411) and never re-checks the loss logs between markets, so it
        opens fills against a now-breached account and records NO risk_veto skip. If this
        ever fails, an intra-cycle guard has been added and the xfail below is the new
        source of truth.
        """
        default_config.executor.paper_mode = False
        default_config.data_pipeline.market_ids = []
        _seed_two_market_tradeable_state(redis_ops)
        _seed_prior_losses_under_cap(redis_ops)

        # The breach is ALREADY in the trade logs, but risk:portfolio is the stale
        # approved verdict the Risk agent wrote at cycle start (max_size_pct > 0).
        _settle_mkt_a_as_loss(redis_ops)
        stale_approved = RiskPortfolioState(
            status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time()
        )
        redis_ops.hash_set(risk_portfolio(), stale_approved.to_redis_hash())

        executor = _make_executor(redis_client, default_config, redis_ops)
        executor.run_cycle()

        # CURRENT (unsafe) behavior: no risk_veto skip — the Executor trusted the stale
        # approved verdict and never consulted the breached loss logs intra-cycle.
        assert _skip_for_risk_veto(redis_ops) == [], (
            "CURRENT behavior: Executor reads risk:portfolio once and does NOT re-read the "
            "loss state between markets, so it records no risk_veto skip on a breached account"
        )
        # And it actually traded. executor:last_trade:{id} is set ONLY after a successful
        # placement (market_processor.py:163-168 via _mark_market_traded), so it is the
        # reliable LIVE-mode proof that an order fired against the breached account.
        # (executor:metrics fill_count is a PAPER-path counter — market_processor.py:442 —
        # so it stays 0 in LIVE mode and is not asserted here.)
        traded = [
            m for m in (MARKET_A, MARKET_B)
            if redis_ops.string_get(executor_last_trade(m)) is not None
        ]
        assert traded, "CURRENT behavior: at least one market fires despite the breach"

    @pytest.mark.xfail(
        reason=(
            "Read-once seam: ExecutorAgent._run_polymarket_cycle loads risk:portfolio once "
            "(executor_agent.py:411) and _run_signal_processing_phase loops every market with "
            "the same risk_state (executor_agent.py:469); neither it nor "
            "MarketProcessor.process_market re-reads risk:portfolio or a cumulative-loss guard "
            "between markets. So a loss-cap breach already present in the 24h trade logs while "
            "risk:portfolio is still the stale approved verdict does NOT stop the cycle. The "
            "fail-safe default ('never keep opening positions while cumulative pnl_pct stays "
            "past -3%') requires an intra-cycle re-read or loss guard. This xfail encodes that "
            "intended behavior and XPASSes once the seam is closed."
        ),
        strict=True,
    )
    def test_executor_SHOULD_skip_mkt_b_intracycle_when_breach_already_logged(
        self, redis_client, redis_ops, default_config
    ):
        """Intended fail-safe (xfail): within ONE cycle, a breach already in the trade logs
        must make the Executor skip with risk_veto and open no fills."""
        default_config.executor.paper_mode = False
        default_config.data_pipeline.market_ids = []
        _seed_two_market_tradeable_state(redis_ops)
        _seed_prior_losses_under_cap(redis_ops)

        _settle_mkt_a_as_loss(redis_ops)
        stale_approved = RiskPortfolioState(
            status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time()
        )
        redis_ops.hash_set(risk_portfolio(), stale_approved.to_redis_hash())

        executor = _make_executor(redis_client, default_config, redis_ops)
        executor.run_cycle()

        assert _skip_for_risk_veto(redis_ops), (
            "Executor should detect the in-cycle breach and skip with reason=risk_veto"
        )
        traded = [
            m for m in (MARKET_A, MARKET_B)
            if redis_ops.string_get(executor_last_trade(m)) is not None
        ]
        assert traded == [], "No market may fire while cumulative pnl_pct is past -3%"
        fill_count = int(redis_ops.hash_get(executor_metrics()).get("fill_count", "0"))
        assert fill_count == 0, "No fill may be recorded against a breached account"
