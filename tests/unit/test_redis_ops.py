"""Unit tests for Redis operations using fakeredis."""

import pytest
import redis as redis_lib
from redis_layer.operations import RedisOperations


class TestHashOperations:
    def test_hash_set_and_get(self, redis_ops):
        redis_ops.hash_set("test:hash", {"field1": "value1", "field2": "value2"})
        result = redis_ops.hash_get("test:hash")
        assert result == {"field1": "value1", "field2": "value2"}

    def test_hash_get_empty(self, redis_ops):
        result = redis_ops.hash_get("nonexistent")
        assert result == {}

    def test_hash_get_field(self, redis_ops):
        redis_ops.hash_set("test:hash", {"a": "1", "b": "2"})
        assert redis_ops.hash_get_field("test:hash", "a") == "1"
        assert redis_ops.hash_get_field("test:hash", "c") is None


class TestStringOperations:
    def test_string_set_and_get(self, redis_ops):
        redis_ops.string_set("test:str", "hello")
        assert redis_ops.string_get("test:str") == "hello"

    def test_string_get_nonexistent(self, redis_ops):
        assert redis_ops.string_get("missing") is None

    def test_string_set_with_ttl(self, redis_ops, redis_client):
        redis_ops.string_set("test:ttl", "value", ttl=10)
        assert redis_ops.string_get("test:ttl") == "value"
        ttl = redis_client.client.ttl("test:ttl")
        assert ttl > 0


class TestSortedSetOperations:
    def test_sorted_set_add_and_range(self, redis_ops):
        redis_ops.sorted_set_add("test:zset", {"member1": 1.0, "member2": 2.0, "member3": 3.0})
        result = redis_ops.sorted_set_range("test:zset", 1.0, 2.5)
        assert len(result) == 2
        assert result[0][0] == "member1"
        assert result[1][0] == "member2"

    def test_sorted_set_trim(self, redis_ops, redis_client):
        for i in range(10):
            redis_ops.sorted_set_add("test:zset", {f"m{i}": float(i)})
        redis_ops.sorted_set_trim("test:zset", 5)
        count = redis_client.client.zcard("test:zset")
        assert count == 5

    def test_sorted_set_rev_range_by_rank(self, redis_ops):
        """Get members by rank, highest score first (for TA price history)."""
        redis_ops.sorted_set_add("test:zrev", {"a": 1.0, "b": 2.0, "c": 3.0})
        rev = redis_ops.sorted_set_rev_range_by_rank("test:zrev", 0, 1, withscores=True)
        assert len(rev) == 2
        assert rev[0][0] == "c" and rev[0][1] == 3.0
        assert rev[1][0] == "b" and rev[1][1] == 2.0


class TestListOperations:
    def test_list_push_and_range(self, redis_ops):
        redis_ops.list_push("test:list", "a")
        redis_ops.list_push("test:list", "b")
        redis_ops.list_push("test:list", "c")
        result = redis_ops.list_range("test:list")
        assert result == ["a", "b", "c"]

    def test_list_range_subset(self, redis_ops):
        for v in ["x", "y", "z"]:
            redis_ops.list_push("test:list", v)
        result = redis_ops.list_range("test:list", 1, 2)
        assert result == ["y", "z"]

    def test_list_trim(self, redis_ops):
        for v in ["a", "b", "c", "d", "e"]:
            redis_ops.list_push("test:list", v)
        redis_ops.list_trim("test:list", -3, -1)
        result = redis_ops.list_range("test:list")
        assert result == ["c", "d", "e"]


class TestKeysScan:
    def test_keys_scan_finds_matching_keys(self, redis_ops):
        redis_ops.hash_set("trade:log:t1", {"market_id": "m1", "timestamp_placed": "100"})
        redis_ops.hash_set("trade:log:t2", {"market_id": "m2", "timestamp_placed": "101"})
        redis_ops.string_set("other:key", "x")
        keys = redis_ops.keys_scan("trade:log:*", count=10)
        assert len(keys) == 2
        assert "trade:log:t1" in keys
        assert "trade:log:t2" in keys

    def test_keys_scan_empty_pattern_returns_empty(self, redis_ops):
        keys = redis_ops.keys_scan("trade:log:*", count=10)
        assert keys == []


class TestGeneralOperations:
    def test_delete(self, redis_ops):
        redis_ops.string_set("test:del", "value")
        assert redis_ops.exists("test:del")
        redis_ops.delete("test:del")
        assert not redis_ops.exists("test:del")

    def test_exists(self, redis_ops):
        assert not redis_ops.exists("nope")
        redis_ops.string_set("yes", "1")
        assert redis_ops.exists("yes")

    def test_set_ttl(self, redis_ops, redis_client):
        redis_ops.string_set("test:expire", "val")
        redis_ops.set_ttl("test:expire", 60)
        ttl = redis_client.client.ttl("test:expire")
        assert ttl > 0


class TestErrorHandling:
    """Error-injection tests: verify each operation re-raises RedisError after logging."""

    def _inject_error(self, redis_ops, method_name):
        """Monkey-patch the underlying Redis client method to raise RedisError."""
        original = getattr(redis_ops._r, method_name)

        def raise_redis_error(*args, **kwargs):
            raise redis_lib.RedisError("injected error")

        setattr(redis_ops._r, method_name, raise_redis_error)
        return original

    def test_hash_set_error(self, redis_ops):
        self._inject_error(redis_ops, "hset")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.hash_set("k", {"f": "v"})

    def test_hash_get_error(self, redis_ops):
        self._inject_error(redis_ops, "hgetall")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.hash_get("k")

    def test_hash_get_field_error(self, redis_ops):
        self._inject_error(redis_ops, "hget")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.hash_get_field("k", "f")

    def test_string_set_error(self, redis_ops):
        self._inject_error(redis_ops, "set")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.string_set("k", "v")

    def test_string_get_error(self, redis_ops):
        self._inject_error(redis_ops, "get")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.string_get("k")

    def test_sorted_set_add_error(self, redis_ops):
        self._inject_error(redis_ops, "zadd")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.sorted_set_add("k", {"m": 1.0})

    def test_sorted_set_range_error(self, redis_ops):
        self._inject_error(redis_ops, "zrangebyscore")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.sorted_set_range("k", 0, 100)

    def test_sorted_set_trim_error(self, redis_ops):
        self._inject_error(redis_ops, "zcard")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.sorted_set_trim("k", 5)

    def test_sorted_set_rev_range_by_rank_error(self, redis_ops):
        self._inject_error(redis_ops, "zrevrange")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.sorted_set_rev_range_by_rank("k", 0, 1)

    def test_list_push_error(self, redis_ops):
        self._inject_error(redis_ops, "rpush")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.list_push("k", "v")

    def test_list_range_error(self, redis_ops):
        self._inject_error(redis_ops, "lrange")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.list_range("k")

    def test_list_trim_error(self, redis_ops):
        self._inject_error(redis_ops, "ltrim")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.list_trim("k", 0, 1)

    def test_keys_scan_error(self, redis_ops):
        self._inject_error(redis_ops, "scan")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.keys_scan("*")

    def test_delete_error(self, redis_ops):
        self._inject_error(redis_ops, "delete")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.delete("k")

    def test_exists_error(self, redis_ops):
        self._inject_error(redis_ops, "exists")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.exists("k")

    def test_set_ttl_error(self, redis_ops):
        self._inject_error(redis_ops, "expire")
        with pytest.raises(redis_lib.RedisError, match="injected error"):
            redis_ops.set_ttl("k", 60)
