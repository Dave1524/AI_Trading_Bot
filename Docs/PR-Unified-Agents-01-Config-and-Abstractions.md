# Pull Request: Unified Agents — Phase 1 — Config, Abstractions, and Decomposition Plan

**Branch:** `feature/unified-agents-01-config-abstractions`
**Target:** `master`
**Status:** Draft
**References:** `Docs/Unified-Agents-Roadmap.md`, DOC-010 #39, `Docs/Trading-Tracks-Reality-Check.md`

---

## Summary

This PR adds the **configuration and abstraction layer** needed so we can move toward one set of agents (TA, Risk, Executor) that trade Polymarket and/or Hyperliquid via a config switch. It does **not** change any existing agent behavior. It introduces:

1. **Trading config:** `trading.venues` so we can enable/disable venues in one place.
2. **Venue adapter interfaces:** Protocols that TA, Risk, and Executor will use to read market data, signals, risk state, and submit orders in a venue-agnostic way.
3. **Canonical internal types:** Minimal shared dataclasses (`UnifiedSignal`, `UnifiedPosition`, `RiskDecision`) that both Poly and HL adapters map into.
4. **HLTradingAgent decomposition plan:** Documented seams and target architecture for breaking the monolith into the standard agent pipeline.

**After this PR, behavior is unchanged.** `trading.venues` is unused by agents until later phases. "Working" means: config loads/validates, new modules import cleanly, full test suite still green.

---

## Motivation

### The Problem

`HLTradingAgent` was built as a monolith that bypasses the agent team entirely:

```
Current HL (monolith — everything in one class):
  HLWebSocketClient → OnlineFeatureEngine → strategies → risk gates → OMS → fill
  TA, Risk, Executor agents never see HL data.

Current Poly (multi-agent pipeline):
  DataPipeline → Redis → TA Agent → Redis → Risk Agent → Redis → Executor Agent
```

This means signals don't flow through the standard decision pipeline for HL. There is no HL TA agent producing signals for Risk to evaluate, no Risk agent gating HL trades, and no Executor routing HL orders. The HL path is effectively a second system.

### The Target

**One set of agents, config to switch venue:**

```
Target (both venues):
  [Data Pipeline per venue] → Redis
  Redis → [TA Agent per venue — venue-specific strategies] → signal → Redis
  Redis → [Risk Agent — venue-aware risk models] → approval → Redis
  Redis → [Executor Agent — routes to venue execution adapter] → order → fill
```

Same agent architecture. Different strategies and execution adapters per venue. Config (`trading.venues`) determines which venue pipelines start.

---

## Architectural Decisions (Locked)

These decisions were made during design review (2026-03-20) and are **not open for renegotiation** in this PR or follow-ups:

| # | Decision | Rationale |
|---|----------|-----------|
| 1 | **Decompose `HLTradingAgent` monolith** into Data Pipeline + TA + Risk + Executor flowing through Redis | Agents must be the single decision layer. No monolithic venue agents. |
| 2 | **Separate TA agent instance per venue** (not one TA running all strategies) | Poly strategies (odds-based) and HL strategies (price action) are fundamentally different. Venue-specific TA instances, common signal output interface. |
| 3 | **Same agent team, venue-specific edges** | Agent architecture (TA → Risk → Executor via Redis) is shared. Differences live at: data ingestion, strategy algorithms, risk parameters, execution adapters. |
| 4 | **Single Docker container for both venues** | Target deployment: one container running multi-agent setup receiving data from either/both venues. |
| 5 | **Keep separate Redis namespaces** | `signal:ta:*` for Poly, `hl:signals:*` for HL. Agents iterate enabled venues and read corresponding namespace. No key migration. |
| 6 | **HL is priority #1** | Poly strategies need rethinking. HL price action trading is the immediate focus. Simultaneous multi-venue is the end state, not the near-term goal. |

---

## What This PR Introduces

### 1. Config: `trading` section

**Location:** `src/config/schema.py` (new `TradingConfig` dataclass) + `config/defaults.yaml`.

```python
@dataclass
class TradingConfig:
    venues: list[str] = field(default_factory=lambda: ["polymarket"])
```

**Validation rules:**
- `venues` must be a non-empty list after deduplication
- Only allowed values: `"polymarket"`, `"hyperliquid"`
- Duplicates are silently deduplicated (normalized)
- Empty list `[]` is a validation error (not a maintenance mode)

**Default:** `["polymarket"]` — current behavior unchanged.

**Env override:** `POLYSCALPER_TRADING_VENUES` (comma-separated, e.g. `polymarket,hyperliquid`). Follows the existing `POLYSCALPER_*` pattern in `loader.py`.

**Loader changes required:**
- Add `TradingConfig` import to `loader.py`
- Add `"trading": TradingConfig` to `_SECTION_CLASSES` (line ~66)
- Add `"TRADING_VENUES": ("trading", "venues", <comma_split_lambda>)` to `_ENV_OVERRIDES`
- Add `trading: TradingConfig` field to `GlobalConfig`
- Add validation in `_validate_config` for allowed venue values + non-empty

**Dual config coexistence (interim contract):**
`trading.venues` lives in `GlobalConfig` / `defaults.yaml`. HL connection parameters (`api_url`, `ws_url`, `testnet`, `symbols`) remain in `HLConfig` / `config/hyperliquid.yaml` via `load_hl_config()`. Operators must keep both configs consistent when HL is enabled. Merging the two config stacks into one loader is **not** in scope for any phase in this roadmap — it's a future simplification once the unified pipeline is stable.

**Note:** `defaults.yaml` already has a `hyperliquid:` section (lines 211-214) with `mode` and `symbols`, but `_SECTION_CLASSES` and `GlobalConfig` ignore it. This PR does not change that — the existing section remains a pointer. A future PR may promote it to a proper config section or remove it in favor of `HLConfig`.

### 2. Venue Adapter Interfaces (Protocols)

**Location:** `src/adapters/__init__.py`, `src/adapters/interfaces.py`, `src/adapters/types.py`

This is a **new shared package**. It does not import `src/contracts/` (Poly) or `src/venues/hyperliquid/` (HL). Implementations in later PRs will live in their respective venue packages.

**Why `src/adapters/` and not `src/venues/`:** `src/venues/` is the HL-specific namespace per track boundary rules. Shared Protocols must live in a neutral package. `src/domain/` is for event types, not interfaces. `src/contracts/` is Poly-only. New package is the clean option.

#### Interfaces (`src/adapters/interfaces.py`)

```python
from typing import Protocol, runtime_checkable

@runtime_checkable
class MarketListSource(Protocol):
    """Returns active tradeable identifiers for this venue."""
    def get_active_ids(self) -> list[str]: ...

@runtime_checkable
class SignalSource(Protocol):
    """Reads signals produced by TA for this venue."""
    def get_signals(self) -> list[UnifiedSignal]: ...

@runtime_checkable
class RiskSource(Protocol):
    """Reads risk state for this venue's positions."""
    def get_risk_state(self) -> RiskDecision: ...

@runtime_checkable
class ExecutionAdapter(Protocol):
    """Submits and manages orders for a specific venue."""
    def submit_order(self, order: UnifiedOrder) -> OrderResult: ...
    def cancel_order(self, order_id: str) -> bool: ...
    def get_positions(self) -> list[UnifiedPosition]: ...
```

All methods are **sync**. The HL adapter wraps its async internals (the HL WS/OMS are async, but the agent cycle is sync via Redis polling). If a future venue requires a native async adapter, we add an `AsyncExecutionAdapter` Protocol then — not now.

#### Canonical Types (`src/adapters/types.py`)

Phase 1 uses **Protocol-only + minimal frozen dataclasses**. Fields are locked when the first adapter maps real types in Phase 2.

```python
@dataclass(frozen=True)
class UnifiedSignal:
    venue: str              # "polymarket" | "hyperliquid"
    symbol: str             # market_id (Poly) or coin symbol (HL)
    direction: str          # "LONG" | "SHORT" (maps from Side enum)
    confidence: float       # 0.0–1.0 directional conviction
    price: float            # reference price at signal time
    size: float             # position size in base units
    setup_id: str           # strategy/setup that generated the signal
    timestamp_ms: int       # signal generation time (ms)

@dataclass(frozen=True)
class UnifiedPosition:
    venue: str
    symbol: str
    direction: str
    size: float
    entry_price: float
    unrealized_pnl: float

@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    reason: str
    max_size: float         # 0.0 if rejected

@dataclass(frozen=True)
class OrderResult:
    filled: bool
    fill_price: float | None
    size: float
    reject_reason: str | None
```

#### Field Mapping (Reference — validates the types are sufficient)

| Field | Polymarket `StrategySignal` | HL `Signal` | `UnifiedSignal` |
|-------|---------------------------|-------------|-----------------|
| venue | (implicit: always poly) | (implicit: always hl) | `venue` |
| identifier | `market_id: str` | `symbol: str` | `symbol` |
| direction | `direction: "YES"/"NO"` | `side: Side.LONG/SHORT` | `direction: "LONG"/"SHORT"` |
| conviction | `probability: float` (0-1, YES prob) | `confidence: float` (0-1) | `confidence` |
| price | `entry_price: float` (odds) | `price: float` (USD) | `price` |
| size | `position_size_pct: float` | `size: float` | `size` |
| setup | `setup_id: str` | `setup_id: str` | `setup_id` |
| time | `timestamp: float` (sec) | `exchange_ts: int` (ms) | `timestamp_ms: int` |

**Semantic note:** Poly `probability` is "probability of YES outcome" while HL `confidence` is "directional conviction strength." Both map to `confidence` as a 0-1 float representing "how sure are we about this direction." The adapter is responsible for the semantic translation (e.g., Poly YES at 0.62 with current odds 0.50 → confidence 0.62, direction LONG).

### 3. HLTradingAgent Decomposition Plan

The current `HLTradingAgent` (307 lines, `src/agents/hl_agent.py`) has four clear seams that map to the standard agent pipeline:

| Monolith Seam | Current Code | Target Agent | Redis Interface |
|---------------|-------------|--------------|-----------------|
| **Data Ingestion** | `HLWebSocketClient` → `_on_message` → `StreamWriter` + `OnlineFeatureEngine` | HL Data Pipeline Agent | Writes: `hl:stream:{symbol}:{type}`, `hl:features:{symbol}:latest` |
| **TA / Strategy** | `_on_bar_close` → strategies → `Signal` + `publish_signal` + `compute_size` | HL TA Agent | Reads: `hl:features:*`; Writes: `hl:signals:{symbol}` |
| **Risk Gates** | `HLRiskLimits` + `HLCircuitBreaker` + `HLKillSwitch` + `PreTradeContextValidator` | HL Risk Agent | Reads: `hl:signals:*`, positions; Writes: `hl:risk:portfolio` |
| **Execution** | `OrderManagementSystem` + `PaperSim` | HL Executor Agent (or unified Executor with HL adapter) | Reads: signals + risk state; Writes: `hl:trade_log:{id}`, positions |

**This PR does not perform the decomposition.** It documents the plan and provides the interfaces the decomposed agents will implement. Decomposition happens in Phases 2-4.

**Key complexity to handle during decomposition:**
- `_on_message` is a sync callback inside an async event loop — the Data Pipeline agent must bridge async WS to sync Redis writes (already done via `StreamWriter`)
- Strategies are stateful (per-symbol instances) — HL TA Agent needs to own these instances and maintain state across bar-close events
- `_on_bar_close` currently does TA + risk + execution in one synchronous call — decomposition means each stage publishes to Redis and the next agent picks it up on the next cycle
- This adds latency (3 Redis hops instead of in-process calls) but enables independent scaling and monitoring per stage

### 4. Schema and Doc Updates

- **`config/defaults.yaml`:** Add `trading.venues: ["polymarket"]` section
- **DOC-004:** Note `trading.venues` exists; link to this PR and `Unified-Agents-Roadmap.md`
- **CLAUDE.md:** Add `src/adapters/` to Source Paths (shared package); add import convention `from adapters.interfaces import ExecutionAdapter`
- **DOC-010 #39:** Remains **open**. Phase 1 adds foundation only. #39 closes when HL trades flow through the multi-agent pipeline end-to-end.

---

## Scope of This PR

| In scope | Out of scope |
|----------|--------------|
| `TradingConfig` with `venues: list[str]` and default `["polymarket"]` | Implementing Poly or HL adapters |
| `POLYSCALPER_TRADING_VENUES` env override (comma-separated) | Changing TA, Risk, or Executor logic |
| Adapter Protocols in `src/adapters/interfaces.py` | Unifying Redis key names or migrating existing keys |
| Canonical types in `src/adapters/types.py` | Running HL pipeline from the same process as Poly agents |
| Skeleton `src/adapters/__init__.py` (re-exports) | Decomposing `HLTradingAgent` (Phase 2+) |
| Unit tests for config loading, validation, and adapter imports | Deprecating `run_hl.py` |
| Decomposition plan documented (this file) | Strategy, Narrative, or Learner venue abstraction |
| DOC-004, CLAUDE.md updates | `trading.venue_default` (deferred to multi-venue executor PR) |
|  | Cost model unification (Poly fees != HL fees; deferred) |
|  | Market lifecycle abstraction (Poly has 5min expiry; HL is continuous; deferred) |

**Explicitly out of scope — agents that are NOT being unified:**
- **Strategy / Narrative / Learner:** Venue abstraction for these agents is deferred indefinitely. The unified path may remain Poly-only for narrative/learner until specified. These agents are not on the critical HL path.

---

## Implementation Checklist (Phase 1)

### Config
- [ ] Add `TradingConfig` dataclass to `src/config/schema.py`
- [ ] Add `trading: TradingConfig` field to `GlobalConfig`
- [ ] Add `"trading": TradingConfig` to `_SECTION_CLASSES` in `loader.py`
- [ ] Add `"TRADING_VENUES"` entry to `_ENV_OVERRIDES` with comma-split parser
- [ ] Add validation in `_validate_config`: non-empty, deduplicated, only `"polymarket"` or `"hyperliquid"` allowed
- [ ] Add `trading:` section to `config/defaults.yaml` with `venues: ["polymarket"]`

### Adapter Interfaces
- [ ] Create `src/adapters/__init__.py` with re-exports
- [ ] Create `src/adapters/interfaces.py` with `MarketListSource`, `SignalSource`, `RiskSource`, `ExecutionAdapter` Protocols
- [ ] Create `src/adapters/types.py` with `UnifiedSignal`, `UnifiedPosition`, `RiskDecision`, `OrderResult` frozen dataclasses
- [ ] Verify: no imports from `src/contracts/` or `src/venues/hyperliquid/` in adapter package

### Documentation
- [ ] Update DOC-004: document `trading.venues` and link to Unified-Agents-Roadmap
- [ ] Update CLAUDE.md: add `src/adapters/` to Source Paths, add import convention
- [ ] This PR doc is accurate and linked from Unified-Agents-Roadmap as "Phase 1 PR"
- [ ] DOC-010 #39: add note that Phase 1 is foundation only; remains open

### Tests
- [ ] Config: load defaults → assert `trading.venues == ["polymarket"]`
- [ ] Config: override via `POLYSCALPER_TRADING_VENUES=polymarket,hyperliquid` → assert list reflects override
- [ ] Config: invalid venue string (e.g. `"binance"`) raises `ValueError`
- [ ] Config: empty list `[]` raises `ValueError`
- [ ] Config: duplicates `["polymarket", "polymarket"]` → deduplicated to `["polymarket"]`
- [ ] Adapter imports: `from adapters.interfaces import ExecutionAdapter` succeeds; `from adapters.types import UnifiedSignal` succeeds
- [ ] Adapter track boundary: `src/adapters/` does not import `contracts` or `venues.hyperliquid` (grep check)
- [ ] Existing tests: `make test` passes; no changes to Poly or HL agent behavior

---

## Later Phases (Not This PR)

| Phase | Work | Depends On |
|-------|------|------------|
| **Phase 2** | Decompose `HLTradingAgent` — extract HL Data Pipeline Agent (WS + feature engine + stream writer). Implement HL `MarketListSource` adapter. | Phase 1 |
| **Phase 3** | Extract HL TA Agent (strategies + signal publishing). Implement HL `SignalSource` adapter. Wire to read from `hl:features:*` and write to `hl:signals:*` via standard agent cycle. | Phase 2 |
| **Phase 4** | Extract HL Risk Agent + HL Executor Agent. Implement HL `RiskSource` and `ExecutionAdapter`. Wire OMS behind the adapter. | Phase 3 |
| **Phase 5** | End-to-end validation: HL paper trades flowing through multi-agent pipeline with real mainnet data, PnL metrics on dashboard. Integration tests. | Phase 4 |
| **Phase 6** | Optional: simultaneous Poly + HL. `trading.venues: ["polymarket", "hyperliquid"]` starts both venue pipelines. `run_hl.py` deprecated when `run_agent.py --venues hyperliquid` produces equivalent behavior with passing integration tests. | Phase 5 |

**`run_hl.py` deprecation gate:** `run_hl.py` is deprecated **only** when `run_agent.py` with `trading.venues: ["hyperliquid"]` produces equivalent end-to-end behavior and all HL integration tests pass against the multi-agent pipeline. No premature removal.

---

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Config key conflicts with existing sections | New `trading` namespace only; no reuse of `data_pipeline` or `executor` keys |
| Adapter location breaks track boundaries | `src/adapters/` is a new neutral package; does not import `contracts` or `venues.hyperliquid`; verified by grep in tests |
| Scope creep into agent logic | This PR explicitly excludes any agent behavior change — config + interfaces + types + docs only |
| Canonical types don't fit one venue in Phase 2 | Field mapping table (above) validates coverage against both `StrategySignal` and `Signal`; types are frozen but fields can be added in Phase 2 if needed |
| Decomposition adds latency (3 Redis hops vs in-process) | Acceptable trade-off: enables independent monitoring, scaling, and testing per stage. HL SLA is relaxed vs Poly's 500ms critical path |
| Dual config stacks (`GlobalConfig` + `HLConfig`) cause confusion | Documented interim contract: `trading.venues` in GlobalConfig, HL connection in HLConfig; both must be consistent; merge is future work |
| Risk model divergence (Poly binary vs HL perps) too wide for unified `RiskDecision` | `RiskDecision` is the output type (approved/rejected + max_size), not the input. Each venue's risk adapter does venue-specific calculations internally and produces a common decision |
| Cost model not abstractable (Poly taker 10bps vs HL taker 2.5bps + maker rebate) | Cost model unification explicitly deferred. Each venue adapter handles its own cost model internally |
| Market lifecycle asymmetry (Poly 5min expiry vs HL continuous) | `MarketListSource` returns IDs/symbols appropriate to venue. Poly adapter handles lifecycle filtering; HL adapter returns configured symbols. No lifecycle abstraction imposed |

---

## Definition of Done

- [ ] `trading.venues` is in config schema and defaults to `["polymarket"]`
- [ ] `POLYSCALPER_TRADING_VENUES` env override works (comma-separated)
- [ ] Validation rejects unknown venues, empty list, and deduplicates
- [ ] `src/adapters/` package exists with Protocols and canonical types
- [ ] Adapter package has zero imports from `contracts` or `venues.hyperliquid`
- [ ] DOC-004 updated with config and roadmap reference
- [ ] CLAUDE.md updated with `src/adapters/` paths and imports
- [ ] Unit tests for config, validation, and adapter imports pass
- [ ] All existing tests pass (`make test`); no behavior change
- [ ] DOC-010 #39 annotated: "Phase 1 complete — foundation only; remains open until Phase 5"
- [ ] This PR doc is linked from `Unified-Agents-Roadmap.md`

---

## References

- `Docs/Unified-Agents-Roadmap.md` — target state, config approach, phased roadmap
- `Docs/Trading-Tracks-Reality-Check.md` — current Poly vs HL split
- `Docs/HL-Architecture.md` — HL component pipeline and Redis key schema
- DOC-010 #39 — architectural gap (unified agents) — remains open through Phase 5
- DOC-009 — lesson: new venues must extend same agents via adapters + config
- `src/agents/hl_agent.py` — the monolith to decompose (Phase 2-4)
- `src/config/schema.py` + `src/config/loader.py` — config stack being extended
