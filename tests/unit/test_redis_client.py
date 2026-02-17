"""Unit tests for RedisClient and RedisPubSub using fakeredis."""

import json
import pytest
import fakeredis
import redis as redis_lib

from redis_layer.client import RedisClient
from redis_layer.pubsub import RedisPubSub, CHANNEL_DATA_READY, CHANNEL_SYSTEM_HALT
from config.schema import RedisConfig


class TestRedisClient:
    def test_client_property_raises_when_not_connected(self):
        client = RedisClient(RedisConfig())
        with pytest.raises(RuntimeError, match="not connected"):
            _ = client.client

    def test_is_connected_initially_false(self):
        client = RedisClient(RedisConfig())
        assert not client.is_connected()

    def test_ping_returns_true_when_connected(self, redis_client):
        assert redis_client.ping()
        assert redis_client.is_connected()

    def test_ping_returns_false_on_error(self):
        client = RedisClient(RedisConfig())
        client._client = fakeredis.FakeRedis(decode_responses=True)
        client._connected = True
        # Simulate error
        client._client.ping = lambda: (_ for _ in ()).throw(redis_lib.ConnectionError())
        assert not client.ping()
        assert not client.is_connected()

    def test_disconnect(self, redis_client):
        redis_client.disconnect()
        assert not redis_client.is_connected()
        assert redis_client._client is None

    def test_disconnect_when_not_connected(self):
        client = RedisClient(RedisConfig())
        client.disconnect()  # Should not raise


class TestRedisClientConnect:
    """Tests for connect() and reconnect() methods."""

    def test_connect_success(self, monkeypatch):
        """connect() creates pool, client, pings, sets connected=True."""
        config = RedisConfig()
        client = RedisClient(config)

        fake_pool = object()
        fake_redis = fakeredis.FakeRedis(decode_responses=True)

        monkeypatch.setattr(
            redis_lib, "ConnectionPool",
            lambda **kwargs: fake_pool,
        )
        monkeypatch.setattr(
            redis_lib, "Redis",
            lambda connection_pool: fake_redis,
        )

        client.connect()
        assert client._connected is True
        assert client._reconnect_attempts == 0
        assert client._pool is fake_pool
        assert client._client is fake_redis

    def test_connect_ping_failure_raises(self, monkeypatch):
        """connect() raises when ping fails."""
        config = RedisConfig()
        client = RedisClient(config)

        def bad_ping():
            raise redis_lib.ConnectionError("refused")

        fake_redis = fakeredis.FakeRedis(decode_responses=True)
        fake_redis.ping = bad_ping

        monkeypatch.setattr(redis_lib, "ConnectionPool", lambda **kwargs: object())
        monkeypatch.setattr(redis_lib, "Redis", lambda connection_pool: fake_redis)

        with pytest.raises(redis_lib.ConnectionError, match="refused"):
            client.connect()
        assert client._connected is False

    def test_reconnect_success(self, monkeypatch):
        """reconnect() calls connect() and returns True on success."""
        config = RedisConfig()
        client = RedisClient(config)

        # Mock connect to succeed
        connected = []
        def mock_connect(self_inner):
            self_inner._connected = True
            self_inner._reconnect_attempts = 0
            connected.append(True)

        monkeypatch.setattr(RedisClient, "connect", mock_connect)
        # Speed up: no real sleep
        monkeypatch.setattr("time.sleep", lambda _: None)

        result = client.reconnect(base_delay=0.0, max_delay=0.0)
        assert result is True
        assert len(connected) == 1

    def test_reconnect_failure(self, monkeypatch):
        """reconnect() returns False on connection failure."""
        config = RedisConfig()
        client = RedisClient(config)

        def mock_connect_fail(self_inner):
            raise redis_lib.ConnectionError("refused")

        monkeypatch.setattr(RedisClient, "connect", mock_connect_fail)
        monkeypatch.setattr("time.sleep", lambda _: None)

        result = client.reconnect(base_delay=0.0, max_delay=0.0)
        assert result is False
        assert client._connected is False

    def test_reconnect_increments_attempts(self, monkeypatch):
        """reconnect() increments _reconnect_attempts on each call."""
        config = RedisConfig()
        client = RedisClient(config)

        def mock_connect_fail(self_inner):
            raise redis_lib.ConnectionError("refused")

        monkeypatch.setattr(RedisClient, "connect", mock_connect_fail)
        monkeypatch.setattr("time.sleep", lambda _: None)

        client.reconnect(base_delay=0.0, max_delay=0.0)
        assert client._reconnect_attempts == 1
        client.reconnect(base_delay=0.0, max_delay=0.0)
        assert client._reconnect_attempts == 2


class TestRedisPubSub:
    def test_publish(self, redis_client):
        pubsub = RedisPubSub(redis_client)
        count = pubsub.publish(CHANNEL_DATA_READY, {"cycle": 1})
        assert isinstance(count, int)

    def test_publish_string_message(self, redis_client):
        pubsub = RedisPubSub(redis_client)
        count = pubsub.publish(CHANNEL_SYSTEM_HALT, "emergency")
        assert isinstance(count, int)

    def test_subscribe_and_close(self, redis_client):
        pubsub = RedisPubSub(redis_client)
        received = []
        pubsub.subscribe(CHANNEL_DATA_READY, lambda msg: received.append(msg))
        assert CHANNEL_DATA_READY in pubsub._subscriptions
        pubsub.close()
        assert len(pubsub._subscriptions) == 0

    def test_unsubscribe_specific(self, redis_client):
        pubsub = RedisPubSub(redis_client)
        pubsub.subscribe(CHANNEL_DATA_READY, lambda msg: None)
        pubsub.subscribe(CHANNEL_SYSTEM_HALT, lambda msg: None)
        pubsub.unsubscribe(CHANNEL_DATA_READY)
        assert CHANNEL_DATA_READY not in pubsub._subscriptions
        assert CHANNEL_SYSTEM_HALT in pubsub._subscriptions
        pubsub.close()

    def test_unsubscribe_all(self, redis_client):
        pubsub = RedisPubSub(redis_client)
        pubsub.subscribe(CHANNEL_DATA_READY, lambda msg: None)
        pubsub.unsubscribe()
        assert len(pubsub._subscriptions) == 0
        pubsub.close()

    def test_listen_raises_without_subscription(self, redis_client):
        pubsub = RedisPubSub(redis_client)
        with pytest.raises(RuntimeError, match="No active subscriptions"):
            pubsub.listen()

    def test_unsubscribe_when_no_pubsub(self, redis_client):
        pubsub = RedisPubSub(redis_client)
        pubsub.unsubscribe()  # Should not raise

    def test_close_when_no_pubsub(self, redis_client):
        pubsub = RedisPubSub(redis_client)
        pubsub.close()  # Should not raise

    def test_handle_message_non_message_type(self, redis_client):
        pubsub = RedisPubSub(redis_client)
        pubsub._handle_message({"type": "subscribe", "channel": "test", "data": 1})
        # Should not raise or call any callback

    def test_handle_message_with_json(self, redis_client):
        pubsub = RedisPubSub(redis_client)
        received = []
        pubsub._subscriptions["test_channel"] = lambda msg: received.append(msg)
        pubsub._handle_message({
            "type": "message",
            "channel": "test_channel",
            "data": json.dumps({"key": "value"}),
        })
        assert received == [{"key": "value"}]

    def test_handle_message_with_invalid_json(self, redis_client):
        pubsub = RedisPubSub(redis_client)
        received = []
        pubsub._subscriptions["test_channel"] = lambda msg: received.append(msg)
        pubsub._handle_message({
            "type": "message",
            "channel": "test_channel",
            "data": "not json",
        })
        assert received == ["not json"]

    def test_channel_constants(self):
        assert CHANNEL_DATA_READY == "cycle:data_ready"
        assert CHANNEL_SYSTEM_HALT == "system:halt"
