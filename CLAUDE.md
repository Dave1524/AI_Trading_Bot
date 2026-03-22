# PolyScalper AI - Claude Code Instructions

## Project Overview

PolyScalper AI is an autonomous multi-agent trading system that scalps binary markets on Polymarket using price action (Wyckoff) analysis and AI-driven decision-making.

**Tech stack:** Python 3.10+, Redis (message bus & state), Docker, OpenRouter (LLM routing), Polymarket CLOB API, Polygon RPC, TA-Lib, pandas, Streamlit (optional UI).

## Architecture

Multi-agent system with Redis-only inter-agent communication (no in-process calls). 7 core agents:

1. **Data Pipeline** (SPEC-001) - Ingests market odds, liquidity, price feeds
2. **Technical Analyst** (SPEC-002) - Wyckoff patterns, price action signals
3. **Risk Manager** (SPEC-003) - Position sizing, loss caps, liquidity checks
4. **Trader/Executor** (SPEC-004) - Signal fusion, CLOB order execution
5. **Narrative Detection** (SPEC-005) - LLM-driven sentiment/narrative analysis (async)
6. **Meta-Learner & Backtester** (SPEC-006) - Learning from outcomes, weight calibration
7. **Monitoring/Dashboard** - Health tracking, metrics

**Critical path** (sync, <500ms): Data Ingestion -> TA -> Risk Manager -> Executor. LLM/Narrative/Meta-Learner are async and never on the critical path.

**Decision cycle:** 5-minute cadence, one decision per cycle.

## Hyperliquid Sprint

A second development track runs in parallel: building a Hyperliquid perpetuals adapter. This track is **independent** of the Polymarket agents — they share only `src/domain/` event types, `src/redis_layer/`, and the `system:data_stale` staleness key.

**Objective:** Real-time L2 and trade data ingestion from Hyperliquid DEX via WebSocket → canonical domain events → Redis streams → trading signals and order execution.

**Intended component pipeline (full system when complete):**
```
Hyperliquid WS feed
  │  (raw JSON messages)
  ▼
WsClient  [src/venues/hyperliquid/ws_client.py — future]
  │  reconnects with exponential backoff; passes raw messages to parser
  ▼
FeedParser  [src/venues/hyperliquid/feed_parser.py — future]
  │  raw payload → domain event (Trade, L2Book, Candle, etc.)
  │  applies SystemClock.align() to normalise exchange timestamps
  ▼
StreamWriter  [src/venues/hyperliquid/stream_writer.py — future]
  │  writes domain events to Redis Streams (hl:stream:{symbol}:{type})
  ▼
Redis Streams  (shared bus — same redis_layer as Polymarket)
  │
  ├─▶ HL TA Agent  [src/agents/hl_ta_agent.py — future]
  │     reads L2Book + Trade streams; emits hl:signal:ta:{symbol}
  │
  ├─▶ HL Risk Agent  [src/agents/hl_risk_agent.py — future]
  │     position sizing, loss caps for perps
  │
  └─▶ HL Executor  [src/agents/hl_executor_agent.py — future]
        signal fusion → order placement via HLOrderClient
          [src/venues/hyperliquid/order_client.py — future]
```

Supporting components (exist or planned):
- `HLInfoClient` — REST snapshots (meta, mid prices, L2 book) used at startup and for slow queries
- `HLMeta` / `AssetConfig` — asset registry bootstrapped from `/info` on startup
- `SystemClock` — EMA exchange-offset; skew gate writes `system:data_stale="1"`
- `HLConfig` / `load_hl_config` — testnet/mainnet endpoint routing

See `Docs/HL-Architecture.md` for full component detail.

**Shared infrastructure (HL uses these; do not modify for HL-only reasons):**
- `src/domain/` — canonical event types (`Trade`, `L2Book`, `Candle`, etc.) + `SystemClock`
- `src/redis_layer/` — Redis client + operations
- `system:data_stale` — clock skew sets `"1"`, staleness guard clears it

**HL-specific source paths:**
- `src/venues/hyperliquid/config.py` — `HLConfig`, `load_hl_config(path) → HLConfig`; `testnet` flag routes endpoints
- `src/venues/hyperliquid/meta.py` — `AssetConfig`, `HLMeta`, `load_meta(api_base) → HLMeta`; call once at startup, not in hot loop
- `src/venues/hyperliquid/info_client.py` — `HLInfoClient(config)`: sync REST snapshot queries (meta, mid prices, L2 book)
- `src/domain/clock.py` — `SystemClock`; EMA exchange-offset tracking, skew detection, staleness gate
- `config/hyperliquid.yaml` — mainnet/testnet endpoints + tracked symbols
- `src/agents/hl_data_pipeline.py` — `HLDataPipelineAgent`: WS ingestion, `hl:stream:*`, `hl:features:*:latest`, staleness, `hl:bar_close:*` pub/sub
- `src/agents/hl_ta_agent.py` — `HLTAAgent`: reads `hl:features:*:latest`, evaluates strategies, publishes `hl:signals:{symbol}` (1s cadence; `updated_ts_ms` change detection)
- `src/agents/hl_risk_agent.py` — `HLRiskAgent`: consumes `hl:signals:*` via `HLSignalSource`, sizing + pre-trade + `HLRiskLimits`, publishes `hl:risk_approved:{symbol}` (1s cadence)
- `src/agents/hl_executor_agent.py` — `HLExecutorAgent`: consumes `hl:risk_approved:*`, `PaperSim` + `HLCircuitBreaker`, writes `hl:trade_log:*`, `hl:executor:positions`, `hl:executor:realized_pnl` (1s cadence)
- `src/venues/hyperliquid/adapters.py` — `HLMarketListSource`, `HLSignalSource`, `HLRiskSource`, `HLExecutionAdapter` (unified `MarketListSource` / `SignalSource` / `RiskSource` / `ExecutionAdapter`)

**HL conventions:**
- Import domain types: `from domain import Trade, L2Book, Side, Timeframe`
- Import clock: `from domain.clock import SystemClock`
- Import venue config: `from venues.hyperliquid.config import HLConfig, load_hl_config`
- All HL exchange timestamps are `int` milliseconds (`exchange_ts: int`)
- **Testnet first** — `HLConfig.testnet=True` until production-ready; never hit mainnet in tests
- HTTP clients: `requests` (sync), 10 s timeout; WS clients: `asyncio` + `websockets` (future PRs)
- WS reconnects: exponential backoff; no spin-loops
- No Polymarket contracts (`src/contracts/`) in HL code; no HL types in Polymarket agents
- Brief naming convention: `hl-pr-NN-short-name.md`

---

## Key Conventions

- **Redis message-driven:** All agent communication via Redis pub/sub events (`cycle:data_ready`, `cycle:ta_ready`, `cycle:risk_ready`)
- **Failure-safe defaults:** Any failure -> HALT (no trades)
- **Cold start weights:** TA=1.0, Narrative=0, Learner=0 until first learning window
- **Configuration:** Use canonical parameter names from SPEC-000 (never hardcode values); multi-venue routing uses `TradingConfig` (`trading.venues`, default `["polymarket"]`, env `POLYSCALPER_TRADING_VENUES`).
- **Paper mode first:** Full pipeline runs without placing real orders; 500+ simulated trades required before live

## Critical Parameters (defaults from SPEC-000)

- `max_position_pct`: 0.3% | `daily_loss_cap_pct`: 3% | `drawdown_circuit_breaker`: 5%
- `min_confidence_threshold`: 0.58
- `min_market_liquidity`: $5k | `max_slippage_pct`: 1%
- `llm_daily_spend_cap_usd`: $1.00
- `learning_update_interval`: 50 trades | `learning_max_weight_delta`: 0.05

## Redis Key Schema

- `market:{id}:odds`, `market:{id}:liquidity` - Market state
- `price:btc:1m` - Price history (sorted sets)
- `signal:ta:{market_id}`, `signal:narrative:{market_id}` - Agent signals
- `risk:portfolio` - Risk approval/veto
- `trade:log:{trade_id}` - Trade execution log
- `learner:weights:current` - Current learning weights
- `system:health:{agent}` - Agent heartbeats (1s)
- `system:data_stale` - Data staleness flag ("0" = fresh, "1" = halt trading)

## Git Workflow

Each plan-based PR is developed in an isolated git worktree under `.worktrees/`:

```
git worktree add .worktrees/<branch-name> -b <branch-name>
# work, commit, then from the main directory:
git merge <branch-name> --no-ff
git worktree remove .worktrees/<branch-name>
git branch -d <branch-name>
```

**Critical rule: commit all in-progress work on master before creating a new worktree.** A worktree starts from HEAD, so any uncommitted changes in the main directory will be absent — causing import errors or test failures in the worktree. Use `wip: <description>` commit messages for incomplete work rather than leaving it uncommitted.

## Contract Quick-Reference (source of truth for enums, constructors, pitfalls)

Before writing code that uses these types, check the actual definitions — do not guess.

### HL Domain (src/domain/types.py)
```python
class Side(str, Enum):   LONG = "LONG"   SHORT = "SHORT"  # NOT BUY/SELL
class Timeframe(str, Enum):   M1 = "M1"   M5 = "M5"   M15 = "M15"
```

### HL Risk (src/risk/hl_limits.py)
```python
HLRiskLimits(config: dict)  # NOT kwargs — pass a dict
# Config keys: daily_loss_cap_pct=0.03, max_position_pct=0.05, max_total_exposure_pct=0.20
# Methods return RiskDecision(approved: bool, reason: str) — never raise
```

### HL Sizing (src/risk/hl_sizing.py)
```python
compute_size(signal, capital_usd, atr, config: dict) → float
# signal must have .price attribute; config keys: risk_pct=0.01, k_atr=2.0, max_position_pct=0.05
```

### HL OMS (src/execution/oms.py)
```python
OrderManagementSystem(paper_sim, risk_limits, kill_switch, circuit_breaker, redis_ops, capital_usd=10_000.0, alert_manager=None)
.submit(signal, l2_snapshot, oracle_px, mid_px, pre_trade_context=None, pre_trade_score=None) → FillResult
```

### Polymarket Contracts (src/contracts/__init__.py)
```python
class MarketState(Enum): RANGE, TRENDING, VOLATILE, UNKNOWN
class OrderIntent(Enum): MAKER_LIMIT, TAKER_MARKET
class TradeOutcome(Enum): WIN, LOSS, SCRATCH, PENDING
class ExitReasonCode(Enum): PROFIT_TARGET, STOP_LOSS, TIME_EXPIRY, INVALIDATION, MANUAL
```

### Common Pitfalls
- `Side.LONG`/`Side.SHORT` — NOT `Side.BUY`/`Side.SELL` (the enum does not have BUY/SELL values)
- `HLRiskLimits(config_dict)` — NOT `HLRiskLimits(daily_loss_cap_pct=0.03, ...)`
- `Candle.trades` is `int` (count), not list; `L2Book.bids/asks` are `list[list[float]]`
- All HL `exchange_ts` are `int` milliseconds, not float seconds
- `compute_size()` returns `0.0` when ATR is None (warmup) — this is expected, not a bug

### Validation
- Run `make lint` for fast syntax/import check (~1s)
- Run `make test-hl` for HL-only tests
- Run `make test` for full unit + integration

## Development Rules

- Always reference the Architecture Specs in `Docs/Architecture_Specs/` (SPEC-000–008) and Strategy Specs in `Docs/Strategy_Specs/` (STRAT-001–005) when implementing features
- Follow the implementation roadmap in `Docs/DOC-005-Roadmap.md` (Phase 1 -> Phase 6)
- Check ADRs in `Docs/ADRs/` for architectural decisions before proposing alternatives
- Check `Docs/DOC-010-Snag_List.md` at session start; add new items discovered during implementation
- Run `make test` (not raw pytest) to ensure correct PYTHONPATH; this runs unit + integration in parallel, excluding slow e2e tests
  - `make test-unit` — fastest, for active development
  - `make test-hl` — HL sprint only (`tests/unit/test_hl_*.py`); fast subset during HL work
  - `make test-slow` — slow e2e (500-trade simulations, docker, heartbeat threads); Polymarket only; run before PR/merge
  - `make test-all` — full suite; CI only
- Never bypass risk management checks or circuit breakers
- All agents must publish heartbeats to `system:health:{agent}`
- LLM calls must have timeouts (3s max) with rule-based fallback
- Data staleness > 30s = halt

### Track boundary rules (hard — never cross these)

- **HL code must not import from `src/contracts/`** — HL uses `src/domain/` event types only; Polymarket contracts are not part of the HL data model
- **Polymarket code must not import from `src/venues/`** — Polymarket agents are unaware of exchange-specific venue adapters
- **Shared packages** (`src/domain/`, `src/redis_layer/`, `src/config/`) may be imported by both tracks, but changes to them must not break the other track's tests
- When in doubt about which track a file belongs to: if it contains `from contracts import` it is Polymarket; if it contains `from venues.hyperliquid` or `from domain import` it is HL

## Documentation Index (DOC-XXX)

- `Docs/DOC-000-PRD-Index.md` - Master document index
- `Docs/DOC-001-PolyScalper_AI_PRD_v2.md` - Full product requirements
- `Docs/DOC-002-PolyScalper_Architecture_PRD.md` - Architecture PRD
- `Docs/Architecture_Specs/` - Architecture specs (SPEC-000 through SPEC-008)
- `Docs/Strategy_Specs/` - Strategy specs (STRAT-001 through STRAT-005)
- `Docs/DOC-003-PolyScalper_Strategy_PRD.md` - Strategy PRD
- `Docs/DOC-004-Development_Plan.md` - Living development plan (contracts, phase gates, implementation log)
- `Docs/DOC-005-Roadmap.md` - Phase order and gates
- `Docs/DOC-006-Testing_Strategy.md` - Testing approach (Polymarket + HL sprint; §8 covers HL-specific patterns)
- `Docs/DOC-007-Integration_Technical_Document.md` - Integration details
- `Docs/DOC-008-Developer_Setup_Guide.md` - Dev environment setup
- `Docs/DOC-009-Lessons_Learned.md` - Per-spec learnings (read at session start; update at session end after tests pass)
- `Docs/DOC-010-Snag_List.md` - Outstanding items, tech debt, deviations (check at session start)
- `Docs/UAT/DOC-011-Phase1-UAT.md`, `DOC-012-Phase1-UAT-Log.md` - Phase 1 UAT runbook and log
- `Docs/HL-Architecture.md` - Hyperliquid sprint component architecture and pipeline
- `Docs/Trading-Tracks-Reality-Check.md` - Polymarket vs Hyperliquid: what runs where, which keys, how to monitor ("which track am I on?")
- `Docs/Unified-Agents-Roadmap.md` - **Target:** one set of agents (TA, Risk, Executor), config to enable Poly and/or HL; roadmap and config approach so we don't build a second system.
- `Docs/PR-Unified-Agents-01-Config-and-Abstractions.md` - **Initial PR:** Phase 1 — config (`trading.venues`) and venue adapter interfaces; no agent behavior change.

## Source Paths

### Polymarket (SPEC-000)

- `src/contracts/` — Shared data contracts (enums, cost_model, liquidity, signal, trade_log, risk_portfolio, hypothesis, narrative_signal, success_metrics)
- `src/config/` — Config schema + loader (YAML + env overrides); includes `TradingConfig` / `trading.venues` (unified agents Phase 1)
- `src/adapters/` — Unified venue adapter `Protocol`s (`MarketListSource`, `SignalSource`, `RiskSource`, `ExecutionAdapter`) and frozen types (`UnifiedSignal`, `UnifiedPosition`, `UnifiedOrder`, `OrderResult`; `adapters.types.RiskDecision` is not `risk.hl_limits.RiskDecision`)
- `src/redis_layer/` — Redis client, operations, pub/sub, key templates (NOTE: named `redis_layer` not `redis` to avoid pip package collision); `stream_utils.exclusive_stream_start` for XRANGE cursor math
- `src/agents/base.py` — BaseAgent abstract class (lifecycle, heartbeat, latency guard, safe state)
- `src/agents/ta_agent.py` — TechnicalAnalystAgent (SPEC-002); `ta_indicators.py`, `ta_contrarian.py`, `ta_signal_builder.py` — TA modules
- `src/agents/risk_agent.py` — RiskManagerAgent (SPEC-003)
- `src/risk/` — Risk modules: position_sizing, loss_limits, exposure, evaluator, trade_log_reader
- `src/utils/` — Time utilities, structured logging
- `src/data_pipeline/` — Polymarket Gamma client, CLOB client (PR F), Binance price feed, PipelineAgent (SPEC-001)
- `src/openrouter/` — OpenRouter API wrapper, task routing, spend tracker (SPEC-007)
- `src/hypotheses/` — Hypothesis evaluator (odds-lag, Wyckoff spring/upthrust, BOS+retest), STRAT-001
- `src/playbook/` — Playbook (STRAT-002): try_playbook_signal, range/volume/candle helpers, setup invalidations
- `src/edge_model/` — Cost model, break-even, EV validation, Monte Carlo gate (STRAT-003)
- `src/narrative/` — Narrative Detection modules: sentiment (LLM), social_search (stub), signal_writer (SPEC-005)
- `src/agents/narrative_agent.py` — NarrativeDetectionAgent (SPEC-005); async 30s timer loop, LLM sentiment via OpenRouter
- `src/liquidity/` — Liquidity checker (eligibility, position cap, impact), slippage tracker (STRAT-004)
- `src/learner/` — Meta-Learner (S-006): weight_updater, monte_carlo_runner, circuit_breaker, data_generator, baseline_backtester
- `src/agents/learner_agent.py` — MetaLearnerAgent (S-006)
- `src/executor/` — Executor (S-004): fusion, consumption_rule, slippage_check, trade_log_writer, clob_adapter (paper + mock)
- `src/agents/executor_agent.py` — ExecutorAgent (S-004)
- `src/metrics/` — Success metrics (ST-005): win_rate, profitability, cost_per_trade, learning_improvement, reliability, daily_trades, pipeline (compute_all_metrics)
- `src/dashboard_api/` — SPEC-008: FastAPI read-only API (health, metrics, trade-log, positions, learner, risk)
- `src/alerting/` — SPEC-008: payload builder, LogAlertSender, WebhookAlertSender (ALERT_WEBHOOK_URL)
- `dashboard/` — React (Vite) frontend; built and served by FastAPI when dist exists
- `tests/conftest.py` — Shared fixtures (fakeredis, sample contracts, config)
- `config/defaults.yaml` — Canonical config defaults from SPEC-000 Appendix

### Hyperliquid Sprint

- `src/domain/__init__.py` — Re-exports all domain types; import as `from domain import Trade, Side`
- `src/domain/events.py` — 7 canonical event dataclasses (`Trade`, `L2Book`, `Candle`, `Funding`, `OI`, `Fill`, `OrderAck`)
- `src/domain/types.py` — Typed primitives (`Symbol`, `Money`, `Bps`, `Side`, `Timeframe`)
- `src/domain/clock.py` — `SystemClock`: EMA offset, `now_ms()`, `align()`, `skew_ok()`
- `src/venues/hyperliquid/config.py` — `HLConfig`, `load_hl_config(path)`
- `src/venues/hyperliquid/meta.py` — `AssetConfig`, `HLMeta`, `load_meta(api_base)`
- `src/venues/hyperliquid/info_client.py` — `HLInfoClient`: REST queries (meta, mid prices, L2 book)
- `config/hyperliquid.yaml` — Mainnet/testnet endpoints + symbols
- `src/dashboard_api/routes/hyperliquid.py` — HL terminal API: bootstrap includes `terminalHints` (e.g. fills on another symbol, stale signal age); `GET /api/hl/fills` merges SQLite `hl_fills` with Redis `hl:trade_log:*` (paper fills visible when API container has no shared DB file)
- `tests/unit/test_hl_*.py` — HL unit tests (naming convention)

## Imports

When importing across packages with `PYTHONPATH=src`, use absolute imports:

**Polymarket:**
```python
from contracts import StrategySignal, MarketState
from config import load_config, GlobalConfig, TradingConfig
from adapters.interfaces import ExecutionAdapter, MarketListSource, SignalSource, RiskSource
from redis_layer import RedisClient, RedisOperations
from agents import BaseAgent
from utils.time import now_timestamp, elapsed_ms
from openrouter import OpenRouterWrapper
```

**Hyperliquid:**
```python
from domain import Trade, L2Book, Candle, Funding, OI, Fill, OrderAck, Side, Timeframe
from domain.clock import SystemClock
from venues.hyperliquid.config import HLConfig, load_hl_config
from venues.hyperliquid.meta import HLMeta, load_meta
from venues.hyperliquid.info_client import HLInfoClient
```

**Unified adapters (neutral — no `contracts` / no `venues.hyperliquid` in this package):**
```python
from adapters import UnifiedSignal, ExecutionAdapter  # or `from adapters.interfaces import …` / `from adapters.types import …`
```

## Session Workflow

### Feature development — single command (preferred)

| Command | Session type | What it does |
|---------|-------------|--------------|
| `/ship <spec-id or description>` | Full pipeline | plan → lint gate → implement → test gate → finish → lint gate |

**Flow:**
```
/ship SPEC-008            →  brief + code + tests + docs, all in one session
```

`/ship` chains plan→implement→finish with automatic quality gates (lint + full test suite) between each phase. It stops immediately on any gate failure, telling you exactly where it stopped and how to resume.

### Feature development — individual commands (when you need just one step)

Always `/clear` between plan and implement.

| Command | Session type | Reads | Writes |
|---------|-------------|-------|--------|
| `/plan-feature <spec-id>` | Planning | interfaces.md + spec + relevant source | `.claude/briefs/current.md` |
| `/implement` | Implementation | brief + listed source files + conftest | code + tests |
| `/review [brief-path]` | Review (read-only) | brief + implementation + tests | nothing (verdict printed) |
| `/finish` | Wrap-up | brief + project docs | interfaces.md, DOC-004, DOC-009, DOC-010 |

**Flow:**
```
/plan-feature SPEC-008   →  brief written
/clear
/implement               →  code + tests + make test passes
/review                  →  (optional) verdict: PASS / NEEDS WORK
/finish                  →  docs updated, brief archived
```

`/review` is optional — use it when another tool (Cursor, Copilot) did the implementation,
or when you want a quality gate before `/finish`. Supports `--strict` for pre-merge reviews.

### Bug fixing (2 commands)

| Command | Session type | Reads | Writes |
|---------|-------------|-------|--------|
| `/diagnose <symptom>` | Investigation (read-only) | source code, Redis, API, browser | `.claude/briefs/fix-<slug>.md` |
| `/fix [brief-path]` | Fix + regression test | diagnosis brief + affected files | code + regression test |

**Flow:**
```
/diagnose "trades not showing on frontend"  →  diagnosis brief written
/clear
/fix                                        →  regression test + fix + e2e verification
/finish                                     →  docs updated
```

### Verification & monitoring

| Command | Session type | Purpose |
|---------|-------------|---------|
| `/e2e [scope]` | Verification | Full end-to-end check: API + Playwright browser + data flow + tests |
| `/monitor [scope]` | Live health | Agent heartbeats, data freshness, trade activity, latency |

**Scopes:** `/e2e full`, `/e2e command`, `/e2e hl-pipeline`, `/e2e api-only` | `/monitor`, `/monitor hl`, `/monitor trades`

**Continuous monitoring:** `/loop 5m /monitor` — runs health check every 5 minutes.

See `.claude/commands/` for full command definitions.
