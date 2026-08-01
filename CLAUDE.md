# PolyScalper AI — Claude Code Instructions

Universal coding principles live in the jbuitenhuis `shared` plugin (auto-injected at SessionStart). This file holds only what's specific to **this** repo.

## Project Overview

Autonomous multi-agent trading system. **Active focus: Hyperliquid.** Polymarket is **PARKED** — revisit only if HL proves a net edge (see the Roadmap under Documentation below).

- **Hyperliquid (ACTIVE)** — perps adapter. Pipeline → TA → Risk → Executor, 1s cadence. See `Docs/HL-Architecture.md`. All new development lives here.
- **Polymarket (PARKED)** — 5-min binary scalping (Wyckoff / price action). 7 agents: Data Pipeline, TA, Risk, Executor, Narrative, Meta-Learner, Monitor. Sync critical path Data→TA→Risk→Executor <500ms. Code stays and tests stay green, but no new work until HL edge is proven.

Shared only: `src/domain/`, `src/redis_layer/`, `src/config/`, `system:data_stale`.

### North Star (the destination — the "why" behind everything)

The horizon everything steers toward is a **"fund-in-a-box"**: a strategy-agnostic execution substrate + a plugin registry of interchangeable strategies + an **AI allocator** (the portfolio manager) deciding which strategies are live and how much capital each gets, under hard risk bounds, with a learning loop that earns the allocator **staged autonomy (manual → advisory → AI-led)**. M0–M3 are shipped and the deterministic allocator is **live** (`src/allocator/`, `hl:allocator:current_config`). Full vision: `Docs/Vision/North-Star-Strategy-Substrate-and-AI-Allocator.md` · [Notion epic](https://app.notion.com/p/37b8d7681ede811ba824ea11bb9088d8). This is the destination, **not** the current build priority — see the keystone below for what gates it.

### The one priority (keystone)

**Does any strategy have net-positive edge after Hyperliquid fees (~12 bps honest round trip)?** Everything is sequenced behind *"can we measure edge?"* — strategies are no longer trusted on thesis + unit tests + noisy live paper alone; they must clear the **backtest harness** (`src/backtest/`, run via `scripts/run_backtest.py`) **net of fees** first. ~88% of the live book's loss is fees, and the live 1m signal (~+1–2 bps gross) cannot clear the floor. The two pushes that follow from this: (1) re-base setups off 1m onto HTF (15m/1h/4h) where the gross move clears cost, and (2) the **RESEARCH-001 meta-labeling factory** to SKIP trades that can't clear the fee floor. Edge validation is the **gate that unlocks the next North Star milestones** (M4 AI-advisory allocator → M5 champion/challenger) — we don't hand the allocator a net-negative book. The Now/Next/Later ordering lives in the Notion Roadmap, not here.

## Track Boundary Rules (HARD — never cross)

- **HL code must NOT import from `src/contracts/`** — HL uses `src/domain/` event types only.
- **Polymarket code must NOT import from `src/venues/`** — Polymarket agents don't know about venue adapters.
- Shared packages may be imported by both tracks, but changes must not break the other track's tests.
- Quick check: `from contracts import …` → Polymarket file; `from venues.hyperliquid …` or `from domain import …` → HL file.

## Research Factory Boundary (HARD — RESEARCH-001, never cross)

The meta-labeling research stack (`Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md`) is **research-only** and isolated from the live bot. These rules come into force as RESEARCH-001 Phase 0 lands `src/research/`:

- **`src/research/` must NEVER be imported by live code** — not `src/agents/`, not `src/executor/`, not `scripts/run_hl.py`. Enforced by an isolation test.
- **Research deps live in `requirements-research.txt`**, never the live `requirements.txt`. Research/backtest artifacts under `data/research/`; the canonical `data/hl_trading.db` is untouched.
- **Shared feature library = parity contract.** The live `OnlineFeatureEngine` and the research feature builder both call the same pure `src/features/*` fns — train-serve skew is the #1 prod risk. Any divergence is a failure, not a tolerance to widen.
- **Promotion gate — the only path out of `bt_*`:** a config reaches the live book ONLY after it clears all three — **DSR-implied Sharpe >1 @95% conf** AND **Profit Factor ≥1.5 (net of 12 bps)** AND **MC trade-shuffle ruin ≤1%** (of breaching the 5% DD circuit breaker). Until then it stays research-only.

## Critical Parameters (never hardcode, read from config)

**Risk / SPEC-000 defaults (Polymarket-origin; shared where applicable):**
`max_position_pct`: 0.3% | `daily_loss_cap_pct`: 3% | `drawdown_circuit_breaker`: 5%
`min_confidence_threshold`: 0.58 | `min_market_liquidity`: $5k | `max_slippage_pct`: 1%
`llm_daily_spend_caps`: $1.00 per feature {narrative, regime_bias, attribution, filter, default} | `learning_update_interval`: 50 trades | `learning_max_weight_delta`: 0.05

**HL edge gate (the new direction's first-class numbers):**
`hl_fee_floor`: ~12 bps honest round trip — the bar every strategy's net edge must clear. **Promotion gate** (RESEARCH-001): DSR-implied Sharpe >1 @95% · Profit Factor ≥1.5 net of 12 bps · MC ruin ≤1%.
`fee_floor_stop_mult`: 5.0 — the **roster-admission** floor, distinct from the 3.0× entry-stop `min_stop_cost_mult`: a strategy may not enter `strategies_enabled` / `allocator_regime_rules` unless its stop floor clears 5.0 × 12 bps = 60 bps (fee-in-R ≤ 0.20). Enforced by `src/strategy/fee_floor.py` + `tests/unit/test_hl_fee_floor_guard.py` (Net-Edge Reset C1, 2026-07-31 — this is the number that retired the 1m book).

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
  - `make test-hl` — the whole unit suite minus `hl_net` (network) tests. It was an `-k "test_hl"` subset until 2026-07-20, when that filter was found to deselect 1695 of 4280 tests — the entire backtest harness, exit engine, HTF work and strategies. Snag #62.
  - `make test-e2e` — the whole `tests/e2e/` tree (~6s serial; docker + canary tests self-skip without infra). **A CI gate since 2026-08-01.** Until then e2e was collected by *no* target — not `test`, not `test-hl`, not `test-slow` (the scenario files carry no `slow` marker) — and had sat red with 6 failures. Snag #70.
  - `make test-slow` — the `slow`-marked subset of e2e only (500-trade sims, docker, heartbeats). Superseded by `test-e2e` for gating.
  - `make test-all` — full suite. **Not what CI runs** — see below.
  - `make lint` — fast syntax/import check (~1s; Python-only, no `node_modules` needed)
  - `make typecheck` — frontend TS type-check (`tsc -b`; Snag #39). Catches `.test.ts` type errors that vitest/esbuild skip, **before** Docker's dashboard-build. Run it for frontend-touching work; needs `node_modules`.
- Backend tests live in `tests/unit/` parallel tree (deviation from plugin's co-located default — intentional, do not migrate).
- Frontend tests are co-located (plugin default) — run via `npm run test:ui` from repo root; type-check with `make typecheck`.
- Fixtures: `fakeredis` for Redis, `tmp_path` for SQLite, stubbed HTTP/WS clients for venues.
- **`tests/conftest.py` is the single owner of tree-wide autouse fixtures** (`_bypass_jwt`, the WS guards). It used to be copied per test tree; when the dashboard routes gained `Depends(jwt_required)`, `tests/unit/` and `tests/integration/` got the copy and `tests/e2e/` did not — five tests asserted `401 == 200` for weeks. Add tree-wide fixtures to the root, never to a sibling copy.

**What CI actually runs** (`.github/workflows/ci.yml`) — four jobs, all four required on `master`:

| Job | Command |
| --- | --- |
| `Lint (ruff)` | `make lint` |
| `Tests (unit + integration)` | `make test` |
| `E2E` | `make test-e2e` |
| `Typecheck (tsc)` | `npm ci && make typecheck` |

## Verification (gate contract)

Deterministic "done = green" gate for this repo. Shared format across my repos
(`~/.claude/verification-contract.md`); the generic `/implement` + `/finish` read it, and this
repo's own `.claude/commands/` already enforce it. Targets are listed under `## Testing` above.

- verify:      `make test-hl`     # default gate for HL work (active track); Polymarket briefs use `make test`
- extra-gates: `make lint`        # fast syntax/import check (~1s). Frontend-touching briefs ALSO run `make typecheck` (tsc -b; Snag #39) — `/finish` auto-runs it when the diff includes *.ts(x)/package.json/tsconfig*.
- extra-gates: `make test-e2e`    # ~6s. A CI job, so a red e2e blocks the merge — catch it locally instead of on the PR.
- harness:     `python scripts/run_backtest.py --strategy <id> --source yahoo|archive`  # STRATEGY/EDGE briefs only — prove net-of-fee edge on the backtest harness, not just live paper (Roadmap cadence). Self-inserts src/ on path; no make wrapper. Code-only briefs skip this.
- pre-merge:   none               # CI is the pre-merge gate — all four jobs must be green on the PR. Was `make test-slow` while e2e ran in no gate at all. Branch protection makes this binding rather than advisory; apply it per `Docs/DOC-011` and confirm with `gh api repos/:owner/:repo/branches/master/protection` returning 200.
- smoke:       none               # live health is manual (`/e2e`, `/monitor`)
- retries:     0                  # trading capital — stop on first red, never auto-retry
- escalate:    stop and report    # failing command + diagnostic tail to Dave; never commit on red

**Verify what the green actually ran.** A passing check is a claim about a specific
environment, not about the code in the abstract — confirm the environment before trusting it.
Two ways this repo has been burned:

- **PR base branch.** A PR opened against a *feature* branch runs that branch's checks, not
  master's gate. PR #53 (P0 net-R promotion trust) merged into an already-merged feature
  branch: Vercel-only CI, CodeRabbit skipped with "reviews are disabled for this base branch",
  the PR board empty — every surface said shipped while `origin/master` did not have the code.
  Before trusting a merge, check `git log origin/master` for the commit, not the PR's status.
- **Dirty working tree.** Run the gate with `git status --porcelain` EMPTY before believing it.
  A test whose outcome depends on VCS or ambient state (here: one shelling out to real
  `git status` via `code_revision()`) passes while uncommitted changes exist, fails on a clean
  checkout, and — worst — flips green under *every* source mutation, because mutating dirties
  the tree. That silently inflates a mutation-testing pass by one test in exactly the moment
  you are trusting mutation results most. Pin such values via env override (`HL_CODE_REVISION`),
  never via real repo state.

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

## Branch / PR / Worktree Workflow

**Single source of truth: `Docs/DOC-011-Branch-PR-Worktree-Workflow.md`** (shared with
Codex via `AGENTS.md`). The git mechanics live in `scripts/` — never re-implement them
inline. Each brief declares an `**Isolation:**` tier and `/implement` obeys it:

- **`branch`** *(default)* — `scripts/start_brief.sh <slug>` → feature branch in the main tree → PR.
- **`worktree`** — concurrent agent on this path / master must stay runnable:
  `scripts/new_worktree.sh <slug>` (handles the four gotchas: `.worktrees/` location,
  `.venv` symlink, brief copy, empty-`hl_trading.db` caveat).

**`master` is protected — never `git push origin master`.** PR required, four green CI checks
(`Lint (ruff)`, `Tests (unit + integration)`, `E2E`, `Typecheck (tsc)`), `enforce_admins` on, so a
direct push is rejected for everyone including the owner. The third `inline` tier (commit direct to
master) was **retired 2026-08-01** — `--inline` exits 5. A one-line fix is a one-line PR.

Flow: `/plan-feature` → `/implement` (branches) → `/finish` (pushes branch + opens PR,
**stops**) → review + merge PR → `/deploy` (post-merge VPS deploy). `/finish` never
deploys; live trading code never ships straight from a branch. `start_brief.sh` is
collision-safe — on a non-zero exit, stop and surface it.

**Commit all WIP on master before creating a worktree** (a worktree starts from HEAD).
HL brief naming: `hl-pr-NN-short-name.md`.

## Session Workflow (commands defined in `.claude/commands/`)

- `/ship <spec-id>` — full pipeline: plan → lint → implement → test → finish
- `/plan-feature <spec-id>` → `/clear` → `/implement` → `/review` (optional) → `/finish` — step-by-step
- `/diagnose <symptom>` → `/clear` → `/fix` → `/finish` — bug workflow
- `/e2e [full|command|hl-pipeline|api-only]` — end-to-end verification
- `/monitor [hl|trades]` — live health; `/loop 5m /monitor` for continuous

## Documentation (start here, then drill in)

**Priority / "what's next" lives in Notion, not the repo.** The [AI Trading Bot — Roadmap (Now/Next/Later/Parked)](https://app.notion.com/p/3878d7681ede81b7aa79dec7bc34765b) is the single ranked view *above* the epics, re-ranked weekly (`/weekly-review`). `.claude/briefs/` = per-task detail. **Stop using docs/memory as a tracker.**

- `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` — **the ratified current direction** (meta-labeling factory, parity contract, promotion gate, phase roadmap)
- `src/backtest/` + `scripts/run_backtest.py` — the edge-validation harness (the keystone tool)
- `Docs/DOC-000-PRD-Index.md` — master index of all docs
- `Docs/Architecture_Specs/SPEC-000…008` — architecture (source of truth for WHAT)
- `Docs/Strategy_Specs/STRAT-001…005` — strategy specs
- `Docs/DOC-004-Development_Plan.md` — living dev plan (contracts, phase gates, log)
- `Docs/DOC-009-Lessons_Learned.md` — read at session start; update at session end after tests pass
- `Docs/DOC-010-Snag_List.md` — read at session start; add new items as discovered
- `Docs/HL-Architecture.md` — HL pipeline detail
- `Docs/Trading-Tracks-Reality-Check.md` — which keys / which track ("which track am I on?")
- `Docs/Unified-Agents-Roadmap.md` — target unified architecture
