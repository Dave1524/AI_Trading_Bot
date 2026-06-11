from types import SimpleNamespace

from config.schema import RedisConfig
import scripts.run_hl as run_hl


def test_hl_runner_uses_loaded_redis_config(monkeypatch):
    loaded_redis = RedisConfig(
        host="redis.internal",
        port=6380,
        db=2,
        password="secret",
    )
    captured = {}

    class FakeRedisClient:
        def __init__(self, config):
            captured["config"] = config

    monkeypatch.setattr(run_hl, "load_config", lambda: SimpleNamespace(redis=loaded_redis))
    monkeypatch.setattr(run_hl, "RedisClient", FakeRedisClient)

    run_hl._create_redis_client_from_loaded_config()

    assert captured["config"] is loaded_redis


def test_hl_runner_uses_default_sqlite_path(monkeypatch):
    monkeypatch.delenv("HL_SQLITE_PATH", raising=False)

    assert run_hl._hl_sqlite_path() == "data/hl_trading.db"


def test_hl_runner_allows_sqlite_path_override(monkeypatch):
    monkeypatch.setenv("HL_SQLITE_PATH", "/workspace/data/hl_trading.db")

    assert run_hl._hl_sqlite_path() == "/workspace/data/hl_trading.db"
