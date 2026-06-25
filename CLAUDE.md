# PolyScalper AI — Claude Code Instructions

Universal coding principles live in the jbuitenhuis `shared` plugin (auto-injected at SessionStart). This file holds only what's specific to **this** repo.

## Project Overview

Autonomous multi-agent trading system. Two tracks:

- **Polymarket** — 5-min binary scalping (Wyckoff / price action). 7 agents: Data Pipeline, TA, Risk, Executor, Narrative, Meta-Learner, Monitor. Sync critical path Data→TA→Risk→Executor <500ms.
- **Hyperliquid** — perps adapter. Pipeline → TA → Risk → Executor, 1s cadence. See `Docs/HL-Architecture.md`.

Shared only: `src/domain/`, `src/redis_layer/`, `src/config/`, `system:data_stale`.

## Track Boundary Rules (HARD — never cross)

- **HL code must NOT import from `src/contracts/`** — HL uses `src/domain/` event types only.
- **Polymarket code must NOT import from `src/venues/`** — Polymarket agents don't know about venue adapters.
- Shared packages may be imported by both tracks, but changes must not break the other track's tests.
- Quick check: `from contracts import …` → Polymarket file; `from venues.hyperliquid …` or `from domain import …` → HL file.

## Critical Parameters (SPEC-000 defaults — never hardcode, read from config)

`max_position_pct`: 0.3% | `daily_loss_cap_pct`: 3% | `drawdown_circuit_breaker`: 5%
`min_confidence_threshold`: 0.58 | `min_market_liquidity`: $5k | `max_slippage_pct`: 1%
`llm_daily_spend_caps`: $1.00 per feature {narrative, regime_bias, attribution, filter, default} | `learning_update_interval`: 50 trades | `learning_max_weight_delta`: 0.05

## Redis Key Schema

Source of truth: `KEY_REGISTRY` in `src/redis_layer/keys.py`. Every pattern below comes from a helper there — never build keys manually.

**Polymarket:**
- `pipeline:active_market_ids` — pipeline-published market ID list (JSON array)
- `market:{id}:odds` — market odds (hash)
- `market:{id}:liquidity` — market liquidity (string)
- `market:{id}:resolution` — resolution result for a market
- `price:{symbol}:{interval}` (e.g. `price:btc:1m`) — price history (sorted set)
- `signal:ta:{market_id}` — TA agent signal (hash)
- `signal:narrative:{market_id}` — narrative agent signal (hash)
- `risk:portfolio` — risk approval/veto state (hash)
- `risk:events` — sorted set of risk veto events (last 500, score=ts)
- `trade:log:{trade_id}` — trade execution log (hash)
- `trade:pending:{market_id}` — lightweight pending position snapshot for dashboard visibility (hash)
- `executor:last_trade:{market_id}` — TTL marker that market was traded this cycle
- `executor:metrics` — fill/reject/slippage counters (hash)
- `executor:decisions` — stream of executor trade decisions (taken/skipped + reasons)
- `paper:position:{market_id}` — open paper trade pending settlement (hash, TTL = time_horizon_sec × 2)
- `ta:calibration:{market_id}` — per-bucket wins/totals for probability calibration (hash)
- `learner:weights:current` — current learner weights (hash; aggregate mirror of the active regime — all consumers read this)
- `learner:weights:current:{regime}` — per-regime active learner weights (hash, `LearnerWeights` shape; regime ∈ trending_up/trending_down/ranging/volatile/unknown)
- `learner:weights:default` — cold-start default learner weights, seeded into each regime key (hash)
- `learner:weights:history` — historical learner weights (list)
- `learner:weights:per_setup:{setup_id}` — per-setup learner weight vector (hash)
- `learner:baseline` — learner baseline metrics (hash)
- `learner:health` — learner health status (hash)
- `system:regime:current` — current market regime (JSON: regime, volatility_bucket, confidence, atr_pct, timestamp)
- `strategist:overrides` — strategist parameter overrides (JSON hash)
- `pipeline:lifecycle` — market lifecycle state (JSON: state, market_id, next_market_id, resolution_time)
- `latency:events` — Redis Stream of agent latency events (rolling 1000-entry window)
- `metrics:latency:cycle` — sorted set of cycle latency samples (cap 1000)
- `metrics:latency:settlement` — sorted set of settlement latency samples (cap 1000)
- `system:metrics:llm_cost_per_decision` — per-decision LLM cost snapshot for the dashboard (hash; writer arrives in Story 233b)

**Hyperliquid:**
- `hl:stream:{symbol}:{event_type}` — Redis Stream for HL domain events
- `hl:dedupe:{stream}:{symbol}` — Redis SET for trade deduplication (TTL 3600s)
- `hl:features:{symbol}:latest` — latest feature snapshot for a symbol (JSON)
- `hl:bar_close:{symbol}` — pub/sub channel for M1 bar close notifications
- `hl:signals:{symbol}` — Redis Stream of trading signals (strategy layer → risk)
- `hl:regime:current:{symbol}` — current market regime per symbol (JSON: regime/adx/atr_pct/atr_percentile/confidence/symbol/ts_ms); written by RegimeClassifierAgent (publish-only, no readers on first ship)
- `hl:risk_approved:{symbol}` — Redis Stream of risk-approved signals (HLRiskAgent → HLExecutorAgent)
- `hl:risk:feedback:{symbol}` — one-way A2A feedback Risk → TA (hash `{reason, confidence, ts_ms}`, TTL 300s; HLRiskAgent writes on every reject, HLTAAgent reads at cycle start)
- `hl:executor:positions` — JSON dict of open positions per symbol
- `hl:executor:realized_pnl` — daily realized PnL in USD
- `hl:manual_intent:{symbol}` — Redis Stream of operator manual intents (UI → executor; close/partial_close/stop_breakeven/adjust_stop/adjust_target). Executor is the SINGLE consumer; validates inline via HLRiskLimits (risk-reducing only while halted)
- `hl:manual_intent_ack:{symbol}` — hash: latest intent ack (intent_id, action, status applied|rejected, reason, ts_ms; last-wins, UI ToastAck polls it)
- `hl:trade_log:{trade_id}` — HL paper trade execution record (hash; mirrors Polymarket trade:log fields)
- `hl:kill_switch` — "1" = halt trading, "0" = inactive
- `hl:kill_switch:reason` — human-readable reason for kill switch activation
- `hl:circuit_breaker:state` — circuit breaker state (consecutive_rejects, slippage_history, ws_disconnect_times, tripped_at, trip_reason)
- `hl:engine:lock` — singleton engine lock (JSON hostname/pid/started_at/token; TTL 30s + heartbeat refresh). A second engine instance refuses to start; `--steal-lock` recovers from a crashed holder
- `hl:latency:{stage}` — sorted set of per-stage latency samples (score=latency_ms, cap 1000)
- `hl:monitoring:metrics` — HL monitoring counters (fills_total, rejects_total, signals_total, etc.)
- `hl:allocator:current_config` — JSON string: current portfolio allocation snapshot; writer = HLAllocatorAgent (~300s slow loop, m3-1), readers = HLRiskAgent (cached, fail-safe to floor) + dashboard. Shape: `AllocationConfig.to_json()` from `src/allocator/`. Helper: `hl_allocator_config()` in `src/redis_layer/keys.py`.

**Shared:**
- `system:health:{agent}` — heartbeats (1s; all agents publish)
- `system:data_stale` — "0" fresh / "1" halt (data staleness >30s sets "1")

## Imports (PYTHONPATH=src — set by Makefile)

```python
# Polymarket
from contracts import StrategySignal, MarketState
from config import load_config, GlobalConfig, TradingConfig
from redis_layer import RedisClient, RedisOperations
from agents import BaseAgent

# Hyperliquid
from domain import Trade, L2Book, Candle, Side, Timeframe
from domain.clock import SystemClock
from venues.hyperliquid.config import HLConfig, load_hl_config

# Unified adapters (neutral — no `contracts`, no `venues.hyperliquid`)
from adapters import UnifiedSignal, ExecutionAdapter
from adapters.interfaces import MarketListSource, SignalSource, RiskSource
```

`redis_layer/` is named that (not `redis/`) to avoid pip package collision.

## Contract Pitfalls (read the source before writing code against these)

- **`Side.LONG` / `Side.SHORT`** — NOT `Side.BUY` / `Side.SELL`. The enum has no BUY/SELL values. (`src/domain/types.py`)
- **`HLRiskLimits(config: dict)`** — pass a dict, NOT kwargs. Methods return `RiskDecision(approved, reason)`, never raise. (`src/risk/hl_limits.py`)
- **`compute_size()` returns `0.0` during ATR warmup** — expected, not a bug. (`src/risk/hl_sizing.py`)
- **`Candle.trades` is `int`** (count), not a list; `L2Book.bids/asks` are `list[list[float]]`. (`src/domain/events.py`)
- All HL `exchange_ts` are `int` milliseconds, never float seconds.
- `adapters.types.RiskDecision` ≠ `risk.hl_limits.RiskDecision` — two distinct types.

## Testing

- **Always `make test` / `make test-hl` / `make test-unit`** — never raw `pytest` (Makefile sets PYTHONPATH=src).
  - `make test-unit` — fastest, active development
  - `make test-hl` — HL-only subset
  - `make test-slow` — Polymarket e2e (500-trade sims, docker, heartbeats); run before merge
  - `make test-all` — full suite (CI)
  - `make lint` — fast syntax/import check (~1s)
- Backend tests live in `tests/unit/` parallel tree (deviation from plugin's co-located default — intentional, do not migrate).
- Frontend tests are co-located (plugin default) — run via `npm run test:ui` from repo root.
- Fixtures: `fakeredis` for Redis, `tmp_path` for SQLite, stubbed HTTP/WS clients for venues.

## Verification (gate contract)

Deterministic "done = green" gate for this repo. Shared format across my repos
(`~/.claude/verification-contract.md`); the generic `/implement` + `/finish` read it, and this
repo's own `.claude/commands/` already enforce it. Targets are listed under `## Testing` above.

- verify:      `make test`        # default gate (unit + integration); HL briefs use `make test-hl`
- extra-gates: `make lint`        # fast syntax/import check (~1s)
- pre-merge:   `make test-slow`   # Polymarket e2e — before merge, not every loop
- smoke:       none               # live health is manual (`/e2e`, `/monitor`)
- retries:     0                  # trading capital — stop on first red, never auto-retry
- escalate:    stop and report    # failing command + diagnostic tail to Dave; never commit on red

## Hyperliquid Stack Operator Notes

- `python scripts/run_hl.py` (no flags) is the decomposed HL stack: `HLDataPipelineAgent` + `HLTAAgent` + `HLRiskAgent` + `HLExecutorAgent` as daemon threads. There is no other mode; the legacy monolith was retired (Audit #14).
- **Before starting, check `pgrep -f run_hl.py` AND `docker ps` for `hl_engine`** — pgrep alone is insufficient: the compose `hl_engine` service runs the same engine against the same Redis, and on 2026-06-12 the pair double-executed every signal (twin trades <1s apart) while clobbering each other's `hl:executor:positions` publishes. Startup now takes `hl:engine:lock` (TTL 30s + heartbeat) and a second instance exits with the holder's hostname/pid; `--steal-lock` is the escape hatch for a crashed holder — never use it against a live engine. Use `.venv/bin/python` (bare `python3` is the Homebrew interpreter without project deps). Startup clock-skew warnings are the candle backfill replaying historical timestamps — transient, self-clearing.
- `python scripts/run_hl.py --pipeline-only` runs only `HLDataPipelineAgent` — keeps `hl:features:*:latest` fresh without trading; useful for a quiet terminal between sessions.
- `scripts/reset_hl_trading_halt.py` clears `hl:kill_switch` + `hl:circuit_breaker:state`; `start.sh --stop` runs it automatically so the next start does not see a latched halt.
- `scripts/clean_hl_paper_state.py` wipes paper Redis state + `hl_fills` rows (dry-run default; `--yes` to mutate, `--redis-only` / `--sqlite-only` to scope).

## Operational Rules (project-specific safety)

- Never bypass risk checks or circuit breakers.
- LLM calls: 3s timeout + rule-based fallback. Spend cap enforced.
- Data staleness >30s → halt trading.
- Failure-safe default: any failure → HALT (no trades).
- Paper mode first: 500+ simulated trades before live.
- Cold start weights: TA=1.0, Narrative=0, Learner=0 until first learning window.

## Git Worktree Workflow

Plan-based PRs in `.worktrees/<branch>`:

```
git worktree add .worktrees/<branch> -b <branch>
# work, commit, then from main directory:
git merge <branch> --no-ff
git worktree remove .worktrees/<branch>
git branch -d <branch>
```

**Commit all WIP on master before creating a worktree.** A worktree starts from HEAD; uncommitted changes won't be present and the worktree will fail with import errors / missing tests. Use `wip: <desc>` commits rather than leaving work uncommitted.

HL brief naming: `hl-pr-NN-short-name.md`.

## Session Workflow (commands defined in `.claude/commands/`)

- `/ship <spec-id>` — full pipeline: plan → lint → implement → test → finish
- `/plan-feature <spec-id>` → `/clear` → `/implement` → `/review` (optional) → `/finish` — step-by-step
- `/diagnose <symptom>` → `/clear` → `/fix` → `/finish` — bug workflow
- `/e2e [full|command|hl-pipeline|api-only]` — end-to-end verification
- `/monitor [hl|trades]` — live health; `/loop 5m /monitor` for continuous

## Documentation (start here, then drill in)

- `Docs/DOC-000-PRD-Index.md` — master index of all docs
- `Docs/Architecture_Specs/SPEC-000…008` — architecture (source of truth for WHAT)
- `Docs/Strategy_Specs/STRAT-001…005` — strategy specs
- `Docs/DOC-004-Development_Plan.md` — living dev plan (contracts, phase gates, log)
- `Docs/DOC-009-Lessons_Learned.md` — read at session start; update at session end after tests pass
- `Docs/DOC-010-Snag_List.md` — read at session start; add new items as discovered
- `Docs/HL-Architecture.md` — HL pipeline detail
- `Docs/Trading-Tracks-Reality-Check.md` — which keys / which track ("which track am I on?")
- `Docs/Unified-Agents-Roadmap.md` — target unified architecture
