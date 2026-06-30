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


class HLConditionCheck(BaseModel):
    """One entry-condition leaf (M2.3) surfaced from the hl:signals stream.

    Mirrors strategy.base.ConditionStatus 1:1 — the operator sees, per leaf, the
    value the strategy observed (computed), the live threshold it was compared
    against (target), and whether it passed (met). On a fired signal every leaf
    is met=True; the field becomes a near-miss tool once the follow-up lands.
    """

    name: str
    computed: float | None = None
    target: float | None = None
    met: bool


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
    # M2.3 — per-condition diagnostics from the latest signal. None when the
    # stream entry carries no entry_conditions field (back-compat); [] when the
    # field is present but malformed (fail-safe, never 500). Optional + default
    # None → flows through /hl/bootstrap and the SSE snapshot automatically.
    entryConditions: list[HLConditionCheck] | None = None
    # hl-readiness-state-machine — one honest posture enum derived in
    # services/hl/readiness.py from sources that already exist (regime classifier,
    # allocator active-set, signal freshness, risk feedback, halt/pause/feed-stale,
    # open-position presence). Typed str (not the Literal) so models stays free of a
    # services import; the closed value set is enforced on the wire by the frontend
    # zod enum. Safe defaults keep /hl/bootstrap + the SSE snapshot back-compatible.
    readinessState: str = "watching"
    # Setups the allocator has explicitly enabled for this symbol (the "Active now"
    # list). [] under a floor / cold-start allocator config.
    activeSetups: list[str] = []
    # Confidence reported by the real regime classifier (hl:regime:current), NOT the
    # per-signal stub. None when the classifier has not published.
    regimeConfidence: float | None = None
    # True when the surfaced ``confidence`` is the known fixed 0.65 strategy stub —
    # the UI must mark it "(stub)" and never render it as a trustworthy number.
    confidenceIsStub: bool = False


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
