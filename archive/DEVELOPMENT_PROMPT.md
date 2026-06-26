# PolyScalper AI — Multi-PR Development Prompt

## Context

This prompt guides the systematic implementation of 4 PRs across Phase 1–4, transforming PolyScalper AI from basic functionality to a fully instrumented, calibrated trading system.

**Total effort:** ~14 days across 4 phases
**Current phase:** Start with PR J
**Git workflow:** Each PR in isolated worktree (`.worktrees/<branch>`)

---

## Phase Roadmap

### Phase 1: Trade Visibility Foundation (Week 1, ~2 days)
**PR J — Trade Visibility: Attribution Endpoint + Frontend Performance Tabs**

Read: `/Docs/dev-plans/PR J — Trade Visibility: Attribution Endpoint + Frontend Performance Tabs`

**Quick summary:**
- Add `GET /api/trade-log/{id}/context` endpoint (hypothesis_ids, narrative_bias, learner_weights)
- Create "Performance by Market" frontend tab (via aggregation from PR I)
- Create "Setup Performance" frontend tab
- Extend TradeDetailModal with decision context section

**Acceptance criteria:**
- AC-J-01 through AC-J-07 (see PR J doc)
- `make test` passes
- Frontend tabs render without console errors

**Dependencies:** PR I (completed ✓)

---

### Phase 2: Agent Observability + Latency (Week 2–3, ~6–7 days)
**Run in parallel:**

#### PR K — Agent Observability: Async Agent API Endpoints (~3 days)
Read: `/Docs/dev-plans/PR K — Agent Observability: Async Agent API Endpoints`

**Quick summary:**
- Expose risk events, narrative signals, learner weight history, executor metrics
- Add learner_weight_history SQLite table + write on weight updates
- Create exit reason pie chart + learner weight history line chart
- API endpoints: `/api/risk/events`, `/api/signal/narrative/{market_id}`, `/api/learner/weights/history`, `/api/executor/metrics`, `/api/strategist/decisions`

**Acceptance criteria:**
- AC-K-01 through AC-K-09 (see PR K doc)
- `make test` passes
- Frontend charts render with real/empty data

**Dependencies:** None (can run in parallel with latency work)

---

#### Latency Observability Implementation (~3–4 days)
Read: `/Docs/dev-plans/2026-02-27-latency-observability.md` (full plan with all tasks)

**Quick summary:**
- Create `LatencyEvent` contract (src/contracts/latency_event.py)
- Implement Redis Stream emission in each agent (track_stage context manager)
- Archive to SQLite latency_events table
- Expose `/api/metrics/latency` endpoints (p50/p95/p99 aggregations)
- Add "Latency" tab to React dashboard with trend chart + SLA color coding

**Acceptance criteria:**
- LatencyEvent contract serializes/deserializes correctly
- Each agent (Data Pipeline, TA, Risk, Executor, Narrative, Meta-Learner) emits LatencyEvents at stage boundaries
- Redis stream capped at 1000 entries
- API endpoints return p50/p95/p99 + SLA breach count
- Dashboard renders latency trends with green (<500ms), yellow (400–500ms), red (>500ms)
- `make test` passes

**Dependencies:** None (parallel with PR K)

**Note:** This is more comprehensive than PR L; choose this unless time-constrained. It creates the `hypothesis_outcomes` table that PR M depends on.

---

### Phase 3: Calibration & Live Weights (Week 4+, ~4 days)
**PR M — Calibration: Live TA Probability + Per-Setup Learner Weights**

Read: `/Docs/dev-plans/PR M — Calibration: Live TA Probability + Per-Setup Learner Weights`

**Quick summary:**
- Live TA probability calibration: bin raw TA probability into buckets; track win rate per bucket; blend (70% raw + 30% calibrated)
- Per-setup learner weights: MetaLearnerAgent maintains separate weight vectors per setup_id
- Lower narrative activation threshold once minimum history exists (from 20 to 10 trades)
- Cost model validation: compare assumed vs. realised slippage; emit calibration warning if deviation > 20%

**Config additions required:**
- `ta_calibration_enabled: true`
- `ta_calibration_window: 200`
- `ta_calibration_buckets: 10`
- `narrative_min_trades_for_activation: 10`
- `per_setup_weights_enabled: true`
- `cost_model_slippage_validation_enabled: true`
- `cost_model_slippage_tolerance_pct: 20.0`

**Acceptance criteria:**
- AC-M-01 through AC-M-09 (see PR M doc)
- Calibration buckets incremented after settled trades
- Per-setup weights written to Redis after learning_update_interval
- Executor uses per-setup weights when available
- Narrative threshold halves after weight > 0 observed once
- Cost model validation emits warnings for slippage deviations
- `make test` passes

**Dependencies:**
- Latency Observability (for hypothesis_outcomes table) OR PR L (if lighter approach chosen)
- PR K (for learner_weight_history table)
- PR H (completed ✓ — rejection rate logging)

---

## Development Workflow (Per PR)

### 1. **Plan Phase**
```bash
# Read the PR specification
# Identify:
# - All acceptance criteria
# - Files to create/modify
# - Test approach (unit + integration)
# - Risks + rollback strategy
```

### 2. **Create Worktree**
```bash
# From main directory (master branch):
git worktree add .worktrees/<pr-branch-name> -b <pr-branch-name>
cd .worktrees/<pr-branch-name>
```

### 3. **Implement Against Acceptance Criteria**
- Write failing tests first (TDD)
- Implement code to pass tests
- No feature bloat; stay focused on AC
- Use shared contracts from `src/contracts/` (never redefine data shapes)
- Follow Redis key schema and import patterns from CLAUDE.md

### 4. **Test & Verify**
```bash
make test
# All tests green before finishing
```

### 5. **Commit & Merge**
```bash
# From worktree: commit all work
git commit -m "$(cat <<'EOF'
<PR title>: <brief description>

<Detailed explanation of changes>

Co-Authored-By: Claude Haiku 4.5 <noreply@anthropic.com>
EOF
)"

# Return to main directory
cd ../..

# Merge (from main directory)
git merge <pr-branch-name> --no-ff

# Cleanup
git worktree remove .worktrees/<pr-branch-name>
git branch -d <pr-branch-name>
```

### 6. **Update Documentation**
- Log session in `Docs/DOC-004-Development_Plan.md` (§5)
- Update `Docs/DOC-009-Lessons_Learned.md` with any insights
- Update `Docs/DOC-010-Snag_List.md` if new issues found

---

## Key Constraints & Conventions

### Redis
- All agent communication via pub/sub events and key-value stores
- Follow key schema from CLAUDE.md
- Never hardcode values; use config from `config/defaults.yaml`

### Contracts
- All data shapes defined in `src/contracts/` (enums, dataclasses, etc.)
- Import as: `from contracts import MyContract`
- Never duplicate contract definitions locally

### Testing
- Run `make test` (NOT raw pytest) — sets correct PYTHONPATH
- Write tests alongside code (TDD)
- Unit tests in `tests/unit/`, integration in `tests/integration/`
- Use conftest fixtures for fake Redis, sample contracts, config

### Imports
```python
from contracts import StrategySignal, MarketState, LatencyEvent  # etc.
from config import load_config, GlobalConfig
from redis_layer import RedisClient, RedisOperations
from agents import BaseAgent
from utils.time import now_timestamp, elapsed_ms
```

### Failure Safety
- Any failure → HALT (no trades)
- Risk checks never bypass
- Circuit breakers always enforced
- LLM calls have 3s timeout with rule-based fallback

### Git Workflow Critical Rule
**Commit all in-progress work on master before creating a new worktree.**
Worktrees start from HEAD; uncommitted changes will be absent.
Use `wip: <description>` commits for incomplete work rather than leaving it uncommitted.

---

## Success Criteria

### For Each PR
- [ ] All acceptance criteria met
- [ ] `make test` passes (100% of new + existing tests)
- [ ] No breaking changes to existing agents
- [ ] Code follows project conventions (imports, naming, error handling)
- [ ] Merged to master via `git merge --no-ff`

### For Phase Completion
- [ ] PR J: Dashboard tabs render, trade context endpoint works
- [ ] PR K: All agent observability endpoints operational
- [ ] Latency Observability: SLA tracking live, distributed event streaming working
- [ ] PR M: Calibration active, per-setup weights in use, cost model validated

---

## Documentation References

Always consult these before implementing:

- **CLAUDE.md** (this repo) — Architecture, conventions, source paths
- **Docs/DOC-000-PRD-Index.md** — Master document index
- **Docs/DOC-004-Development_Plan.md** — Phase gates, implementation log
- **Docs/DOC-009-Lessons_Learned.md** — Prior learnings per spec
- **Docs/DOC-010-Snag_List.md** — Open issues, tech debt
- **Docs/Architecture_Specs/SPEC-000.md** — Critical parameters, Redis schema

---

## Quick Checklist for Session Start

- [ ] Read target PR doc in `/Docs/dev-plans/`
- [ ] Read `CLAUDE.md` + `DOC-004` + `DOC-009` + `DOC-010`
- [ ] Check `Docs/Architecture_Specs/` for relevant specs
- [ ] Create worktree with `git worktree add .worktrees/<branch> -b <branch>`
- [ ] Write failing tests first
- [ ] Implement to AC
- [ ] Run `make test`
- [ ] Commit + merge
- [ ] Update session log in `DOC-004-Development_Plan.md`

---

## Phase Transition Rules

**Before moving to the next phase:**
1. All AC from current PR met ✓
2. `make test` green ✓
3. Code merged to master ✓
4. Session logged in `DOC-004` ✓
5. Lessons learned added to `DOC-009` ✓

**Dependencies verified:**
- PR J → no active dependencies
- PR K → independent
- Latency Observability → independent
- PR M → requires Latency Observability (or PR L) + PR K

---

## Contact & Escalation

If you encounter:
- **Ambiguous AC:** Refer to the PR doc; if still unclear, note as snag in `DOC-010`
- **Test failures:** Check conftest fixtures, PYTHONPATH (use `make test`)
- **Merge conflicts:** Resolve via manual inspection; prefer keeping new work if uncertain
- **Architecture questions:** Consult relevant SPEC-*.md in `Docs/Architecture_Specs/`

---

**Ready to begin with PR J.** Use this prompt to guide each phase systematically.
