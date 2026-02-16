"""Dashboard API dependencies — Redis client, config, safe connection."""

import os
from typing import Any

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations


def get_redis_client() -> RedisClient | None:
    """Create Redis client from REDIS_URL or config."""
    config = load_config()
    client = RedisClient(config.redis)
    try:
        client.connect()
        return client
    except Exception:
        return None


def get_redis_ops() -> RedisOperations | None:
    """Get RedisOperations; returns None if Redis unavailable."""
    client = get_redis_client()
    if client is None:
        return None
    return RedisOperations(client)
