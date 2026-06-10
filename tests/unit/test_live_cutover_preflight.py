"""Story 244 — live-cutover preflight (read-only safety gate).

Refuses any paper->live cutover unless Story 243 promotion evidence exists and the
deterministic safety state is clean. Never flips paper_mode.
"""

import time

import fakeredis

from config.loader import load_config
from config.schema import RedisConfig
from contracts import RiskPortfolioState
from learner.live_cutover import evaluate_live_cutover_preflight
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_circuit_breaker_state,
    hl_kill_switch,
    paper_position,
    risk_portfolio,
    system_data_stale,
)
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager


def _ops(server) -> RedisOperations:
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    rc._connected = True
    return RedisOperations(rc)


def _db_with_promotion(tmp_path) -> DatabaseManager:
    db = DatabaseManager(str(tmp_path / "cut.db"))
    db.initialize()
    db.execute(
        """INSERT INTO challenger_decisions (
            challenger_id, regime, entry_type, action, reason, promote, n_samples,
            n_discordant, challenger_wins, champion_wins, ties, p_value, alpha,
            champion_mean_pnl, challenger_mean_pnl, window_first_ts, window_last_ts, ts, created_at
        ) VALUES (?, ?, 'promotion', 'promote', 'significant_outperformance', 1, 30, 30, 28, 2, 0,
                  0.001, 0.05, 0.01, 0.02, 1.0, 2.0, 3.0, 3.0)""",
        ("chal_1", "ranging"),
    )
    db.commit()
    return db


def _check(preflight, name):
    return next(c for c in preflight.checks if c.name == name)


def test_refuses_when_challenger_evidence_absent(fake_redis_server, tmp_path):
    db = DatabaseManager(str(tmp_path / "empty.db"))
    db.initialize()
    pf = evaluate_live_cutover_preflight(_ops(fake_redis_server), load_config(), db, now=time.time())
    assert pf.cleared is False
    assert "challenger_promotion_evidence" in pf.blockers


def test_cleared_when_all_safety_checks_pass(fake_redis_server, tmp_path):
    db = _db_with_promotion(tmp_path)
    pf = evaluate_live_cutover_preflight(_ops(fake_redis_server), load_config(), db, now=time.time())
    assert pf.cleared is True
    assert pf.blockers == []
    assert _check(pf, "challenger_promotion_evidence").passed is True
    assert _check(pf, "min_size_configured").passed is True


def test_stale_data_blocks(fake_redis_server, tmp_path):
    db = _db_with_promotion(tmp_path)
    ops = _ops(fake_redis_server)
    ops.string_set(system_data_stale(), "1")
    pf = evaluate_live_cutover_preflight(ops, load_config(), db, now=time.time())
    assert pf.cleared is False
    assert "data_not_stale" in pf.blockers


def test_kill_switch_blocks(fake_redis_server, tmp_path):
    db = _db_with_promotion(tmp_path)
    ops = _ops(fake_redis_server)
    ops.string_set(hl_kill_switch(), "1")
    pf = evaluate_live_cutover_preflight(ops, load_config(), db, now=time.time())
    assert pf.cleared is False
    assert "hl_kill_switch_clear" in pf.blockers


def test_tripped_circuit_breaker_blocks(fake_redis_server, tmp_path):
    db = _db_with_promotion(tmp_path)
    ops = _ops(fake_redis_server)
    ops.hash_set(hl_circuit_breaker_state(), {"tripped_at": "1771000000.0", "trip_reason": "slippage"})
    pf = evaluate_live_cutover_preflight(ops, load_config(), db, now=time.time())
    assert pf.cleared is False
    assert "hl_circuit_breaker_clear" in pf.blockers


def test_stale_paper_approval_blocks(fake_redis_server, tmp_path):
    db = _db_with_promotion(tmp_path)
    ops = _ops(fake_redis_server)
    approval = RiskPortfolioState(status="approved", max_size_pct=0.003, reason="ok", timestamp=1.0)
    ops.hash_set(risk_portfolio(), approval.to_redis_hash())
    pf = evaluate_live_cutover_preflight(ops, load_config(), db, now=time.time())
    assert pf.cleared is False
    assert "no_stale_paper_approval" in pf.blockers


def test_open_paper_position_blocks(fake_redis_server, tmp_path):
    db = _db_with_promotion(tmp_path)
    ops = _ops(fake_redis_server)
    ops.hash_set(paper_position("mkt_1"), {"trade_id": "t1", "status": "open"})
    pf = evaluate_live_cutover_preflight(ops, load_config(), db, now=time.time())
    assert pf.cleared is False
    assert "no_stale_paper_approval" in pf.blockers


def test_veto_risk_state_does_not_block(fake_redis_server, tmp_path):
    db = _db_with_promotion(tmp_path)
    ops = _ops(fake_redis_server)
    veto = RiskPortfolioState(status="veto", max_size_pct=0.0, reason="cooldown", timestamp=1.0)
    ops.hash_set(risk_portfolio(), veto.to_redis_hash())
    pf = evaluate_live_cutover_preflight(ops, load_config(), db, now=time.time())
    assert pf.cleared is True  # a veto is not a stale approval


def test_paper_mode_check_is_informational_only(fake_redis_server, tmp_path):
    db = _db_with_promotion(tmp_path)
    pf = evaluate_live_cutover_preflight(_ops(fake_redis_server), load_config(), db, now=time.time())
    paper_check = _check(pf, "paper_mode_currently_on")
    assert paper_check.required is False
    assert paper_check.passed is True  # never a blocker


def test_evidence_via_redis_history_fallback(fake_redis_server):
    """No SQLite available -> promotion evidence is found in Redis weight history."""
    import json

    from redis_layer.keys import learner_weights_history

    ops = _ops(fake_redis_server)
    ops.list_push(learner_weights_history(), json.dumps({"trigger": "challenger_promotion"}))
    pf = evaluate_live_cutover_preflight(ops, load_config(), None, now=time.time())
    assert _check(pf, "challenger_promotion_evidence").passed is True
