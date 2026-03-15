"""RetryOrchestrator — classifies HLError subclasses and applies retry policy — HL-PR-17."""
from __future__ import annotations

import time
import logging
from typing import Any, Callable

from execution.errors import RetryableError, RejectError, RiskStopError

logger = logging.getLogger(__name__)


class RetryOrchestrator:
    """Classifies HLError subclasses and applies retry policy.

    RetryableError  → retry up to max_retries with exponential backoff (base_delay * 2^attempt)
    RejectError     → no retry; re-raise immediately
    RiskStopError   → activate kill switch + re-raise; no retry
    """

    def __init__(
        self,
        max_retries: int = 3,
        base_delay_sec: float = 0.5,
        kill_switch: Any = None,
    ) -> None:
        self._max_retries = max_retries
        self._base_delay = base_delay_sec
        self._kill_switch = kill_switch

    def run(self, fn: Callable, *args: Any, **kwargs: Any) -> Any:
        """Execute fn with retry policy. Returns result or re-raises on exhaustion."""
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                return fn(*args, **kwargs)
            except RiskStopError as exc:
                if self._kill_switch is not None:
                    self._kill_switch.activate(f"RiskStopError: {exc}")
                raise
            except RejectError:
                raise
            except RetryableError as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    delay = self._base_delay * (2 ** attempt)
                    logger.warning(
                        "RetryableError on attempt %d/%d, sleeping %.2fs: %s",
                        attempt + 1,
                        self._max_retries + 1,
                        delay,
                        exc,
                    )
                    time.sleep(delay)
        raise last_exc  # type: ignore[misc]
