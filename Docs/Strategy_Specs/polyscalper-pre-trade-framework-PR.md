# Pull Request: Pre-Trade Framework — Hyperliquid Trading Strategy Layer

**Branch:** `feature/pre-trade-framework-hyperliquid`  
**Target:** `main`  
**Author:** Dave  
**Status:** Draft — pending gap analysis from Claude Code audit

---

## Summary

This PR introduces a structured **Pre-Trade Framework** as a first-class decision layer in the PolyScalper Hyperliquid trading pipeline. Inspired by @TraderMorin's 9-question pre-trade checklist, this framework encodes institutional-grade trade discipline directly into the agent pipeline — transforming the Executioner from a reactive executor into a gate-controlled, evidence-based order placement engine.

The core insight: **most trading losses aren't signal failures — they're discipline failures**. This PR encodes discipline as code.

---

## Motivation

PolyScalper at MVP stage has functional signal generation and order execution on Hyperliquid. However, the following structural gaps exist in the current approach:

- Trades execute without a defined **narrative context** (the macro "why")
- **Directional bias** is not formally set before chart analysis
- **Key levels** (support/resistance anchors) are not required pre-conditions for entry
- Setup patterns exist but **triggers** (the precise entry event) are conflated with setup detection
- **First Trouble Areas (FTA)** — the first opposing supply/demand zone — are not tracked, leaving partial TP and early warning logic undefined
- **Stop loss placement** is mechanical (fixed % or ATR) rather than thesis-based
- **Entry rules** (size, confirmation, scale-in logic) are implicit per agent
- **Exit rules** (target ladder, partials, invalidation) are not predefined per trade
- **Trade journal** does not capture pre-trade decision metadata, making post-trade review impossible

Without these fields, performance review is a black box. You cannot improve what you cannot inspect.

---

## What This PR Introduces

### 1. `PreTradeContext` — Structured Decision Object

A new data model that must be populated before any order is placed on Hyperliquid:

```python
@dataclass
class PreTradeContext:
    # Framework fields
    narrative: str                    # Macro story driving the market right now
    bias: Literal["bullish", "bearish", "neutral"]  # HTF directional lean
    key_level: float                  # Price anchor for the trade
    setup_type: str                   # Named pattern (e.g., "BOS-retest", "OB-tap")
    trigger: str                      # Precise entry condition (e.g., "M5 close above X")
    fta_zone: tuple[float, float]     # (low, high) of first trouble area
    stop_loss: float                  # Thesis invalidation price
    entry_rules: EntryPlaybook        # Size, confirmation, scale-in config
    exit_rules: ExitPlaybook          # Target ladder, partial levels, invalidation

    # Metadata
    symbol: str
    timeframe: str
    confidence_score: float           # 0.0–1.0 composite from agents
    generated_at: datetime
    agent_sources: dict[str, str]     # Which agent produced each field
```

### 2. `PreTradeValidator` — Upstream Gate

A new agent/service inserted **before** the Executioner in the Hyperliquid pipeline:

```
[Signal Agents] → [PreTradeValidator] → [Executioner] → [Hyperliquid API]
                         ↑
                  [NarrativeAgent]
                  [BiasAgent]  
                  [KeyLevelAgent]
                  [SetupMatcher]
                  [RiskManager]
```

The validator:
- Assembles the `PreTradeContext` from upstream agent outputs
- Enforces a **minimum completeness threshold** (configurable — e.g., 7/9 fields required)
- Scores confidence per field and produces a composite score
- **Blocks execution** if threshold is not met — logs reason to trade journal
- **Passes** the full context object downstream to the Executioner

### 3. Executioner Agent Updates

The Executioner is updated to:
- Accept `PreTradeContext` as a required input (not optional)
- Use `fta_zone` as the first partial TP target
- Use `stop_loss` from context (not recalculate independently)
- Use `entry_rules.size` for position sizing
- Attach `PreTradeContext` to the trade record at journal write time

### 4. FTA Logic

First Trouble Area detection is a new sub-module:
- Identifies the nearest opposing supply/demand zone between entry and target
- Used as: (a) partial TP level, (b) early warning if price reacts strongly, (c) confirmation if price breaks through cleanly
- Logged per trade for post-trade review

### 5. Trade Journal Schema — New Fields

```sql
ALTER TABLE trades ADD COLUMN pre_trade_context JSONB;
ALTER TABLE trades ADD COLUMN pre_trade_score FLOAT;
ALTER TABLE trades ADD COLUMN pre_trade_blocked BOOLEAN DEFAULT FALSE;
ALTER TABLE trades ADD COLUMN pre_trade_block_reason TEXT;
```

### 6. Frontend — Trade Card Updates

Trade cards in the dashboard gain a collapsible **Pre-Trade Checklist** section showing:
- ✅/❌ status per framework question
- Narrative text
- Key level + FTA zone on mini chart overlay
- Confidence score badge

---

## Scope Decision: Hyperliquid Only

**Polymarket is explicitly out of scope for this PR.**

Rationale:
- Polymarket trades binary outcomes (yes/no), not price levels — key level, FTA, and stop loss concepts do not directly translate
- The two integrations share minimal agent infrastructure; extending to Polymarket would require a parallel abstraction layer
- Polymarket binary markets have different liquidity, timing, and edge dynamics — a separate framework design is warranted
- Estimated incremental cost to support Polymarket: ~40% additional scope for ~15% of trading volume

**Decision: Build Hyperliquid-native first. Revisit Polymarket framework separately after this is validated.**

---

## Implementation Phases

### Phase 1 — Schema & Data Model (no behavior change)
- [ ] Define `PreTradeContext` dataclass
- [ ] Define `EntryPlaybook` and `ExitPlaybook` sub-models
- [ ] Add journal schema migrations
- [ ] Wire existing agent outputs into `PreTradeContext` fields (passive, no blocking)

### Phase 2 — Validation Gate
- [ ] Implement `PreTradeValidator` service
- [ ] Define completeness threshold config
- [ ] Implement per-field confidence scoring
- [ ] Connect gate to Executioner input
- [ ] Test in paper trading mode with gate in LOG-ONLY mode (no blocking yet)

### Phase 3 — FTA Detection
- [ ] Implement FTA zone detection using existing key level logic
- [ ] Add FTA to exit playbook as first partial TP
- [ ] Add early-warning monitoring post-entry

### Phase 4 — Executioner Integration
- [ ] Require `PreTradeContext` as Executioner input
- [ ] Enable blocking mode (trades without valid context are rejected)
- [ ] Log all blocked trades to journal

### Phase 5 — Frontend
- [ ] Pre-trade checklist panel in trade cards
- [ ] Confidence score badge
- [ ] Blocked trade reason display

---

## Testing Plan

- [ ] Unit tests: `PreTradeContext` serialization/deserialization
- [ ] Unit tests: `PreTradeValidator` completeness scoring
- [ ] Integration test: full pipeline with mock agent outputs
- [ ] Paper trading: 48h run with gate in LOG-ONLY mode — measure how often existing trades would have been blocked
- [ ] Paper trading: 48h run with gate ACTIVE — compare trade frequency and outcome vs baseline
- [ ] Journal review: verify all 9 fields are persisted and queryable

---

## Risks & Mitigations

| Risk | Mitigation |
|------|-----------|
| Over-filtering — too many good trades blocked | Start with low threshold (5/9), tune upward |
| Narrative agent missing — framework incomplete | Narrative defaults to "unknown"; field is informational, not blocking in Phase 1 |
| FTA detection false positives | FTA is advisory only; does not block execution |
| Executioner latency increase | PreTradeValidator runs async; context is pre-assembled before signal fires |
| Polymarket agents break if Hyperliquid pipeline changes | All changes are isolated to Hyperliquid agent namespace |

---

## Definition of Done

- [ ] `PreTradeContext` populated on every Hyperliquid trade
- [ ] Executioner blocked without valid context (in production mode)
- [ ] All 9 fields persisted in trade journal
- [ ] Frontend trade cards show pre-trade checklist
- [ ] 0 regressions on Polymarket pipeline
- [ ] Paper trading validation complete

---

## References

- @TraderMorin Pre-Trade Framework (9 Questions)
- PolyScalper PRD — Section 4: Agent Communication Protocol
- PolyScalper PRD — Section 5: Risk Management
- Related: `feature/trade-journal-observability` (prerequisite if not yet merged)
