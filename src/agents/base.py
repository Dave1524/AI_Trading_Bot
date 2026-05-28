"""Base agent — lifecycle orchestration only. Concerns live in `agents.concerns.*`."""

from __future__ import annotations

import logging
import signal
import threading
from abc import ABC, abstractmethod

from config.schema import GlobalConfig
from contracts.enums import AgentStatus
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations

logger = logging.getLogger("polyscalper.agent")


class BaseAgent(ABC):
    """Abstract base class for all PolyScalper agents — lifecycle only."""

    def __init__(
        self,
        name: str,
        config: GlobalConfig,
        redis_client: RedisClient,
    ) -> None:
        self.name = name
        self.config = config
        self.redis_client = redis_client
        self.redis_ops = RedisOperations(redis_client)
        self._status = AgentStatus.INIT
        self._running = False
        self._shutdown_event = threading.Event()

    @property
    def status(self) -> AgentStatus:
        return self._status

    def start(self) -> None:
        self._status = AgentStatus.STARTING
        self._install_signal_handlers()

        try:
            self._initialize()
        except Exception as e:
            logger.error("[%s] Initialization failed: %s", self.name, e)
            self._status = AgentStatus.HALTED
            return

        self._status = AgentStatus.RUNNING
        self._running = True
        logger.info("[%s] Agent started", self.name)

        try:
            self._run_loop()
        except Exception as e:
            logger.error("[%s] Unhandled error in run loop: %s", self.name, e)
            self._status = AgentStatus.HALTED
        finally:
            self.stop()

    def stop(self) -> None:
        if self._status == AgentStatus.STOPPED:
            return
        self._running = False
        try:
            self._cleanup()
        except Exception as e:
            logger.error("[%s] Cleanup error: %s", self.name, e)
        self._status = AgentStatus.STOPPED
        logger.info("[%s] Agent stopped", self.name)

    @abstractmethod
    def _initialize(self) -> None: ...

    @abstractmethod
    def _run_loop(self) -> None: ...

    @abstractmethod
    def _cleanup(self) -> None: ...

    def _install_signal_handlers(self) -> None:
        try:
            signal.signal(signal.SIGTERM, self._signal_handler)
            signal.signal(signal.SIGINT, self._signal_handler)
        except (ValueError, OSError):
            pass

    def _signal_handler(self, signum: int, frame) -> None:
        logger.info("[%s] Received signal %d, shutting down", self.name, signum)
        self._shutdown_event.set()
        self._running = False

    def _pause(self) -> None:
        self._status = AgentStatus.PAUSED
        logger.warning("[%s] Paused — Redis unreachable", self.name)

    def _resume(self) -> None:
        self._status = AgentStatus.RUNNING
        logger.info("[%s] Resumed — Redis reconnected", self.name)
