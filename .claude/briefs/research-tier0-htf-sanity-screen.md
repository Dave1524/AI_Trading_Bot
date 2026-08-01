# Brief: Tier 0 — HTF cost-sensitivity sanity screen (thesis triage, zero promotion weight)

**Date:** 2026-06-26   **Verify:** `make test-hl` + `make lint` green (the screen adds a runner, not engine behaviour)
**Spec:** `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` · harness = `src/backtest/`, `scripts/run_backtest.py`

> **What this is:** the cheapest kill/keep funnel ahead of the expensive promotion path. It runs the EXISTING
> Yahoo (Track B, gates-OFF) harness across the timeframe ladder at honest cost, and outputs a triage table:
> which `(strategy × timeframe)` pairs still clear PF after fees, and which die. **Quant ruling (binding):
> Yahoo data is a THESIS SCREEN ONLY — zero promotion weight.** Nothing here promotes anything. Survivors
> become the candidate set for the K pre-registration and the CPCV/archive verdict (Tier 2), which is the
> only path that carries promotion weight.

## Why (confirmed against code + the expert passes this session — do not re-derive)

1. **The harness already produces net-of-fee P&L today.** `PipelineBacktester` accrues taker fee, slippage
   and funding into the equity curve; `run_backtest.py` exposes `--taker-fee-bps` / `--slippage-bps`. No build
   needed to get a net number — only a sweep wrapper + an honest cost matrix.
2. **The cost assumption was wrong in the dangerous direction.** Harness default taker = **2.5 bps/leg**
   (`run_backtest.py:66`), but the SME doc-verified HL **base-tier taker = 4.5 bps/leg**. Honest all-in is
   `4.5 + 3.5 slip = 8 bps/leg = 16 bps round trip`, vs the documented 12 bps floor. At a gross edge of
   ~+1.7 bps/trade, a 4 bps RT error decides pass/fail. This screen runs BOTH cost assumptions so the
   sensitivity is explicit — and gives Dave the data to rule on the 12→16 governance change.
3. **HTF GO verdicts already exist @ 1d** (`hl_range_reversion`, `hl_v_reversal`, `hl_ewmac`, Track B,
   gates-OFF) but only at one timeframe and at the old 2.5 bps cost. The open question is *where on the
   ladder* (15m / 1h / 4h) the edge survives honest fees — and whether the live 1m bleeder
   (`hl_trend_continuation`) clears at ANY higher timeframe.
4. **Journal R is gross; read the verdict off net equity.** `hl_trade_journal.realized_R` excludes fees,
   slippage AND funding (confirmed live + backtest). The triage MUST rank on net-of-fee P&L / PF from the
   equity curve, never on journal R. (Funding-in-journal is a separate fix; out of scope here.)

## Acceptance criteria

1. **Sweep runner** (`scripts/run_tier0_screen.py` or equivalent) that drives `run_backtest.py` over the run
   matrix below and collects each cell's net P&L, Profit Factor, trade count `N`, win rate, and max DD into a
   single results table (CSV under `data/research/tier0/` + a printed summary). It SHOULD reuse the existing
   entry point, not re-implement the backtester.
2. **Run matrix:**
   - **Strategies:** `hl_trend_continuation` (the live 1m bleeder — does it survive re-basing?),
     `hl_range_reversion`, `hl_v_reversal`, `hl_ewmac` (the existing 1d GO strategies — do they hold lower
     on the ladder?).
   - **Timeframes:** `15m`, `1h`, `4h` (1d already verified — include as the control row).
   - **Cost scenarios:** **A = 12 bps** (`--taker-fee-bps 2.5 --slippage-bps 3.5`, current documented floor)
     and **B = 16 bps** (`--taker-fee-bps 4.5 --slippage-bps 3.5`, SME base-tier honest). Optionally a third
     **C = staking** (`--taker-fee-bps 3.8`, Silver-tier 15% discount) to show whether staking rescues a
     near-miss.
   - **Symbols:** BTC, ETH (pooled report; per-symbol breakdown retained). Source = `yahoo`, gates-OFF.
   - **Window:** the longest Yahoo history available per timeframe (state the start/end actually used).
3. **Triage table — the deliverable.** One row per `(strategy × timeframe × cost)` with PF, net P&L, `N`,
   and a kill/keep flag against **PF ≥ 1.5** (the ratified bar). A pair is a **KEEP** only if it clears PF≥1.5
   at cost scenario **B (16 bps)**; clears only at A = **MARGINAL**; clears only with staking (C) = **STAKING-
   DEPENDENT**; else **KILL**. Print the survivor set explicitly.
4. **Honesty annotations on the output** (so it can never be mis-read as promotion evidence):
   - Header banner: "THESIS SCREEN — Yahoo gates-OFF — ZERO promotion weight. Promotion requires
     Tier 2 (CPCV + L2 archive + VPIN). See RESEARCH-001 §5."
   - Flag every cell where `N` is below the quant's min sample (3,000) as **UNDERPOWERED** — most HTF/Yahoo
     cells will be; that's expected and is precisely why this is a screen, not a verdict.
5. **No live-path change, no engine import.** Pure research runner. `make test-hl` + `make lint` stay green.

## Out of scope (do NOT pull forward)

- CPCV, uniqueness weighting, DSR, MC ruin, the synthetic GARCH ensemble — that is the Tier 2 verdict.
- L2 / archive replay, VPIN — promotion-weight only; lives in Track A.
- The 12→16 bps cost-floor doc change (pending Dave's separate governance OK — this screen *informs* it).
- Adding `funding_usd` to the journal, stop-fill modelling alignment — separate correctness brief.
- Any parameter tuning. Theory-justified defaults only; the tunable surface is pre-registered in the K doc.

## Hand-off

The **survivor set** from criterion 3 is the input to `Docs/Research_Specs/RESEARCH-001-K-trial-preregistration.md`
— only survivors get a declared trial budget, which keeps the DSR `SR₀` hurdle reachable. Killed pairs are
recorded (in the registry) but carry no trials.
