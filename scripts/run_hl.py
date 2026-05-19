#!/usr/bin/env python3
"""Entry point for the Hyperliquid trading agent.

Usage:
    python scripts/run_hl.py [--testnet] [--symbols BTC ETH] [--config config/hyperliquid.yaml]
    python scripts/run_hl.py --pipeline-only   # feed Redis only; use after clearing hl:kill_switch for a quiet terminal
"""

import argparse
import asyncio
import logging
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from agents.hl_agent import HLTradingAgent
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from storage import hl_fills_repo
from storage.database import DatabaseManager
from utils.logging import setup_logging
from venues.hyperliquid.config import load_hl_config
from venues.hyperliquid.meta import load_meta

_DEFAULT_RISK_CONFIG = {
    "daily_loss_cap_pct": 0.03,
    "max_position_pct": 0.05,
    "max_total_exposure_pct": 0.20,
    "cooldown_sec": 300,
    "max_consecutive_rejects": 5,
    "max_slippage_breaches_in_window": 3,
    "slippage_window": 10,
    "max_ws_disconnects_in_window": 3,
    "ws_disconnect_window_sec": 60,
    "risk_pct": 0.01,
    "k_atr": 2.0,
}

_DEFAULT_STRATEGY_CONFIG = {
    "imbalance_min": 0.10,
    "confidence": 0.65,
    "default_size": 1.0,
    "adx_trend_min": 25.0,
    "spread_bps_lockout": 20.0,
    "vol_lockout_atr_bps": 100.0,
    "z_threshold": 1.5,
    "vol_cap_bps": 100.0,
    "compression_ratio": 0.70,
    "atr_window": 20,
    "spread_cap_bps": 15.0,
    "imbalance_threshold": 0.05,
    "adx_range_max": 20.0,
    # Pre-trade framework (Phase 2): min filled fields 1-9, blocking=False = LOG-ONLY
    "pre_trade_min_fields": 5,
    "pre_trade_blocking": False,
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Hyperliquid trading agent")
    parser.add_argument("--testnet", action="store_true", default=False, help="Force testnet endpoints (overrides YAML)")
    parser.add_argument("--symbols", nargs="+", default=None, help="Override tracked symbols")
    parser.add_argument("--config", default="config/hyperliquid.yaml", help="Config YAML path")
    parser.add_argument("--capital", type=float, default=10_000.0, help="Capital in USD")
    parser.add_argument(
        "--use-pipeline",
        action="store_true",
        default=False,
        help="Run HLDataPipelineAgent in background; trading agent reads features from Redis",
    )
    parser.add_argument(
        "--use-ta-agent",
        action="store_true",
        default=False,
        help="Use standalone TA agent (implies --use-pipeline)",
    )
    parser.add_argument(
        "--fully-decomposed",
        action="store_true",
        default=False,
        help="Run HLDataPipeline + HLTAAgent + HLRiskAgent + HLExecutorAgent; monolith is health shell only",
    )
    parser.add_argument(
        "--pipeline-only",
        action="store_true",
        default=False,
        help="Only HLDataPipelineAgent (WS → Redis streams/features). No monolith trading, TA, risk, or executor.",
    )
    args = parser.parse_args()

    if args.pipeline_only and (args.use_pipeline or args.use_ta_agent or args.fully_decomposed):
        parser.error("--pipeline-only cannot be combined with --use-pipeline / --use-ta-agent / --fully-decomposed")

    if args.fully_decomposed:
        args.use_ta_agent = True
    if args.use_ta_agent:
        args.use_pipeline = True

    setup_logging()
    logger = logging.getLogger("polyscalper.run_hl")

    logger.info("Loading config from %s", args.config)
    cfg = load_hl_config(args.config)

    # CLI overrides
    if args.testnet:
        cfg = cfg.__class__(
            mainnet_api=cfg.mainnet_api,
            testnet_api=cfg.testnet_api,
            mainnet_ws=cfg.mainnet_ws,
            testnet_ws=cfg.testnet_ws,
            testnet=True,
            symbols=args.symbols or cfg.symbols,
        )
    elif args.symbols:
        cfg = cfg.__class__(
            mainnet_api=cfg.mainnet_api,
            testnet_api=cfg.testnet_api,
            mainnet_ws=cfg.mainnet_ws,
            testnet_ws=cfg.testnet_ws,
            testnet=cfg.testnet,
            symbols=args.symbols,
        )

    logger.info("Bootstrapping asset meta from %s", cfg.api_url)
    try:
        meta = load_meta(cfg.api_url)
    except RuntimeError as exc:
        logger.error("Failed to bootstrap meta: %s", exc)
        sys.exit(1)

    logger.info("Connecting to Redis")
    from config.schema import RedisConfig
    redis_client = RedisClient(RedisConfig())
    redis_client.connect()
    redis_ops = RedisOperations(redis_client)

    if args.pipeline_only:
        from agents.hl_data_pipeline import HLDataPipelineAgent
        from config.loader import load_config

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
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            logger.info("Stopped by user")
        return

    if args.use_pipeline:
        from config.loader import load_config
        from agents.hl_data_pipeline import HLDataPipelineAgent

        global_cfg = load_config()
        pipeline = HLDataPipelineAgent(
            global_cfg, cfg, meta, redis_client, raw_data_dir="data/raw"
        )
        threading.Thread(
            target=pipeline.start, daemon=True, name="hl-data-pipeline"
        ).start()
        time.sleep(2)

    if args.use_ta_agent:
        from agents.hl_ta_agent import HLTAAgent

        ta_agent = HLTAAgent(
            config=global_cfg,
            hl_config=cfg,
            redis_client=redis_client,
            strategy_config=_DEFAULT_STRATEGY_CONFIG,
        )
        threading.Thread(
            target=ta_agent.start, daemon=True, name="hl-ta-agent"
        ).start()
        time.sleep(2)

    logger.info("Initializing HL SQLite database")
    db = DatabaseManager("data/hl_trading.db")
    hl_fills_repo.initialize(db)

    if args.fully_decomposed:
        from agents.hl_executor_agent import HLExecutorAgent
        from agents.hl_risk_agent import HLRiskAgent

        risk_agent = HLRiskAgent(
            config=global_cfg,
            hl_config=cfg,
            redis_client=redis_client,
            risk_config=_DEFAULT_RISK_CONFIG,
            strategy_config=_DEFAULT_STRATEGY_CONFIG,
            capital_usd=args.capital,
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

    agent = HLTradingAgent(
        config=cfg,
        meta=meta,
        redis_ops=redis_ops,
        risk_config=_DEFAULT_RISK_CONFIG,
        strategy_config=_DEFAULT_STRATEGY_CONFIG,
        capital_usd=args.capital,
        paper_mode=True,
        db=db,
        use_pipeline=args.use_pipeline,
        use_ta_agent=args.use_ta_agent,
        use_risk_executor=args.fully_decomposed,
    )

    logger.info("Starting agent (testnet=%s, symbols=%s)", cfg.testnet, cfg.symbols)
    try:
        asyncio.run(agent.run())
    except KeyboardInterrupt:
        logger.info("Stopped by user")


if __name__ == "__main__":
    main()
