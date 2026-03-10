"""HL-PR-10: Execution router — returns the appropriate adapter for paper or live mode."""

from __future__ import annotations

from execution.paper_sim import PaperSim


class ExecutionRouter:
    """Route order execution to the appropriate adapter based on config."""

    def __init__(self, config: dict) -> None:
        self._paper_mode: bool = bool(config.get("paper_mode", True))

    def get_adapter(self) -> PaperSim:
        """Return a PaperSim adapter for paper_mode=True, else raise."""
        if self._paper_mode:
            return PaperSim()
        raise NotImplementedError("Live adapter not implemented")
