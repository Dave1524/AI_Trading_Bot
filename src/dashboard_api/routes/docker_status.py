"""Docker Status endpoint — Get container health status."""

import json
import os
import subprocess
import time
from typing import Any

from fastapi import APIRouter, HTTPException

router = APIRouter()

_COMPOSE_CWD = os.environ.get("COMPOSE_CWD", os.getcwd())


@router.get("/docker/status")
def get_docker_status() -> dict[str, Any]:
    """
    Get status of all Docker containers.

    Returns:
        Dictionary with containers array and timestamp
    """
    try:
        # Run docker compose ps --format json
        result = subprocess.run(
            ["docker", "compose", "ps", "--format", "json"],
            capture_output=True,
            text=True,
            timeout=5,
            cwd=_COMPOSE_CWD,
        )

        if result.returncode != 0:
            raise HTTPException(
                status_code=500,
                detail=f"Docker command failed: {result.stderr}"
            )

        # Parse JSON output (each line is a separate JSON object)
        containers = []
        if result.stdout:
            for line in result.stdout.strip().split('\n'):
                if not line:
                    continue
                try:
                    container = json.loads(line)
                    containers.append({
                        "name": container.get("Name", "unknown"),
                        "status": container.get("State", "unknown"),
                        "health": container.get("Health", ""),
                    })
                except json.JSONDecodeError:
                    continue

        return {
            "containers": containers,
            "timestamp": time.time(),
        }

    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="Docker command timeout")
    except FileNotFoundError:
        raise HTTPException(
            status_code=503,
            detail="Docker not found — ensure Docker is installed"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get Docker status: {str(e)}"
        )
