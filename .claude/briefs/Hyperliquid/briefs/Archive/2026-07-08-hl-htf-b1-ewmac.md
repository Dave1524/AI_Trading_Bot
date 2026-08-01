# Brief: EWMAC HTF trend plugin — SUPERSEDED (shipped 2026-06-23/24); residual = docstring drift fix
**Spec:** HTF re-basing epic Phase B1 (`hl-htf-rebasing-epic.md`)  **Track:** HL  **Date:** 2026-07-05
**Notion:** N/A
**Isolation:** inline — single-file, comment-only, zero behaviour change  **Slug:** hl-htf-b1-ewmac

> **This version supersedes the 2026-06-23 B1 brief at this path.** The work that brief specced is
> **SHIPPED and live** — do not re-implement any of it. Verified 2026-07-05 against the repo
> (see evidence below). The only implementation-ready work remaining is a stale-docstring fix.

## Shipped-state evidence (verified 2026-07-05 — do not re-spec)

| Original B1 exit criterion | Status | Evidence |
|---|---|---|
| Registered plugin | ✅ SHIPPED | `src/strategy/plugins/ewmac.py` (`EWMACStrategy(BaseStrategy)`, `@register(_META)`, `setup_id="hl_ewmac"`); imported by `src/strategy/plugins/__init__.py:25` |
| Bidirectional LONG+SHORT | ✅ SHIPPED | forecast sign drives `Side.LONG`/`Side.SHORT`; tests `test_rising_trend_fires_long` / `test_falling_trend_fires_short` |
| Harness-validated net-of-cost GO incl. 1d-2022 bear proxy | ✅ SHIPPED | DOC-004:1161–1189 verbatim table — 64/256 GO @ 1d (BTC bear +$236/Sharpe +0.79, ETH OOS +$287/+0.98, both net of 12 bps); 16/64 and 48/192 explicitly NO-GO (bear-negative) |
| Registered at the GO interval | ✅ SHIPPED | `StrategyMeta.bar_interval="1d"`, `family="trend"`, `valid_regimes=(REGIME_TRENDING,)`; `test_ewmac_bound_to_go_interval` pins it |
| Live-enabled + allocator-governed | ✅ SHIPPED | `scripts/run_hl.py:49` in `strategies_enabled` ("ENABLED 2026-06-23"); `hl_default_risk_config.py:262,272` regime rules; `allocator/deterministic.py:30` + `allocator/families.py:31` |
| GO recorded in DOC-004 | ✅ SHIPPED | DOC-004 §"[2026-06-23] — HTF re-basing Phase B1 — EWMAC" |
| Deployed | ✅ SHIPPED | epic merge `69f2530` (DOC-004:1214); DOC-004:1223 (2026-06-24 HTF-backfill deploy that warmed EWMAC live — live-verified `hl:closed_candles`/`hl:features:*:1d:latest`) |
| Test coverage | ✅ SHIPPED | 21 tests in `tests/unit/test_hl_ewmac.py`: crossover long/short, vol-scaling, no-signal-in-chop, warmup silence, HTF one-close-per-bar, stop hints, `seed_rolling_state` warmup (added by `56c69bf` after the ~8-months-to-warm production gap) |

Commits: `b317835` (feat, GO @ 1d 64/256) · `56c69bf` (warmup seeding fix) · merge `69f2530`.
Every test scenario the original brief demanded (crossover long/short, HTF-only firing, no-signal in
chop, net-of-fee harness expectancy) exists and is green — the edge gate for B1 was **passed and
recorded**, not skipped.

## Remaining problem (the only in-scope work)

The module docstring of `src/strategy/plugins/ewmac.py` (lines ~35–39) still claims the plugin is
"registered-but-dormant", at `bar_interval="1m"`, and "NOT in any live `strategies_enabled`" — all
three are false since the landing commit itself. On a live trading strategy file this is dangerous
drift: a future reader (human or agent) could conclude EWMAC is safe to modify or re-enable
"for the first time".

## Expected behaviour

- The module docstring accurately states: shipped + live-enabled since 2026-06-23, GO @
  `bar_interval="1d"`, speed pair 64/256, decisive 1d-2022 bear proxy positive on both symbols, and
  points at the DOC-004 B1 verdict section as the authority.
- Zero behaviour change: no code statement modified, no config value touched, no test edited.

## Test scenarios

- `make test-hl` green, unchanged count (docstring edits cannot move tests — this is the proof of
  zero behaviour change).
- Grep check: no remaining occurrence of "dormant" / `"1m"` claims in the ewmac.py module docstring.

## SOLID mapping

Exempt — docs-only, single-file, no design surface.

## Files to modify
- `src/strategy/plugins/ewmac.py` — module docstring only (correct the stale dormant/1m/not-enabled claims).

## Files to create
- None.

## Verification
- verify: `make test-hl` (must stay green, unchanged failures = none)
- extra-gates: `make lint`
- harness: **N/A — no strategy behaviour change.** The B1 harness gate was already passed and is
  recorded in DOC-004:1161–1189. Any FUTURE change to EWMAC behaviour or config (speed pairs,
  `ewmac_forecast_threshold`, interval, regime rules) is a NEW strategy/edge brief and MUST re-clear
  `python scripts/run_backtest.py --strategy hl_ewmac --source yahoo` net of 12 bps (incl. the
  1d-2022 bear proxy on both symbols) before any live enablement — that bar does not lapse because
  B1 once passed it.
- retries: 0 — stop on first red.

## Do not touch
- Any executable line of `ewmac.py`; `scripts/run_hl.py`; `src/risk/hl_default_risk_config.py`;
  the allocator modules; `tests/unit/test_hl_ewmac.py`. No `contracts` import (HL file).

## Pre-conditions / notes
- Optional follow-up (out of scope, operational not code): a per-strategy live-fill soak read for
  `hl_ewmac` since 2026-06-24 (~11 daily closes so far) — journal query `variant='live'`,
  `setup_id='hl_ewmac'` via `/monitor` or the EOD analysis. No such artifact exists yet; DOC-004's
  "paper-soak" line predates the deploy.
- If `/implement` finds the docstring already corrected, close this brief as a no-op — the
  supersession record above is the brief's real payload.
