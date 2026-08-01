# M3 — Deterministic Allocator + Portfolio Risk — Development Plan

**Epic:** North Star — Strategy-Agnostic Substrate + AI Allocator
**Feature (Notion):** [⚖️ M3 — Deterministic allocator + portfolio risk](https://app.notion.com/p/37b8d7681ede816fa55ee7db45296de2)
**Vision:** `Docs/Vision/North-Star-Strategy-Substrate-and-AI-Allocator.md` §4, §6 (floor), §7, M3 row of §9, §12 (FinceptTerminal Risk-Contribution)
**Track:** Hyperliquid (lands on HL; substrate concept is venue-neutral by design)
**Status:** Planned — briefs ready, workflow not yet launched

---

## 1. What M3 is (one paragraph)

A **real portfolio, safely, with no AI yet.** A deterministic, rules-first allocator runs **off the critical path** on a slow loop, reads each symbol's regime plus recent per-strategy expectancy, and publishes an **allocation config** — which strategies are active and the capital weight of each — that the deterministic kernel reads next tick. Portfolio risk becomes **first-class**: total heat, cross-strategy **correlation via family tags**, and a max-concurrent / min-weight floor are enforced before a trade is approved, so two "different" momentum strategies can't silently become one big leveraged bet. This is **AGT-07 done right** and becomes the **permanent fallback floor** beneath the future AI allocator (M4+).

The non-negotiable from the Vision (§4.1): the trade tick stays pure rules; the allocator only ever **publishes config the kernel reads**, never sits inside a trade decision, and can only choose **within** the existing hard risk bounds (failure → HALT, kill switch, circuit breakers all intact).

---

## 2. Story → brief map

| Notion story | Brief | Title | Depends on |
|---|---|---|---|
| *(new — the seam)* | [`m3-0-allocation-contract.md`](m3-0-allocation-contract.md) | Allocation contract: config type, family taxonomy, Redis key, knobs | — |
| [M3.1](https://app.notion.com/p/37b8d7681ede817888fce09f7ee12df9) | [`m3-1-deterministic-allocator-agent.md`](m3-1-deterministic-allocator-agent.md) | Rules-first allocator agent (regime/metrics → active set + weights) | m3-0 |
| [M3.4](https://app.notion.com/p/37b8d7681ede81669985f03ec31d5f96) | [`m3-4-weights-into-sizing.md`](m3-4-weights-into-sizing.md) | Weights → per-trade sizing + active-set gate | m3-0 |
| [M3.2](https://app.notion.com/p/37b8d7681ede813fb7edf449e71cd39f) | [`m3-2-portfolio-risk.md`](m3-2-portfolio-risk.md) | Portfolio risk: family/correlation heat + concurrency floor | m3-0 |
| [M3.3](https://app.notion.com/p/37b8d7681ede81888396e78ee6cd16ab) | [`m3-3-risk-contribution-view.md`](m3-3-risk-contribution-view.md) | Per-strategy risk-contribution view + LIQ DIST gauge | m3-0 |

**Why a 5th brief (`m3-0`):** all four Notion stories share one seam — the `AllocationConfig` shape, the family-tag taxonomy, the `hl:allocator:current_config` Redis key, and the config knobs. Defining it once, first, and merging it to master means the four leaf briefs branch from a base that already has the contract. Without it the fan-out hits the documented failure mode (worktrees branch from a stale base → import errors). See §5.

---

## 3. Dependency DAG (the shape of the work)

```
                    ┌──────────────────────────────┐
                    │  m3-0  Allocation contract    │   (foundation — merge to master)
                    │  AllocationConfig · families  │
                    │  hl:allocator:current_config  │
                    │  config knobs (both dicts)    │
                    └───────────────┬──────────────┘
            ┌───────────────────────┼───────────────────────┐
            ▼                       ▼                         ▼
   ┌────────────────┐   ┌──────────────────────┐   ┌────────────────────┐
   │ m3-1 Allocator │   │ m3-4 → m3-2          │   │ m3-3 Risk-contrib  │
   │ agent (writer) │   │ sizing then risk     │   │ view (reader)      │
   │ NEW files +    │   │ BOTH touch           │   │ dashboard backend  │
   │ run_hl wiring  │   │ hl_risk_agent.py     │   │ + frontend         │
   │                │   │ → one agent, in seq  │   │                    │
   └────────────────┘   └──────────────────────┘   └────────────────────┘
        (parallel)            (sequential pair)          (parallel)
```

- **m3-1** writes the config (new package `src/allocator/` + `src/agents/hl_allocator_agent.py` + `run_hl.py` wiring). Disjoint files.
- **m3-4** and **m3-2** *both* edit `src/agents/hl_risk_agent.py` (the consume + the gate). To avoid a self-conflict in parallel worktrees they run **sequentially in one track** (m3-4 first — it's the direct consumer of m3-0's weights — then m3-2 layers the portfolio-risk gate).
- **m3-3** is the dashboard (separate backend service + route + frontend component). Disjoint files; can run in parallel with everything after m3-0.

Each leaf degrades gracefully if a sibling isn't merged yet (fail-safe to the floor: all strategies active, weight 1.0) — so partial delivery is safe.

---

## 4. Key architecture decisions (locked unless flagged)

1. **Allocator is off the critical path.** New `HLAllocatorAgent` on a slow loop (default 300 s), mirroring `RegimeClassifierAgent` (`src/agents/regime_classifier_agent.py`, 60 s cadence, publish-only). It never sits in the Data→TA→Risk→Executor tick.
2. **Publish, don't re-derive.** Allocator writes one JSON to `hl:allocator:current_config`; the risk agent reads it once per cycle and caches. Mirrors the regime-key pattern the risk agent already uses.
3. **Fail-safe to the floor, not to halt.** A missing / stale / unparseable allocation config means **today's behavior** — every strategy active at weight 1.0. The allocator is *additive*; the hard risk caps (`max_position_pct`, daily loss, heat) always still apply. This is the §6 "deterministic regime→strategy lookup is always the fallback floor."
4. **Regime vocabulary = `TRENDING` / `RANGE` / `VOLATILE`** (+ missing/`unknown` → floor). Verified at the writer: `RegimeClassifierAgent._publish` emits `decision.regime` from `src/strategy/regime_classifier.py` (`REGIME_TRENDING/RANGE/VOLATILE`). The CLAUDE.md `trending_up/trending_down/...` note is **stale** — the allocator keys off the uppercase trio. (Re-verify at implementation; treat any unrecognized string as `unknown` → floor.)
5. **Family tags are config-declared, not strategy-declared.** The §5 contract eventually puts the family tag on the strategy plugin (M1). M1's registry is **built but unmerged** (`.worktrees/m1-strategy-registry`, Dave's gate). To **decouple M3 from M1**, M3 declares the `setup_id → family` map in config (`src/allocator/families.py` + a config override). When M1 merges, the map can move onto the contract without changing the risk math. Default taxonomy: `hl_trend_continuation → momentum`, `hl_breakout → momentum`, `hl_mean_reversion → reversion`.
6. **Knobs live in both config dicts** (project rule): `src/risk/hl_default_risk_config.py::DEFAULT_HL_RISK_CONFIG` **and** `scripts/run_hl.py::_DEFAULT_RISK_CONFIG`. Allocator-loop knobs (interval, enabled) also surface where the new agent is constructed in `run_hl.py`.
7. **Default rollout = allocator OFF (floor-only).** Ship the machinery; the system behaves exactly as today until Dave flips `allocator_enabled: true` and watches it in paper. See §7 open fork — this is the one I want a yes/no on before launch.

---

## 5. How this runs as ONE dynamic workflow

Maps to the "foundation → fan-out → integrate" pipeline. Each agent runs the repo's `/implement` lifecycle (read brief → TDD → `make test-hl` + `make lint`) so the feature is **developed, implemented, and verified per-brief**, with a review + e2e gate at the end.

- **Phase 1 — Foundation (1 agent, barrier).** Implement `m3-0`. Run `make test-hl` + `make lint`. **Merge to master.** Everything downstream branches from here. *Model: Sonnet (mechanical: types, key helper, config).* 
- **Phase 2 — Fan-out (3 agents, parallel, each in its own worktree off post-foundation master).**
  - Track A: `m3-1` allocator agent. *Sonnet → spot-check Opus on the weight/tilt math.*
  - Track B: `m3-4` **then** `m3-2`, **same agent, sequential** (shared file `hl_risk_agent.py`). *Opus (risk-path correctness).* 
  - Track C: `m3-3` dashboard. *Sonnet (mirrors the existing scorecard endpoint + panel).* 
- **Phase 3 — Integrate + verify (1 agent, barrier).** Merge all tracks, run `make test-hl`, frontend tests (`npm run test:ui`), `make lint`, and `/e2e hl-pipeline`. Then `/code-review` over the combined diff. *Opus (synthesis/judgment).* 

**Workflow guardrails (from prior runs — see memory):**
- Worktrees branch from a **stale base** unless Phase 1 merges first → Phase 1 is a hard barrier, not parallel.
- `.claude/worktrees/` pollutes vitest globs and frontend tests are deferred — **Phase 3 must explicitly run and gate the frontend suite**, don't trust an inline pass.
- Messaging the main session **kills** a background workflow with no notice — watch `/workflows`, don't ping mid-run; resume with `Workflow({scriptPath, resumeFromRunId})` (cached prefix replays).
- `args` propagation to inline scripts has bitten us — pass brief paths explicitly in the script, don't rely on `args`.

**Ballpark:** ~6 implementation agents + review/e2e ≈ 1 medium workflow. The exact recommendation (tier mix, % of weekly allowance, wall-clock) is in the chat response — launch only on your OK.

---

## 6. Success criteria (feature-level — verified in Phase 3)

From the Notion feature + Vision §11:

- [ ] **2+ strategies run concurrently with an explicit, risk-bounded capital split** — e.g. in TRENDING, `hl_trend_continuation` + `hl_breakout` both active with published weights that sum sensibly and respect the min-weight floor.
- [ ] **Portfolio heat + correlation limits are enforced** — two same-family (momentum) positions cannot concentrate past `max_family_heat_R`; max-concurrent cap holds; no silent same-bet stacking.
- [ ] **Allocation is fully deterministic + auditable** — same (regime, metrics) inputs → same config; every cycle's decision is logged with its inputs.
- [ ] **Weights actually change trade sizes** — allocator weight × stop-derived size = final size, and never breaches `max_position_pct`.
- [ ] **Risk-contribution view live** — per-strategy weight / vol / risk% / VaR$ / concentration table + a LIQ-DIST stop-proximity gauge in the HL terminal.
- [ ] **Floor safety** — disabling the allocator (or wiping its key) returns the system to today's behavior with no errors.

---

## 7. Open forks for Dave (confirm before launch)

1. **Allocator default state** — ship **OFF / floor-only** (recommended, safety-first; flip one flag in paper to activate) vs **ON** (deterministic rules drive allocation from day one). *One-line change in `m3-0` either way.*
2. **Family taxonomy source** — **config-declared** (recommended; decouples M3 from the unmerged M1 registry) vs **block M3 on merging M1 first** so families ride the strategy contract. *Recommendation: config now, migrate to the contract when you merge M1.*
3. **Workflow vs sequential** — run the 5 briefs as one dynamic workflow (recommended given the clean foundation→fan-out shape) vs implement sequentially yourself with `/implement` per brief.

---

## 8. Out of scope (explicitly NOT M3)

- **No AI / LLM allocator** — that's M4 (advisory) and beyond. M3 is rules-only.
- **No champion/challenger automation** — M5.
- **No strategy-contract/registry formalization** — that's M1 (unmerged); M3 deliberately works against the existing hardcoded strategy list + `setup_id`.
- **No new strategies** — M3 allocates across the existing three (`hl_trend_continuation`, `hl_mean_reversion`, `hl_breakout`).
- **Polymarket** — M3 lands on HL only.
