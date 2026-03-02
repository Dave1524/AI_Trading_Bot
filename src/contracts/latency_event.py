"""LatencyEvent contract — emitted by each agent at processing stage boundaries."""

import json
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class LatencyEvent:
    cycle_id: str
    agent_name: str
    stage_name: str
    start_ms: int
    end_ms: int
    duration_ms: int = field(init=False)
    status: str = "success"
    error_msg: Optional[str] = None
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.duration_ms = self.end_ms - self.start_ms

    def to_dict(self) -> dict[str, str]:
        """Serialize to flat string dict for Redis Stream XADD."""
        return {
            "cycle_id": self.cycle_id,
            "agent_name": self.agent_name,
            "stage_name": self.stage_name,
            "start_ms": str(self.start_ms),
            "end_ms": str(self.end_ms),
            "duration_ms": str(self.duration_ms),
            "status": self.status,
            "error_msg": self.error_msg or "",
            "metadata": json.dumps(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "LatencyEvent":
        """Deserialize from Redis Stream entry (all values are strings)."""
        obj = cls(
            cycle_id=data["cycle_id"],
            agent_name=data["agent_name"],
            stage_name=data["stage_name"],
            start_ms=int(data["start_ms"]),
            end_ms=int(data["end_ms"]),
            status=data.get("status", "success"),
            error_msg=data.get("error_msg") or None,
            metadata=json.loads(data.get("metadata", "{}")),
        )
        return obj
