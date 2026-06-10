"""Learner weight provenance helpers.

Story 242 keeps the existing learner:weights:current contract intact while
making every weight update auditable and reversible.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from contracts import LearnerWeights, TradeLog, TradeOutcome
from learner.weight_updater import DEFAULT_BASELINE_WR, REGIME_BASELINES


def weights_json(weights: LearnerWeights | dict[str, str]) -> str:
    if isinstance(weights, LearnerWeights):
        return json.dumps(weights.to_redis_hash())
    return json.dumps(weights)


def _win_rate(logs: list[TradeLog]) -> float:
    resolved = [t for t in logs if t.filled and t.outcome != TradeOutcome.ABSTAIN]
    if not resolved:
        return 0.0
    wins = sum(1 for t in resolved if t.outcome == TradeOutcome.WIN)
    return wins / len(resolved)


def _baseline_for_regime(regime: str | None) -> float:
    return REGIME_BASELINES.get(regime, DEFAULT_BASELINE_WR) if regime else DEFAULT_BASELINE_WR


def _json_to_weights_dict(raw: str | dict[str, Any] | None) -> dict[str, str]:
    if raw is None:
        return {}
    data = json.loads(raw) if isinstance(raw, str) else raw
    return {
        "ta": str(data.get("ta", "1.0")),
        "narrative": str(data.get("narrative", "0.0")),
        "learner": str(data.get("learner", "0.0")),
    }


def weights_from_history_entry(raw: str, prefer: str = "new") -> dict[str, str]:
    """Parse old raw-weight entries and new provenance entries.

    Old Redis entries are plain ``{"ta": ..., "narrative": ..., "learner": ...}``.
    New entries contain JSON strings under ``new_weights_json`` / ``weights_json``
    and ``previous_weights_json``.
    """
    data = json.loads(raw)
    if {"ta", "narrative", "learner"}.issubset(data):
        return _json_to_weights_dict(data)
    if prefer == "previous" and data.get("previous_weights_json"):
        return _json_to_weights_dict(data["previous_weights_json"])
    if data.get("new_weights_json"):
        return _json_to_weights_dict(data["new_weights_json"])
    if data.get("weights_json"):
        return _json_to_weights_dict(data["weights_json"])
    return {}


def build_weight_update_provenance(
    *,
    previous_weights: LearnerWeights,
    new_weights: LearnerWeights,
    trade_entries: list[tuple[str, TradeLog]],
    config: Any,
    regime: str | None,
    trigger: str = "weight_update",
    update_id: str | None = None,
    ts: float | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    resolved_entries = [
        (trade_id, log)
        for trade_id, log in trade_entries
        if log.filled and log.outcome != TradeOutcome.ABSTAIN
    ]
    resolved_entries.sort(key=lambda item: item[1].timestamp_placed)
    resolved_logs = [log for _, log in resolved_entries]
    n = len(resolved_logs)
    hold_out = float(getattr(config.learning, "hold_out_fraction", 0.2))
    split = int(n * (1.0 - hold_out)) if n else 0
    train_logs = resolved_logs[:split]
    holdout_logs = resolved_logs[split:]

    payload: dict[str, Any] = {
        "update_id": update_id or f"lw_{uuid.uuid4().hex}",
        "ts": ts if ts is not None else time.time(),
        "regime": regime,
        "trigger": trigger,
        "previous_weights_json": weights_json(previous_weights),
        "weights_json": weights_json(new_weights),
        "new_weights_json": weights_json(new_weights),
        "window_first_trade_id": resolved_entries[0][0] if resolved_entries else None,
        "window_last_trade_id": resolved_entries[-1][0] if resolved_entries else None,
        "window_first_ts": resolved_logs[0].timestamp_placed if resolved_logs else None,
        "window_last_ts": resolved_logs[-1].timestamp_placed if resolved_logs else None,
        "trade_count": n,
        "train_count": len(train_logs),
        "holdout_count": len(holdout_logs),
        "train_win_rate": _win_rate(train_logs),
        "holdout_win_rate": _win_rate(holdout_logs),
        "baseline_win_rate": _baseline_for_regime(regime),
    }
    if extra:
        payload.update(extra)
    return payload


def sqlite_insert_values(payload: dict[str, Any]) -> tuple:
    return (
        payload["ts"],
        payload["weights_json"],
        payload["trigger"],
        payload.get("update_id"),
        payload.get("regime"),
        payload.get("previous_weights_json"),
        payload.get("window_first_trade_id"),
        payload.get("window_last_trade_id"),
        payload.get("window_first_ts"),
        payload.get("window_last_ts"),
        payload.get("trade_count"),
        payload.get("train_count"),
        payload.get("holdout_count"),
        payload.get("train_win_rate"),
        payload.get("holdout_win_rate"),
        payload.get("baseline_win_rate"),
    )


SQLITE_INSERT = """
INSERT INTO learner_weight_history (
    ts, weights_json, trigger, update_id, regime, previous_weights_json,
    window_first_trade_id, window_last_trade_id, window_first_ts, window_last_ts,
    trade_count, train_count, holdout_count, train_win_rate, holdout_win_rate,
    baseline_win_rate
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""
