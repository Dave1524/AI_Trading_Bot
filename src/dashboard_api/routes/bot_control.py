"""Bot Control endpoint — Start/stop agent Docker containers.

The dashboard_api and redis services are always running (infrastructure).
Start/stop only controls the 6 agent services.
"""

import logging
import os
import subprocess
import time
from typing import Any

# Directory containing docker-compose.yml (set to /app in container, or cwd when running locally)
_COMPOSE_CWD = os.environ.get("COMPOSE_CWD", os.getcwd())

# Agent services managed by start/stop (NOT redis or dashboard_api — those stay up)
_AGENT_SERVICES = [
    "data_pipeline", "ta_agent", "risk_agent",
    "executor_agent", "narrative_agent", "learner_agent",
]

from fastapi import APIRouter, HTTPException

logger = logging.getLogger("polyscalper.dashboard_api")

router = APIRouter()


def _get_redis_ops():
    """Get Redis client and operations for state tracking."""
    from config.loader import load_config
    from redis_layer.client import RedisClient
    from redis_layer.operations import RedisOperations
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return client, RedisOperations(client)


def _get_bot_state() -> str:
    """Get current bot state from Redis (stopped/starting/running/stopping)."""
    try:
        client, ops = _get_redis_ops()
        state = ops.string_get("system:bot_state")
        return state if state else "stopped"
    except Exception:
        return "stopped"


def _set_bot_state(state: str) -> None:
    """Set bot state in Redis."""
    try:
        client, ops = _get_redis_ops()
        ops.string_set("system:bot_state", state, ttl=None)
    except Exception as e:
        logger.error(f"Failed to set bot state: {e}")


@router.get("/bot/status")
def get_bot_status() -> dict[str, Any]:
    """Get current bot state and Docker status."""
    state = _get_bot_state()

    # Check Docker containers status (cwd so compose finds docker-compose.yml in container)
    try:
        result = subprocess.run(
            ["docker", "compose", "ps", "--format", "json"],
            capture_output=True,
            text=True,
            timeout=5,
            cwd=_COMPOSE_CWD,
        )
        docker_status = "running" if result.returncode == 0 and result.stdout else "stopped"
    except Exception:
        docker_status = "unknown"

    # Read paper_mode from config
    paper_mode = True
    try:
        from config.loader import load_config
        paper_mode = load_config().executor.paper_mode
    except Exception:
        pass

    return {
        "state": state,
        "docker_status": docker_status,
        "paper_mode": paper_mode,
        "timestamp": time.time(),
    }


@router.post("/bot/start")
def start_bot() -> dict[str, Any]:
    """Start agent Docker containers (not redis/dashboard — those stay up)."""
    current_state = _get_bot_state()

    if current_state in ("starting", "running"):
        raise HTTPException(status_code=400, detail=f"Bot already {current_state}")

    _set_bot_state("starting")

    try:
        # Only start agent services — redis and dashboard_api are infrastructure
        result = subprocess.run(
            ["docker", "compose", "up", "-d", "--no-recreate"] + _AGENT_SERVICES,
            capture_output=True,
            text=True,
            timeout=60,
            cwd=_COMPOSE_CWD,
        )

        if result.returncode != 0:
            _set_bot_state("stopped")
            raise HTTPException(
                status_code=500,
                detail=f"Failed to start containers: {result.stderr}"
            )

        # Wait for containers to initialize
        time.sleep(2)

        _set_bot_state("running")

        logger.info("Bot agents started successfully via Docker Compose")
        return {
            "status": "success",
            "message": "Bot started successfully",
            "state": "running",
            "timestamp": time.time(),
        }

    except subprocess.TimeoutExpired:
        _set_bot_state("stopped")
        raise HTTPException(status_code=500, detail="Docker compose start timeout")
    except HTTPException:
        raise
    except Exception as e:
        _set_bot_state("stopped")
        raise HTTPException(status_code=500, detail=f"Failed to start bot: {str(e)}")


@router.post("/bot/stop")
def stop_bot() -> dict[str, Any]:
    """Stop agent Docker containers (redis/dashboard stay up)."""
    current_state = _get_bot_state()

    if current_state in ("stopped", "stopping"):
        raise HTTPException(status_code=400, detail=f"Bot already {current_state}")

    _set_bot_state("stopping")

    try:
        # Only stop agent services — redis and dashboard_api stay running
        result = subprocess.run(
            ["docker", "compose", "stop"] + _AGENT_SERVICES,
            capture_output=True,
            text=True,
            timeout=60,
            cwd=_COMPOSE_CWD,
        )

        if result.returncode != 0:
            _set_bot_state("running")
            raise HTTPException(
                status_code=500,
                detail=f"Failed to stop containers: {result.stderr}"
            )

        _set_bot_state("stopped")

        logger.info("Bot agents stopped successfully via Docker Compose")
        return {
            "status": "success",
            "message": "Bot stopped successfully",
            "state": "stopped",
            "timestamp": time.time(),
        }

    except subprocess.TimeoutExpired:
        _set_bot_state("running")
        raise HTTPException(status_code=500, detail="Docker compose stop timeout")
    except HTTPException:
        raise
    except Exception as e:
        _set_bot_state("running")
        raise HTTPException(status_code=500, detail=f"Failed to stop bot: {str(e)}")
