# Brief (STUB): RESEARCH-001 Spike — read the H2 GO/NO-GO on Track-B

**Spec:** RESEARCH-001 §5, §10 · `Docs/Research_Specs/RESEARCH-001-Track-B-Baselines.md` (BL-0 anchor)
**Track:** HL — research-only · **Type: DATA RUN + analysis, not a code build** (the harness already exists)
**Slug:** research-001-spike-h2-trackb-verdict
**Notion:** [Story 122 — veto + H2 test](https://app.notion.com/p/38a8d7681ede81c7b4d5f57ec73cb662) (In progress) · [Spike Feature](https://app.notion.com/p/38a8d7681ede81cfa8eee0fd226b0261)
**depends-on:** ✅ all shipped — `generate_labels` (Track-B), `cpcv.py`, `meta_labeler.py`, `evaluate_meta_label.py`
**edge-gate status:** THIS IS the keystone GO/NO-GO. A positive lift gates Track-A (#2) + DEV-C sizing (#3); a NO kills the direction cheaply.

## Goal (1 paragraph)
The meta-label veto *instrument* is fully built and unit-proven (synthetic control: veto lifts OOS
`E[net_r]` 0.0→+0.5R). The spike's actual question is unanswered until it runs on real data. Generate
a ≥3k net-of-fee labeled set on the live Track-B (Binance USD-M perp) feed for `hl_trend_continuation`,
run the CPCV meta-labeler + `p_min=0.55` veto, and **read `h2_supported` + the lift** against the BL-0
net-negative anchor (best firing strategy −0.047 R/trade). Record the verdict as a dated `BL-N` row in
the Track-B baselines doc. Output is a decision, not a merge.

## Run (the whole task)
```
# 1. Generate the labeled set (months of BTC 1m → ≥3k entries; live Binance USD-M, $0, cached)
PYTHONPATH=src .venv/bin/python -m research.generate_labels \
  --source binance --symbols BTC --start 2024-06-01 --end 2025-01-01 \
  --out data/research/labels_trackB_hl_trend_continuation.jsonl

# 2. Read the H2 verdict (start with a SMALL CPCV for a fast first pass; the LOCKED 16/8 = 12,870 fits is heavy)
PYTHONPATH=src .venv/bin/python -m research.evaluate_meta_label \
  --labels data/research/labels_trackB_hl_trend_continuation.jsonl \
  --n-groups 6 --k 3 --p-min 0.55 --out data/research/meta_label_report_trackB.json
# then re-run at the LOCKED --n-groups 16 --k 8 for the honest DSR-N path count if the first pass is promising
```

## Acceptance / decision criteria
- A ≥3k-row `bt_trackB` labeled set exists for `hl_trend_continuation` (CLI prints the `>=3000` check).
- `evaluate_meta_label` produces `h2_supported` + baseline vs post-veto `E[net_r]` + lift + win-rates.
- **GO** = lift > 0 AND post-veto `E[net_r]` > 0 (clears the BL-0 net-negative floor) on held-out CPCV folds.
- The verdict is appended as a dated `BL-N` row in `RESEARCH-001-Track-B-Baselines.md` with the config + report path.
- Fidelity caveat recorded: a Track-B YES is *directional* (gates-OFF superset) and needs the Track-A confirmation (#2) before any promotion; a Track-B NO is trustworthy.

## Notes
- No new code expected. If the run surfaces a harness bug, that becomes its own `/fix`, not scope creep here.
- Commit the 2026-06-28 spike ship (5 src + 5 tests + docs) before/with this run so the harness under test is on `master`.
- `/ship` does not fit (nothing to build) — run the commands, read the number, log the `BL-N` row. Frame as analysis.
