# Brief: HL M2 — Attribution + 4-pillar scorecard + leaderboard + observability

**Track:** Hyperliquid (paper mode)  **Date:** 2026-06-13  **Type:** North Star **M2** (Vision §7, §9, §12 — "the allocator gets something to reason *from*; you can see per-strategy edge")
**Source of record:** `Docs/Vision/North-Star-Strategy-Substrate-and-AI-Allocator.md` (M2 row line 127; cheap-observability line 141; ComputedMetrics/risk-score line 175; four pillars line 65/104).

## Track boundary (HARD — do not cross)
HL only. Every file touched here imports from `domain/`, `venues/hyperliquid`, `redis_layer`, `config`, `storage`, `strategy`, `exits`, `dashboard_api`. **Never** `from contracts import …`. Changes to shared packages (`redis_layer/keys.py`, `storage/schema.py`) must not break Polymarket tests — `make test` must stay green, not just `make test-hl`.

## Vocabulary lock (verified — three different "regime" values exist; do not conflate)
- **Journal `regime` column** (`hl_trade_journal.regime`): written by the executor at close via `_read_regime(symbol)` reading `hl:regime:current:{symbol}`. Values from `RegimeClassifier`: `"TRENDING" | "RANGE" | "VOLATILE"` (uppercase) or `None`. This is the regime the **scorecard stratifies by**.
- **`regime_at_entry`** (`_OpenPosition.regime_at_entry`, executor line 100): the same classifier value captured **at entry** (line 680), published to `hl:executor:positions` (line 1782), rehydrated on restart (line 350). **Currently NOT written to the journal.** See M2.1 decision fork.
- **Snapshot `signals.regime`** (`terminal._latest_signal` line 70): a heuristic `"trend"/"range"` (lowercase) derived from `adx_1m > 25`. Unrelated to the classifier; do not use it for attribution. (M2.4 may surface the real classifier regime — see that story.)

The journal already carries the classifier regime on every row, so **no Redis join is needed for the scorecard** — group on the SQLite column.

## Critical-path safety (M2.3 only — non-negotiable)
The Data→TA→Risk→Executor path (<1s, deterministic) must not gain latency or a new failure mode. M2.3 condition capture happens **inside `on_bar()` using already-local variables** (zero extra feature reads) and is serialized in `publish_signal()` as **one** `json.dumps` of a small list of plain dicts (cannot raise). No network round-trip. The risk agent and existing stream consumers ignore unknown stream fields, so adding the field is backward-compatible. **Do not** add condition data to `UnifiedSignal` (`adapters/types.py`) — that widens the HL→risk contract for no consumer; the risk agent needs only `confidence` + `setup_id`.

---

## Sequencing (build + merge in this order)
1. **M2.1 backend** — scorecard query + service + API (foundation; everything reads it).
2. **M2.3 backend** — condition status on `hl:signals` + snapshot (independent of M2.1; touches critical path, do early while focused).
3. **M2.2 frontend** — leaderboard (reads M2.1 API).
4. **M2.4 frontend** — stats ribbon (reads existing snapshot + a small risk-score addition).
5. **M2.3 frontend** — condition checklist UI (reads the M2.3-backend snapshot field).

`depends_on` per story below makes this explicit.

---

## M2.1 — Per-setup expectancy → 4-pillar scorecard, stratified BY REGIME (backend)

### What
Add a scorecard that scores every setup on the **four pillars** — *risk per trade, win rate, risk:reward, sample size* — **stratified by regime**, plus the canonical `ComputedMetrics` (sharpe / sortino / maxdd / risk_score). Expose it via a new read-only endpoint. **Filter to the paper run** (`variant='live'`). Extend the existing journal service/repo/models — do **not** duplicate them.

### Why these are gaps (verified against source)
- `journal_repo.get_expectancy_by_setup()` / `get_expectancy_by_regime()` exist and are wired to `GET /hl/journal/summary`, but: (a) **no variant filter** — `shadow_trail` rows commingle with `live`; (b) **no `setup_id × regime` cross-cut**; (c) `get_expectancy_by_regime` **omits `win_rate`**; (d) **no `avg_win_R`/`avg_loss_R` split** (only combined `avg_realized_R`), so true R:R is not derivable; (e) **no per-trade R series**, so sharpe/sortino/maxdd cannot be computed from the AVG aggregations.
- `_attribution_where(since_ts, min_hold_sec)` is the shared WHERE builder — extend it with an optional `variant` param (keeps the churn filter intact).

### Decision fork (implementer picks — recommend **A**, document the choice in the PR)
**The scorecard stratifies "by regime" — but which regime, entry-time or close-time?**
- **A (recommended): stratify by `regime_at_entry`.** The pillar question is "how does this setup perform *in the regime it was triggered in*" — entry regime is the honest answer. `regime_at_entry` is already captured in memory + published + rehydrated; it is simply not persisted. **Cost:** a schema migration adding a `regime_at_entry TEXT` column to `hl_trade_journal` (+ `HL_JOURNAL_MIGRATIONS` tuple, mirroring the existing `variant`/`n_exits` pattern at `schema.py` line 285), threading `regime_at_entry` through `ClosedTrade` (`exits/trade_journal.py`) and `TradeJournal.close()` / `JournalEntry`, and populating it at `hl_executor_agent._open_journal_entry` (from `pos.regime_at_entry`) + `_close_journal_entry`. The scorecard `GROUP BY` uses the new column; old rows (null) fall into an `"unknown"` bucket.
- **B (smaller blast radius): stratify by the existing close-time `regime` column.** No schema change, no executor change. **Caveat to document:** a trade that entered in TRENDING and closed in RANGE is attributed to RANGE — misleading if regime flips mid-trade.

Pick one and state it. If A, the migration is the only schema change in M2 and must be reversible-safe (additive column, default null) and tested for idempotency (mirror `test_initialize_idempotent`). If B, add a one-line `# KNOWN DEBT` note in the service and the PR that the scorecard regime is close-time.

### The four pillars → concrete columns (sourced, no hardcoding)
| Pillar | Source |
|---|---|
| **Risk per trade** | `capital_usd * risk_pct` (max $ risk) and/or `r_unit` (stop distance) — both stored per row. Aggregate as `AVG(risk_pct)` and `AVG(capital_usd * risk_pct)`. |
| **Win rate** | `SUM(CASE WHEN realized_R > 0 THEN 1 ELSE 0 END)*1.0/COUNT(*)` — already in the setup query; add to the regime/cross-cut query too. |
| **Risk : reward** | **NEW**: `AVG(realized_R) WHERE realized_R > 0` (avg_win_R) and `AVG(realized_R) WHERE realized_R < 0` (avg_loss_R); R:R = `avg_win_R / abs(avg_loss_R)`. Also expose `avg_mae_R` / `avg_mfe_R` (already computed) as supporting excursion stats. |
| **Sample size** | `COUNT(*)` — already returned. |

### ComputedMetrics (canonical payload — see `scorecard_payload` section)
sharpe / sortino / maxdd / risk_score require the **ordered per-trade `realized_R` series** per (setup, regime). Add a query `get_trade_series_by_setup_regime(db, since_ts, variant, min_hold_sec) -> dict[(setup_id, regime), list[float]]` (or per-group list) ordered by `exit_ts_ms`. Compute sharpe/sortino/maxdd **off the critical path** in the service layer (pure Python, fail-safe → 0.0 when N < 2). Use SPEC/config defaults where a parameter is needed (e.g. risk-free = 0 for paper; do not hardcode a magic Sharpe annualization without noting it). `risk_score` 0–100 formula: implementer's choice, but it MUST be a pure function of available inputs (win_rate, R:R, maxdd, sample size) and documented; 3-band thresholds (safe/moderate/elevated) are config-able constants, not literals scattered in code.

### Files
- **EDIT** `src/storage/journal_repo.py` — add `variant` param to `_attribution_where`; add `win_rate` + `avg_win_R`/`avg_loss_R` to the regime query and a new `get_scorecard_rows()` (`GROUP BY setup_id, <regime_col>`) and `get_trade_series_by_setup_regime()`.
- **EDIT** `src/dashboard_api/services/hl/journal_service.py` — add `get_scorecard(db, since_ts, variant="live")`; keep `get_summary` unchanged (back-compat) or add an optional `variant` param defaulting to current behavior. Reuse `DEFAULT_CHURN_MIN_HOLD_SEC`. Compute ComputedMetrics here (or a small new `scorecard_service.py` if it grows past ~60 lines — implementer's call).
- **EDIT** `src/dashboard_api/models/hl_journal_models.py` — add `ScorecardRow` (setup_id, regime, the 4 pillars, sharpe, sortino, maxdd, risk_score, equity_R) and `ScorecardResponse` (rows + total_trades + since_ts + variant). Extend `RegimeExpectancy` with `win_rate` (additive, default 0.0). Keep snake_case (matches existing 1:1 SQLite mapping).
- **EDIT** `src/dashboard_api/routes/hyperliquid.py` — add `GET /hl/scorecard?since_ts=&variant=live` (thin handler mirroring `/hl/journal/summary` line 239; pass `fills.get_hl_db()`). Validate `since_ts >= 0` and `variant` ∈ {live, shadow_trail, all} (reject/normalize otherwise).
- **IF fork A:** **EDIT** `src/storage/schema.py` (add `regime_at_entry` column + migration tuple), `src/exits/trade_journal.py` (`ClosedTrade.regime_at_entry`, `JournalEntry`, `TradeJournal.open/close`), `src/agents/hl_executor_agent.py` (`_open_journal_entry` capture, `_close_journal_entry` pass-through, and `_record_shadow_outcome` for parity), `src/storage/journal_repo.py` `insert_journal_entry` INSERT column list.

### Acceptance
- `GET /hl/scorecard` returns `ScorecardResponse` with one row per (setup_id, regime) present in the journal, each carrying all four pillars + sharpe/sortino/maxdd/risk_score, computed only over `variant='live'` rows with the churn filter applied.
- By-regime stratification is present and correct: a setup that traded in two regimes yields two rows.
- `shadow_trail` rows do not affect `variant='live'` numbers (prove with a mixed-variant fixture).
- Endpoint is fail-safe: `db is None` or query error → empty `rows`, HTTP 200 (mirror `journal_service._empty`).
- Existing `GET /hl/journal/summary` behavior is unchanged for current callers.

### Test scenarios (`tests/unit/`, fakeredis/`:memory:` DB — mirror `test_hl_journal_repo.py` fixtures)
- `test_hl_journal_repo.py` (extend): scorecard query groups by (setup_id, regime); win_rate present on regime query; avg_win_R/avg_loss_R partition correctly (insert one +1R and one −0.5R LONG → avg_win_R=1.0, avg_loss_R=−0.5); **variant filter** — insert 2 `live` + 1 `shadow_trail` for the same setup, assert scorecard counts only the 2; churn filter still excludes sub-30s `reversal_signal`.
- `test_hl_scorecard_service.py` (new): sharpe/sortino/maxdd from a known R series (e.g. `[1,1,-1,2,-0.5]`) match hand-computed values; N<2 → 0.0 not crash; risk_score lands in the documented band for a known-good vs known-bad series; `db=None` → empty.
- Route test (extend the HL routes test): `GET /hl/scorecard` returns 200 + shape; `variant=all` includes shadow rows; negative `since_ts` rejected.
- **IF fork A:** `test_hl_trade_journal.py` — `ClosedTrade.regime_at_entry` round-trips through `close()`; `test_hl_journal_repo.py` — migration idempotent, old null rows bucket as `"unknown"`; executor test — `_open_journal_entry` stamps `pos.regime_at_entry`.
- Gate: `make test-hl` + `make test` (Polymarket unaffected) + `make lint`.

---

## M2.3 — "Why didn't it fire" per-condition status (backend)

### What
Publish, on each emitted signal, the per-condition diagnostic `{name, computed, target, met}` for every leaf the strategy evaluated, so the operator can see *which conditions passed/failed* at the current bar. Attach it to the `hl:signals` stream and surface it in the terminal snapshot (`HLSignalSummary`). UI is a separate story.

### Scope decision (lock this — keeps blast radius small)
**Conditions are published only for signals that FIRE** (this is the acceptance the Vision asks for: condition status *on* the signal). A full "near-miss when nothing fires" diagnostic (publishing conditions when all strategies return `None`) is **out of scope** — it needs a separate per-symbol diagnostic channel and a different publish trigger (`HLTAAgent._evaluate_strategies` when `fired` is empty). Flag it as a follow-up in the PR; do not build it here.

### Where (verified)
- `Signal` dataclass (`strategy/base.py` line 19) already has a free-form `metadata: dict` that all three strategies populate with the **computed** values (`ema9_5m`, `l2_imbalance`, `compression_pct`, …). `metadata` is currently **dropped** by `publish_signal()` (never serialized). The target (threshold) and the bool (met) are not captured.
- Thresholds are **strategy instance attributes** (`self._imbalance_min=0.10`, `self._z_threshold=1.5`, `self._compression_ratio=0.70`, etc.), sourced from the strategy config dict (`scripts/run_hl._DEFAULT_STRATEGY_CONFIG`), **not** `config/defaults.yaml`. The `target` in each condition MUST be the live instance attribute, not a literal — so the panel reflects config changes.
- Each strategy's regime gate (`volatility_lockout`, `is_trend`/`is_range`) is the most diagnostic check (it decides whether entry logic runs at all). Include those conditions too, using the values already evaluated in `on_bar`.

### How (light — implementer decides exact shape)
- Add `entry_conditions: list[dict] | None = None` (or a small `ConditionStatus` dataclass list) to `Signal`. Each entry: `{name: str, computed: float|None, target: float|None, met: bool}`. Build it in each strategy's `on_bar()` at the point `Signal(...)` is constructed, from local variables — **no new feature reads**.
- In `publish_signal()`: `if signal.entry_conditions: fields["entry_conditions"] = json.dumps(signal.entry_conditions)` before `stream_add`. Omit the field entirely when absent (old path). One `json.dumps` of plain scalars — cannot raise, no I/O.
- In `terminal._latest_signal()` (line 62): parse `fields.get("entry_conditions")` with `json.loads` wrapped in try/except → `[]` on failure; add as `entryConditions` key.
- `HLSignalSummary` (`hl_terminal_models.py` line 58): add `entryConditions: list[HLConditionCheck] | None = None` where `HLConditionCheck(BaseModel)` = `{name, computed: float|None, target: float|None, met: bool}`. Optional + default None → fully backward-compatible; flows through `/hl/bootstrap` and `/hl/stream` automatically.

### Acceptance
- Each of the three strategies, when it returns a `Signal`, attaches `entry_conditions` covering its regime gate + each entry leaf, with `target` equal to the live instance attribute and `met=True` for every condition (a fired signal means all passed — the value of this view is showing the operator the *thresholds and computed values* at entry, and it becomes a near-miss tool once the follow-up lands).
- `hl:signals:{symbol}` stream entries carry an `entry_conditions` JSON field when present; absent when a strategy emits no conditions (back-compat).
- `GET /hl/bootstrap` and the SSE snapshot expose `signals.entryConditions`; the risk agent and `HLSignalSource` are unaffected (field ignored).
- **No measurable change** to critical-path behavior: no new Redis reads in `on_bar`/`publish_signal`; existing TA/strategy tests still pass unchanged.

### Test scenarios
- `tests/unit/test_strategy_*.py` (or the existing strategy tests): a firing trend/MR/breakout signal carries `entry_conditions`; each condition's `target` equals the configured instance attribute (assert `imbalance_min`/`z_threshold`/`compression_ratio` flow through, NOT a literal); `met` is True for all on a fired signal.
- `tests/unit/test_strategy_base.py` (publish): `publish_signal` writes `entry_conditions` as JSON when set, omits it when None; round-trips via `json.loads`; a signal with no conditions produces the identical field set as before (regression).
- Snapshot/terminal test: `_latest_signal` surfaces `entryConditions` from a stream entry; malformed JSON → `[]` (fail-safe); absent field → None.
- Backward-compat: `HLSignalSource.get_signals()` ignores the new field (existing risk tests untouched).
- Gate: `make test-hl` + `make lint`.

---

## M2.2 — Strategy leaderboard (frontend, net-new)

### What
A leaderboard panel showing **RANK / EQUITY / RETURN% / SHARPE / MAXDD** per strategy, with a **stable colour per strategy derived from `hash(setup_id)`**, sortable, reading the **M2.1 scorecard API**. No equivalent component exists — net-new.

### Where / data flow
`GET /hl/scorecard` → new `getHLScorecard(sinceTs?)` in `frontend/api/hyperliquid.ts` (via `apiGet`, never raw fetch) → new `useHLScorecard` hook (thin `useFetch` wrapper, ~30s poll, mirror `useMetrics.ts`) → new `StrategyLeaderboardPanel.tsx`. Add Zod `hlScorecardRowSchema` + `hlScorecardResponseSchema` to `frontend/schemas/hyperliquid.ts` mirroring the Pydantic models **exactly** (snake_case field names).

The scorecard is per (setup_id, regime). The leaderboard is **per strategy** — the panel aggregates rows by `setup_id` (sum/weight EQUITY across regimes; the API may also expose an "all regimes" rollup row — implementer decides whether to roll up client- or server-side, prefer server-side if cheap). Map columns: EQUITY = `equity_R` (Σ realized_R), RETURN% = a documented function of equity_R vs risk (or leave as R if % is ambiguous in paper — state the choice), SHARPE = `sharpe`, MAXDD = `maxdd`.

### Reuse / new
- **REUSE** `Card`/`CardHeader`/`CardContent`/`CardTitle` (`.terminal-panel` glass inherited), `StatTile` for numeric cells, `Badge` for rank. **REUSE** raw CSS variables (`--color-success`/`--color-danger`/`--color-accent` etc.) — there is no "Fable" package; tokens are CSS vars in `frontend/index.css`.
- **NEW** `frontend/components/hyperliquid/StrategyLeaderboardPanel.tsx`, `frontend/hooks/useHLScorecard.ts`, schema + api additions.
- Stable colour: small pure `colorForStrategy(setupId)` helper hashing the id to a hue (deterministic). Document the hash; same setup_id → same colour across renders.

### Mount
Right rail of `HyperliquidTerminalView.tsx`, **flat/no-position branch** (line 116–128), beneath `OrderTicketPanel`. (A `TerminalDock` "Performance" tab is an acceptable alternative — implementer's call; right rail is simpler and matches the recon.) **MUST** add the new hook to `vi.mock(...)` in `HyperliquidTerminalView.test.tsx` or the view suite breaks.

### Acceptance
- Panel renders RANK / EQUITY / RETURN% / SHARPE / MAXDD columns from the scorecard API.
- Each strategy row has a stable hash-derived colour (same id → same colour; assert determinism).
- Sortable by at least SHARPE and EQUITY; documented fallback sort (EQUITY/equity_R) when SHARPE is null/N<2.
- Empty/loading/error states render without crashing (no rows → friendly empty state).
- Sign-based tone: positive EQUITY/SHARPE success tone, negative danger tone.

### Test scenarios (co-located `*.test.tsx`, vitest, fixture-driven — mirror `EntryReadinessCard.test.tsx`)
- `StrategyLeaderboardPanel.test.tsx`: renders rows from a fixture scorecard; columns present; `colorForStrategy('hl_trend_continuation')` deterministic across two calls and differs from another id; negative sharpe → danger tone; empty rows → empty state; click a sortable header reorders.
- `useHLScorecard.test.ts`: `vi.mock` the api module, `renderHook`, assert it calls `getHLScorecard` and returns `{data,error,loading}` (mirror `useHLStream.test.ts` pattern).
- `HyperliquidTerminalView.test.tsx`: add the `useHLScorecard` mock; assert the panel title renders in the flat branch.
- Gate: `npm run test:ui` (from repo root).

---

## M2.4 — Always-visible portfolio stats ribbon (frontend)

### What
An always-visible ribbon with **hero P&L numbers + a 0–100 risk score in a 3-band colour** (safe / moderate / elevated), so portfolio health is glanceable.

### Where / decision
- **Do NOT modify `SystemRibbon.tsx`** — it is the *alert* ribbon (halt/pause/connection) and returns `null` when nominal; its null-on-nominal contract is asserted in `SystemRibbon.test.tsx`. The stats ribbon is a **separate, always-rendered** `PortfolioStatsRibbon.tsx`.
- Hero numbers come from data already in the snapshot/hooks: day P&L (`useHLDailyPerformance().data.summary.netPnlUsd`, already wired in the view at line 149), realized PnL / unrealized from the account/position state in the stores. **No new Redis writes.**
- **Risk score**: prefer reading the M2.1 scorecard's portfolio-level risk_score if M2.1 exposes one cheaply; otherwise compute a lightweight client-side 0–100 from snapshot signals already present (`systemStatus.circuitBreaker.consecutiveRejects`, `signals.signalAgeSec`, halted/paused flags, day P&L sign). The formula is the implementer's choice but MUST be pure, documented, and produce a 3-band classification with config-able thresholds. (If a server-side `risk_score` is the single source of truth, prefer wiring it through the snapshot or scorecard rather than duplicating the formula on the client — note which you chose.)

### Reuse / new
- **REUSE** `StatTile` (its `tone` prop = the 3-band colour directly: success/neutral/danger; `accent` available). **REUSE** CSS-var tokens.
- **NEW** `frontend/components/hyperliquid/PortfolioStatsRibbon.tsx`; mount in `HyperliquidTerminalView.tsx` between `TerminalHeader` and `SystemRibbon` (lines ~77–79) — always rendered (no null-on-nominal).

### Acceptance
- Ribbon is always visible (renders in nominal state, unlike SystemRibbon).
- Shows hero P&L number(s) and a 0–100 risk score with a clear 3-band colour mapping.
- 3 bands assert distinct tones at representative scores (e.g. 20→safe/success, 55→moderate/neutral, 85→elevated/danger).
- Degrades gracefully when account/performance data is null (em-dash / 0, no crash).

### Test scenarios
- `PortfolioStatsRibbon.test.tsx` (mirror `SystemRibbon.test.tsx` fixture style): renders hero P&L from a fixture; risk-score band colour switches at the documented thresholds; null data → fallback display; positive vs negative P&L tone.
- `HyperliquidTerminalView.test.tsx`: assert the ribbon is present unconditionally (and SystemRibbon still null-on-nominal — do not regress that test).
- Gate: `npm run test:ui`.

---

## M2.3-UI — Condition checklist (frontend)

### What
Render the `entryConditions` list (from the M2.3-backend snapshot field) as a per-condition checklist (computed vs target vs met) so the operator sees *why a signal did/didn't fire* at the current bar.

### Where / reuse
- **EXTEND `EntryReadinessCard.tsx`** (mounted in the flat branch, line 118) — add a conditions sub-section **below** the existing `_Row` list and the `lastRejectReason` block, gated on `signals?.entryConditions?.length`. New internal `_ConditionRow` (check/x icon by `met`, name, `computed` with value, `target` threshold). When the list is null/empty, render nothing → **zero visual regression**.
- Optionally also extend the **orphaned** `SignalsMetricsPanel.tsx` (not currently mounted — note it in the PR; primary surface is `EntryReadinessCard`). Do not introduce a new mount for it as part of this story unless trivial.
- Add `entryConditions` to the Zod schema: `hlConditionCheckSchema` + `entryConditions: z.array(hlConditionCheckSchema).nullish()` on `hlSignalSummarySchema` (`frontend/schemas/hyperliquid.ts` line 89). It flows through `applyHyperliquidSnapshot` → `useSignalStore.signals` automatically (already maps `snapshot.signals` wholesale, store line 154) — **no store change needed**.

### Acceptance
- When `signals.entryConditions` is present, `EntryReadinessCard` shows one row per condition with met-state icon, computed value, and target threshold.
- When absent/empty, the card renders exactly as today (regression-safe).
- Schema is backward-compatible (nullish) — existing snapshots without the field still parse.

### Test scenarios
- `EntryReadinessCard.test.tsx` (extend): a signal fixture with `entryConditions` renders the checklist rows + met icons + target values; a fixture without it renders unchanged (snapshot of the existing rows); empty array → no checklist section.
- Schema test (if a schema test file exists): `hlSignalSummarySchema` parses a payload with and without `entryConditions`.
- Gate: `npm run test:ui`.

---

## Canonical scorecard payload (the dict shape M2.1 returns; M2.2 reads)
Per the Vision `ComputedMetrics` (line 175) + four pillars (line 65). Snake_case to match SQLite/Pydantic 1:1. One object per (setup_id, regime):

```
ScorecardRow = {
  "setup_id": str,            # e.g. "hl_trend_continuation"
  "regime": str,              # "TRENDING" | "RANGE" | "VOLATILE" | "unknown"  (entry-regime under fork A)
  # --- pillar 1: risk per trade ---
  "avg_risk_pct": float,      # AVG(risk_pct)
  "avg_risk_usd": float,      # AVG(capital_usd * risk_pct)
  # --- pillar 2: win rate ---
  "win_rate": float,          # SUM(realized_R>0)/COUNT(*)
  # --- pillar 3: risk:reward ---
  "avg_win_R": float,         # AVG(realized_R) WHERE realized_R > 0
  "avg_loss_R": float,        # AVG(realized_R) WHERE realized_R < 0  (<= 0)
  "rr_ratio": float,          # avg_win_R / abs(avg_loss_R), 0.0 if no losers
  "avg_mae_R": float,         # supporting excursion stat (already stored)
  "avg_mfe_R": float,
  # --- pillar 4: sample size ---
  "count": int,               # COUNT(*)
  # --- canonical ComputedMetrics (off-path, from ordered realized_R series) ---
  "equity_R": float,          # SUM(realized_R) — leaderboard EQUITY
  "avg_realized_R": float,    # AVG(realized_R) — expectancy
  "sharpe": float,            # mean/stdev of R series; 0.0 if N<2
  "sortino": float,           # mean/downside-stdev; 0.0 if N<2
  "maxdd": float,             # max drawdown of cumulative-R curve (>= 0, in R)
  "risk_score": float         # 0..100, pure documented fn(win_rate, rr_ratio, maxdd, count); 3-band
}

ScorecardResponse = {
  "rows": list[ScorecardRow],
  "total_trades": int,        # Σ count over rows
  "since_ts": int | None,
  "variant": str              # "live" (paper run) by default
}
```
Notes for the implementer: `variant="live"` means the **main paper-execution path** in this codebase (NOT real money; the only other value is `"shadow_trail"`). Document this in the model docstring. Pre-2026-06-12 rows have ~10× understated `realized_R` (R-unit cutover, `trade_journal.py` line 12) — the scorecard should default `since_ts` to the cutover epoch **or** the PR must state that spanning the cutover skews R aggregates (recommend: let the caller pass `since_ts`, and have the UI default to the current paper session).

---

## Test plan (whole epic)
- **Backend:** `make test-hl` after each backend story; `make test` (full, incl. Polymarket) before merge to prove the shared-package edits (`keys.py` if touched, `schema.py` migration) don't break the other track; `make lint` throughout. New/extended files: `tests/unit/test_hl_journal_repo.py`, `tests/unit/test_hl_scorecard_service.py` (new), `tests/unit/test_hl_trade_journal.py` (fork A), the HL routes test, and the strategy/publish tests for M2.3. Use `:memory:` `DatabaseManager` + the existing `_closed(...)` ClosedTrade factory; fakeredis for any Redis. **No raw pytest** — Makefile sets `PYTHONPATH=src`.
- **Frontend:** `npm run test:ui` (vitest, repo root). New co-located `*.test.tsx`/`*.test.ts` for the leaderboard panel + hook, the stats ribbon, and the extended `EntryReadinessCard`. Every new hook added to `HyperliquidTerminalView` MUST be added to that view test's `vi.mock` block.
- **Critical-path proof (M2.3):** assert no new Redis read appears in `on_bar`/`publish_signal` (the conditions are built from local vars + one `json.dumps`); existing strategy + `HLSignalSource` + risk-agent tests must pass unmodified (proves the stream-field addition is ignored downstream).
- **No live engine / no docker / no mutating git** — unit + lint only, per task constraints.

## Risks
- **Regime-attribution semantics (M2.1 fork).** Stratifying by close-time regime (fork B) misattributes trades whose regime flipped mid-trade; fork A (regime_at_entry) is correct but adds a schema migration touching the executor write path. Wrong choice → the scorecard the allocator reasons from is subtly misleading. Mitigation: pick A and migrate, OR pick B and label it KNOWN DEBT in the service + PR.
- **R-unit cutover (2026-06-12).** Mixing pre/post-cutover rows in R aggregates understates pre-cutover trades ~10×. Mitigation: default the scorecard window to the current paper session / cutover epoch; never silently aggregate across it.
- **Variant leakage.** Forgetting the `variant='live'` filter pollutes every pillar with shadow-arm outcomes. Mitigation: default the new query to `variant='live'`; explicit mixed-variant test.
- **Small sample / unstable metrics.** Sharpe/sortino/maxdd are noise at low N (the journal currently holds tens of trades; net-negative both recent days per session memory). Mitigation: 0.0 for N<2, surface `count` prominently, leaderboard fallback-sorts by EQUITY when SHARPE is null; the PR should not over-claim edge.
- **Critical-path regression (M2.3).** Any accidental Redis read or exception in `on_bar`/`publish_signal` adds latency/failure to the <1s deterministic path. Mitigation: build conditions from local vars only; single non-raising `json.dumps`; keep `metadata` handling unchanged; regression-test that existing strategy tests are untouched.
- **Shared-schema migration breaks Polymarket.** The `regime_at_entry` migration edits `storage/schema.py` (shared). Mitigation: additive nullable column + `HL_JOURNAL_MIGRATIONS` tuple only; run `make test` (full) not just `make test-hl`; idempotency test.
- **View test fragility.** Adding `useHLScorecard` to the view without mocking it in `HyperliquidTerminalView.test.tsx` breaks the suite. Mitigation: add the mock in the same PR.
- **risk_score divergence (M2.4 vs M2.1).** If both the ribbon and the scorecard compute a risk_score with different formulas, they will disagree on screen. Mitigation: single source of truth — compute server-side in M2.1 and thread through, or keep the ribbon score explicitly distinct (session-health) and labelled as such.
