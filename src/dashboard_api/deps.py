"""Dashboard API dependencies — Redis client, config, safe connection, HL providers."""

import time
from functools import lru_cache
from pathlib import Path

from config.loader import load_config
from dashboard_api.hl_remote_info import HLRemoteInfo
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager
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


_hl_db_instance: DatabaseManager | None = None
_hl_db_path: str = "data/hl_trading.db"


def get_hl_db() -> DatabaseManager | None:
    """Return a DatabaseManager for the HL fills DB; returns None if unavailable.

    Body is identical to dashboard_api.services.hl.fills.get_hl_db — consolidated
    here so routes can receive the DB via Depends(get_hl_db) and tests swap it via
    app.dependency_overrides rather than monkeypatching an internal module.
    """
    global _hl_db_instance, _hl_db_path
    from storage import hl_fills_repo

    try:
        if _hl_db_instance is None:
            _hl_db_instance = DatabaseManager(_hl_db_path)
            hl_fills_repo.initialize(_hl_db_instance)
        return _hl_db_instance
    except Exception:
        return None


@lru_cache(maxsize=1)
def get_manual_order_store():  # type: ignore[return]
    """Return the process-singleton manual-order store.

    @lru_cache ensures all FastAPI workers share one instance so create / cancel /
    list always see the same in-memory state.  Returns ManualOrderStore; typed as
    Any to avoid a circular-import type annotation.
    """
    from dashboard_api.services.hl.manual_orders import ManualOrderStore

    return ManualOrderStore()
