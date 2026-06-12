"""Redis CRUD operations wrapping hash/string/sorted-set/list types."""

import logging
from typing import Any

import redis

from redis_layer.client import RedisClient

logger = logging.getLogger("polyscalper.redis.ops")


class RedisOperations:
    """High-level Redis CRUD with error handling."""

    def __init__(self, client: RedisClient) -> None:
        self._client = client

    @property
    def _r(self) -> redis.Redis:
        return self._client.client

    # --- Hash operations ---

    def hash_set(self, key: str, mapping: dict[str, str]) -> None:
        try:
            self._r.hset(key, mapping=mapping)
        except redis.RedisError as e:
            logger.error("hash_set failed for %s: %s", key, e)
            raise

    def hash_get(self, key: str) -> dict[str, str]:
        try:
            return self._r.hgetall(key)
        except redis.RedisError as e:
            logger.error("hash_get failed for %s: %s", key, e)
            raise

    def hash_increment(self, key: str, field: str, by: int = 1) -> int:
        """Atomically increment an integer field in a hash (HINCRBY). Returns new value."""
        try:
            return self._r.hincrby(key, field, by)
        except redis.RedisError as e:
            logger.error("hash_increment failed for %s.%s: %s", key, field, e)
            raise

    def hash_get_field(self, key: str, field: str) -> str | None:
        try:
            return self._r.hget(key, field)
        except redis.RedisError as e:
            logger.error("hash_get_field failed for %s.%s: %s", key, field, e)
            raise

    # --- String operations ---

    def string_set(self, key: str, value: str, ttl: int | None = None) -> None:
        try:
            self._r.set(key, value, ex=ttl)
        except redis.RedisError as e:
            logger.error("string_set failed for %s: %s", key, e)
            raise

    def string_get(self, key: str) -> str | None:
        try:
            return self._r.get(key)
        except redis.RedisError as e:
            logger.error("string_get failed for %s: %s", key, e)
            raise

    def publish(self, channel: str, message: str) -> int:
        """Publish to a Redis pub/sub channel. Returns subscriber count."""
        try:
            return int(self._r.publish(channel, message))
        except redis.RedisError as e:
            logger.error("publish failed for %s: %s", channel, e)
            raise

    # --- Sorted set operations ---

    def sorted_set_add(self, key: str, mapping: dict[str, float]) -> None:
        """Add members with scores (e.g., timestamp -> value)."""
        try:
            self._r.zadd(key, mapping)
        except redis.RedisError as e:
            logger.error("sorted_set_add failed for %s: %s", key, e)
            raise

    def sorted_set_range(
        self, key: str, start: float, end: float
    ) -> list[tuple[str, float]]:
        """Get members by score range, returned with scores."""
        try:
            return self._r.zrangebyscore(key, start, end, withscores=True)
        except redis.RedisError as e:
            logger.error("sorted_set_range failed for %s: %s", key, e)
            raise

    def sorted_set_trim(self, key: str, max_count: int) -> None:
        """Keep only the latest `max_count` entries."""
        try:
            current = self._r.zcard(key)
            if current > max_count:
                self._r.zremrangebyrank(key, 0, current - max_count - 1)
        except redis.RedisError as e:
            logger.error("sorted_set_trim failed for %s: %s", key, e)
            raise

    def sorted_set_remove_range_by_score(
        self, key: str, min_score: float, max_score: float
    ) -> None:
        """Remove all members with scores in [min_score, max_score]."""
        try:
            self._r.zremrangebyscore(key, min_score, max_score)
        except redis.RedisError as e:
            logger.error("sorted_set_remove_range_by_score failed for %s: %s", key, e)
            raise

    def sorted_set_rev_range_by_rank(
        self, key: str, start: int, end: int, withscores: bool = False
    ) -> list:
        """Get members by rank, highest score first (newest first for timestamp-scored sets).
        Returns list of members, or list of (member, score) if withscores=True."""
        try:
            return self._r.zrevrange(key, start, end, withscores=withscores)
        except redis.RedisError as e:
            logger.error("sorted_set_rev_range_by_rank failed for %s: %s", key, e)
            raise

    # --- List operations ---

    def list_push(self, key: str, value: str) -> None:
        try:
            self._r.rpush(key, value)
        except redis.RedisError as e:
            logger.error("list_push failed for %s: %s", key, e)
            raise

    def list_range(self, key: str, start: int = 0, end: int = -1) -> list[str]:
        try:
            return self._r.lrange(key, start, end)
        except redis.RedisError as e:
            logger.error("list_range failed for %s: %s", key, e)
            raise

    def list_trim(self, key: str, start: int, end: int) -> None:
        try:
            self._r.ltrim(key, start, end)
        except redis.RedisError as e:
            logger.error("list_trim failed for %s: %s", key, e)
            raise

    # --- Stream operations (latency events) ---

    def stream_add(self, key: str, fields: dict[str, str], maxlen: int = 1000) -> str:
        """Append entry to a Redis Stream; auto-trim to maxlen."""
        try:
            return self._r.xadd(key, fields, maxlen=maxlen, approximate=True)
        except redis.RedisError as e:
            logger.error("stream_add failed for %s: %s", key, e)
            raise

    def stream_range(
        self, key: str, start: str = "-", end: str = "+"
    ) -> list[tuple[str, dict]]:
        """Read all entries between start and end (inclusive)."""
        try:
            return self._r.xrange(key, min=start, max=end)
        except redis.RedisError as e:
            logger.error("stream_range failed for %s: %s", key, e)
            raise

    def stream_rev_range(self, key: str, count: int = 100) -> list[tuple[str, dict]]:
        """Read most recent stream entries newest-first."""
        try:
            return self._r.xrevrange(key, max="+", min="-", count=count)
        except redis.RedisError as e:
            logger.error("stream_rev_range failed for %s: %s", key, e)
            raise

    def stream_trim(self, key: str, maxlen: int) -> None:
        """Trim stream to at most maxlen entries (exact)."""
        try:
            self._r.xtrim(key, maxlen=maxlen, approximate=False)
        except redis.RedisError as e:
            logger.error("stream_trim failed for %s: %s", key, e)
            raise

    def stream_len(self, key: str) -> int:
        """Return number of entries in stream."""
        try:
            return self._r.xlen(key)
        except redis.RedisError as e:
            logger.error("stream_len failed for %s: %s", key, e)
            raise

    # --- Key scanning ---

    def keys_scan(self, pattern: str, count: int = 100, page_size: int = 100) -> list[str]:
        """Cursor-based SCAN bounded by count (max_keys).

        page_size controls how many keys Redis returns per batch (hint only);
        iteration stops as soon as count keys are collected, so memory usage
        is O(count) regardless of total keyspace size.
        """
        try:
            cursor = 0
            keys: list[str] = []
            while True:
                cursor, batch = self._r.scan(cursor=cursor, match=pattern, count=page_size)
                for key in batch:
                    keys.append(key)
                    if len(keys) >= count:
                        return keys
                if cursor == 0:
                    break
            return keys
        except redis.RedisError as e:
            logger.error("keys_scan failed for %s: %s", pattern, e)
            raise

    # --- General ---

    def delete(self, key: str) -> None:
        try:
            self._r.delete(key)
        except redis.RedisError as e:
            logger.error("delete failed for %s: %s", key, e)
            raise

    def exists(self, key: str) -> bool:
        try:
            return bool(self._r.exists(key))
        except redis.RedisError as e:
            logger.error("exists failed for %s: %s", key, e)
            raise

    def set_ttl(self, key: str, ttl_sec: int) -> None:
        try:
            self._r.expire(key, ttl_sec)
        except redis.RedisError as e:
            logger.error("set_ttl failed for %s: %s", key, e)
            raise

    # --- Set operations ---

    def set_add(self, key: str, member: str) -> bool:
        """Add member to a Redis set. Returns True if newly added, False if already present."""
        try:
            return bool(self._r.sadd(key, member))
        except redis.RedisError as e:
            logger.error("set_add failed for %s: %s", key, e)
            raise

    def set_is_member(self, key: str, member: str) -> bool:
        """Return True if member is in the Redis set at key."""
        try:
            return bool(self._r.sismember(key, member))
        except redis.RedisError as e:
            logger.error("set_is_member failed for %s: %s", key, e)
            raise
