# RESEARCH-001 — Meta-Labeling Research Factory

**Status:** RATIFIED (2026-06-25) · governing spec for the HL quant overhaul
**Track:** Hyperliquid · research-only (`variant=bt_*`) until the promotion gate passes
**One-line:** Replace 1-minute trial-and-error scalping with a versioned research
assembly line — information-driven sampling → triple-barrier labeling → a
meta-labeling sizing model — validated under purged cross-validation and promoted
to live only after a Deflated-Sharpe + risk-of-ruin gate.

> This document records **every parameter choice and hypothesis** so we can compute an
> honest Deflated Sharpe Ratio (trial count `N` is meaningless without it) and curb ad-hoc
> overfitting. It is the source of truth for WHAT we build and the bar each stage must clear.
> Implementation detail lives in the per-phase briefs under `.claude/briefs/`.

---

## 1. Problem statement

The live HL scalper is consistently net-negative. Forensics (DOC-009/010, the trade
journal) attribute the loss to a **fee floor the signal cannot clear**: at 1m cadence the
gross edge is ≈ +1–2 bps/trade against a ~12 bps honest round trip (2.5 fee + 3.5 slip per
leg, both sides) — ~88% of the dollar loss is fees. Win rate is ~56% but the book bleeds
because wins are small, losers are full-size, and ~85% of losers never go green (entry
quality, not just exits).

**Diagnosis (the "Sisyphus paradigm"):** we have been solving a microstructural,
information-density problem with chronological tools. Chronological 1m bars sample noise in
quiet periods and under-sample information bursts in volatile ones (heteroscedastic,
non-IID). The cure is a paradigm shift to information-driven sampling + a model that decides
*whether a trade clears cost*, not just *which direction*.

**The fee is a structural floor.** No sampling/labeling change shrinks 12 bps. The only
levers that move it: fewer/bigger trades (higher timeframe — already our direction) and
trading only in healthy liquidity (VPIN gate). Meta-labeling's job is precisely to **skip
the trades that cannot clear the hurdle**.

---

## 2. Governing hypotheses (falsifiable)

- **H1 (sampling):** Information-driven bars (dollar / trade-imbalance) restore
  homoscedasticity and raise the per-bar information content enough to make entries more
  predictive than 1m time bars. *Reject if* a meta-labeler on info-bars does not beat one on
  time bars under identical CPCV.
- **H2 (meta-labeling):** A secondary model trained to predict "this primary signal clears
  12 bps net" lifts the realized, cost-aware expectancy above zero by vetoing/zero-sizing
  sub-cost trades. *Reject if* net-of-fee expectancy stays ≤ 0 after the gate.
- **H3 (toxicity):** Pausing on high VPIN avoids liquidation-cascade fills that account for
  a disproportionate share of loss-R. *Reject if* removing toxic-window trades does not
  improve net-R in replay.
- **H4 (robustness):** Edge survives synthetic ensembles. *Reject if* the AR(1)+GARCH(1,1)
  path ensemble or the MC trade-shuffle pushes ruin probability above ε.

A strategy config that cannot reject the null on H2 **and** clear the §5 gate is not
promotable, regardless of raw backtest P&L.

> **Baseline to beat:** the raw, unfiltered net-of-fee expectancy of each primary strategy
> (what the H2 veto must lift above 0) is tracked, dated, in
> [`RESEARCH-001-Track-B-Baselines.md`](RESEARCH-001-Track-B-Baselines.md). BL-0 (2026-06-27):
> every firing strategy is net-negative per trade after 12 bps; `range_reversion` /
> `mean_reversion` are the least-negative (most headroom).

---

## 3. Architecture — the Research Factory (assembly line)

Each stage is an independently-testable unit producing a **versioned artifact**. Everything
lives in a new research-only package `src/research/` (never imported by the live bot) and
writes `variant=bt_*` to the journal. Stage boundaries:

| Stage | Input → Output | Artifact | Notes |
|------|----------------|----------|-------|
| **S0 · Conditioning** | raw archive → clean event store | deduped event iterator | Collapse repeated same-`exchange_ts` candle records (WS in-progress flood) to last-wins. Trades are already trade-id-deduped by RawWriter. |
| **S1 · Sampling** | clean events → bars | bar store (parquet/feather) | Baseline = time bars (live parity). Target = dollar bars + trade-imbalance bars built from the trade stream. |
| **S2 · Labeling** | bars + primary signal → labeled feature matrix | feature matrix w/ `t1` | Triple-barrier with the **net-of-fee** label (§4). Each row carries the barrier-touch timestamp `t1` for purging. |
| **S3 · Modeling** | features → P(success) | fitted meta-labeler + CV report | Price-derivable features only (so the GARCH ensemble is valid). CPCV (§6). Every config → experiment registry (§7). |
| **S4 · Sizing** | P + edge-vs-cost → size | sized signal | López de Prado bet sizing: size = f(P), floor = 0 (veto). Risk-based stop retained. |
| **S5 · Validation** | sized strategy → gate verdict | DSR + ruin report | CPCV folds + GARCH ensemble + VPIN gate → §5 promotion gate. |

**Cross-cutting contracts:**
- **Feature parity:** S1/S2/S3 compute features via the *same* pure primitives the live
  `OnlineFeatureEngine` uses (`src/features/ta.py`, `src/features/microstructure.py`,
  `src/features/range_levels.py`). An automated parity test replays a fixture through both
  the live engine and the research builder and asserts identical snapshots at bar closes.
  This is the train-serve-skew guard.
- **Experiment registry:** append-only trials log (§7) — without it DSR's `N` is a guess.

---

## 4. Label definition (S2)

For each primary-model signal, simulate the triple-barrier outcome over the bar stream:

- **Upper barrier** = profit target (from the existing `compute_target_plan`).
- **Lower barrier** = protective stop (from `compute_stop_plan`, cost-floored).
- **Vertical barrier** = max holding time (`time_stop_bars` / wall-clock cap).

**Meta-label** `y = 1` iff the trade's **net R after the 12 bps round trip is > 0** at the
touched barrier, else `0`. (NOT raw TP-before-SL — that reproduces the win-rate-vs-cost
pathology.) The secondary model predicts `P(y=1)` from **entry-time** features only.

**Sizing (S4):** `size = base_risk × g(P)` where `g` maps probability to a fraction in
`[0, 1]`, `g(P)=0` below a confidence floor `p_min` (veto). Direction is never the model's
job — only whether the gross edge is worth the bet.

---

## 5. Promotion gate (the only path out of `bt_*`)

A config is promotable to the live path **only** when ALL hold, computed on out-of-sample
CPCV folds + the synthetic ensemble:

1. **DSR-implied Sharpe > 1 at 95% confidence** — Deflated Sharpe Ratio accounting for the
   trial count `N` and the variance of trial Sharpes (Bailey & López de Prado).
2. **Profit Factor ≥ 1.5** (gross profit / gross loss), net of the 12 bps cost. (Raised from
   1.3 on 2026-06-26 — Dave-ratified; thin-sample HTF Sharpe variance demands a higher PF to
   keep DSR honest. The 12 bps cost itself is under separate review — see the SME cost-floor note.)
3. **Risk of ruin ≤ ε = 1%** — probability of breaching the 5% drawdown circuit breaker,
   estimated by Monte-Carlo trade-shuffling of the OOS trade sequence (and confirmed against
   the GARCH ensemble). Literal 0% is unattainable for a leveraged book; 1% is the bar.

Any config exceeding the ruin threshold or below either Sharpe/PF bar is rejected as
structurally fragile. Promotion is also gated behind the repo's existing `make test` /
`make test-hl` / `make lint` green.

---

## 6. Validation protocol

- **CPCV (Combinatorial Purged Cross-Validation):** split into `N_GROUPS` groups, test on
  `k`-group combinations; **purge** training samples whose `[t0, t1]` label window overlaps
  any test window; **embargo** `EMBARGO_BARS` after each test block. Defeats leakage from
  overlapping labels (a primary reason ML funds fail).
- **Synthetic ensemble:** fit `AR(1)+GARCH(1,1)` to archive log-prices; simulate
  `N_PATHS` paths of matched length; run the sized strategy over each; build the
  DSR/ruin distributions from the ensemble (robustness to alternative market realizations).
  GARCH augments **price paths only** — it cannot synthesize L2/trade microstructure, which
  is why VPIN/OFI stay rule-based on real data.
- **Toxicity gate (VPIN):** volume-bucketed, aggressor-classified (we have `Trade.side`);
  pause execution when the rolling VPIN CDF exceeds `VPIN_TAU`. Calibrated on the real
  archive; validated as a loss-R reducer in replay before it can gate anything.

---

## 7. Experiment registry (DSR honesty)

Append-only ledger (research SQLite table or JSONL under `data/research/`), one row per
backtest config: config hash, full parameter snapshot, in-sample Sharpe, OOS Sharpe per
fold, trade count, timestamp, git SHA. DSR reads `N` = distinct configs tried and the
cross-trial Sharpe variance from this ledger. No config is counted toward a verdict unless
it is logged here. This is the programmatic form of "record every parameter choice."

---

## 8. Parameter ledger (LOCKED — quant lead, 2026-06-25)

| Param | Symbol | Value (LOCKED) | Phase |
|------|--------|----------------|-------|
| Dollar-bar threshold | `DOLLAR_BAR_USD` | **1/50 of the 7-day trailing ADV** (per symbol, BTC/ETH) | S1 |
| Imbalance-bar threshold | `IMBALANCE_THETA` | **Expected Imbalance Bar**: `|θ_T|` = EWMA over the prior **100** bar imbalances (`2v⁺ − E₀[v_t]`) | S1 |
| H1 acceptance | — | **return-kurtosis reduction ≥ 20%** vs the 1-minute chronological baseline (homoscedasticity restored) | S1 |
| Triple-barrier TP/SL | — | existing `compute_target_plan` / `compute_stop_plan` | S2 |
| Vertical barrier | `MAX_HOLD_BARS` | existing `time_stop_bars` | S2 |
| Round-trip cost (label + gate) | — | 12 bps (2.5 fee + 3.5 slip/leg) | fixed |
| Bet-sizing `g(P)` | — | **Normal-CDF**: `m = x·(2·Z[z] − 1)`, `x`=primary side ±1, `z = (p − ½)/√(p(1−p))` | S4 |
| Confidence floor (veto) | `p_min` | **0.55** — any `p ≤ 0.55` → size 0 | S4 |
| CPCV groups / test size | `S`,`k` | **S = 16**, `k = S/2 = 8` → C(16,8)=**12,870** paths | S3 |
| Embargo | `h` | **1.1 × vertical-barrier horizon** | S3 |
| GARCH paths | `N_PATHS` | **2,000** | S5 |
| GARCH refit cadence | — | every **1,000 info-bars** OR on **HMM regime shift** | S5 |
| VPIN bucket size / count | `VPIN_V`,`n` | **1/50 of daily volume** / **n = 50** | S5 |
| VPIN toxicity threshold | `τ` | **0.8** | S5 |
| VPIN acceptance test | — | dropping the **top-10% VPIN windows** improves **Net-R ≥ 15%** in replay | S5 |
| Live net_R reject gate | `k` | reject live if rolling **Paper Net-R < 2.0 × cost** over the last **500 trades** | DEV-E |
| Min training/promotion sample | — | **DSR-power MinTRL sized to bar cadence** (ADR-007 §3 — supersedes the flat 3,000-trade floor, which was a 1m artifact; `src/research/sample_sufficiency.py`); challenger ≤ **10% notional** | spike / M5 |
| DSR confidence | — | 95% | fixed |
| Profit Factor floor | — | **1.5** (raised from 1.3, 2026-06-26) | fixed |
| Ruin threshold | `ε` | 1% (of breaching 5% DD), verified by MC trade-shuffle | fixed |
| M6 hard bounds | — | max **5×** leverage (account-wide); max daily turnover **3.0×** notional; kill-switch flatten at **5% DD** | M6 |

> **Amended by ADR-007 (2026-06-30, accepted).** The "Min training/promotion sample" row was the
> one LOCKED parameter re-derived: the flat 3,000-trade floor is replaced by a DSR-power MinTRL
> sized to each candidate's bar cadence (CPCV path count S=16/k=8 + stationary block-bootstrap
> for the multiple-testing correction). ADR-007 is the authority for that change; the §5 promotion
> bar (DSR>1@95% · PF≥1.5 · ruin≤1%) is unchanged.

> **HMM is now an in-scope dependency** (it was deferred earlier): the quant spec uses it for the
> GARCH refit trigger and for M4's HITL regime-vs-rationale check. Treated as a Phase-3 / M4
> prerequisite rather than a standalone regime engine. **Execution model: Taker + VPIN** is the
> ratified live model — the maker-fee A/B is **superseded (killed)**: displayed depth is deceptive
> in volatility and rebates don't offset adverse selection; VPIN pausing is the superior control.

---

## 9. Isolation & safety (HARD)

- New code in `src/research/` only; **never imported by the live bot or the engine**.
- ML toolchain (`scikit-learn`/`lightgbm`, experiment tracking, columnar feature store) are
  **research-only deps** (`requirements-research.txt`), off the low-latency execution path.
- All runs write `variant=bt_*`; canonical `data/hl_trading.db` untouched by tests
  (`tmp_path`/`:memory:`); research artifacts under `data/research/`.
- No `contracts` import; no Polymarket/shared-config change; no live-path or `strategies_enabled`
  edit until a config clears the §5 gate. Feature-parity refactor must be **behaviour-
  preserving** for the live engine (pure-function extraction only).

---

## 10. Phase roadmap

| Phase | Scope | Gate to advance |
|------|-------|-----------------|
| **0 · Foundation** | S0 dedup conditioning + the shared feature/parity contract + parity test | parity test green; no live behaviour change |
| **Spike · Meta-label veto** | S2 net-of-fee labels (harness-generated, ≥ the cadence-sized DSR-power floor — ADR-007 §8, not the old ≥3–5k) on `hl_trend_continuation` + a price-feature meta-labeler under CPCV | H2 testable; veto improves net-of-fee expectancy OOS |
| **1 · Sampling** | S1 dollar + imbalance bars; H1 comparison vs time bars | info-bar model beats time-bar model under CPCV |
| **2 · Sizing + registry** | S4 bet sizing; S7 experiment registry; DSR wired into reports | DSR computable with real `N` |
| **3 · Robustness** | S5 GARCH ensemble + MC ruin + VPIN gate | full §5 gate evaluable |
| **4 · Promotion** | first config through the §5 gate → shadow live | DSR>1@95% + PF≥1.5 + ruin≤1% |

---

## 11. Reuse map (build on, don't rebuild)

- **Triple-barrier** ≈ already built: `compute_stop_plan` (lower), `compute_target_plan`
  (upper), `time_stop_bars` (vertical), `resolve_bar_exit` (path resolution).
- **Chandelier trail** exists (`src/exits/chandelier.py`) — repair the dead-runner ratchet,
  don't reimplement.
- **edge-vs-cost gate** = the crude rule-based proto-meta-labeler to be superseded by S3.
- **Risk-of-ruin / walk-forward** gate already shipped (exit-engine epic) — extend with MC
  shuffle.
- **Labeled dataset** = the existing `hl_trade_journal` (R, fees, regime, setup_id, MAE/MFE)
  + Track-A archive replay (the harness shipped this session) for volume.
- **Pure features** = `src/features/*` — promoted to the single source of truth for parity.

---

## 12. Open calibration items / known risks

**All §8 parameters are LOCKED (quant lead, 2026-06-25)**, with one subsequent amendment: the
"Min training/promotion sample" floor was re-derived by **ADR-007 (2026-06-30)** — see §8. No other
open calibration. Residual risks:

- **Train-serve skew** is the #1 production risk → the parity test is non-negotiable.
- **Microstructure synthesis** is out of GARCH's reach; if learned toxicity features are
  ever wanted, that needs a Hawkes/agent-based simulator (deferred, multi-month).
- **Archive scope:** *corrected by ADR-007* — the archive is a **download**, not a wait. The
  official `hyperliquid-archive` requester-pays bucket covers L2 back to ~2023-04 (probed
  2026-06-30), so the edge question gets years of real history (multiple drawdowns), not the
  redundant ~18-day VPS slice. Permanent caveat: no L2 exists for the 2022 bear (HL did not
  exist) — that regime is testable only on spot-OHLC proxy (gates-OFF). See ADR-007.
- **Sample sufficiency:** *re-derived by ADR-007 §3* — no longer a flat 3,000-trade count (a 1m
  artifact) but a **DSR-power MinTRL sized to bar cadence** (`src/research/sample_sufficiency.py`),
  so a 1d HTF candidate is DSR-evaluable at ~150–300 well-separated trades instead of being
  structurally stuck. The CPCV path count + stationary block-bootstrap supply the multiple-testing
  correction; the §5 promotion bar is unchanged.
- **HMM dependency (NEW):** the GARCH refit trigger and M4's HITL regime check now require a
  2-state HMM — re-scoped *in* (was deferred). It is a Phase-3 / M4 prerequisite, not a
  standalone regime engine; the `every 1,000 info-bars` cadence is the no-HMM fallback.

> Index linkage: add to `Docs/DOC-000-PRD-Index.md` under a new "Research Specs" section at
> `/finish`.
