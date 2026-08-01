# Brief: HL Sprint 2 — Integration & Sequencing (Stories 221 / 222 / 223)
**Sprint:** HL Sprint 2 — Goal-Aware Executor  **Track:** HL  **Date:** 2026-06-03
**Role:** Meta/integration brief. Reconciles three standalone story briefs into one implement order, a shared-file ownership matrix, and a consolidated open-questions list. Implement the individual briefs — this file is the map, not a fourth unit of work.

## Overview
Sprint 2 ("Goal-Aware Executor") adds **three deterministic, config-driven safety/selectivity rules** across the HL pipeline — no LLM, no human-in-the-loop. **Story 221 (AGT-04)**: the executor tracks session-start equity on the first fill of each UTC day and auto-pauses trading (`hl:executor:paused="1"`, TTL→midnight UTC) when session drawdown breaches `session_drawdown_pause_pct` (2%); the risk agent reads the flag and vetoes new entries while paused (open-position exits are never blocked, structurally, because exits don't traverse risk). **Story 222 (was AGT-05 HITL)**: the risk agent rejects any proposed entry whose size exceeds `position_size_anomaly_multiplier`×(rolling-`position_size_anomaly_window` median of recently approved sizes), falling back to the existing absolute-cap gate until the window fills. **Story 223 (AGT-06)**: the TA agent reads `hl:executor:positions` at cycle start and raises its effective confidence threshold to `max(feedback_threshold, base + contrarian_signal_delta)` (0.05) for any candidate that contradicts the open position's direction, logging suppressed contrarians. The HITL/human-approval gates that originally lived under AGT-05/06 are **explicitly deferred** by this sprint; all three rules are fully automatic.

## Story → brief map
| Story | Slug / brief | One-line scope | Primary agent surface |
|---|---|---|---|
| 221 (AGT-04) | `hl-sprint-2-221-session-drawdown-pause` | Session-drawdown auto-pause + risk veto while paused | Executor (writes pause) + Risk (reads/vetoes) |
| 222 (was AGT-05) | `hl-sprint-2-222-position-size-anomaly` | Reject size > Nx rolling-median (peer-relative anomaly) | Risk only (+ new pure module) |
| 223 (AGT-06) | `hl-sprint-2-223-contrarian-direction-rule` | Raise TA threshold when candidate contradicts open position | TA only (+ `RiskConfig` dataclass field) |

Brief paths:
- `/Users/davehamelink/dev/AI_Trading_Bot/.claude/briefs/hl-sprint-2-221-session-drawdown-pause.md`
- `/Users/davehamelink/dev/AI_Trading_Bot/.claude/briefs/hl-sprint-2-222-position-size-anomaly.md`
- `/Users/davehamelink/dev/AI_Trading_Bot/.claude/briefs/hl-sprint-2-223-contrarian-direction-rule.md`

## Shared-file ownership matrix
Every file any story touches, who touches it, and the exact change. **Bold = multi-story file** (extra care on edit order / merge).

| File | 221 | 222 | 223 | Notes |
|---|---|---|---|---|
| **`src/agents/hl_risk_agent.py`** | **YES** — import `hl_executor_paused`; add an **early veto** at the top of `_process_signal()` (read `hl:executor:paused`; if `"1"` → `_write_feedback(symbol, "executor_paused", conf)`, `rejects_total++`, `return` before sizing/gates). | **YES** — import `deque` + `is_size_anomalous`; add `__init__` per-symbol `_recent_sizes` deque store + `_anomaly_window`/`_anomaly_multiplier` reads; insert anomaly gate **after** `check_position_size`, **before** exposure; append approved `size_usd` to the deque on the approve path. | no | **TWO stories edit this file.** 221's veto is the FIRST gate (short-circuits a paused entry before any work). 222's gate sits mid-sequence (after the absolute position-size cap). They are independent early-return gates and do not overlap textually, but land 221 first so 222 edits a file that already has the paused-veto block. |
| `src/agents/hl_executor_agent.py` | YES — add `_session_equity()`, `_session_unrealized_pnl()`, `_record_session_baseline_if_first_fill()` (wired into `_apply_fill()`), `_seconds_to_midnight_utc()`, `_session_drawdown_guard()` (called from `run_cycle()` after `_publish_state()`); read `session_drawdown_pause_pct`; add baseline cache fields; `import datetime`. Must NOT reuse `BaseAgent._pause`/`_resume` names. | no | no | 221-only. 223 *reads* `hl:executor:positions` (executor-written) but does NOT modify how positions are written. |
| `src/agents/hl_ta_agent.py` | no | no | YES — import `hl_executor_positions`; add `_read_open_position_side(symbol)`; resolve `open_side` once/symbol in `run_cycle()`; thread into `_evaluate_strategies`; compute `effective_threshold = max(feedback, base + contrarian_signal_delta)` for contradicting candidates; swap the confidence gate to `effective_threshold`; INFO-log suppressed contrarians. | 223-only. |
| **`src/redis_layer/keys.py`** | **YES** — add helpers `hl_executor_paused()` + `hl_executor_session_baseline()`; add BOTH to `KEY_REGISTRY` as `"string"`. **Registry count 44 → 46** (bump `test_redis_keys.py::test_registry_count`). | no (reads existing keys only) | no (reads existing `hl_executor_positions`) | 221-only writer. 222/223 only *reference* existing helpers; neither edits this file. |
| **`src/risk/hl_default_risk_config.py`** (canonical `DEFAULT_HL_RISK_CONFIG`) | **YES** — add `"session_drawdown_pause_pct": 0.02`. | **YES** — add `"position_size_anomaly_multiplier": 3.0` + `"position_size_anomaly_window": 50`. | no (223 uses the dataclass, not the dict) | **TWO stories add keys to this dict.** Different keys, no collision, but both must also update the run_hl.py twin (next row). |
| **`scripts/run_hl.py`** (inline `_DEFAULT_RISK_CONFIG`, ~line 25) | **YES** — add the SAME `session_drawdown_pause_pct=0.02`. | **YES** — add the SAME two anomaly keys. | no | **DRIFT TWIN.** This inline dict is NOT imported from `hl_default_risk_config.py`; it is hand-maintained and passed to BOTH `HLRiskAgent(risk_config=…)` and `HLExecutorAgent(risk_config=…)`. Any key added to the canonical dict MUST be mirrored here or the running agents never see it (silent `.get(default)` fallback). 221 and 222 each touch BOTH copies. |
| `src/config/schema.py` (`RiskConfig` dataclass) | no | no | YES — add `contrarian_signal_delta: float = 0.05` after `risk_feedback_threshold_cap` (line 18), before `drawdown_circuit_breaker` (line 19). | 223-only. This is the GlobalConfig dataclass, a DIFFERENT surface from the HL risk-config dict. 221/222 explicitly must NOT touch it; 223 explicitly must NOT touch the dict. |

**Files created (no overlap):** 222 creates `src/risk/hl_position_anomaly.py` (pure stats) + `tests/unit/test_hl_position_anomaly.py`. 221 and 223 create no source files.

**Test files touched:** 221 → `test_redis_keys.py`, `test_hl_executor_agent.py`, `test_hl_risk_agent.py`. 222 → `test_hl_position_anomaly.py` (new), `test_hl_risk_agent.py`. 223 → `test_hl_ta_agent.py`. Note `test_hl_risk_agent.py` is touched by BOTH 221 and 222 (additive test cases, distinct test functions — same land-221-first ordering keeps it clean).

### Two flagged coupling hotspots (read before implementing)
1. **`src/agents/hl_risk_agent.py` is edited by BOTH 221 and 222.** 221 adds a paused-veto at the top of `_process_signal`; 222 adds an anomaly gate mid-sequence. Land 221 first so 222 starts from a file that already contains the veto — avoids a 3-way merge if these were ever parallelized.
2. **The HL risk-config lives in TWO files that must stay in sync** — canonical `DEFAULT_HL_RISK_CONFIG` (`src/risk/hl_default_risk_config.py`) and the inline `_DEFAULT_RISK_CONFIG` in `scripts/run_hl.py` (~line 25). Both 221 (`session_drawdown_pause_pct`) and 222 (`position_size_anomaly_*`) add keys and MUST add them in **both** copies. 223 is exempt — its `contrarian_signal_delta` goes on the `RiskConfig` dataclass (`src/config/schema.py`), not the dict. The standing dedupe of the two copies (import the canonical dict into run_hl.py) is OUT of scope for the sprint; only ADD keys.

## Recommended implement order: 221 → 222 → 223
- **221 first** — it introduces the two new Redis keys + registry bump (foundation) and adds the paused-veto block to `hl_risk_agent.py`; landing it first means 222 edits an already-updated risk agent rather than racing it on the same file.
- **222 second** — risk-only; builds on the 221'd `hl_risk_agent.py` and adds its config keys to both dict copies alongside 221's (shared dict touched, so serialize).
- **223 last** — disjoint surface (`hl_ta_agent.py` + `RiskConfig` dataclass); no hard code dependency on 221/222, but ordering last keeps the shared-file edits (risk agent + risk-config dict) fully serialized before TA work begins.

All three briefs independently pin this same 221 → 222 → 223 sequence in their Pre-conditions.

## Exact commands (run in order)
Run each story's `/implement` then `/finish` to completion (tests green) before starting the next. The default `/implement` (no arg) reads `.claude/briefs/current.md`, which is pre-pointed at Story 221 (see below) — but the explicit paths below are unambiguous and order-safe.

```
# Story 221 — session-drawdown auto-pause
/implement .claude/briefs/hl-sprint-2-221-session-drawdown-pause.md
/finish    .claude/briefs/hl-sprint-2-221-session-drawdown-pause.md

# Story 222 — position-size anomaly rule
/implement .claude/briefs/hl-sprint-2-222-position-size-anomaly.md
/finish    .claude/briefs/hl-sprint-2-222-position-size-anomaly.md

# Story 223 — contrarian-direction threshold rule
/implement .claude/briefs/hl-sprint-2-223-contrarian-direction-rule.md
/finish    .claude/briefs/hl-sprint-2-223-contrarian-direction-rule.md
```

Per-story evidence gate: **`make test-hl`** (Makefile sets `PYTHONPATH=src`; never raw pytest). `/finish` handles doc updates (interfaces.md, DOC-004 log, etc.) and brief archival per its workflow.

## Open questions for Dave
Aggregated and de-duplicated from all three briefs' `open_questions`.

- **None blocking.** All three planners returned an empty (or self-resolved) open-questions list; every load-bearing ambiguity was resolved by a locked decision recorded in the respective brief. The two decisions worth Dave's awareness (not action) are:
  1. **`hl:executor:paused` name vs the Notion spec text.** The story literally writes `executor:paused`; all three briefs standardize on the `hl:`-namespaced **`hl:executor:paused`** (HL track, both writer/reader are HL agents, every HL key is `hl:`-namespaced). Intentional divergence — `/implement` must not "correct" it back. (Owner: Story 221.)
  2. **Contrarian vs Story-213 feedback delta do NOT stack additively.** Locked: `effective_threshold = max(feedback_threshold, base + contrarian_signal_delta)` for a contradicting candidate (never `base + feedback_delta + contrarian_delta`). Keeps the gate bounded and matches the AC wording. Test case (f) in Story 223 asserts max-not-add. (Owner: Story 223.)

If either locked decision is wrong for your intent, flag before running `/implement` — both are baked into the implementation and tests.
