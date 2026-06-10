"""Live-cutover preflight (Story 244).

A read-only readiness gate run BEFORE any paper->live cutover. It refuses unless
Story 243 produced promotion evidence and the deterministic safety state is clean:
no stale-data halt, no kill switch, no tripped circuit breaker, and no stale paper
approval/position that a first live cycle could reuse.

This module NEVER flips ``executor.paper_mode`` and NEVER places an order. It only
reports whether the documented checklist is satisfied. Enabling live capital
remains a deliberate, documented operator action gated on a cleared preflight —
see Docs/Live-Cutover-Procedure.md.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from redis_layer.keys import (
    hl_circuit_breaker_state,
    hl_kill_switch,
    learner_challenger_evaluations,
    learner_weights_history,
    risk_portfolio,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

_PAPER_POSITION_PATTERN = "paper:position:*"
_PROMOTION_TRIGGER = "challenger_promotion"


@dataclass
class CutoverCheck:
    name: str
    passed: bool
    detail: str
    required: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CutoverPreflight:
    cleared: bool
    checks: list[CutoverCheck] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    ts: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "cleared": self.cleared,
            "blockers": self.blockers,
            "ts": self.ts,
            "checks": [c.to_dict() for c in self.checks],
        }


def evaluate_live_cutover_preflight(
    redis_ops: RedisOperations,
    config: Any,
    storage_db: Any | None = None,
    *,
    now: float,
) -> CutoverPreflight:
    """Run every preflight check and aggregate into a cleared/blocked verdict."""
    checks = [
        _check_challenger_evidence(redis_ops, storage_db),
        _check_data_not_stale(redis_ops),
        _check_kill_switch_clear(redis_ops),
        _check_circuit_breaker_clear(redis_ops),
        _check_no_stale_paper_approval(redis_ops),
        _check_min_size_configured(config),
        _check_paper_mode_lock(config),
    ]
    blockers = [c.name for c in checks if c.required and not c.passed]
    return CutoverPreflight(cleared=not blockers, checks=checks, blockers=blockers, ts=now)


# --- individual checks ----------------------------------------------------

def _check_challenger_evidence(redis_ops: RedisOperations, storage_db: Any | None) -> CutoverCheck:
    """Require Story 243 out-of-sample promotion evidence before any live cutover."""
    found = _promotion_evidence_sqlite(storage_db)
    if found is None:
        found = _promotion_evidence_redis(redis_ops)
    return CutoverCheck(
        name="challenger_promotion_evidence",
        passed=found,
        detail=(
            "Story 243 challenger promotion recorded"
            if found
            else "no challenger promotion evidence — run shadow evaluation to promotion first"
        ),
    )


def _promotion_evidence_sqlite(storage_db: Any | None) -> bool | None:
    if storage_db is None:
        return None
    try:
        row = storage_db.execute(
            "SELECT COUNT(*) AS c FROM challenger_decisions WHERE promote = 1"
        ).fetchone()
        if row and row["c"] > 0:
            return True
        hist = storage_db.execute(
            "SELECT COUNT(*) AS c FROM learner_weight_history WHERE trigger = ?",
            (_PROMOTION_TRIGGER,),
        ).fetchone()
        return bool(hist and hist["c"] > 0)
    except Exception:
        return None


def _promotion_evidence_redis(redis_ops: RedisOperations) -> bool:
    try:
        for raw in redis_ops.list_range(learner_challenger_evaluations(), 0, -1):
            data = _safe_json(raw)
            if data.get("type") == "promotion" and data.get("promote"):
                return True
        for raw in redis_ops.list_range(learner_weights_history(), 0, -1):
            if _safe_json(raw).get("trigger") == _PROMOTION_TRIGGER:
                return True
    except Exception:
        return False
    return False


def _check_data_not_stale(redis_ops: RedisOperations) -> CutoverCheck:
    stale = _safe_get(redis_ops, system_data_stale()) == "1"
    return CutoverCheck(
        name="data_not_stale",
        passed=not stale,
        detail="system:data_stale=1 (data halt active)" if stale else "data fresh",
    )


def _check_kill_switch_clear(redis_ops: RedisOperations) -> CutoverCheck:
    tripped = _safe_get(redis_ops, hl_kill_switch()) == "1"
    return CutoverCheck(
        name="hl_kill_switch_clear",
        passed=not tripped,
        detail="hl:kill_switch=1 (trading halted)" if tripped else "kill switch inactive",
    )


def _check_circuit_breaker_clear(redis_ops: RedisOperations) -> CutoverCheck:
    tripped_at = ""
    try:
        state = redis_ops.hash_get(hl_circuit_breaker_state()) or {}
        tripped_at = str(state.get("tripped_at", "") or "")
    except Exception:
        pass
    tripped = tripped_at not in ("", "0", "0.0", "None")
    return CutoverCheck(
        name="hl_circuit_breaker_clear",
        passed=not tripped,
        detail=f"circuit breaker tripped_at={tripped_at}" if tripped else "circuit breaker clear",
    )


def _check_no_stale_paper_approval(redis_ops: RedisOperations) -> CutoverCheck:
    """The first live cycle must re-evaluate risk fresh, not reuse a paper approval.

    Fails when risk:portfolio still carries an ``approved`` status or any open paper
    position lingers — both would let live execution skip a fresh risk evaluation.
    """
    approved = False
    open_positions: list[str] = []
    try:
        portfolio = redis_ops.hash_get(risk_portfolio()) or {}
        approved = portfolio.get("status") == "approved"
        open_positions = redis_ops.keys_scan(_PAPER_POSITION_PATTERN, count=5)
    except Exception:
        pass
    clean = not approved and not open_positions
    if approved:
        detail = "risk:portfolio still 'approved' — clear/restart so live re-evaluates risk"
    elif open_positions:
        detail = f"{len(open_positions)} open paper position(s) would carry into live"
    else:
        detail = "no stale paper approval or open position"
    return CutoverCheck(name="no_stale_paper_approval", passed=clean, detail=detail)


def _check_min_size_configured(config: Any) -> CutoverCheck:
    cap = float(getattr(config.risk, "max_position_pct", 0.0) or 0.0)
    return CutoverCheck(
        name="min_size_configured",
        passed=cap > 0.0,
        detail=f"max_position_pct={cap} (live must start at minimum size)",
    )


def _check_paper_mode_lock(config: Any) -> CutoverCheck:
    """Informational: paper_mode is expected to still be True when preflight runs."""
    paper_mode = bool(getattr(config.executor, "paper_mode", True))
    return CutoverCheck(
        name="paper_mode_currently_on",
        passed=True,  # informational — never blocks the preflight verdict
        required=False,
        detail=(
            "paper_mode=true (flip only after this preflight clears)"
            if paper_mode
            else "paper_mode=false (LIVE) — ensure this was a gated, documented cutover"
        ),
    )


# --- helpers --------------------------------------------------------------

def _safe_get(redis_ops: RedisOperations, key: str) -> str | None:
    try:
        return redis_ops.string_get(key)
    except Exception:
        return None


def _safe_json(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}
