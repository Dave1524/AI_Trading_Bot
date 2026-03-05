"""SPEC-003: Risk evaluation pipeline — orchestrates rules, returns RiskPortfolioState."""

import time
from typing import TYPE_CHECKING

from contracts import RiskPortfolioState, TradeLog
from risk.exposure import OpenPosition, exposure_exceeded
from risk.loss_limits import (
    consecutive_loss_cooldown_active,
    daily_loss_exceeded,
    drawdown_exceeded,
)
from risk.position_sizing import cap_position_pct, kelly_fraction

if TYPE_CHECKING:
    from config.schema import GlobalConfig


def evaluate_risk(
    *,
    trade_logs_24h: list[TradeLog],
    trade_logs_15min: list[TradeLog],
    proposed_size_pct: float,
    probability: float,
    available_liquidity_usd: float,
    capital_usd: float,
    open_positions: list[OpenPosition],
    now_ts: float,
    config: "GlobalConfig",
    max_latency_ms: float = 50.0,
) -> RiskPortfolioState:
    """Single entry point: evaluate all risk rules, return approve or veto.

    Evaluation order (veto takes precedence):
    1. Drawdown — 24h > 5% → veto
    2. Daily loss — >= 3% → veto
    3. Consecutive loss — 5 in 15 min → veto
    4. Exposure — total > 10% → veto
    5. Position size — cap at 0.5% capital and 1% liquidity
    6. If none veto → approved
    """
    t0 = time.perf_counter()

    risk_cfg = config.risk
    liq_cfg = config.liquidity
    paper_mode = getattr(config.executor, "paper_mode", False)

    # 1–3. Loss-based blocks (drawdown, daily cap, consecutive loss): skip in paper mode
    # — no real cash at risk; keep learning/trading without circuit breakers.
    if not paper_mode:
        if drawdown_exceeded(trade_logs_24h, risk_cfg.drawdown_circuit_breaker):
            return RiskPortfolioState(
                status="veto",
                max_size_pct=0.0,
                reason="drawdown_circuit_breaker",
                timestamp=now_ts,
            )
        if daily_loss_exceeded(trade_logs_24h, risk_cfg.daily_loss_cap_pct):
            return RiskPortfolioState(
                status="veto",
                max_size_pct=0.0,
                reason="daily_cap",
                timestamp=now_ts,
            )
        newest_first = sorted(trade_logs_15min, key=lambda t: t.timestamp_placed, reverse=True)
        if consecutive_loss_cooldown_active(newest_first, risk_cfg.consecutive_loss_cooldown_count):
            return RiskPortfolioState(
                status="veto",
                max_size_pct=0.0,
                reason="cooldown",
                timestamp=now_ts,
            )

    # 4. Exposure
    if exposure_exceeded(
        open_positions,
        proposed_size_pct,
        now_ts,
        risk_cfg.max_exposure_pct,
    ):
        return RiskPortfolioState(
            status="veto",
            max_size_pct=0.0,
            reason="exposure",
            timestamp=now_ts,
        )

    # 5. Position size (Kelly + caps)
    # Use Kelly if proposed_size_pct not set; else use proposed
    if proposed_size_pct <= 0 and 0 < probability < 1:
        kelly = kelly_fraction(probability)
        proposed_size_pct = kelly

    capped_pct, reason = cap_position_pct(
        proposed_size_pct,
        capital_usd,
        available_liquidity_usd,
        risk_cfg.max_position_pct_hard_cap,
        liq_cfg.max_position_pct_of_liquidity,
    )

    if reason == "size_cap" and capped_pct <= 0:
        return RiskPortfolioState(
            status="veto",
            max_size_pct=0.0,
            reason="size_cap",
            timestamp=now_ts,
        )

    # Latency guard
    elapsed_ms = (time.perf_counter() - t0) * 1000
    if elapsed_ms > max_latency_ms:
        return RiskPortfolioState(
            status="veto",
            max_size_pct=0.0,
            reason="latency",
            timestamp=now_ts,
        )

    return RiskPortfolioState(
        status="approved",
        max_size_pct=capped_pct,
        reason="ok",
        timestamp=now_ts,
    )
