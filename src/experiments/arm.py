"""Deterministic A/B arm assignment for LLM experiments (Story 227).

Pure logic — no Redis, no I/O. The split MUST be deterministic across processes
so the offline report can reproduce it; that is why we hash with sha256 and
NEVER use the builtin hash() (hash() is salted per-process via PYTHONHASHSEED).
"""

import hashlib

from config.schema import ExperimentsConfig

_BUCKETS = 100


def assign_arm(decision_id: str, feature: str, config: ExperimentsConfig) -> str:
    """Return the experiment arm for a decision.

    - "control" when the feature is missing from config OR is disabled.
    - "on"/"off" otherwise, via the deterministic split
      ``sha256(decision_id) % 100 < arm_split * 100``.

    Edge cases: ``arm_split >= 1.0`` -> always "on"; ``arm_split <= 0.0`` ->
    always "off".
    """
    experiment = config.features.get(feature)
    if experiment is None or not experiment.enabled:
        return "control"

    split = experiment.arm_split
    if split >= 1.0:
        return "on"
    if split <= 0.0:
        return "off"

    bucket = int(hashlib.sha256(decision_id.encode()).hexdigest(), 16) % _BUCKETS
    return "on" if bucket < split * _BUCKETS else "off"
