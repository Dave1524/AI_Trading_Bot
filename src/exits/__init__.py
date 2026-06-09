"""Pure exit-calculation primitives (no Redis, no contracts).

Holds MAE/MFE instrumentation (Story 01), the stop engine (Story 02), and the
target planner + Chandelier trail (Story 04). Modules here take plain inputs and
return plain dataclasses so they stay trivially unit-testable and free of
transport concerns.
"""

from exits.chandelier import ChandelierTrail, chandelier_level
from exits.stop_engine import StopPlan, compute_stop_plan
from exits.target_planner import TargetPlan, compute_target_plan

__all__ = [
    "ChandelierTrail",
    "chandelier_level",
    "StopPlan",
    "compute_stop_plan",
    "TargetPlan",
    "compute_target_plan",
]
