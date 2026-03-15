"""Unit tests for NonceAllocator — HL-PR-17."""
from __future__ import annotations

import time
import fakeredis
import pytest

from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from execution.nonce import NonceAllocator


@pytest.fixture
def hl_redis_ops():
    server = fakeredis.FakeServer()
    client = RedisClient.__new__(RedisClient)
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


class TestNonceAllocatorSequential:
    def test_10_sequential_calls_unique_and_increasing(self, hl_redis_ops):
        alloc = NonceAllocator(hl_redis_ops)
        nonces = [alloc.next() for _ in range(10)]
        # All unique
        assert len(set(nonces)) == 10
        # Strictly increasing
        assert nonces == sorted(nonces)

    def test_nonces_are_integers(self, hl_redis_ops):
        alloc = NonceAllocator(hl_redis_ops)
        n = alloc.next()
        assert isinstance(n, int)


class TestNonceAllocatorBootstrap:
    def test_bootstrap_bumps_counter_to_now_ms_when_counter_is_zero(
        self, hl_redis_ops
    ):
        before = int(time.time() * 1000)
        alloc = NonceAllocator(hl_redis_ops)
        n = alloc.next()
        after = int(time.time() * 1000)
        # First nonce should be at least `before + 1` (bootstrap sets to now_ms, next() increments)
        assert n >= before

    def test_bootstrap_does_not_regress_existing_counter(self, hl_redis_ops):
        """If Redis already has a large counter, bootstrap must not reduce it."""
        large_value = int(time.time() * 1000) + 10_000_000
        hl_redis_ops._r.set(NonceAllocator.REDIS_KEY, large_value)
        alloc = NonceAllocator(hl_redis_ops)
        n = alloc.next()
        # Must be larger than the pre-seeded value
        assert n > large_value

    def test_bootstrap_survives_restart_without_replay(self, hl_redis_ops):
        """Simulate restart: counter from first run must be continued by second allocator."""
        alloc1 = NonceAllocator(hl_redis_ops)
        last = alloc1.next()

        # Second allocator on same redis — should continue above last
        alloc2 = NonceAllocator(hl_redis_ops)
        n = alloc2.next()
        assert n > last
