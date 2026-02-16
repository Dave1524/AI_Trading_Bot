"""SPEC-008: FastAPI dashboard backend — health, metrics, trade log, positions."""

import logging
import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from dashboard_api.routes import health, metrics, trade_log, positions, learner, risk_state

logger = logging.getLogger("polyscalper.dashboard_api")

app = FastAPI(
    title="PolyScalper Dashboard API",
    description="Read-only API for PnL, agent health, cost, trade log, positions (SPEC-008)",
    version="0.1.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router, prefix="/api", tags=["health"])
app.include_router(metrics.router, prefix="/api", tags=["metrics"])
app.include_router(trade_log.router, prefix="/api", tags=["trade-log"])
app.include_router(positions.router, prefix="/api", tags=["positions"])
app.include_router(learner.router, prefix="/api", tags=["learner"])
app.include_router(risk_state.router, prefix="/api", tags=["risk"])

# Serve React build when available (dashboard/dist)
_dist = Path(__file__).resolve().parent.parent.parent / "dashboard" / "dist"
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")
    from fastapi.responses import FileResponse
    @app.get("/")
    def serve_index():
        return FileResponse(_dist / "index.html")
    @app.get("/{path:path}")
    def serve_spa(path: str):
        p = _dist / path
        if p.is_file():
            return FileResponse(p)
        return FileResponse(_dist / "index.html")


def run() -> None:
    port = int(os.environ.get("DASHBOARD_PORT", "8000"))
    uvicorn.run("dashboard_api.main:app", host="0.0.0.0", port=port)


if __name__ == "__main__":
    run()
