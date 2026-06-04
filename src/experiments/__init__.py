"""LLM cost + value instrumentation and A/B experiment harness (Story 227).

Four single-responsibility concerns:
- ``arm``                — deterministic on/off/control assignment (pure).
- ``llm_call_log``       — emit one cost record per LLM call (stream writer).
- ``value_attribution``  — settlement -> rolling Sharpe / cost (math + write).
- ``report``             — read + stats + render (A/B comparison).
"""

from experiments.arm import assign_arm
from experiments.llm_call_log import record_llm_call
from experiments.value_attribution import attribute_settlement
from experiments.report import build_experiment_report

__all__ = [
    "assign_arm",
    "record_llm_call",
    "attribute_settlement",
    "build_experiment_report",
]
