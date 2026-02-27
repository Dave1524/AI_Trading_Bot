"""Integration test: run_agent initializes logging and agents emit INFO logs.

PR A — Observability Foundation: proves that scripts/run_agent.py calls setup_logging
once and that at least one INFO-level log from an agent or pipeline is emitted.
"""

import logging
import os
import sys
from unittest.mock import patch, MagicMock

import pytest

# Repo root so we can import scripts.run_agent
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)


@pytest.fixture(autouse=True)
def set_agent_env():
    """Ensure AGENT is set so main() does not exit early."""
    with patch.dict(os.environ, {"AGENT": "ta"}, clear=False):
        yield


def test_run_agent_initializes_logging_and_emits_info(caplog):
    """Running main() initializes logging and at least one INFO log is emitted."""
    from scripts.run_agent import main, _create_agent

    # Mock agent that logs once at INFO and returns (no long-running loop)
    class MockAgent:
        def start(self):
            logging.getLogger("polyscalper.agent").info(
                "test info log from mock agent"
            )

    with caplog.at_level(logging.INFO):
        with patch("scripts.run_agent._create_agent", return_value=MockAgent()):
            with patch("scripts.run_agent.RedisClient") as mock_redis_class:
                mock_client = MagicMock()
                mock_redis_class.return_value = mock_client

                main()

    # 1) setup_logging was used: polyscalper logger has INFO level and a handler
    root_logger = logging.getLogger("polyscalper")
    assert root_logger.level == logging.INFO, "polyscalper logger should be INFO"
    assert len(root_logger.handlers) >= 1, "polyscalper should have at least one handler"

    # 2) At least one INFO-level log from an agent or pipeline was captured
    info_records = [r for r in caplog.records if r.levelno == logging.INFO]
    assert any(
        "test info log from mock agent" in r.message for r in info_records
    ), "Expected at least one INFO log from mock agent"
