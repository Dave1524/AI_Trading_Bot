"""HL terminal-domain response models — signals, events, system status, snapshot, hints.

Field naming uses camelCase identifiers (legal Python, matches the existing wire
shape 1:1 — no alias config required).

HLSnapshotResponse references account-domain models that live in
hl_account_models.py; the import lives at the bottom of this module to satisfy
both load orders (terminal → account and account → terminal). HLSystemStatus is
defined at the top so hl_account_models can safely import it even while this
module is mid-load.
"""

from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field


class HLCircuitBreaker(BaseModel):
    active: bool
    reason: str | None
    consecutiveRejects: int


class HLSystemMetrics(BaseModel):
    signalsTotal: int
    fillsTotal: int
    rejectsTotal: int
    feedLatencyMs: int | None


class HLSystemStatus(BaseModel):
    automationStatus: str
    paperMode: bool
    liveModeEnabled: bool
    stale: bool
    hlFeedStale: bool
    polyDataStale: bool
    halted: bool
    paused: bool = False
    warning: str | None
    killSwitchActive: bool
    circuitBreaker: HLCircuitBreaker
    metrics: HLSystemMetrics


HLStatusResponse = HLSystemStatus


class HLSignalMetrics(BaseModel):
    spreadBps: float | None
    l2Imbalance: float | None
    riskUtilizationPct: float | None
    executionQueue: int


class HLSignalSummary(BaseModel):
    setupId: str | None
    side: str | None
    confidence: float | None
    signalAgeSec: float | None
    feedLatencyMs: int | None
    riskState: str
    executionStatus: str
    regime: str
    metrics: HLSignalMetrics
    lastRejectReason: str | None = None
    lastRejectConfidence: float | None = None
    lastRejectTsMs: int | None = None


class HLEventLogEntry(BaseModel):
    id: str
    timestamp: int
    symbol: str
    kind: Literal[
        "signal", "entry", "exit", "protect", "reject", "suppress", "order", "system"
    ]
    level: Literal["info", "success", "warn", "error"]
    title: str
    detail: str | None
    status: str | None
    reasonCode: str | None = None


class HLEventLogResponse(BaseModel):
    events: list[HLEventLogEntry]
    count: int


class HLChartMarker(BaseModel):
    id: str
    time: int
    label: str
    text: str
    color: str


class HLMetaResponse(BaseModel):
    symbols: list[str]
    timeframes: list[str]
    paperMode: bool
    liveModeEnabled: bool


class HLTerminalHintFillsOnOtherSymbols(BaseModel):
    kind: Literal["fills_on_other_symbols"]
    symbols: list[str]
    counts: dict[str, int]
    message: str


class HLTerminalHintStaleFeatures(BaseModel):
    kind: Literal["stale_features"]
    feedLatencyMs: int
    message: str


class HLTerminalHintStaleSignal(BaseModel):
    kind: Literal["stale_signal"]
    signalAgeSec: float
    message: str


HLTerminalHint = Annotated[
    Union[
        HLTerminalHintFillsOnOtherSymbols,
        HLTerminalHintStaleFeatures,
        HLTerminalHintStaleSignal,
    ],
    Field(discriminator="kind"),
]


# Forward refs into account_models — see module docstring.
class HLSnapshotResponse(BaseModel):
    symbol: str
    symbols: list[str]
    timeframes: list[str]
    topBar: "HLTopBarState"
    market: "HLMarketSnapshot"
    orderBook: "HLOrderBook"
    recentTrades: list["HLRecentTrade"]
    signals: HLSignalSummary
    account: "HLAccountState"
    position: "HLPositionState | None"
    allPositions: "dict[str, HLPositionState]" = {}
    openOrders: list["HLOpenOrder"]
    eventLog: list[HLEventLogEntry]
    chartMarkers: list[HLChartMarker]
    systemStatus: HLSystemStatus
    terminalHints: list[HLTerminalHint]


from dashboard_api.models.hl_account_models import (  # noqa: E402
    HLAccountState,
    HLOpenOrder,
    HLPositionState,
)
from dashboard_api.models.hl_market_models import (  # noqa: E402
    HLMarketSnapshot,
    HLOrderBook,
    HLRecentTrade,
    HLTopBarState,
)

HLSnapshotResponse.model_rebuild()
