"""System Logs endpoint — Read logs from Redis or log files."""

import time
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query

from config.app_timezone import display_tz

router = APIRouter()


def _get_redis_ops():
    """Get Redis client and operations."""
    from config.loader import load_config
    from redis_layer.client import RedisClient
    from redis_layer.operations import RedisOperations
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return client, RedisOperations(client)


@router.get("/logs")
def get_system_logs(
    limit: int = Query(default=100, ge=1, le=1000),
    level: str = Query(default="info", pattern="^(debug|info|warn|error)$")
) -> dict[str, Any]:
    """
    Get recent system logs from Redis (logs:system sorted set).

    Args:
        limit: Maximum number of log entries to return (1-1000)
        level: Minimum log level to include (debug/info/warn/error)

    Returns:
        Dictionary with logs array, count, and timestamp
    """
    try:
        client, ops = _get_redis_ops()
    except Exception:
        # Return empty logs if Redis is unavailable
        return {
            "logs": [
                {
                    "time": datetime.now(display_tz()).strftime("%H:%M:%S"),
                    "level": "error",
                    "msg": "Redis unavailable — unable to fetch logs"
                }
            ],
            "count": 1,
            "timestamp": time.time(),
        }

    # Try to fetch logs from Redis sorted set
    try:
        # Fetch last N logs from sorted set (logs:system)
        # Format: {time}|{level}|{message}
        raw_logs = ops.sorted_set_rev_range_by_rank("logs:system", 0, limit - 1)

        if not raw_logs:
            return {
                "logs": [
                    {
                        "time": datetime.now(display_tz()).strftime("%H:%M:%S"),
                        "level": "info",
                        "msg": "No logs available yet"
                    }
                ],
                "count": 1,
                "timestamp": time.time(),
            }

        # Parse and filter logs
        level_priority = {"debug": 0, "info": 1, "warn": 2, "error": 3}
        min_priority = level_priority.get(level, 1)

        logs = []
        for entry in raw_logs:
            try:
                parts = entry.decode("utf-8").split("|", 2)
                if len(parts) != 3:
                    continue

                log_time, log_level, log_msg = parts
                log_priority = level_priority.get(log_level, 0)

                # Filter by level
                if log_priority >= min_priority:
                    logs.append({
                        "time": log_time,
                        "level": log_level,
                        "msg": log_msg
                    })
            except Exception:
                continue

        return {
            "logs": logs[:limit],
            "count": len(logs),
            "timestamp": time.time(),
        }

    except Exception as e:
        # Return error log if something fails
        return {
            "logs": [
                {
                    "time": datetime.now(display_tz()).strftime("%H:%M:%S"),
                    "level": "error",
                    "msg": f"Failed to fetch logs: {str(e)}"
                }
            ],
            "count": 1,
            "timestamp": time.time(),
        }
