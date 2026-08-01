# Brief: A2 — Journal writes net-of-fee truth (net_pnl, net_R, fee_usd populated)
**Spec:** N/A (Notion story 252 — Net-Edge Reset Phase A) · https://app.notion.com/p/3a58d7681ede81e992b1d7942fc6388a
**Date:** 2026-07-23  **Track:** HL  **Isolation:** branch (stacked on `hl-a1-honest-paper-costs`)
**Slug:** hl-a2-journal-net-truth
**depends-on:** A1 (committed `0b6e6d2` on the parent branch — honest per-leg fee+slippage). **blocks:** A3 (allocator net tilt), A4 (dashboard/EOD net).
**edge-gate:** n/a (measurement infra, not a strategy).

## Goal (1–3 sentences)
Populate the net-of-fee columns on `hl_trade_journal` for LIVE paper closes — `fee_usd`, `funding_usd`, `net_pnl_usd`, `net_realized_R` (net R) — reusing A1's honest `_paper_close_accounting` as the single cost owner, and flag every row's `accounting_source` so measured and estimated never mix. Add a one-off backfill that restates the historical live journal rows (net columns currently NULL) at the honest rate, flagged `estimated`. **Out of scope:** exchange-measured fills (paper only today), funding beyond A1's estimate (B2 owns funding), any change to the backtest net path or the promotion gate, allocator/dashboard reads (A3/A4).

## Acceptance criteria (from Notion story 252, verbatim intent)
- 100% of newly closed LIVE trades have non-null `fee_usd`, `net_pnl_usd`, `net_realized_R` on their `hl_trade_journal` row.
- Property (parametrized across exit types + both sides): `net_realized_R == net_pnl_usd / (r_unit * size)` AND equivalently `net_realized_R == realized_R − cost_in_R`, where `cost_in_R = (gross_pnl_usd − net_pnl_usd) / (r_unit * size)`.
- Fee is summed across ALL exit-ladder legs, not entry+final only — verified on a 3-leg TP-ladder fixture: journal `fee_usd == taker_bps × size × (entry_px + vwap_exit_px)` (which, by linearity of a constant per-leg bps, equals Σ per-leg fees at their rung prices — no double charge).
- Historical live journal rows are restated by a backfill script, flagged `accounting_source='estimated'`; a query separates estimated from measured.
- Shadow (`variant='shadow_trail'`) rows are UNCHANGED (net columns stay NULL — counterfactual arm).
- `make test-hl` green; cross-track `make test` green; `make lint` clean.

## Verification checklist (for human + /review)
- [ ] `test_hl_journal_net_truth.py::test_closed_trade_new_fields_default_none` — dataclass defaults
- [ ] `::test_insert_roundtrips_net_columns` — journal_repo INSERT/SELECT of the 3 new columns
- [ ] `::test_migration_adds_columns_to_legacy_table` — HL_JOURNAL_MIGRATIONS idempotent ALTER
- [ ] `::test_close_populates_net_fields[...]` — executor live close writes non-null net fields (fakeredis + tmp DB)
- [ ] `::test_net_R_identity[...]` — the property, parametrized (long/short × stop/target/reversal)
- [ ] `::test_three_leg_ladder_fee_is_full_sum` — fee == bps×size×(entry+vwap)
- [ ] `::test_shadow_rows_unchanged` — shadow close leaves net NULL
- [ ] `test_backfill_hl_journal_net.py::*` — restates NULL-net rows, flags estimated, idempotent, dry-run default
- [ ] Track boundary: all edits are HL (`src/exits`, `src/agents`, `src/storage`, `scripts`) — no `contracts` import in HL files.

## Files to modify
- `src/exits/trade_journal.py` — add `fee_usd`, `funding_usd`, `accounting_source` fields to `ClosedTrade` (default None); update module docstring (net columns now populated for live paper rows, not backtest-only).
- `src/storage/schema.py` — add `fee_usd REAL`, `funding_usd REAL`, `accounting_source TEXT` to `HL_TRADE_JOURNAL_TABLE`; append the three to `HL_JOURNAL_MIGRATIONS`; update the block comment above the table (live rows now populate net_realized_R/net_pnl_usd).
- `src/storage/journal_repo.py` — extend `insert_journal_entry` INSERT column list + values with the three new fields.
- `src/agents/hl_executor_agent.py` — new fail-safe helper `_journal_net_fields(trade_id, closed) -> dict` (reuses `_paper_close_accounting` + reads `size` from the trade-log hash; returns fee/funding/net_pnl/net_R/accounting_source, `{}` on any error); wire it into `_close_journal_entry` via `dataclasses.replace` for the LIVE close path only. Shadow path (`_persist_shadow_outcome`) untouched.

## Files to create
- `scripts/backfill_hl_journal_net.py` — restate historical live journal rows. Join `hl_trade_journal` (variant='live', net_pnl_usd IS NULL) ↔ `hl_fills` (size, entry fill_px) on trade_id; compute estimated fee/slippage/net at the honest owner bps; UPDATE net_pnl_usd/net_realized_R/fee_usd/funding_usd + accounting_source='estimated'. Dry-run default; `--yes` to write; `--db <path>` (default canonical `data/hl_trading.db`). Idempotent (only NULL-net rows).
- `tests/unit/test_hl_journal_net_truth.py`
- `tests/unit/test_backfill_hl_journal_net.py`

## Files to delete
- none

## New interfaces
- `ClosedTrade.fee_usd: float | None`, `.funding_usd: float | None`, `.accounting_source: str | None` (default None).
- `HLExecutorAgent._journal_net_fields(trade_id: str, closed: ClosedTrade) -> dict` (fail-safe → `{}`).
- `scripts/backfill_hl_journal_net.py: backfill_journal_net(db, *, dry_run=True) -> dict` (returns `{scanned, restated, skipped}`).
- `hl_trade_journal` columns: `fee_usd`, `funding_usd`, `accounting_source`.

## Test plan
- TDD: write `test_hl_journal_net_truth.py` + `test_backfill_hl_journal_net.py` first (red), then implement.
- Fixtures: `fakeredis` for the executor Redis, `tmp_path` SQLite via `DatabaseManager`, `hl_fills_repo.initialize` to build both tables.
- Property test computes expected net independently from the fixture inputs (never re-derives from the code under test).
- Cost owner: assert `fee_usd` uses `TAKER_FEE_BPS_PER_LEG` (grep-pin already covered by A1's one-owner test; here assert the journal value equals the owner-derived number).

## Do not touch
- `src/backtest/*` net path, `src/research/*` promotion gate (run-scoped, variant `bt_*` — live rows never leak in).
- `hl_fills` accounting (A1 owns; already populated) — A2 reads size from it, does not rewrite it.
- Shadow A/B (`variant='shadow_trail'`) rows.

## Pre-conditions / notes
- `hl_trade_journal` already has `net_realized_R` + `net_pnl_usd` columns (backtest-only until now). A2 makes LIVE rows populate them — additive; existing consumers read `hl_fills.net_pnl_usd`, not journal net, so nothing breaks.
- The journal row has NO `size` column; `size` (full original) lives on the entry `hl_fills` row → both the executor helper and the backfill read it from there.
- Linearity: hash `size` stays full + exit at `vwap` ⇒ `_paper_close_accounting` fee already equals the per-leg ladder sum. Do NOT also charge fees at `_fill_tranche` (would double count).
- `net_realized_R` denom guard: `r_unit * size <= 0` ⇒ leave `net_realized_R` None but still persist `net_pnl_usd` (mirrors the backtest `r_distance <= 0` edge case).
