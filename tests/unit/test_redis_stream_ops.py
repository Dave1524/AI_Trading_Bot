import pytest
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations


@pytest.fixture
def ops(fake_redis):
    """fake_redis comes from conftest.py."""
    client = RedisClient.__new__(RedisClient)
    client._client = fake_redis
    return RedisOperations(client)


def test_stream_add_and_read(ops):
    ops.stream_add("latency:events", {"foo": "bar", "n": "42"})
    entries = ops.stream_range("latency:events")
    assert len(entries) == 1
    _entry_id, fields = entries[0]
    assert fields["foo"] == "bar"
    assert fields["n"] == "42"


def test_stream_trim(ops):
    for i in range(5):
        ops.stream_add("latency:events", {"i": str(i)})
    ops.stream_trim("latency:events", maxlen=3)
    entries = ops.stream_range("latency:events")
    assert len(entries) == 3


def test_stream_len(ops):
    ops.stream_add("latency:events", {"x": "1"})
    ops.stream_add("latency:events", {"x": "2"})
    assert ops.stream_len("latency:events") == 2
