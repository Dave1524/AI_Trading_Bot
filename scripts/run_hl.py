#!/usr/bin/env python3
"""Entry point for the Hyperliquid decomposed stack.

Usage:
    python scripts/run_hl.py [--testnet] [--symbols BTC ETH] [--config config/hyperliquid.yaml]
    python scripts/run_hl.py --pipeline-only   # feed Redis only; quiet terminal between sessions
"""

import argparse
import logging
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from redis_layer.client import RedisClient
from config.loader import load_config
from config.hl_runtime_defaults import (
    hl_regime_config,
    hl_risk_config,
    hl_strategy_config,
)
from storage import hl_fills_repo
from storage.database import DatabaseManager
from utils.logging import setup_logging
from venues.hyperliquid.config import load_hl_config
from venues.hyperliquid.engine_lock import EngineLockHeldError, HLEngineLock
from venues.hyperliquid.meta import load_meta

# All three HL runtime-default dicts now come from one pure library builder
# (src/config/hl_runtime_defaults.py, HL PR-25 slice 3 / P5). They used to be defined
# inline here, which put the strategy and regime defaults inside an entry-point script
# where library code — notably the backtest config adapter — could not read them. The
# harness therefore fell through to each pure function's own fallbacks and silently
# diverged from live on sizing risk, the regime clock, and the interval stop-floor
# table. The accessors return exactly the dicts this file used to define, so the
# running agents see byte-identical config; adding a key there now reaches both live
# and research automatically. Never reintroduce an inline default dict here.
_DEFAULT_RISK_CONFIG = hl_risk_config()
_DEFAULT_STRATEGY_CONFIG = hl_strategy_config()
_DEFAULT_REGIME_CONFIG = hl_regime_config()


def _apply_cli_overrides(cfg, args):
    if not args.testnet and not args.symbols:
        return cfg
    return cfg.__class__(
        mainnet_api=cfg.mainnet_api,
        testnet_api=cfg.testnet_api,
        mainnet_ws=cfg.mainnet_ws,
        testnet_ws=cfg.testnet_ws,
        testnet=True if args.testnet else cfg.testnet,
        symbols=args.symbols or cfg.symbols,
    )


def _block_until_interrupt(logger: logging.Logger) -> None:
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        logger.info("Stopped by user")


def _create_redis_client_from_loaded_config() -> RedisClient:
    global_cfg = load_config()
    return RedisClient(global_cfg.redis)


def _hl_sqlite_path() -> str:
    return os.environ.get("HL_SQLITE_PATH", "data/hl_trading.db")


def _run_pipeline_only(cfg, meta, redis_client, logger):
    from agents.hl_data_pipeline import HLDataPipelineAgent

    global_cfg = load_config()
    pipeline = HLDataPipelineAgent(
        global_cfg, cfg, meta, redis_client, raw_data_dir="data/raw"
    )
    threading.Thread(
        target=pipeline.start, daemon=True, name="hl-data-pipeline"
    ).start()
    logger.info(
        "Pipeline-only mode: updating hl:features / hl:stream:* (no trading loop). Ctrl+C to stop."
    )
    _block_until_interrupt(logger)


def _run_decomposed_stack(cfg, meta, redis_client, args, logger):
    from agents.hl_allocator_agent import HLAllocatorAgent
    from agents.hl_data_pipeline import HLDataPipelineAgent
    from agents.hl_executor_agent import HLExecutorAgent
    from agents.hl_risk_agent import HLRiskAgent
    from agents.hl_ta_agent import HLTAAgent
    from agents.hl_regime_classifier_agent import RegimeClassifierAgent

    global_cfg = load_config()

    logger.info("Initializing HL SQLite database")
    db = DatabaseManager(_hl_sqlite_path())
    hl_fills_repo.initialize(db)

    pipeline = HLDataPipelineAgent(
        global_cfg, cfg, meta, redis_client, raw_data_dir="data/raw"
    )
    threading.Thread(
        target=pipeline.start, daemon=True, name="hl-data-pipeline"
    ).start()
    time.sleep(2)

    ta_agent = HLTAAgent(
        config=global_cfg,
        hl_config=cfg,
        redis_client=redis_client,
        strategy_config=_DEFAULT_STRATEGY_CONFIG,
    )
    threading.Thread(target=ta_agent.start, daemon=True, name="hl-ta-agent").start()
    time.sleep(1)

    risk_agent = HLRiskAgent(
        config=global_cfg,
        hl_config=cfg,
        redis_client=redis_client,
        risk_config=_DEFAULT_RISK_CONFIG,
        strategy_config=_DEFAULT_STRATEGY_CONFIG,
        capital_usd=args.capital,
        db=db,
    )
    threading.Thread(
        target=risk_agent.start, daemon=True, name="hl-risk-agent"
    ).start()
    time.sleep(1)

    executor_agent = HLExecutorAgent(
        config=global_cfg,
        hl_config=cfg,
        redis_client=redis_client,
        risk_config=_DEFAULT_RISK_CONFIG,
        capital_usd=args.capital,
        db=db,
    )
    threading.Thread(
        target=executor_agent.start, daemon=True, name="hl-executor-agent"
    ).start()
    time.sleep(1)

    # WI-4: prod Binance fetch seam (stdlib urllib). Only exercised when
    # _DEFAULT_REGIME_CONFIG["regime_source"] == "binance"; default "hl" leaves it dormant.
    from market_data.binance_klines import fetch_recent, symbol_for

    def _binance_regime_fetch(symbol: str, interval: str, limit: int) -> list:
        return fetch_recent(symbol_for(symbol), interval, limit)

    regime_agent = RegimeClassifierAgent(
        config=global_cfg,
        hl_config=cfg,
        redis_client=redis_client,
        regime_config=_DEFAULT_REGIME_CONFIG,
        binance_fetch=_binance_regime_fetch,
    )
    threading.Thread(
        target=regime_agent.start, daemon=True, name="hl-regime-agent"
    ).start()

    allocator_agent = HLAllocatorAgent(
        config=global_cfg,
        hl_config=cfg,
        redis_client=redis_client,
        risk_config=_DEFAULT_RISK_CONFIG,
        db=db,
    )
    threading.Thread(
        target=allocator_agent.start, daemon=True, name="hl-allocator-agent"
    ).start()

    logger.info(
        "Decomposed HL stack running (testnet=%s, symbols=%s). Ctrl+C to stop.",
        cfg.testnet,
        cfg.symbols,
    )
    _block_until_interrupt(logger)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Hyperliquid decomposed stack")
    parser.add_argument("--testnet", action="store_true", default=False, help="Force testnet endpoints (overrides YAML)")
    parser.add_argument("--symbols", nargs="+", default=None, help="Override tracked symbols")
    parser.add_argument("--config", default="config/hyperliquid.yaml", help="Config YAML path")
    parser.add_argument("--capital", type=float, default=10_000.0, help="Capital in USD")
    parser.add_argument(
        "--pipeline-only",
        action="store_true",
        default=False,
        help="Only HLDataPipelineAgent (WS → Redis streams/features). No TA, risk, or executor.",
    )
    parser.add_argument(
        "--steal-lock",
        action="store_true",
        default=False,
        help="Take over hl:engine:lock from a crashed engine. Never use while another engine (local or Docker hl_engine) is actually running.",
    )
    return parser


def _acquire_engine_lock(redis_client: RedisClient, *, steal: bool, logger: logging.Logger) -> HLEngineLock:
    lock = HLEngineLock(redis_client.client)
    try:
        lock.acquire(steal=steal)
    except EngineLockHeldError as exc:
        logger.error("%s", exc)
        sys.exit(1)
    lock.start_heartbeat()
    return lock


def main() -> None:
    args = _build_parser().parse_args()

    setup_logging()
    logger = logging.getLogger("polyscalper.run_hl")

    logger.info("Loading config from %s", args.config)
    cfg = load_hl_config(args.config)
    cfg = _apply_cli_overrides(cfg, args)

    logger.info("Bootstrapping asset meta from %s", cfg.api_url)
    try:
        meta = load_meta(cfg.api_url)
    except RuntimeError as exc:
        logger.error("Failed to bootstrap meta: %s", exc)
        sys.exit(1)

    logger.info("Connecting to Redis")
    redis_client = _create_redis_client_from_loaded_config()
    redis_client.connect()

    # One engine per Redis: a second instance (local or Docker hl_engine) would
    # double-consume hl:signals:* and execute every signal twice (2026-06-12).
    lock = _acquire_engine_lock(redis_client, steal=args.steal_lock, logger=logger)
    try:
        if args.pipeline_only:
            _run_pipeline_only(cfg, meta, redis_client, logger)
            return
        _run_decomposed_stack(cfg, meta, redis_client, args, logger)
    finally:
        lock.release()


if __name__ == "__main__":
    main()
