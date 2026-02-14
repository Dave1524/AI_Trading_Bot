"""Redis client with connection management, health checks, and reconnection."""

import logging
import time

import redis

from config.schema import RedisConfig

logger = logging.getLogger("polyscalper.redis")


class RedisClient:
    """Managed Redis connection with automatic reconnection."""

    def __init__(self, config: RedisConfig) -> None:
        self._config = config
        self._pool: redis.ConnectionPool | None = None
        self._client: redis.Redis | None = None
        self._connected = False
        self._reconnect_attempts = 0

    @property
    def client(self) -> redis.Redis:
        if self._client is None:
            raise RuntimeError("RedisClient not connected. Call connect() first.")
        return self._client

    def connect(self) -> None:
        """Establish Redis connection with connection pooling."""
        self._pool = redis.ConnectionPool(
            host=self._config.host,
            port=self._config.port,
            db=self._config.db,
            password=self._config.password,
            socket_timeout=self._config.socket_timeout,
            socket_connect_timeout=self._config.socket_connect_timeout,
            retry_on_timeout=self._config.retry_on_timeout,
            max_connections=self._config.max_connections,
            decode_responses=True,
        )
        self._client = redis.Redis(connection_pool=self._pool)
        self._client.ping()
        self._connected = True
        self._reconnect_attempts = 0
        logger.info("Redis connected to %s:%s", self._config.host, self._config.port)

    def disconnect(self) -> None:
        """Close Redis connection."""
        if self._pool:
            self._pool.disconnect()
        self._client = None
        self._pool = None
        self._connected = False
        logger.info("Redis disconnected")

    def ping(self) -> bool:
        """Check if Redis is reachable."""
        try:
            if self._client:
                self._client.ping()
                self._connected = True
                return True
        except (redis.ConnectionError, redis.TimeoutError):
            self._connected = False
        return False

    def is_connected(self) -> bool:
        return self._connected

    def reconnect(self, base_delay: float = 1.0, max_delay: float = 30.0) -> bool:
        """Attempt reconnection with exponential backoff.

        Returns True if reconnection succeeded.
        """
        delay = min(base_delay * (2 ** self._reconnect_attempts), max_delay)
        logger.warning(
            "Redis reconnect attempt %d, waiting %.1fs",
            self._reconnect_attempts + 1,
            delay,
        )
        time.sleep(delay)
        self._reconnect_attempts += 1

        try:
            self.connect()
            return True
        except (redis.ConnectionError, redis.TimeoutError, OSError) as e:
            logger.error("Redis reconnect failed: %s", e)
            self._connected = False
            return False
