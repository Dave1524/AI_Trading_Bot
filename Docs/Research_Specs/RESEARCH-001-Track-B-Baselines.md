# RESEARCH-001 — Track-B Strategy Baselines (the anchor)

**Purpose.** A dated, append-only ledger of how the current strategies perform on the
**gates-OFF Track-B label set**, so we can see — at a glance, over the whole research
build — whether anything we ship is moving the needle on the keystone question:

> **Does any strategy have net-positive edge after the LOCKED 12 bps round trip?**

Every meta-labeling / sizing / robustness change re-runs this harness and adds a new dated
row. The **anchor metric is mean net-R per trade (expectancy)** — win-rate is context, not
the score. A positive `net_r(exp)` on a held-out evaluation is the thing the whole factory is
trying to manufacture.

This is **research evidence, not a promotion gate.** The §5 promotion gate (DSR-implied
Sharpe >1 @95% · PF ≥1.5 net of 12 bps · MC ruin ≤1%) is computed elsewhere on a *validated*
config. These baselines measure the **raw, unfiltered primary populations** — i.e. what the
meta-labeler must improve on.

---

## LOCKED methodology (keep constant so dated rows are comparable)

| Knob | Value | Why locked |
|---|---|---|
| Provider | **Binance USD-M perpetual futures** `fapi.binance.com/fapi/v1/klines` ($0, no key) | Perp-native HL-BTC proxy (perp-vs-perp). |
| Symbol / interval | `BTC` / `1m` | The live cadence; single-symbol. |
| Window | **2024-09-01 → 2025-01-01** (4 months, ~175k 1m bars) | A strong BTC trend leg (~$58k→$95k) with real volatility. |
| Population | **gates-OFF superset** (`default_backtest_config`, `require_microstructure_gates=False`) | Track-B labels every as-deployed primary entry; no L2 needed. |
| Cost | **LOCKED 12 bps round trip** (`cost_r` in every row) | The honest HL fee floor; the bar net edge must clear. |
| Variant | `bt_trackB` | The in-row seam vs. as-deployed Track-A. |
| Harness | `research.generate_labels` @ commit `615a04d` (PR #27) | Pin the code version; note it if it changes. |

**Reproduce** (per strategy; first run fetches + caches ~25 MB, the rest are offline):

```bash
PYTHONPATH=src python -m research.generate_labels \
  --source binance --symbols BTC --interval 1m \
  --start 2024-09-01 --end 2025-01-01 \
  --strategy <setup_id> --out data/research/labels_trackB_<setup_id>.jsonl
```

Columns: **N** = complete labeled rows · **win%** = `y=1` share (price-and-fee winners) ·
**gross_r** = mean side-signed price R · **cost_r** = mean 12 bps cost in R · **net_r(exp)** =
**mean net R per trade (the anchor)** · **sum_net_r** = total net R over the window.

---

## BL-0 — 2026-06-27 (baseline zero — raw primaries, no meta-label veto)

Live Binance USD-M perp pull, 4 months, harness `615a04d`. **No model, no veto, no sizing** —
this is the unfiltered as-deployed population the H2 meta-labeler must beat.

| setup_id | N | win% | gross_r | cost_r | **net_r (exp)** | sum_net_r |
|---|---:|---:|---:|---:|---:|---:|
| hl_range_reversion | 56,649 | 46.2 | +0.158 | 0.205 | **−0.0471** | −2,669.8 |
| hl_mean_reversion | 66,582 | 38.3 | +0.127 | 0.191 | **−0.0644** | −4,290.5 |
| hl_abrupte_ontsnapping | 2,967 | 30.2 | −0.017 | 0.053 | **−0.0698** | −207.0 |
| hl_trend_continuation | 63,032 | 34.5 | +0.011 | 0.143 | **−0.1317** | −8,303.0 |
| hl_v_reversal | 2,293 | 32.8 | +0.007 | 0.155 | **−0.1476** | −338.4 |
| hl_onderbreking | 1,052 | 33.7 | −0.013 | 0.134 | **−0.1479** | −155.6 |
| hl_ewmac | 0 | — | — | — | — | — |
| hl_breakout | 0 | — | — | — | — | — |
| hl_funding_carry | 0 | — | — | — | — | — |

**Read:**
- **Every firing strategy is net-negative per trade after fees.** Even the least-bad
  (`hl_range_reversion`, 46.2% win) bleeds **−0.047 R/trade**; the worst lose ~0.15 R/trade.
- **Fees, not direction, are the killer.** `gross_r` is thin or negative (−0.02 … +0.16 R)
  while `cost_r` is 0.05–0.21 R — the 12 bps swamps the edge. This is the win-rate-vs-cost
  pathology the meta-labeler exists to veto, now quantified on real data.
- **Most-promising raw substrate:** the two reversion families (`range_reversion`,
  `mean_reversion`) — highest gross edge and least-negative expectancy, so they have the most
  headroom for a net-of-fee veto to flip positive.
- **Null results are honest:** `hl_funding_carry` needs `funding_rate` (no funding on OHLC),
  `hl_ewmac` is a continuous HTF trend filter (needs rebasing, not 1m), `hl_breakout`'s
  compression gate is unreachable (known dormant) — all correctly emit 0 entries on this feed.

**Anchor going forward:** the H2 spike succeeds if a net-of-fee meta-label veto lifts at least
one of these `net_r(exp)` values **above 0 on held-out (CPCV) data**. The first family to watch
is `range_reversion` / `mean_reversion`.

---

## How to add the next dated row

1. Re-run the harness with the **LOCKED methodology above** (same provider/window/interval/cost).
   If you must change a knob (new symbol, longer window, a veto applied), **say so in the row
   title** — never silently change the anchor.
2. Add a new `## BL-N — YYYY-MM-DD (what changed)` section with the same columns.
3. State the delta vs. the prior baseline in one line (which `net_r(exp)` moved, and why).
4. Keep BL-0 forever as the raw-primary reference. New rows show progress *against* it.
