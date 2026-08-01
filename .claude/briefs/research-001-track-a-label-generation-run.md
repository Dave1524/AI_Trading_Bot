# Brief STUB: RESEARCH-001 — Track-A label-generation run (the keystone confirmation)

**Spec:** RESEARCH-001 §5/§6 · ADR-007  **Track:** HL / research-only
**Source:** `Docs/ADRs/ADR-007-track-a-data-sourcing-and-sample-sufficiency.md` · Notion Feature "Track-A Label Generation" (roadmap queue #3) · [Roadmap](https://app.notion.com/p/3878d7681ede81b7aa79dec7bc34765b)
**depends-on:** `research-001-adr007-dsr-power-rule` — **MERGED 2026-07-03 (PR #37)** ✅ (the DSR-power sufficiency rule it uses is live in `research.sample_sufficiency`). A0 archive backfill (`scripts/sync_hl_archive.py`) also shipped (PR #33). No open blockers.
**edge-gate:** THIS IS the keystone confirmation (does any HTF candidate clear ~12 bps net?). Not itself a code build — a VPS run + analysis on the shipped harness. Complements the 2026-07-08 A1 first-pass §5 read (OHLC-only, full-sample proxies → all NOT promotable); this run supplies the gates-ON real-L2 CPCV fold Sharpes a defensible §5 verdict needs (feed them to the §7 registry via the `a1_registry_seed` pattern, then `research.evaluate_promotion_gate`).

## Goal (one paragraph)
With the cadence-sized DSR-power floor now in `research.sample_sufficiency`, run `research.generate_labels`
on the **VPS Track-A archive** (gates-ON, real L2, `--source archive`) for the live on-thesis 1d HTF
candidates (`hl_range_reversion`, `hl_v_reversal`, `hl_ewmac`) → a faithful net-of-12bps labeled set whose
sufficiency is judged against the new cadence floor (hundreds of trades for 1d, not 3,000) → re-run the H2
meta-label veto eval (`research.evaluate_meta_label`) net of fees and read whether the veto lifts OOS
expectancy above the fee floor. Output feeds the §5 promotion-gate read and gates DEV-C sizing.

## Not a `/ship` code brief (likely)
The harness (`generate_labels`, `evaluate_meta_label`, `sample_sufficiency`, archive sync) all already exist.
This is an operational run against VPS data + a written-up read, so it may be a `/plan-feature` (if any glue
is missing) or a direct run + analysis session. Confirm the VPS archive coverage first (`scripts/sync_hl_archive.py`
status; local `data/raw` is only partial — the full unbroken gates-ON window lives on the VPS).

## Open questions for the human before starting
- Which symbols/window? (BTC+ETH; how many months of gates-ON L2 does the VPS now hold?)
- Does the 1d candidate population over the available window clear its own DSR-power floor? (If not, the
  ADR's spot-OHLC Q1 proxy path may be the first read instead.)

## Pre-condition
- ~~Merge the `research-001-adr007-dsr-power-rule` PR first~~ **SATISFIED — merged PR #37 (2026-07-03).**
- **Confirm VPS Track-A archive coverage before planning ACs** — the full unbroken gates-ON L2 window lives on
  the VPS (`root@138.201.88.30`), not local (`data/raw` is only partial). The run/replay must execute where the
  data is, or pull the archive down first. This is the first clarifying question `/ship` Phase 1 should resolve.
