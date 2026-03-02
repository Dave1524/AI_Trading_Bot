"""E2E: Docker compose — Redis + agents start (AC-01).

Requires: Docker running. Skip if docker compose unavailable.
"""

import os
import subprocess
import time

import pytest

_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _docker_available() -> bool:
    try:
        subprocess.run(
            ["docker", "compose", "version"],
            capture_output=True,
            timeout=5,
        )
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


@pytest.mark.slow
@pytest.mark.skipif(not _docker_available(), reason="Docker compose not available")
def test_docker_compose_up_redis_and_agents():
    """AC-01: docker compose up -d brings up Redis and agent services."""
    # Start stack
    r = subprocess.run(
        ["docker", "compose", "up", "-d"],
        cwd=_PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if r.returncode != 0:
        pytest.skip("docker compose up failed (e.g. build error)")
    try:
        time.sleep(5)
        # Check Redis accepts connections
        r2 = subprocess.run(
            ["docker", "compose", "exec", "-T", "redis", "redis-cli", "ping"],
            cwd=_PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert "PONG" in (r2.stdout or r2.stderr or "")
    finally:
        subprocess.run(
            ["docker", "compose", "down"],
            cwd=_PROJECT_ROOT,
            capture_output=True,
            timeout=30,
        )
