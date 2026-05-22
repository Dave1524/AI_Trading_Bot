"""Dashboard API dependencies — Redis client, config, safe connection, HL providers."""

import time
from pathlib import Path

from config.loader import load_config
from dashboard_api.hl_remote_info import HLRemoteInfo
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from venues.hyperliquid.config import HLConfig, load_hl_config

_DEFAULT_HL_SYMBOLS = ["BTC", "ETH"]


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


def _hl_config_paths() -> list[Path]:
    """Paths to try for hyperliquid.yaml (cwd-relative and project-root from this file)."""
    here = Path(__file__).resolve()
    # dashboard_api/deps.py -> project root = here.parent.parent.parent
    project_root = here.parent.parent.parent
    return [
        Path("config/hyperliquid.yaml"),
        project_root / "config" / "hyperliquid.yaml",
    ]


def _load_hl_config_safe() -> HLConfig | None:
    for path in _hl_config_paths():
        try:
            if path.exists():
                return load_hl_config(str(path))
        except Exception:
            continue
    return None


def get_hl_symbol_source() -> list[str]:
    """HL symbol list (uppercase); falls back to BTC/ETH when config missing."""
    cfg = _load_hl_config_safe()
    if cfg and cfg.symbols:
        return [symbol.upper() for symbol in cfg.symbols]
    return list(_DEFAULT_HL_SYMBOLS)


def get_hl_remote_info() -> HLRemoteInfo:
    """HL Info REST client; returns a no-op instance when config is missing."""
    return HLRemoteInfo(_load_hl_config_safe())


def get_clock_ms() -> int:
    """Current wall-clock time in milliseconds; injected so tests can freeze time."""
    return int(time.time() * 1000)
