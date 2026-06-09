"""Response models for the HL trade-journal summary endpoint (SPEC-009 S7).

Field names use snake_case to match the SQLite aggregation rows 1:1 (no alias
config required), consistent with HLFillRow in hl_account_models.py.
"""

from __future__ import annotations

from pydantic import BaseModel


class SetupExpectancy(BaseModel):
    setup_id: str
    count: int
    avg_realized_R: float
    avg_mae_R: float
    avg_mfe_R: float
    win_rate: float


class RegimeExpectancy(BaseModel):
    regime: str
    count: int
    avg_realized_R: float
    avg_mae_R: float
    avg_mfe_R: float


class JournalSummary(BaseModel):
    by_setup: list[SetupExpectancy]
    by_regime: list[RegimeExpectancy]
    total_trades: int
    since_ts: int | None
