# Workflow Commands Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Create three slash commands (`/plan-feature`, `/implement`, `/finish`) and a populated interface registry that eliminate repeated codebase reading across sessions.

**Architecture:** Commands live in `.claude/commands/` (project-level, auto-discovered by Claude Code). Briefs live in `.claude/briefs/` (gitignored, session tooling). Interface registry lives in `memory/interfaces.md` (auto-memory, persists across sessions). Each command has a single job and assumes zero context beyond what it explicitly reads.

**Tech Stack:** Claude Code slash commands (markdown files with `$ARGUMENTS` substitution), project auto-memory system.

---

## Task 1: Create directory structure

**Files:**
- Create: `.claude/commands/` directory
- Create: `.claude/briefs/` directory
- Create: `.claude/briefs/archive/` directory
- Modify: `.gitignore` (if present) — add `.claude/briefs/`

**Step 1: Create the directories**

```bash
mkdir -p .claude/commands
mkdir -p .claude/briefs/archive
```

**Step 2: Add briefs to gitignore**

Check if `.gitignore` exists:
```bash
ls .gitignore
```

If it exists, add:
```
.claude/briefs/
```

If it doesn't exist, create it with that line.

**Step 3: Verify**

```bash
ls .claude/
```

Expected output includes: `commands/`, `briefs/`, `settings.local.json`

**Step 4: Commit**

```bash
git add .claude/commands/.gitkeep .claude/briefs/.gitkeep
git add .gitignore
git commit -m "chore: add command and brief directory structure"
```

---

## Task 2: Create `memory/interfaces.md`

**Files:**
- Create: `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md`

**Step 1: Write the interface registry**

This is the file that `/plan-feature` reads instead of opening source files. Paste exactly:

```markdown
# PolyScalper AI — Interface Registry
_Updated by /finish after each PR. Format: signature [PR/date]_

---

## contracts/__init__.py
**Enums:** MarketState, OrderIntent, TradeOutcome, ExitReasonCode, AgentStatus
**Dataclasses (all have .to_redis_hash() / from_redis_hash()):**
  CostModelInput, CostModelOutput
  LiquiditySnapshot, LiquidityConfig, SlippageRecord, LiquidityCheckResult
  StrategySignal, InvalidationRules
  TradeLog
  RiskPortfolioState
  NarrativeSignal  (constants: BIAS_YES, BIAS_NO, BIAS_NEUTRAL, SOURCE_LLM, SOURCE_FALLBACK)
  LearnerWeights  (constants: WEIGHT_TA, WEIGHT_NARRATIVE, WEIGHT_LEARNER)
  Hypothesis, HypothesisResult, HypothesisEvaluatorInput
  LatencyEvent
**Functions:** is_valid_setup_id(setup_id) → bool, should_drop_hypothesis(h) → bool
**Constants:** SETUP_IDS, SETUP_REGISTRY, HYPOTHESIS_ODDS_LAG, HYPOTHESIS_WYCKOFF_SPRING, HYPOTHESIS_WYCKOFF_UPTHRUST, HYPOTHESIS_BOS_RETEST

---

## config/schema.py
GlobalConfig  — top-level config dataclass containing:
  .risk: RiskConfig         (max_position_pct, daily_loss_cap_pct, min_confidence_threshold, drawdown_circuit_breaker)
  .liquidity: LiquidityConfig  (min_liquidity_usd, max_position_pct_of_liquidity, max_slippage_pct)
  .learning: LearningConfig    (learning_window_trades, learning_update_interval, ta_default, narrative_default)
  .system: SystemConfig        (cycle_interval_sec, critical_path_budget_ms, heartbeat_interval_sec)
  .llm: LLMConfig              (llm_daily_spend_cap_usd, llm_timeout_sec, llm_fallback)
  .redis: RedisConfig          (host, port, db, password, socket_timeout)
  .data_pipeline: DataPipelineConfig  (gamma_api_base_url, clob_api_base_url, market_ids)
  .executor: ExecutorConfig    (paper_mode, retry_max, paper_capital_usd)
  .storage: StorageConfig      (sqlite_path, enabled)
  .ta: TAAgentConfig           (rsi_period, ema_fast_period, contrarian_enabled, max_latency_ms)
  .narrative: NarrativeAgentConfig  (loop_interval_sec, max_analysis_latency_ms, signal_ttl_sec, enabled)
  .strategist: StrategistConfig  (enabled, review_interval_min)

load_config(path: str | None) → GlobalConfig  [config/loader.py]

---

## redis_layer/client.py
RedisClient(config: RedisConfig)
  .connect() → None
  .disconnect() → None
  .ping() → bool
  .is_connected() → bool
  .reconnect(base_delay, max_delay) → bool
  @property .client → redis.Redis

---

## redis_layer/operations.py
RedisOperations(client: RedisClient)
  .hash_set(key, mapping: dict[str,str]) → None
  .hash_get(key) → dict[str,str]
  .hash_get_field(key, field) → str | None
  .string_set(key, value, ttl=None) → None
  .string_get(key) → str | None
  .sorted_set_add(key, mapping: dict[str,float]) → None
  .sorted_set_range(key, start, end) → list[tuple[str,float]]
  .sorted_set_trim(key, max_count) → None
  .sorted_set_rev_range_by_rank(key, start, end, withscores) → list
  .list_push(key, value) → None
  .list_range(key, start, end) → list[str]
  .stream_add(key, fields: dict, maxlen) → str
  .stream_range(key, start, end) → list[tuple[str,dict]]
  .stream_len(key) → int
  .keys_scan(pattern, count, page_size) → list[str]
  .delete(key) → None
  .exists(key) → bool
  .set_ttl(key, ttl_sec) → None

---

## redis_layer/keys.py
market_odds(market_id) → str              # market:{id}:odds
market_liquidity(market_id) → str         # market:{id}:liquidity
price_feed(symbol, interval) → str        # price:{symbol}:{interval}
signal_ta(market_id) → str                # signal:ta:{market_id}
signal_narrative(market_id) → str         # signal:narrative:{market_id}
risk_portfolio() → str                    # risk:portfolio
trade_log(trade_id) → str                 # trade:log:{trade_id}
learner_weights_current() → str           # learner:weights:current
learner_weights_history() → str           # learner:weights:history
system_health(agent_name) → str           # system:health:{agent}
system_data_stale() → str                 # system:data_stale
pipeline_active_market_ids() → str        # pipeline:active_market_ids
paper_position(market_id) → str           # paper:position:{market_id}
latency_events_stream() → str             # latency:events:stream

---

## agents/base.py
BaseAgent(name: str, config: GlobalConfig, redis_client: RedisClient)
  .start() → None
  .stop() → None
  .run_cycle() → None  [abstract — override in subclass]
  .get_current_weights() → dict[str, float]
  @property .status → AgentStatus
COLD_START_WEIGHTS = {"ta": 1.0, "narrative": 0.0, "learner": 0.0}
NOTE: all agents must call heartbeat; BaseAgent handles this automatically

---

## agents/ta_agent.py
TechnicalAnalystAgent(config: GlobalConfig, redis_client: RedisClient)
  AGENT_NAME = "ta"
  Reads: price_feed, market_odds, market_liquidity
  Writes: signal_ta(market_id)
  SLA: < 100ms

---

## agents/risk_agent.py
RiskManagerAgent(config: GlobalConfig, redis_client: RedisClient, capital_usd: float | None)
  AGENT_NAME = "risk"
  Reads: signal_ta, trade logs
  Writes: risk_portfolio()
  SLA: < 50ms

---

## agents/executor_agent.py
ExecutorAgent(config: GlobalConfig, redis_client: RedisClient, clob_adapter: ClobAdapter | None, storage_db: DatabaseManager | None)
  AGENT_NAME = "executor"
  Reads: signal_ta, signal_narrative, risk_portfolio, learner_weights_current, market_odds
  Writes: trade:log:{trade_id}, paper:position:{market_id}
  SLA: critical path < 500ms

---

## agents/narrative_agent.py
NarrativeDetectionAgent(config: GlobalConfig, redis_client: RedisClient, openrouter_wrapper, social_search)
  AGENT_NAME = "narrative"
  Writes: signal_narrative(market_id)
  NOTE: async 30s loop — never on critical path

---

## agents/learner_agent.py
MetaLearnerAgent(config: GlobalConfig, redis_client: RedisClient, storage_db: DatabaseManager | None)
  .run_monte_carlo_cycle() → tuple[float, float, bool]
  .run_baseline_backtest_cycle() → dict
  NOTE: async 60s loop — never on critical path

---

## executor/fusion.py
@dataclass FusedSignal(direction: str | None, confidence: float, probability: float)
fuse_signal(ta_signal, narrative_signal, weights: LearnerWeights, min_confidence_threshold=0.58) → FusedSignal

---

## executor/clob_adapter.py
@dataclass PlaceResult(success: bool, order_id: str | None, error_message: str | None)
ClobAdapter [abstract]: .place_order(market_id, direction, size, order_intent) → PlaceResult
PaperClobAdapter(ClobAdapter)  — paper mode, no real orders
MockClobAdapter(ClobAdapter, success, reject_slippage, slippage_pct, max_slippage_pct)

---

## executor/trade_log_writer.py
build_trade_log(market_id, direction, size, outcome, pnl_pct, timestamp_placed, expected_cost_bps, realized_cost_bps, order_intent, filled, timestamp_fill, setup_id, exit_reason_code, gas_usd, llm_usd, market_slug) → TradeLog
write_trade_log_to_redis(redis_ops, trade_id, log: TradeLog) → None
write_trade_log_to_sqlite(db, trade_id, log, btc_price_entry, btc_price_exit, volatility_regime, atr_pct, simulated, hypothesis_ids, narrative_bias, learner_weights_snapshot) → None

---

## risk/evaluator.py
evaluate_risk(*, trade_logs_24h, trade_logs_15min, proposed_size_pct, probability, available_liquidity_usd, capital_usd, open_positions, now_ts, config, max_latency_ms=50.0) → RiskPortfolioState

---

## risk/position_sizing.py
kelly_fraction(probability: float, odds_payout=0.9) → float
cap_position_pct(proposed_size_pct, capital_usd, available_liquidity_usd, max_position_pct_hard_cap=0.005, max_position_pct_of_liquidity=0.01) → tuple[float, str]

---

## playbook/playbook.py
try_playbook_signal(market_id, market_state, hypothesis_results, cost_output, fill_prob, market_odds, daily_trades_today, config, price_series, volume_series, ta_probability, ta_confidence) → StrategySignal | None
PLAYBOOK_SETUP_IDS: frozenset

---

## hypotheses/evaluator.py
evaluate_hypotheses(input_data: HypothesisEvaluatorInput, config: HypothesisConfig | None) → list[HypothesisResult]
evaluate_hypotheses_from_config(input_data: HypothesisEvaluatorInput, config: GlobalConfig) → list[HypothesisResult]

---

## edge_model/
compute_cost(...)  → CostModelOutput       [edge_model/cost.py]
p_break_even(...)  → float                 [edge_model/break_even.py]
ev_ok(...)         → bool                  [edge_model/break_even.py]
monte_carlo_gate_passed(...)  → bool       [edge_model/monte_carlo_gate.py]

---

## learner/weight_updater.py
compute_weight_update(current: LearnerWeights, logs: list[TradeLog], config, last_update_trade_count, regime) → tuple[LearnerWeights | None, int]

---

## metrics/pipeline.py
@dataclass AllMetrics(win_rate, profitability, cost_per_trade, learning_improvement, reliability, daily_trades)
compute_all_metrics(redis_ops, config, period_end_ts, *, learner_health_dict, unrecoverable_errors_count, notional_per_trade_usd) → AllMetrics

---

## storage/database.py
DatabaseManager(db_path: str)
  .initialize() → None
  @property .connection → sqlite3.Connection
  .execute(sql, params) → sqlite3.Cursor
  .commit() → None
  .close() → None

---

## storage/trade_repo.py
insert_trade(db, trade_id, log: TradeLog, btc_price_entry, ..., simulated) → None
get_trades_since(db, since_ts, limit) → list[dict]
get_win_rate(db, since_ts, regime) → float
get_trades_filtered(db, market_id, setup_id, outcome, offset, limit) → tuple[list[dict], int]
get_trade_context(db, trade_id) → dict | None
get_trades_by_market(db) → list[dict]
get_trades_by_setup(db) → list[dict]
get_trades_by_exit_reason(db) → list[dict]
get_performance_by_setup(db, since_ts) → list[dict]

---

## dashboard_api/routes/
GET /health                      → {redis, timestamp, agents}           [routes/health.py]
GET /metrics                     → {timestamp, metrics}                 [routes/metrics.py]
GET /positions                   → {risk_portfolio, status}             [routes/positions.py]
GET /learner                     → {weights, health}                    [routes/learner.py]
GET /signal/current              → live bot state snapshot              [routes/signal.py]
GET /trade-log                   → list[TradeLogEntry]                  [routes/trade_log.py]
GET /trade-log/markets           → list[MarketSummaryRow]               [routes/trade_log.py]
GET /trade-log/setups            → list[SetupSummaryRow]                [routes/trade_log.py]
GET /trade-log/exit-reasons      → list[ExitReasonRow]                  [routes/trade_log.py]
```

**Step 2: Verify the file was written**

```bash
wc -l memory/interfaces.md
```

Expected: ~130+ lines

**Step 3: Commit**

```bash
git add memory/interfaces.md
git commit -m "docs: add interface registry (memory/interfaces.md)"
```

---

## Task 3: Write `/plan-feature` command

**Files:**
- Create: `.claude/commands/plan-feature.md`

**Step 1: Write the command file**

Paste the following exactly — this is the full content of the command:

````markdown
You are executing the /plan-feature workflow for PolyScalper AI.

## Your job

Produce `.claude/briefs/current.md` — a dense, implementation-ready brief that the
/implement command will use. The brief must contain everything needed to implement
the feature without reading additional files.

## Arguments

The user invoked this as: /plan-feature $ARGUMENTS

## Steps

### 1. Read the interface registry

Read `memory/interfaces.md` from the auto-memory directory:
`/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md`

This gives you current public interfaces without opening source files.

### 2. Read the spec (if a spec ID was given)

If $ARGUMENTS contains a spec ID (SPEC-000 through SPEC-008 or STRAT-001 through STRAT-005),
read the corresponding file:
- Architecture specs: `Docs/Architecture_Specs/`
- Strategy specs: `Docs/Strategy_Specs/`

If $ARGUMENTS is a description (not a spec ID), use it as the feature goal and skip this step.

### 3. Read relevant source files

Read ONLY the source files you will need to modify or understand for this feature — guided
by interfaces.md. Do not browse the full codebase. If you are unsure which files are relevant,
read interfaces.md again before opening source files.

### 4. Ask clarifying questions if needed

If acceptance criteria are ambiguous or you must choose between approaches, ask ONE targeted
question. Otherwise skip this step.

### 5. Write `.claude/briefs/current.md`

Write the brief using this exact format:

```
# Brief: [Feature name]
**Spec:** [SPEC-XXX or "N/A"]  **Date:** [today's date]

## Acceptance criteria
[Copy-paste verbatim from spec — do not summarise or paraphrase]

## Files to modify
- src/path/to/file.py — what changes (be specific: add function X, extend class Y)

## Files to create
- src/path/to/new_file.py — what it contains
- tests/unit/test_xxx.py — what it tests

## New interfaces
FunctionName(arg: Type, arg2: Type) → ReturnType
GET /api/endpoint → ResponseType

## Test plan
- unit: tests/unit/test_xxx.py — mock redis, assert fields populated
- integration: tests/integration/test_yyy.py — verify end-to-end flow

## Do not touch
- [list modules out of scope — be explicit]

## Pre-conditions / notes
[Confirmed assumptions about existing state, e.g. "trade:log:* has setup_id field since PR I"]
```

### 6. Print summary

After writing the brief, print:
```
Brief written to .claude/briefs/current.md

Files to touch: [count]
  Modify: [list]
  Create: [list]

New interfaces:
  [list]

Test files:
  [list]

→ Run /clear then /implement
```
````

**Step 2: Verify**

```bash
cat .claude/commands/plan-feature.md
```

Check that `$ARGUMENTS` appears exactly once in the "Arguments" section and once in the spec-reading step.

**Step 3: Commit**

```bash
git add .claude/commands/plan-feature.md
git commit -m "feat: add /plan-feature command"
```

---

## Task 4: Write `/implement` command

**Files:**
- Create: `.claude/commands/implement.md`

**Step 1: Write the command file**

````markdown
You are executing the /implement workflow for PolyScalper AI.

## Your job

Implement the feature described in `.claude/briefs/current.md`. No planning. No spec reading.
Code and tests only.

## Steps

### 1. Read the brief

Read `.claude/briefs/current.md`.

If it does not exist, stop immediately and say:
"No brief found at .claude/briefs/current.md — run /plan-feature first, then /clear, then /implement."

### 2. Read listed source files only

Read ONLY the files listed under "Files to modify" and "Files to create" in the brief.
Also read `tests/conftest.py` for shared fixtures.

Do NOT read spec files. Do NOT read DOC-004, DOC-009, or DOC-010. Do NOT browse any file
not listed in the brief.

### 3. Implement

Follow the brief exactly. Work in this order:

1. Write tests first (TDD) — they should fail before implementation
2. Write the implementation to make tests pass
3. Never bypass risk management checks or circuit breakers
4. All new agents must publish heartbeats via BaseAgent (it handles this automatically)
5. Use absolute imports: `from contracts import ...`, `from redis_layer import ...`
6. Use `make test` — not raw pytest — to verify (sets PYTHONPATH correctly)

### 4. Run tests

```bash
make test
```

All tests must pass before you declare the implementation complete.

Do not update DOC-004, DOC-009, DOC-010, or memory/interfaces.md.
Those are handled by /finish.

### 5. Declare done

When tests pass, say:
"Implementation complete. Tests passing.

→ Review the changes, then run /finish to update docs and the interface registry."
````

**Step 2: Verify**

```bash
cat .claude/commands/implement.md
```

Check that it explicitly forbids reading specs and project docs.

**Step 3: Commit**

```bash
git add .claude/commands/implement.md
git commit -m "feat: add /implement command"
```

---

## Task 5: Write `/finish` command

**Files:**
- Create: `.claude/commands/finish.md`

**Step 1: Write the command file**

````markdown
You are executing the /finish workflow for PolyScalper AI.

## Your job

Wrap up a completed feature: confirm tests pass, update all project docs, refresh the
interface registry, and archive the brief.

## Steps

### 1. Confirm tests pass

Run:
```bash
make test
```

If tests fail, stop immediately and say:
"Tests failing — fix before running /finish. Do not update docs with a broken implementation."

### 2. Update memory/interfaces.md

Read `.claude/briefs/current.md` to find new and changed interfaces.

Add them to `memory/interfaces.md` at:
`/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md`

Find the correct module section and append. Format:
- Functions: `function_name(args) → ReturnType  [YYYY-MM-DD]`
- Endpoints: `GET /api/path → ResponseType  [YYYY-MM-DD]`
- Classes: `ClassName(constructor_args)` with methods indented below

Do not rewrite existing entries. Append only. If a new module has no section yet, add one.

### 3. Update DOC-004

Append a session entry to `Docs/DOC-004-Development_Plan.md` under the implementation log.

Use this format:
```
### [YYYY-MM-DD] — [Feature name]
- Spec: [SPEC-XXX or N/A]
- Files modified: [list]
- Files created: [list]
- New interfaces: [list]
- Tests added: [list]
```

### 4. Update DOC-009

Append to `Docs/DOC-009-Lessons_Learned.md`.

If genuine new learnings were discovered (e.g. a gotcha about fakeredis, an import pattern,
an unexpected constraint), write them as short, specific bullets under the feature name.

If nothing new was learned, write:
```
### [YYYY-MM-DD] — [Feature name]
No new lessons — implementation matched brief.
```

### 5. Check DOC-010

Read `Docs/DOC-010-Snag_List.md`.

If any tech debt, deviations, or known issues were discovered during implementation,
append them. If nothing to add, skip.

### 6. Archive the brief

Move `.claude/briefs/current.md` to `.claude/briefs/archive/YYYY-MM-DD-[feature-name].md`

Replace YYYY-MM-DD with today's date. Use the feature name from the brief title,
lowercased with hyphens (e.g. "latency-observability").

```bash
mv .claude/briefs/current.md .claude/briefs/archive/YYYY-MM-DD-feature-name.md
```

### 7. Print completion checklist

```
/finish complete

✓ Tests passing (make test)
✓ memory/interfaces.md updated
✓ DOC-004 updated
✓ DOC-009 updated
✓ DOC-010 checked
✓ Brief archived → .claude/briefs/archive/[filename]

Ready for next feature. Run /plan-feature <spec-id> to start.
```
````

**Step 2: Verify**

```bash
cat .claude/commands/finish.md
```

Check that it runs `make test` first and that the archive step uses `mv` not `cp`.

**Step 3: Commit**

```bash
git add .claude/commands/finish.md
git commit -m "feat: add /finish command"
```

---

## Task 6: Update CLAUDE.md

**Files:**
- Modify: `CLAUDE.md`

**Step 1: Read the current Session Workflow section**

Read `CLAUDE.md` and find the `## Session Workflow` section (currently steps 1–5 starting with "Each Claude Code implementation session follows these steps").

**Step 2: Replace it**

Replace the entire `## Session Workflow` section with:

```markdown
## Session Workflow

Three commands, three separate sessions. Always `/clear` between plan and implement.

| Command | Session type | Reads | Writes |
|---------|-------------|-------|--------|
| `/plan-feature <spec-id>` | Planning | interfaces.md + spec + relevant source | `.claude/briefs/current.md` |
| `/implement` | Implementation | brief + listed source files + conftest | code + tests |
| `/finish` | Wrap-up | brief + project docs | interfaces.md, DOC-004, DOC-009, DOC-010 |

**Flow:**
```
/plan-feature SPEC-008   →  brief written
/clear
/implement               →  code + tests + make test passes
/finish                  →  docs updated, brief archived
```

See `.claude/commands/` for full command definitions.
```

**Step 3: Run tests to confirm nothing broken**

```bash
make test
```

**Step 4: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: replace Session Workflow steps with slash command table"
```

---

## Task 7: Smoke-test all three commands

No automated test is possible for markdown commands, but do a manual walkthrough to confirm each command file is well-formed.

**Step 1: Check all three commands exist**

```bash
ls -la .claude/commands/
```

Expected:
```
plan-feature.md
implement.md
finish.md
```

**Step 2: Check $ARGUMENTS appears in plan-feature.md**

```bash
grep "ARGUMENTS" .claude/commands/plan-feature.md
```

Expected: 2 matches (once in the Arguments section header, once in the spec-reading step).

**Step 3: Check implement.md explicitly forbids spec reading**

```bash
grep -i "do not read\|not read\|do not browse" .claude/commands/implement.md
```

Expected: at least 1 match.

**Step 4: Check finish.md runs make test first**

```bash
head -30 .claude/commands/finish.md | grep -i "make test\|tests fail"
```

Expected: both appear near the top.

**Step 5: Check interfaces.md has all major modules**

```bash
grep "^##" memory/interfaces.md
```

Expected: 15+ module headings covering agents, contracts, executor, dashboard_api, storage, etc.

**Step 6: Final commit**

```bash
git add .
git commit -m "chore: workflow commands and interface registry complete"
```

---

## Done

After these tasks the workflow is:

```
# Planning session (reads spec + codebase, produces brief)
/plan-feature SPEC-008
→ .claude/briefs/current.md written
→ /clear

# Implementation session (reads brief only, writes code)
/implement
→ code + tests written, make test passes

# Wrap-up (updates all docs, archives brief)
/finish
→ interfaces.md, DOC-004, DOC-009, DOC-010 updated
→ brief archived
```

---

## Permissions

To avoid repeated permission prompts when running the workflow, configure Cursor project permissions:

- **File:** `.cursor/cli.json` (project root). The `.cursor/` directory is gitignored except for `!.cursor/cli.json` so this file can be committed.
- **Content:** See **Permissions (Cursor `.cursor/cli.json`)** in `Docs/plans/2026-03-01-workflow-commands-design.md` for the full allow list (Shell: make, mv, git, ls, grep, head, cat, wc; Read/Write: memory, .claude/briefs, Docs, src, tests, CLAUDE.md, and the auto-memory interfaces path).
- **Gap:** The auto-memory path is machine-specific; on another machine either replicate the path or use only the in-repo `memory/interfaces.md` and drop the absolute-path entries from `cli.json`.
