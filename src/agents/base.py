"""Base agent class — lifecycle, heartbeat, latency guard, safe state.

All PolyScalper agents extend BaseAgent. It provides:
- State machine: INIT -> STARTING -> RUNNING <-> PAUSED -> HALTED / STOPPED
- Heartbeat thread: writes system:health:{agent} every 1s with TTL
- Latency guard: skip cycle if sync > 500ms (AC-02)
- Redis health check: pause on disconnect, resume on reconnect (AC-01)
- Safe state entry for all 9 failure modes (SPEC-000 §6)
- Signal handlers for SIGTERM/SIGINT -> graceful shutdown
- Cold start weights: TA=1.0, Narrative=0, Learner=0
"""

import json
import logging
import signal
import threading
import time
from abc import ABC, abstractmethod

from contracts.enums import AgentStatus
from config.schema import GlobalConfig
from redis_layer.client import RedisClient
from redis_layer.keys import system_health, learner_weights_current, metrics_latency_cycle
from redis_layer.operations import RedisOperations
from utils.time import now_timestamp, elapsed_ms

logger = logging.getLogger("polyscalper.agent")


# Default cold start weights when learner:weights:current is empty
COLD_START_WEIGHTS = {
    "ta": 1.0,
    "narrative": 0.0,
    "learner": 0.0,
}


class BaseAgent(ABC):
    """Abstract base class for all PolyScalper agents."""

    def __init__(self, name: str, config: GlobalConfig, redis_client: RedisClient) -> None:
        self.name = name
        self.config = config
        self.redis_client = redis_client
        self.redis_ops = RedisOperations(redis_client)
        self._status = AgentStatus.INIT
        self._running = False
        self._heartbeat_thread: threading.Thread | None = None
        self._heartbeat_stop = threading.Event()
        self._shutdown_event = threading.Event()

    @property
    def status(self) -> AgentStatus:
        return self._status

    # --- Lifecycle ---

    def start(self) -> None:
        """Start the agent: initialize, start heartbeat, enter run loop."""
        self._status = AgentStatus.STARTING
        self._install_signal_handlers()

        try:
            self._initialize()
        except Exception as e:
            logger.error("[%s] Initialization failed: %s", self.name, e)
            self._enter_safe_state(f"init_failure: {e}")
            return

        self._start_heartbeat()
        self._status = AgentStatus.RUNNING
        self._running = True
        logger.info("[%s] Agent started", self.name)

        try:
            self._run_loop()
        except Exception as e:
            logger.error("[%s] Unhandled error in run loop: %s", self.name, e)
            self._enter_safe_state(f"run_loop_error: {e}")
        finally:
            self.stop()

    def stop(self) -> None:
        """Graceful shutdown."""
        if self._status == AgentStatus.STOPPED:
            return
        self._running = False
        self._stop_heartbeat()
        try:
            self._cleanup()
        except Exception as e:
            logger.error("[%s] Cleanup error: %s", self.name, e)
        self._status = AgentStatus.STOPPED
        logger.info("[%s] Agent stopped", self.name)

    def _run_loop(self) -> None:
        """Main run loop — runs cycles until shutdown."""
        while self._running and not self._shutdown_event.is_set():
            cycle_start = now_timestamp()

            # AC-01: Check Redis health
            if not self._check_redis_health():
                self._pause()
                self._wait_for_redis()
                self._resume()
                continue

            # AC-02: Latency guard
            if not self._check_latency_budget(cycle_start):
                logger.warning("[%s] Latency budget exceeded, skipping cycle", self.name)
                self._sleep_remaining(cycle_start)
                continue

            try:
                self.run_cycle()
            except Exception as e:
                logger.error("[%s] Cycle error: %s", self.name, e)
                self._enter_safe_state(f"cycle_error: {e}")
                break

            # AC-L-01/02: Cycle latency tracking
            cycle_latency_ms = int(elapsed_ms(cycle_start))
            try:
                self.redis_ops.sorted_set_add(
                    metrics_latency_cycle(), {str(cycle_latency_ms): time.time()}
                )
                self.redis_ops.sorted_set_trim(metrics_latency_cycle(), 1000)
            except Exception as _e:
                logger.warning("[%s] Cycle latency write failed: %s", self.name, _e)
            if cycle_latency_ms > 500:
                logger.warning(
                    "[%s] event=sla_breach latency_ms=%d", self.name, cycle_latency_ms
                )

            self._sleep_remaining(cycle_start)

    def _get_cycle_interval_sec(self) -> float:
        """Seconds between cycles. Subclasses may override (e.g. executor in paper mode)."""
        return float(self.config.system.cycle_interval_sec)

    def _sleep_remaining(self, cycle_start: float) -> None:
        """Sleep until next cycle, respecting shutdown."""
        elapsed = time.time() - cycle_start
        interval = self._get_cycle_interval_sec()
        remaining = interval - elapsed
        if remaining > 0:
            self._shutdown_event.wait(timeout=remaining)

    # --- Abstract methods for subclasses ---

    @abstractmethod
    def _initialize(self) -> None:
        """Agent-specific initialization. Called once before run loop."""

    @abstractmethod
    def run_cycle(self) -> None:
        """Execute one decision cycle. Implemented by each agent."""

    @abstractmethod
    def _cleanup(self) -> None:
        """Agent-specific cleanup. Called once on shutdown."""

    # --- Heartbeat (AC-03) ---

    def _start_heartbeat(self) -> None:
        self._heartbeat_stop.clear()
        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop, daemon=True, name=f"{self.name}-heartbeat"
        )
        self._heartbeat_thread.start()

    def _stop_heartbeat(self) -> None:
        self._heartbeat_stop.set()
        if self._heartbeat_thread and self._heartbeat_thread.is_alive():
            self._heartbeat_thread.join(timeout=2)

    def _heartbeat_loop(self) -> None:
        """Write heartbeat to Redis every heartbeat_interval_sec."""
        key = system_health(self.name)
        interval = self.config.system.heartbeat_interval_sec
        ttl = self.config.system.heartbeat_ttl_sec

        while not self._heartbeat_stop.is_set():
            try:
                payload = json.dumps({
                    "status": self._status.value,
                    "timestamp": now_timestamp(),
                    "agent": self.name,
                })
                self.redis_ops.string_set(key, payload, ttl=ttl)
            except Exception as e:
                logger.warning("[%s] Heartbeat write failed: %s", self.name, e)
            self._heartbeat_stop.wait(timeout=interval)

    # --- Redis health (AC-01) ---

    def _check_redis_health(self) -> bool:
        return self.redis_client.ping()

    def _pause(self) -> None:
        self._status = AgentStatus.PAUSED
        logger.warning("[%s] Paused — Redis unreachable", self.name)

    def _resume(self) -> None:
        self._status = AgentStatus.RUNNING
        logger.info("[%s] Resumed — Redis reconnected", self.name)

    def _wait_for_redis(self) -> None:
        """Block until Redis is reachable again or shutdown requested."""
        base_delay = self.config.system.redis_reconnect_base_delay_sec
        max_delay = self.config.system.redis_reconnect_max_delay_sec

        while not self._shutdown_event.is_set():
            if self.redis_client.reconnect(base_delay, max_delay):
                return
            if self._shutdown_event.is_set():
                return

    # --- Latency guard (AC-02) ---

    def _check_latency_budget(self, cycle_start: float) -> bool:
        """Return False if we've already exceeded the latency budget."""
        ms = elapsed_ms(cycle_start)
        budget = self.config.system.critical_path_budget_ms
        if ms > budget:
            logger.warning(
                "[%s] Latency %.1fms exceeds budget %dms — abstaining",
                self.name, ms, budget,
            )
            return False
        return True

    # --- Safe state (AC-05, SPEC-000 §6) ---

    def _enter_safe_state(self, reason: str) -> None:
        """Enter safe state: no new trades, halt agent."""
        self._status = AgentStatus.HALTED
        self._running = False
        logger.critical("[%s] SAFE STATE entered — reason: %s", self.name, reason)

        # Write halt status to heartbeat
        try:
            key = system_health(self.name)
            payload = json.dumps({
                "status": AgentStatus.HALTED.value,
                "timestamp": now_timestamp(),
                "agent": self.name,
                "reason": reason,
            })
            self.redis_ops.string_set(key, payload, ttl=self.config.system.heartbeat_ttl_sec)
        except Exception:
            pass  # Best effort during failure

    # --- Cold start weights ---

    def get_current_weights(self) -> dict[str, float]:
        """Get current learner weights, falling back to cold start defaults."""
        try:
            weights = self.redis_ops.hash_get(learner_weights_current())
            if weights:
                return {k: float(v) for k, v in weights.items()}
        except Exception as e:
            logger.warning("[%s] Failed to read weights: %s", self.name, e)
        return dict(COLD_START_WEIGHTS)

    # --- Signal handlers ---

    def _install_signal_handlers(self) -> None:
        try:
            signal.signal(signal.SIGTERM, self._signal_handler)
            signal.signal(signal.SIGINT, self._signal_handler)
        except (ValueError, OSError):
            # Can't set signal handlers outside main thread
            pass

    def _signal_handler(self, signum: int, frame) -> None:
        logger.info("[%s] Received signal %d, shutting down", self.name, signum)
        self._shutdown_event.set()
        self._running = False
