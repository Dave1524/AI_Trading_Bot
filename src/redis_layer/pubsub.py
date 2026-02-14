"""Redis pub/sub for agent event channels."""

import json
import logging
from typing import Callable, Any

import redis

from redis_layer.client import RedisClient

logger = logging.getLogger("polyscalper.redis.pubsub")

# Canonical event channels
CHANNEL_DATA_READY = "cycle:data_ready"
CHANNEL_TA_READY = "cycle:ta_ready"
CHANNEL_RISK_READY = "cycle:risk_ready"
CHANNEL_SYSTEM_HALT = "system:halt"


class RedisPubSub:
    """Publish/subscribe wrapper for agent events."""

    def __init__(self, client: RedisClient) -> None:
        self._client = client
        self._pubsub: redis.client.PubSub | None = None
        self._subscriptions: dict[str, Callable] = {}

    def publish(self, channel: str, message: dict | str) -> int:
        """Publish a message to a channel. Returns number of subscribers that received it."""
        payload = json.dumps(message) if isinstance(message, dict) else message
        try:
            count = self._client.client.publish(channel, payload)
            logger.debug("Published to %s (%d receivers)", channel, count)
            return count
        except redis.RedisError as e:
            logger.error("Publish to %s failed: %s", channel, e)
            raise

    def subscribe(self, channel: str, callback: Callable[[dict], None]) -> None:
        """Subscribe to a channel with a callback."""
        if self._pubsub is None:
            self._pubsub = self._client.client.pubsub()

        self._subscriptions[channel] = callback
        self._pubsub.subscribe(**{channel: self._handle_message})
        logger.info("Subscribed to %s", channel)

    def _handle_message(self, message: dict) -> None:
        """Internal message handler that routes to callbacks."""
        if message["type"] != "message":
            return
        channel = message["channel"]
        callback = self._subscriptions.get(channel)
        if callback is None:
            return
        try:
            data = json.loads(message["data"])
        except (json.JSONDecodeError, TypeError):
            data = message["data"]
        callback(data)

    def listen(self, timeout: float | None = None) -> None:
        """Block and listen for messages. Use timeout=None for indefinite."""
        if self._pubsub is None:
            raise RuntimeError("No active subscriptions")
        self._pubsub.get_message(timeout=timeout)

    def unsubscribe(self, channel: str | None = None) -> None:
        """Unsubscribe from a channel (or all if None)."""
        if self._pubsub is None:
            return
        if channel:
            self._pubsub.unsubscribe(channel)
            self._subscriptions.pop(channel, None)
        else:
            self._pubsub.unsubscribe()
            self._subscriptions.clear()

    def close(self) -> None:
        """Close the pub/sub connection."""
        if self._pubsub:
            self._pubsub.close()
            self._pubsub = None
            self._subscriptions.clear()
