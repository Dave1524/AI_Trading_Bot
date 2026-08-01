# Brief: HL entry-readiness + position posture state machine (UI backend + frontend)
**Date:** 2026-06-30   **Verify:** `make test-hl` && `make lint` && `npm run test:ui`

## Context (why)
The terminal's "Entry Readiness" card collapses a 6-dimensional state into a single
`riskState` badge (`ready`/`halted`/`unknown`). Result: a 12.9h-old, allocator-suppressed
`hl_mean_reversion` signal renders as a green **READY** with a `0.65` **stub** confidence and
a **Regime: trend** label derived from `adx_1m` instead of the real 15m classifier. A healthy,
intentionally-idle bot reads as broken, so the operator keeps re-debugging it.

Fix: the **backend computes one honest `readinessState` enum** from sources that already exist
(regime classifier, allocator active set, signal freshness, risk feedback, halt/pause/feed-stale,
open-position presence); the card becomes a **dumb per-state renderer** styled to the Figma S1
design. The IN-POSITION branch (`PositionCommandCenter` + `EngineStateChip` + SPEC-009 lifecycle)
**already exists** — the readiness card must **defer** to it, not duplicate it.

State model agreed in-session (precedence, first match wins):
`feed_stale > halted > paused > in_position > warming_up > armed > blocked > suppressed > watching`

## Acceptance criteria

### Backend
- `HLSignalSummary` gains four fields (safe defaults so `/hl/bootstrap` + SSE stay back-compat):
  `readinessState` (enum), `activeSetups: list[str]`, `regimeConfidence: float | None`,
  `confidenceIsStub: bool`.
- `signals.regime` now reflects the **real classifier** (`hl:regime:current:{sym}`), NOT the
  `adx_1m > 25` hack in `terminal.py` (~line 72) — delete that derivation.
- A **pure** `derive_readiness_state(...)` returns exactly one of
  `feed_stale | halted | paused | in_position | warming_up | armed | blocked | suppressed | watching`
  by the precedence above. Definitions that must hold:
  - **feed_stale** — `systemStatus.hlFeedStale`.
  - **halted** — `systemStatus.killSwitchActive` (and not feed_stale).
  - **paused** — `systemStatus.paused` or `systemStatus.circuitBreaker.active`.
  - **in_position** — an open position exists for the symbol (`snapshot.position is not None`).
  - **warming_up** — regime missing OR `regimeConfidence` below the warmup floor (classifier not warm).
  - **armed** — newest signal age ≤ `HL_STALE_SIGNAL_AGE_SEC` AND its `setupId ∈ activeSetups`
    AND all `entryConditions.met` AND no fresh risk reject.
  - **blocked** — fresh + active signal AND a fresh `hl:risk:feedback:{sym}` reject present.
  - **suppressed** — newest signal `setupId ∉ activeSetups` for the current regime.
  - **watching** — feed fresh, regime classified, ≥1 active setup, none of the above.
- `confidenceIsStub` is `true` whenever the surfaced confidence is the known `0.65` stub
  (until a real model confidence exists).
- New fields flow through `build_snapshot` to both the bootstrap route and the SSE snapshot.

### Frontend
- `EntryReadinessCard` renders off `signals.readinessState`: **badge label + tone + headline +
  body per state**, using Figma S1 tokens (Space Grotesk uppercase labels, JetBrains Mono values,
  `--color-*`). Tone map: feed_stale/halted = danger; paused/blocked = warning; warming_up = accent;
  armed = success; suppressed = muted; watching = neutral; in_position = success (defer).
- **Regime + "Active now"** (`activeSetups`) visible in every flat-branch state.
- `armed` shows setup/side/signal-age/conditions; `suppressed` shows regime + active-now +
  last-fired age + "held, not retraded"; `in_position` shows "In position — entries paused" and
  points at the command center (no signal headline).
- Confidence is shown **only with a `(stub)` marker** when `confidenceIsStub` (per Figma node
  `64:62`) — never rendered as a trustworthy number.
- The card **never** shows a success/"ready" badge over a stale or suppressed signal.

### Gate
`make test-hl`, `make lint`, and `npm run test:ui` all green.

## Files to modify
- `src/dashboard_api/services/hl/terminal.py` — `_latest_signal`: read real regime via
  `hl:regime:current:{sym}`; read allocator (`hl_allocator_config()`, reuse the `AllocationConfig`
  pattern from `risk_contribution_service.py:72-73`, fail-safe to all-inactive) → `activeSetups`
  for `regime_by_symbol[sym]`; pass position presence + `system_status` into
  `derive_readiness_state`; populate the four new fields; remove the `adx_1m > 25` regime line.
- `src/dashboard_api/models/hl_terminal_models.py` — add the four fields to `HLSignalSummary`.
- `frontend/schemas/hyperliquid.ts` — extend `hlSignalSummarySchema` (readinessState enum,
  activeSetups, regimeConfidence, confidenceIsStub).
- `frontend/components/hyperliquid/EntryReadinessCard.tsx` — rewrite as a per-state renderer
  reading the spec map; drop `_riskBadgeVariant(ready/halted/unknown)`.
- `frontend/types/index.ts` — re-export new types if it mirrors the schema.
- `frontend/components/hyperliquid/EngineStateChip.tsx` — verify SPEC-009 lifecycle covers the 5
  management states (Open / Breakeven / Trailing / Scaling out / Closing); add a "Scaling out"
  mapping if a partial-fill lifecycle value exists. (light)

## Files to create
- `src/dashboard_api/services/hl/readiness.py` — `ReadinessState` literal + pure
  `derive_readiness_state(...)` + `active_setups_for(alloc, symbol)`. One concept, pure, no Redis.
- `tests/unit/test_hl_readiness_state.py` — parametrized over all 9 states + precedence cases.
- `frontend/components/hyperliquid/readinessState.ts` — `state → {label, tone, headline, visibleRows}`
  spec map (keeps the card dumb).
- `frontend/components/hyperliquid/EntryReadinessCard.test.tsx` — render per state.

## Test plan
- **Backend unit** (`test_hl_readiness_state.py`): minimal fixtures (signal dict, allocator
  `AllocationConfig`, regime dict, `HLSystemStatus`, position|None); parametrize-assert the derived
  enum for all 9 states; precedence cases: `feed_stale + suppressed → feed_stale`,
  `paused + in_position → paused`, `in_position + fresh-armed-signal → in_position`,
  `suppressed vs watching` boundary, `armed` requires active+fresh+met+no-reject.
- **Backend integration**: a `build_snapshot` test with a TRENDING fixture + suppressed
  `mean_reversion` signal → `readinessState == "suppressed"`, `regime == "TRENDING"` (classifier,
  not adx_1m), `activeSetups == ["hl_ewmac","hl_v_reversal"]`, `confidenceIsStub is True`.
- **Frontend** (`EntryReadinessCard.test.tsx`): one render per state; assert badge text + that the
  success badge is **absent** for `stale`/`suppressed`; assert `(stub)` marker present when stubbed.

## Out of scope / do not touch
- Engine / strategy / risk / allocator logic — read-only consumption, no new Redis keys.
- Rebuilding chart / dock / price-ladder / footer / `PositionCommandCenter` internals — they exist
  and are reused; only the readiness card + its data contract change.
- Producing a real model confidence (we only flag the stub).
- Manual-intent / exit-engine behavior. Polymarket components.

## Notes / preconditions
- Verified live on VPS (2026-06-30): `hl:regime:current:BTC` = TRENDING / adx_15m 56.7 / conf 1.0;
  `hl:allocator:current_config.active_by_symbol.BTC` = `hl_ewmac` + `hl_v_reversal` only
  (`hl_mean_reversion` false); newest `hl:signals:BTC` = `hl_mean_reversion` 0.65, ~12.9h old.
  → the current screenshot is the **`suppressed`** state mislabeled as READY.
- Allocator read precedent: `src/dashboard_api/services/hl/risk_contribution_service.py:72-73`
  (`AllocationConfig`, floor/fail-safe). Regime key helper: confirm/add `hl_regime_current` in
  `src/redis_layer/keys.py` (key `hl:regime:current:{symbol}`); other helpers exist
  (`hl_signals`, `hl_risk_feedback`, `hl_executor_positions`, `hl_allocator_config`).
- Position lifecycle already on `HLPositionState.lifecycle` → `EngineStateChip`; the IN-POSITION
  branch is the command center, the readiness card only defers.
- Design source: Figma `RuwlHM52uFY7T2lRklPopz` node `58:2` (**S1 · In-Position**). Tokens:
  `--color-bg #08111e`, `--color-panel`, `--color-surface-2 #162337`, text `#e8f0ff / #8ea0bf / #7185a4`,
  success `#00c853`, danger `#ff5252`, accent `#3b82f6`, accent-2 `#0ea5a4`, warning `#f59e0b`;
  fonts Space Grotesk (labels) + JetBrains Mono (values). **Use `/frontend-design`** for the card
  build and **`/figma-use`** when reading/pushing Figma nodes. Note: the Figma already marks the
  confidence `(stub)` (node `64:62`) — match that. Aligns with the existing
  `fable-hl-terminal-redesign.md` effort (this is its readiness/posture slice).
- Warmup floor: treat regime as "warming" when `hl:regime:current` is absent or `confidence` < ~0.5
  (pin the exact value in the derivation; classifier needs ~30 15m bars / ~first hour post-restart).
- Isolation: `branch` (default). HL brief naming applies on push.

-> /clear then /implement
