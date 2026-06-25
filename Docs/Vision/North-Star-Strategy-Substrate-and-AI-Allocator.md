# North Star — The Strategy-Agnostic Trading Substrate + AI Allocator

**Status:** Vision / North Star. The horizon we steer toward, not a build plan. Features break off this; this doc does not go stale with any single PR.
**Owner:** Dave Hamelink
**Relationship to existing docs:**
- [Unified-Agents-Roadmap](../Unified-Agents-Roadmap.md) — the *venue*-agnostic substrate (this doc adds the *strategy*-agnostic axis on top).
- Notion **[Epic] Agentic Architecture Enhancement — Gulli Patterns** — the agentic upgrades; this North Star is the connective vision above it. **AGT-07 HLOrchestratorAgent evolves from a regime lookup table into the AI Allocator described here.**
- [DoopieCash-Method](../Reference/DoopieCash-Method.md) — the first fully-specified strategy plugins (and the first instance of the "management profile" part of the strategy contract).
- Notion **[Epic] Strategy-Agnostic Substrate + AI Allocator (North Star)** — this doc's **feature planning**: milestones M0–M6 broken out as Features. https://app.notion.com/p/37b8d7681ede811ba824ea11bb9088d8
- **FinceptTerminal** (reference implementation) — prior art mined for adoptable patterns (§12). Its `alpha_arena` is the reference design for M5 + the autonomy gate.
- **[RESEARCH-001 — Meta-Labeling Research Factory](../Research_Specs/RESEARCH-001-meta-labeling-research-factory.md)** — a **parallel, gated research track** (NOT an M-milestone) that fixes the signal-quality / edge-vs-cost floor *beneath* the allocator. Its promotion gate (DSR-implied Sharpe>1 @95% / Profit Factor≥1.3 / Monte-Carlo ruin≤1%) is the concrete out-of-sample threshold M5's champion/challenger inherits; its meta-labeler raises the signal quality M4 allocates over. Stays in `variant=bt_*` (research-only) until it clears that gate.
- **Harmonized sprint backlog (Notion)** — the single EPIC→FEATURE→STORY plan + a tagged Issues/Tech-Debt lane lives in the Notion **Task Inbox** (`Project = AI Trading Bot`), sequenced as sprints **DEV-A…DEV-F** (Foundation → Meta-Labelling → Position Sizing → Robustness → Shadow Live → Completion) with `Execution Gate` / `Track` / `Blocked By` properties. This doc is the *vision*; that backlog is the *execution order*.

---

## 1. The vision in one paragraph

A **fund-in-a-box**: a deterministic execution **substrate** that doesn't know or care *which* strategy produced a trade; a growing **registry** of strategies as interchangeable plugins (price-action setups, order-book/whale microstructure, news/Bayesian, anything); and an **AI allocator** — the portfolio manager — that continuously decides *which strategies are live and how much capital each gets*, in the current market context, within hard risk bounds. A **learning loop** measures every strategy the same way and lets the allocator earn autonomy: **manual today, advisory next, AI-led once the evidence proves it.** You supervise at the portfolio level instead of picking trades.

---

## 2. Why — the problem with today

- The pipeline **conflates "how to execute a decision" with "what to decide."** Strategy logic is baked into the agents; adding a strategy is code surgery, not registration.
- Strategy selection is **static** — manual config, or at best a 3-row regime lookup (`TRENDING→trend`, `RANGE→meanrev`, `VOLATILE→breakout`). It can't answer the only question that matters: *"which strategy has edge **right now**, and how much capital should it get?"*
- There is **no uniform way to add, compare, retire, or allocate across** strategies — so the system can't become a portfolio, only a single bet at a time.
- The richest judgement in trading — reading many weak signals at once and deciding what's *in season* — is exactly what an AI reasoning layer is good at, and exactly what we don't yet exploit.

---

## 3. The North Star architecture

```
            ┌──────────────────────────────────────────────────────────┐
   slow     │  AI ALLOCATOR  (portfolio manager, OFF the critical path) │
  loop      │  context → {active strategies, capital weights, overrides}│
 (s–min)    └───────────────┬───────────────────────▲──────────────────┘
                            │ allocation config      │ attribution + scores
                            ▼                         │
            ┌───────────────────────────┐   ┌─────────┴──────────────────┐
            │   STRATEGY REGISTRY        │   │   LEARNING LOOP            │
            │   plugins behind ONE       │   │   per-strategy 4-pillar    │
            │   contract (setup_id…)     │   │   scorecard + champion/    │
            └───────────────┬───────────┘   │   challenger promotion     │
                            │ signals        └────────────────────────────┘
   fast      ┌──────────────▼───────────────────────────────────────────┐
   loop      │  DETERMINISTIC SUBSTRATE                                  │
 (≤1s)       │  Data → TA → Risk → Executor → Exit engine  (venue-agnostic)│
             └──────────────────────────────────────────────────────────┘
```

| Layer | Responsibility | Status today |
|---|---|---|
| **Substrate** | The strategy-agnostic kernel: ingest, evaluate signals, size, execute, manage exits. Fast, deterministic, auditable, failure-safe. | Exists (HL + PM); venue-unification pending per Unified-Agents-Roadmap |
| **Strategy registry** | Plugins implementing one contract. Adding a strategy = registering a plugin. | `BaseStrategy`/`Signal` *is* this seam; 3 HL + 5 PM plugins exist |
| **AI allocator** | Decide which strategies are live, capital weight each, parameter overrides, when to retire — from live context. Off the critical path. | AGT-07 stub (lookup); upgrades to a reasoning allocator |
| **Learning loop** | Measure every strategy identically; promote what works, retire what doesn't; the evidence that lets autonomy advance. | Per-setup expectancy data exists; not yet wired to act on HL |

---

## 4. Principles (the non-negotiables)

1. **Deterministic kernel; AI off the critical path.** The trade tick (Data→TA→Risk→Executor, ≤1s HL / <500ms PM) stays pure rules — for speed, auditability, and failure-safety. The AI allocator runs on a slow loop (seconds–minutes), *publishes config the kernel reads*, never sits inside a trade decision. (3s timeout + rule fallback; spend-capped.)
2. **Strategy = plugin behind a uniform contract.** Every strategy — TA pattern, order-book microstructure, news model — speaks the same input/output language. The substrate and allocator treat them identically.
3. **Portfolio, not single-strategy.** Multiple strategies run concurrently; the allocator splits capital toward edge. This makes **portfolio-level risk first-class** — correlation between strategies, total heat, and capital fragmentation are explicit constraints, not afterthoughts.
4. **Staged autonomy, gated by evidence.** Allocation authority advances **manual → AI-advisory → AI-led**, and each step is *earned* by the learning loop demonstrating out-of-sample benefit. A deterministic fallback allocator (the regime lookup) is always present as the floor and the safety net.
5. **One scorecard for all.** Every strategy is judged by the same four pillars — *risk per trade, win rate, risk/reward, sample size* (the DoopieCash evaluation frame). Attribution is mandatory, not optional; a strategy that can't be measured can't be allocated to.
6. **Venue-agnostic.** Composes with the Unified-Agents-Roadmap: a strategy plugin is venue-neutral; venue is a config-selected adapter at the edge.
7. **Inherit today's safety defaults.** Failure → HALT, circuit breakers, data-staleness halt, kill switch, spend caps — the substrate keeps all of them. The allocator can only ever choose *within* these hard bounds.

---

## 5. The strategy contract (the seam that makes everything uniform)

A strategy plugin is anything that can satisfy this shape. (Conceptual — the implementation already starts from `BaseStrategy`/`Signal`.)

- **Consumes:** a market-context view — features, order book, regime, liquidity, news, position state. (It reads what it needs; it does not reach into other strategies.)
- **Produces a trade intent:** `side, size hint, confidence, stop, targets, management profile (TPSplitPolicy + stop style), setup_id, rationale`.
- **Declares metadata:** which regimes / venues / symbols it is valid in; its capital ceiling; a **family / correlation tag** (so the allocator knows two "different" strategies that are really one bet).

The management profile and TP/stop vocabulary come straight from [DoopieCash-Method](../Reference/DoopieCash-Method.md) — that doc is the worked example of this contract's exit half.

---

## 6. The AI allocator (the heart, and the hard part)

**Decides:** which strategies are active this moment, the capital weight of each, any parameter overrides (e.g. which `TPSplitPolicy`, confidence floor), and when to bench/retire a strategy.

**Reads (the "context surface"):** regime, volatility, liquidity, order-book imbalance / whale levels, **recent per-strategy expectancy and its trend**, cross-strategy correlation, session P&L goal, news. Curating this surface *is* the project — "AI selects well **given the right information**" is your own framing, and the information is the dependency.

**Runs:** off the critical path, on a slow cadence; emits an *allocation config* the deterministic kernel consumes next tick. Latency, cost, and non-determinism are why it never sits in the trade loop.

**Autonomy ladder (your decision — staged):**
- **Manual** — you set the active set and weights; allocator is dark.
- **Advisory** — allocator *proposes* changes with rationale; you approve (HITL). Builds the track record.
- **AI-led** — allocator acts autonomously **within hard risk bounds**, human override always one switch away. Reached only after champion/challenger shows the advisory calls beat the deterministic floor out-of-sample.

The **deterministic regime→strategy lookup is always the fallback** — if the AI is slow, unsure, or disabled, the floor allocator runs.

---

## 7. The learning loop (how the allocator earns trust)

- **Attribution:** per-strategy / per-setup expectancy, R-multiples, MAE/MFE, win rate — by regime. (The HL journal already records this; it's queryable but not yet *acted on*.)
- **Champion/challenger:** new strategies and new allocation *policies* enter as **challengers at minimum size or in shadow**, promoted to live capital only on **out-of-sample** edge. This is the gate that makes "did the AI/learning actually help?" falsifiable — and it's the mechanism that advances the autonomy ladder.
- **The four pillars** are the universal scorecard every strategy and the allocator itself are graded on.

---

## 8. Strategy families — the registry's residents

The registry is **open-ended by design**. First and near-term residents:

- **Price-action / TA** — DoopieCash APA setups: V-Vorm, Abrupte ontsnapping, Onderbreking (first new plugins); existing HL trend / mean-reversion / breakout.
- **Microstructure / order-book** — resting-liquidity & whale-level reading; long/short-squeeze anticipation around large orders (your example). PM **whale-copy** already proves the pattern.
- **Event / probabilistic** — news-scalping / Bayesian arb (exists on PM), funding/basis on perps.
- **Future** — anything that can satisfy the contract. The point is that adding one is *registration plus evaluation*, never a rewrite.

---

## 9. Roadmap — today → North Star (staged, each milestone shippable)

Autonomy advances only as the evidence layer beneath it lands. Aligned to the Gulli epic sprints where they overlap.

| # | Milestone | Unlocks | Aligns with |
|---|---|---|---|
| **M0** | **Exit mechanics: `TPSplitPolicy` + management profiles in the exit engine** (scale-out, runner, stop ratchet wired) | Every existing strategy gets proper exits; the contract's exit half becomes real | foundation; precedes all |
| **M1** | **Strategy contract + registry** — formalize the plugin seam; migrate the existing strategies onto it; add one book plugin (V-Vorm) | "Add a strategy = register a plugin" becomes true | — |
| **M2** | **Attribution + scorecard** — wire HL per-setup expectancy into the 4-pillar scorecard + dashboard | The allocator gets something to reason *from*; you can see per-strategy edge | Gulli AGT-09 (MetaLearner regime) |
| **M3** | **Deterministic allocator** — regime/metrics → active set + capital weights, rules-first; **portfolio risk** (total heat, correlation) | A real portfolio, safely, with no AI yet | Gulli **AGT-07** (done right) |
| **M4** ⚠ | **AI-advisory allocator** — LLM proposes allocation changes off-path; you approve; rationale logged; champion/challenger infra | Autonomy step 2; track record begins | Gulli AGT-08 (Narrative RAG), Sprint 5 off-path AI |
| **M5** ⚠ | **Champion/challenger automation** — challengers at min size; promotion on out-of-sample edge (**inherits the RESEARCH-001 gate**) | "Did it help?" becomes falsifiable and automatic | Gulli Sprint 4 (champion/challenger) |
| **M6** ⚠ | **AI-led allocation (gated)** — allocator runs autonomously within hard bounds; human override always present | Autonomy step 3; the North Star operating mode | — |

⚠ **M4–M6 are not yet decomposed** — `needs-quant` (see the §9 status note + the quant-lead prompt). They are *Parked* in the Notion backlog until their acceptance criteria are set.

Cross-cutting, in parallel as prioritized: **venue unification** (Unified-Agents-Roadmap) and **cloud deploy / live-learning readiness** (Gulli Sprint 4).

> **Status (2026-06-25): M0–M3 are SHIPPED** (exit mechanics, strategy registry, attribution scorecard, deterministic allocator — all live on the VPS). **M4–M6 are intentionally NOT yet decomposed into stories** — they are flagged *needs-quant* in the backlog: the HITL approval-queue schema, what the advisory LLM emits (allocation-config schema), the champion/challenger promotion thresholds, and the AI-led hard bounds are open questions for the quant lead before they become real Features.
>
> **Current focus is the parallel `RESEARCH-001` research factory** — with M0–M3 shipped, the binding constraint is signal edge vs. cost, attacked off the live path in `bt_*`. Sprints **DEV-A…DEV-F** in the Notion backlog sequence it; **M4/M5 do not start until the research factory has produced a gate-passing config** (M5 inherits its DSR/PF/ruin gate, M4 allocates over its meta-labeled signal).

**Reference designs & adopted patterns** (from the FinceptTerminal review, 2026-06-10 — see §12): much of the off-critical-path half of this roadmap already has a worked reference implementation to adapt rather than invent.

- **M5 + the autonomy gate** → **FinceptTerminal `alpha_arena`** is the closest thing to a finished blueprint: a multi-entrant trading *competition* with a Sharpe/MaxDD/return leaderboard, per-entrant circuit breakers, a HITL approval queue, a reasoning-trace panel, and a two-layer live-money promotion gate. Adopt its data model wholesale, swapping "LLM-model entrant" → "strategy-plugin entrant."
- **M1 registry** → its `node_editor` is a real *executable* typed-port graph whose port types (`SignalData / RiskData / MarketData / PriceData / TechnicalData`) already mirror our Data→TA→Risk→Executor stages — an optional visual-builder path. Its `AlgoStrategy` / `ConditionDef` also enrich the contract (bars-ago `offset`, indicator-vs-indicator compare, `capital_pct` authored on the strategy but overridden by the allocator).
- **M2 scorecard** → cheap observability wins worth pulling early: per-condition live status (`computed / target / met` — "why didn't it fire") and an always-visible stats ribbon (P&L + risk-score 0–100).
- **M3 portfolio risk** → its per-holding Risk-Contribution table (weight / vol / risk% / VaR$ / concentration) maps directly to per-strategy risk attribution.
- **M2/M4/M5 evaluation** → its backtesting screen wraps the `optimize → walk-forward → promote` chain over six Python providers (VectorBT, Backtesting.py, Zipline…) — adopt one rather than build our own.

---

## 10. Risks & open questions

- **Allocator safety (the big one).** An AI allocating capital can be brilliant or quietly ruinous. Mitigation = the whole of §4.4 + §7: staged autonomy, hard bounds, deterministic floor, champion/challenger.
- **Correlation blindness.** Two "different" strategies that are the same bet concentrate risk silently. Mitigation = mandatory family/correlation tags + portfolio-heat limits (M3).
- **Overfitting the allocator** to the recent regime. Mitigation = out-of-sample promotion only; regime-stratified evaluation.
- **Attribution noise at low sample size** (the 4th pillar). Don't let the allocator chase 5-trade luck.
- **Capital fragmentation** across too many concurrent strategies. Mitigation = a max-concurrent-strategies / min-weight floor.
- **LLM latency / cost / non-determinism.** Why it is structurally off the critical path and spend-capped, with a rule fallback.
- **Open design questions** to resolve as milestones approach: the exact context-surface schema the allocator reads; the allocation-config schema the kernel consumes; how capital weights translate to per-trade sizing under the existing stop-derived sizer; cross-venue capital accounting.

---

## 11. What "done" looks like (the horizon)

A library of largely-uncorrelated strategies; an AI portfolio manager that continuously allocates capital to whichever have edge in the current regime, within hard risk bounds; a learning loop that promotes what works and retires what doesn't; and you supervising the **portfolio**, not the trades. New ideas — from a book, an order-book observation, a paper — enter as plugins and prove themselves on their own evidence. The system gets smarter as it runs, not as it's rewritten.

---

## 12. Prior art & adoptable patterns (FinceptTerminal review)

Reviewed `github.com/Fincept-Corporation/FinceptTerminal` (`fincept-qt/src/screens`, 2026-06-10) for ideas. It's a Qt/C++ Bloomberg-style terminal — **the value is ideas, data-models, and UX, not code** (our stack is Python + React). ~50 of its 60 modules are terminal breadth (economics, gov-data, maritime, news…) and are out of scope; ~10 map onto the off-critical-path layers this North Star is weakest on. Full notes in memory `reference_fincept_terminal_patterns`.

**The headline find — `alpha_arena` ≈ our champion/challenger + autonomy ladder, already designed.** A multi-entrant trading *competition*: named competition, capital-per-entrant, cadence, paper↔live toggle, live leaderboard (RANK/EQUITY/RETURN%/**SHARPE/MAXDD**/FEES/LEV), per-entrant circuit breaker, a HITL approve/reject queue, a per-entrant reasoning-trace panel, and a real-money promotion gate. Its entrants are LLMs deciding each trade; ours are deterministic strategy plugins with an AI allocator on top — so the **competition/leaderboard/gate scaffolding transfers cleanly** (it's the reference design for M5 + the autonomy gate), while their per-tick-LLM flavour is a separate option we needn't adopt.

- **The promotion gate (`LiveModeGateDialog`)** is exactly our `manual → led` step, in two layers: (1) hard compliance — type a verbatim "real money" phrase + age + jurisdiction + paste a *separate* agent-wallet key (never the master); (2) evidence — paper-first, human reads the scorecard before enabling. We adopt the UX and **add the explicit out-of-sample evidence threshold** our staged-autonomy wants (theirs is an implicit human eyeball).
- **HITL approval queue** (`action_center` / Alpha Arena `HitlPanel`): per-decision approve/reject with reason — the missing rung between advisory and led (today we only have an all-or-nothing kill switch).
- **`node_editor`** — a genuine executable typed-port pipeline builder; `ConnectionType` already enumerates `SignalData / RiskData / MarketData / PriceData / TechnicalData`. An optional visual strategy/registry builder (M1); adopt the typed-port data model even before any canvas.
- **Strategy contract enrichment** (`AlgoStrategy` / `ConditionDef`): condition ops incl. `crosses_above` / `between` / `rising`, bars-ago `offset`, indicator-vs-indicator compare, and a bundled exit profile with **`capital_pct` authored on the strategy but overridden by the allocator** — the clean §5/§6 seam. Plus `max_daily_loss` as a per-deployment hard floor.
- **Portfolio risk** (`ComputedMetrics` + Risk-Contribution view): sharpe/sortino/beta/alpha/vol/maxdd/**risk-score 0–100**/concentration/VaR/CVaR, a per-strategy risk-contribution table, and a `LIQ DIST` stop-proximity column (M3 + §7).
- **Backtest harness**: `optimize`(per-param min/max/step) → `walk_forward`(splits/train-ratio) → promote, wrapping six Python providers — the M2/M4/M5 evaluation backbone, adoptable rather than built.
- **Smaller steals**: per-condition live status (`computed/target/met`); the `TerminalToolBridge` poll-register-execute-return loop (how an off-path AI calls tools without blocking); per-agent LLM profiles + feature toggles; stable-colour-by-hash for entity identity; a paper blotter with Positions/Orders/Trades + live P&L.

**Feature planning for this epic lives in Notion** (see header). Each milestone M0–M6 is a Feature; the FinceptTerminal patterns above are folded into the relevant feature's scope.
