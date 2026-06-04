"""Emit one record per LLM call to the system:metrics:llm_calls stream (Story 227).

This lives on the LLM path, so emission is strictly best-effort: any Redis
failure is swallowed and logged, never raised (LSP — instrumentation must not
change the wrapper's return contract).
"""

import logging

from redis_layer.keys import system_metrics_llm_calls
from redis_layer.operations import RedisOperations
from utils.time import now_timestamp

logger = logging.getLogger("polyscalper.experiments.llm_call_log")

_MAXLEN = 1000


def record_llm_call(
    redis_ops: RedisOperations,
    *,
    feature: str,
    cost_usd: float,
    decision_id: str,
    arm: str,
    ts: float | None = None,
    maxlen: int = _MAXLEN,
) -> None:
    """Append one call record to ``system:metrics:llm_calls``.

    Fields (the five AC fields, all stringified for the stream):
    ``feature``, ``cost_usd``, ``decision_id``, ``timestamp``, ``experiment_arm``.
    """
    if ts is None:
        ts = now_timestamp()
    fields = {
        "feature": str(feature),
        "cost_usd": f"{cost_usd:.6f}",
        "decision_id": str(decision_id),
        "timestamp": repr(float(ts)),
        "experiment_arm": str(arm),
    }
    try:
        redis_ops.stream_add(system_metrics_llm_calls(), fields, maxlen=maxlen)
    except Exception as exc:  # noqa: BLE001 — best-effort on the LLM path
        logger.warning("record_llm_call failed (swallowed): %s", exc)
