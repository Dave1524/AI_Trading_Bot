#!/usr/bin/env python3
"""Run a PolyScalper agent by name. Dispatches via AGENT env var.

Usage:
  AGENT=data_pipeline python scripts/run_agent.py
  AGENT=ta python scripts/run_agent.py
  ...
"""

import os
import sys
import uuid

# Ensure src is on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from config.loader import load_config
from redis_layer.client import RedisClient
from storage.database import DatabaseManager
from utils.logging import setup_logging


def _ensure_run_trace_id() -> str:
    """Return existing RUN_TRACE_ID from env, or generate and set a new one."""
    existing = os.environ.get("RUN_TRACE_ID")
    if existing:
        return existing
    rtid = f"run_{uuid.uuid4().hex[:8]}"
    os.environ["RUN_TRACE_ID"] = rtid
    return rtid


def main() -> None:
    agent_name = os.environ.get("AGENT", "").strip().lower()
    if not agent_name:
        print("Error: AGENT env var required (data_pipeline, ta, risk, executor, narrative, learner, strategist)")
        sys.exit(1)

    config = load_config()

    # ADR: Centralize logging — call setup_logging exactly once from this entry point.
    # Level and format from config only (config/defaults.yaml or LOG_LEVEL/LOG_FORMAT env).
    import logging
    level_str = config.logging.log_level
    fmt_str = config.logging.log_format
    setup_logging(level=level_str, log_format=fmt_str, agent_name=agent_name)
    # Also configure root logger for non-polyscalper namespaces (e.g. agents.executor_agent)
    root = logging.getLogger()
    root.setLevel(getattr(logging, level_str.upper(), logging.INFO))
    if not root.handlers:
        root.addHandler(logging.StreamHandler(sys.stdout))

    run_trace_id = _ensure_run_trace_id()
    logging.getLogger(__name__).info("event=agent_start agent=%s run_trace_id=%s", agent_name, run_trace_id)

    redis_config = config.redis
    client = RedisClient(redis_config)
    client.connect()

    try:
        agent = _create_agent(agent_name, config, client)
        agent.start()
    finally:
        client.disconnect()


def _create_agent(name: str, config, redis_client):
    """Create agent instance by name."""
    if name == "data_pipeline":
        from data_pipeline.pipeline_agent import PipelineAgent
        return PipelineAgent(config, redis_client)
    if name == "ta":
        from agents.ta_agent import TechnicalAnalystAgent
        return TechnicalAnalystAgent(config, redis_client)
    if name == "risk":
        from agents.risk_agent import RiskManagerAgent
        return RiskManagerAgent(config, redis_client)
    if name == "executor":
        from agents.executor_agent import ExecutorAgent
        storage_db = None
        if getattr(config.storage, "enabled", True):
            storage_db = DatabaseManager(config.storage.sqlite_path)
            storage_db.initialize()
        return ExecutorAgent(config, redis_client, storage_db=storage_db)
    if name == "narrative":
        from agents.narrative_agent import NarrativeDetectionAgent
        return NarrativeDetectionAgent(config, redis_client)
    if name == "learner":
        from agents.learner_agent import MetaLearnerAgent
        storage_db = None
        if getattr(config.storage, "enabled", True):
            storage_db = DatabaseManager(config.storage.sqlite_path)
            storage_db.initialize()
        return MetaLearnerAgent(config, redis_client, storage_db=storage_db)
    if name == "strategist":
        from agents.strategist_agent import StrategistAgent
        return StrategistAgent(config, redis_client)
    print(f"Error: unknown agent '{name}'")
    sys.exit(1)


if __name__ == "__main__":
    main()
