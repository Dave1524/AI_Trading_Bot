"""Story 244 — drift/regime gate on learner adaptation.

Pure evaluate_gate behavior + MetaLearnerAgent wiring (pause skips the update,
revert restores prior weights via the Story 242 path, gate state is persisted,
malformed payloads fail safe).
"""

import copy
import json
import time

import fakeredis
import pytest

from config.loader import load_config
from config.schema import LearningConfig, RedisConfig
from contracts import LearnerWeights, OrderIntent, TradeLog, TradeOutcome
from learner.gating import (
    REASON_DRIFT,
    REASON_LOW_CONFIDENCE,
    REASON_MALFORMED,
    REASON_REGIME_SHIFT,
    REASON_STABLE,
    STATUS_OK,
    STATUS_PAUSE,
    STATUS_REVERT,
    GateState,
    evaluate_gate,
)
from redis_layer.client import RedisClient
from redis_layer.keys import (
    learner_gate_state,
    learner_weights_current,
    learner_weights_current_regime,
    learner_weights_history,
    system_regime_current,
)
from redis_layer.operations import RedisOperations


class _Cfg:
    def __init__(self, **kw):
        base = LearningConfig()
        for k, v in kw.items():
            setattr(base, k, v)
        self.learning = base


# --------------------------------------------------------------------------
# pure evaluate_gate
# --------------------------------------------------------------------------
def test_gate_disabled_is_ok():
    gate = evaluate_gate(json.dumps({"regime": "ranging"}), None, _Cfg(gate_enabled=False))
    assert gate.status == STATUS_OK
    assert not gate.is_blocking


def test_valid_regime_proceeds_and_advances_reference():
    gate = evaluate_gate(json.dumps({"regime": "ranging", "atr_pct": 0.4}), None, _Cfg())
    assert gate.status == STATUS_OK
    assert gate.reason == REASON_STABLE
    assert gate.ref_regime == "ranging"
    assert gate.ref_atr_pct == 0.4


def test_absent_payload_proceeds_legacy():
    """No regime key (classifier off / legacy) is not a malformed miss -> proceed."""
    gate = evaluate_gate(None, None, _Cfg())
    assert gate.status == STATUS_OK


def test_malformed_payload_fails_safe_pause():
    gate = evaluate_gate("{not json", None, _Cfg(gate_action="revert"))
    assert gate.status == STATUS_PAUSE  # always pause on garbage, never revert
    assert gate.reason == REASON_MALFORMED


def test_present_without_regime_field_is_malformed():
    gate = evaluate_gate(json.dumps({"atr_pct": 0.4}), None, _Cfg())
    assert gate.status == STATUS_PAUSE
    assert gate.reason == REASON_MALFORMED


def test_low_confidence_pauses():
    gate = evaluate_gate(
        json.dumps({"regime": "ranging", "confidence": 0.3}),
        None,
        _Cfg(gate_min_regime_confidence=0.5),
    )
    assert gate.status == STATUS_PAUSE
    assert gate.reason == REASON_LOW_CONFIDENCE


def test_regime_shift_pauses_when_enabled():
    ref = GateState(STATUS_OK, REASON_STABLE, "ranging", 0.0, STATUS_PAUSE, ref_regime="ranging")
    gate = evaluate_gate(
        json.dumps({"regime": "volatile"}), ref, _Cfg(gate_pause_on_regime_change=True)
    )
    assert gate.status == STATUS_PAUSE
    assert gate.reason == REASON_REGIME_SHIFT


def test_regime_shift_ignored_when_disabled_by_default():
    ref = GateState(STATUS_OK, REASON_STABLE, "ranging", 0.0, STATUS_PAUSE, ref_regime="ranging")
    gate = evaluate_gate(json.dumps({"regime": "volatile"}), ref, _Cfg())
    assert gate.status == STATUS_OK  # default does not pause on normal regime switches


def test_drift_breach_within_regime_reverts_when_configured():
    ref = GateState(
        STATUS_OK, REASON_STABLE, "ranging", 0.0, STATUS_REVERT, ref_regime="ranging", ref_atr_pct=0.4
    )
    gate = evaluate_gate(
        json.dumps({"regime": "ranging", "atr_pct": 1.2}),
        ref,
        _Cfg(gate_action="revert", gate_drift_atr_pct_threshold=0.5),
    )
    assert gate.status == STATUS_REVERT
    assert gate.reason == REASON_DRIFT
    assert gate.drift_score == pytest.approx(0.8)


# --------------------------------------------------------------------------
# agent wiring
# --------------------------------------------------------------------------
def _make_agent(fake_redis_server, storage_db=None, **learning_overrides):
    from agents.learner_agent import MetaLearnerAgent

    config = copy.deepcopy(load_config())
    for key, value in learning_overrides.items():
        setattr(config.learning, key, value)
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    rc._connected = True
    agent = MetaLearnerAgent(config, rc, storage_db=storage_db)
    agent._initialize()
    return agent


def _write_trade(ops, trade_id, ts):
    from redis_layer.keys import trade_log

    log = TradeLog(
        market_id=f"m_{trade_id}", direction="YES", size=10.0, outcome=TradeOutcome.WIN,
        pnl_pct=0.01, timestamp_placed=ts, expected_cost_bps=50.0, realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT, filled=True, timestamp_fill=ts, setup_id="bos_retest",
    )
    ops.hash_set(trade_log(trade_id), log.to_redis_hash())


def test_gate_pause_skips_weight_update_and_writes_state(fake_redis_server):
    agent = _make_agent(
        fake_redis_server, learning_update_interval=10, gate_pause_on_regime_change=True
    )
    ops = RedisOperations(agent.redis_client)
    # Prior reference says "ranging"; current regime flips to "volatile" -> shift.
    ops.string_set(
        learner_gate_state(),
        GateState(STATUS_OK, REASON_STABLE, "ranging", 0.0, STATUS_PAUSE, ref_regime="ranging").to_json(),
    )
    ops.string_set(system_regime_current(), json.dumps({"regime": "volatile"}))
    before = ops.hash_get(learner_weights_current())
    now = time.time()
    for i in range(15):
        _write_trade(ops, f"w_{i:02d}", now - 100 + i)

    agent.run_cycle()

    assert ops.hash_get(learner_weights_current()) == before  # update skipped
    gate = json.loads(ops.string_get(learner_gate_state()))
    assert gate["status"] == STATUS_PAUSE
    assert gate["reason"] == REASON_REGIME_SHIFT
    assert gate["ts"] > 0


def test_gate_revert_restores_prior_weights_via_provenance(fake_redis_server):
    agent = _make_agent(
        fake_redis_server,
        gate_action="revert",
        gate_pause_on_regime_change=True,
    )
    ops = RedisOperations(agent.redis_client)
    # Current champion at learner=0.20; history holds the prior set at learner=0.10.
    cur = LearnerWeights(ta=1.0, narrative=0.0, learner=0.20).to_redis_hash()
    prev = LearnerWeights(ta=1.0, narrative=0.0, learner=0.10).to_redis_hash()
    ops.hash_set(learner_weights_current(), cur)
    ops.hash_set(learner_weights_current_regime("volatile"), cur)
    ops.list_push(learner_weights_history(), json.dumps(prev))
    ops.string_set(
        learner_gate_state(),
        GateState(STATUS_OK, REASON_STABLE, "ranging", 0.0, STATUS_REVERT, ref_regime="ranging").to_json(),
    )
    ops.string_set(system_regime_current(), json.dumps({"regime": "volatile"}))
    now = time.time()
    for i in range(5):
        _write_trade(ops, f"w_{i:02d}", now - 50 + i)

    agent.run_cycle()

    restored = ops.hash_get(learner_weights_current())
    assert float(restored["learner"]) == 0.10  # reverted to prior set
    assert ops.hash_get(learner_weights_current_regime("volatile")) == restored
    last_hist = json.loads(ops.list_range(learner_weights_history(), -1, -1)[0])
    assert last_hist["trigger"] == "gate_revert"


def test_malformed_regime_payload_fails_safe(fake_redis_server):
    agent = _make_agent(fake_redis_server, learning_update_interval=10)
    ops = RedisOperations(agent.redis_client)
    ops.string_set(system_regime_current(), "{garbage")
    before = ops.hash_get(learner_weights_current())
    now = time.time()
    for i in range(15):
        _write_trade(ops, f"w_{i:02d}", now - 100 + i)

    agent.run_cycle()

    assert ops.hash_get(learner_weights_current()) == before  # paused, no update
    gate = json.loads(ops.string_get(learner_gate_state()))
    assert gate["status"] == STATUS_PAUSE
    assert gate["reason"] == REASON_MALFORMED


def test_dashboard_gate_route_surfaces_state(fake_redis_server):
    """Operator visibility: /api/learner/gate returns the persisted gate state."""
    from unittest.mock import patch

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from dashboard_api.routes.learner import router

    ops = RedisOperations(
        _redis_client_for(fake_redis_server)
    )
    ops.string_set(
        learner_gate_state(),
        GateState(STATUS_PAUSE, REASON_REGIME_SHIFT, "volatile", 0.0, STATUS_PAUSE, ts=123.0).to_json(),
    )
    app = FastAPI()
    app.include_router(router, prefix="/api")
    with patch("dashboard_api.routes.learner._get_redis_ops", return_value=ops):
        resp = TestClient(app).get("/api/learner/gate")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == STATUS_PAUSE
    assert body["reason"] == REASON_REGIME_SHIFT


def _redis_client_for(server):
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    rc._connected = True
    return rc
