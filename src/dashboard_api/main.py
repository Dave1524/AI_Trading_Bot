"""SPEC-008: FastAPI dashboard backend — health, metrics, trade log, positions."""

import logging
import os

import uvicorn
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from dashboard_api.auth import jwt_required
from dashboard_api.routes import (
    auth as auth_routes,
    health,
    metrics,
    trade_log,
    positions,
    learner,
    risk_state,
)

logger = logging.getLogger("polyscalper.dashboard_api")

# Phase 2 routes - import with error handling
try:
    from dashboard_api.routes import bot_control
except Exception as e:
    logger.error(f"Failed to import bot_control: {e}")
    bot_control = None

try:
    from dashboard_api.routes import system_logs
except Exception as e:
    logger.error(f"Failed to import system_logs: {e}")
    system_logs = None

try:
    from dashboard_api.routes import market_data
except Exception as e:
    logger.error(f"Failed to import market_data: {e}")
    market_data = None

try:
    from dashboard_api.routes import polymarket_markets
except Exception as e:
    logger.error(f"Failed to import polymarket_markets: {e}")
    polymarket_markets = None

try:
    from dashboard_api.routes import docker_status
except Exception as e:
    logger.error(f"Failed to import docker_status: {e}")
    docker_status = None

try:
    from dashboard_api.routes import signal as signal_routes
except Exception as e:
    logger.error(f"Failed to import signal routes: {e}")
    signal_routes = None

try:
    from dashboard_api.routes import latency as latency_routes
except Exception as e:
    logger.error(f"Failed to import latency routes: {e}")
    latency_routes = None

try:
    from dashboard_api.routes import hyperliquid as hyperliquid_routes
except Exception as e:
    logger.error(f"Failed to import hyperliquid routes: {e}")
    hyperliquid_routes = None

try:
    from dashboard_api.routes import risk as risk_events_routes
except Exception as e:
    logger.error(f"Failed to import risk events routes: {e}")
    risk_events_routes = None

try:
    from dashboard_api.routes import executor_metrics as executor_metrics_routes
except Exception as e:
    logger.error(f"Failed to import executor_metrics routes: {e}")
    executor_metrics_routes = None

app = FastAPI(
    title="PolyScalper Dashboard API",
    description="Real-time API for bot control, agent health, metrics, market data, and positions (SPEC-008)",
    version="0.2.0",
)


def _cors_origins_from_env() -> list[str]:
    raw = os.environ.get("DASHBOARD_CORS_ORIGINS", "*").strip()
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
    return origins or ["*"]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins_from_env(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Auth router — no JWT dependency (it IS the login endpoint)
app.include_router(auth_routes.router, prefix="/api", tags=["auth"])

_jwt = [Depends(jwt_required)]

# Existing routes
app.include_router(health.router, prefix="/api", tags=["health"], dependencies=_jwt)
app.include_router(metrics.router, prefix="/api", tags=["metrics"], dependencies=_jwt)
app.include_router(trade_log.router, prefix="/api", tags=["trade-log"], dependencies=_jwt)
app.include_router(positions.router, prefix="/api", tags=["positions"], dependencies=_jwt)
app.include_router(learner.router, prefix="/api", tags=["learner"], dependencies=_jwt)
app.include_router(risk_state.router, prefix="/api", tags=["risk"], dependencies=_jwt)

# Phase 2 routes
if bot_control:
    app.include_router(bot_control.router, prefix="/api", tags=["bot-control"], dependencies=_jwt)
else:
    logger.error("bot_control module not available - routes will not be registered")

if system_logs:
    app.include_router(system_logs.router, prefix="/api", tags=["system-logs"], dependencies=_jwt)
if market_data:
    app.include_router(market_data.router, prefix="/api", tags=["market-data"], dependencies=_jwt)
if polymarket_markets:
    app.include_router(polymarket_markets.router, prefix="/api", tags=["polymarket"], dependencies=_jwt)
if docker_status:
    app.include_router(docker_status.router, prefix="/api", tags=["docker"], dependencies=_jwt)
if signal_routes:
    app.include_router(signal_routes.router, prefix="/api", tags=["signal"], dependencies=_jwt)
if latency_routes:
    app.include_router(latency_routes.router, prefix="/api", tags=["latency"], dependencies=_jwt)
if hyperliquid_routes:
    app.include_router(hyperliquid_routes.router, prefix="/api", tags=["hyperliquid"], dependencies=_jwt)
if risk_events_routes:
    app.include_router(risk_events_routes.router, prefix="/api", tags=["risk-events"], dependencies=_jwt)
if executor_metrics_routes:
    app.include_router(executor_metrics_routes.router, prefix="/api", tags=["executor-metrics"], dependencies=_jwt)

# Strategist & Lifecycle routes
try:
    from dashboard_api.routes import strategist as strategist_routes
    app.include_router(strategist_routes.router, tags=["strategist"], dependencies=_jwt)
except Exception as e:
    logger.error(f"Failed to import strategist routes: {e}")

try:
    from dashboard_api.routes import lifecycle as lifecycle_routes
    app.include_router(lifecycle_routes.router, tags=["lifecycle"], dependencies=_jwt)
except Exception as e:
    logger.error(f"Failed to import lifecycle routes: {e}")


def run() -> None:
    port = int(os.environ.get("DASHBOARD_PORT", "8000"))
    uvicorn.run("dashboard_api.main:app", host="0.0.0.0", port=port)


if __name__ == "__main__":
    run()
