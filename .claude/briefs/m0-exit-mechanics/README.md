# M0 — Exit mechanics: TPSplitPolicy + management profiles

North Star M0 (Notion 301.x, stories M0.1–M0.5). SPEC-009 and the shipped exit-engine
code are the source of truth where Notion wording is vague. Branch: `m0-exit-mechanics`.

## Story order (dependency-driven, not Notion numbering)

| Order | Story | Brief |
|-------|-------|-------|
| 1 | M0.4 TPSplitPolicy presets | `m0-4-tp-split-policy.md` |
| 2 | M0.1 Multi-tranche scale-out | `m0-1-multi-tranche-scale-out.md` |
| 3 | M0.2 Runner tranche | `m0-2-runner-tranche.md` |
| 4 | M0.3 Stop ratchet + restart survival | `m0-3-stop-ratchet.md` |
| 5 | M0.5 Management profile on the contract | `m0-5-management-profile-contract.md` |

`make test-hl` green after every story. Capstone: a simulation test proving a 40/40/20
scale-out with stop ratchet SL→BE→TP1 and a persisting runner.

## Shared contract decisions (locked up front so stories don't churn each other)

- **`TPSplitPolicy`** (`src/exits/tp_split_policy.py`, pure): ordered tranche fractions
  of the INITIAL position size, sum == 1.0. `runner_last=True` means the final tranche
  has NO TP price — it is the runner. Presets: `40_40_20`, `30_30_40`, `5x20` (all
  runner-last, per DoopieCash §4.2). "Always leave TP1" ⇒ a runner policy needs ≥ 2
  tranches. Constructor raises on invalid numbers; the wire/config parser
  (`tp_split_policy_from`) is fail-safe and returns None (= legacy single-TP).
- **`TargetPlan`** grows `targets_px: tuple[float, ...]` + `tranche_fractions:
  tuple[float, ...]` (empty = legacy). Ladder spacing: TPk = entry ± k × d₁ where d₁ =
  |net_target_1 − entry| (DoopieCash 1·1·2 / scalp 0.25→0.50 both imply TPk = k·d₁).
  Existing single-target fields stay; `net_target_1_px == targets_px[0]`.
- **`ExitPlaybook`** grows `tranche_mode: bool = False` (M0.1) and `stop_style: str = ""`
  (M0.3; "" = legacy trail, "ratchet" = DoopieCash manual ratchet). Tranche behavior is
  ONLY entered when the planner explicitly set `tranche_mode` — existing signals with
  the legacy single target + dead `partials=[0.5]` keep today's full-close-at-TP1
  behavior, no silent semantic flip. Both fields are additive with defaults: the
  9-field completeness count in `framework_gate.py` is untouched.
- **`_OpenPosition`** grows `initial_size`, `tp_targets_px`, `tp_fractions`,
  `tranches_filled`, `closed_size`, `closed_notional`, `setup_id`, `stop_style`.
  Tranche fractions are of `initial_size` (DoopieCash percentages), clamped to
  remaining size. `target_px` remains published and always mirrors the NEXT pending
  priced target (0.0 when only the runner remains) so the terminal/legacy readers keep
  working.
- **Exit accounting:** each tranche realizes PnL at its trigger price; the journal's
  single `ClosedTrade` row closes at the volume-weighted average exit price (R is
  linear in price, so blended px ⇒ correct blended realized_R with no schema change).
  Per-tranche facts merge onto `hl:trade_log:{trade_id}` (`partial_exit_*` +
  `tranches_filled` + `remaining_size`).
- **Ratchet semantics (M0.3):** on TP1 fill stop → entry (exactly entry, Notion is
  explicit; the 0.1·ATR buffer stays exclusive to the MFE-breakeven path); on TPk fill
  (k ≥ 2) stop → TP(k−1). Tighten-only. `stop_style="ratchet"` disables the
  MFE-breakeven and Chandelier trail for that position (manual ratchet only, per
  DoopieCash). Stop-outs after ≥ 1 tranche filled are `exit_reason="ratchet_stop"` and
  do NOT feed the anomalous-stop-hit monitor (same logic as the breakeven exemption).
- **Restart survival (M0.3):** the executor rehydrates `_OpenPosition`s (incl. tranche
  + ratchet state) from `hl:executor:positions` on `_initialize` — SPEC-009 S9.1
  restart-recovery row. Paper mode re-issues synthetic order ids; a live client
  re-places the protective stop and flattens on failure. Journal entries are reopened
  (MAE/MFE sampling restarts from rehydrate — accepted M0 limitation).
- **Profile delivery (M0.5):** `ManagementProfile` (stop_style + TPSplitPolicy) on
  `Signal`; `publish_signal` adds a `management_profile` JSON field; `UnifiedSignal`
  gains `management_profile: str = ""` (frozen-safe default); risk agent parses it,
  hands `tp_split` to the target planner and `stop_style` to the context builder.
  Fallback when absent at ANY hop: legacy behavior (single TP, trail).
- **Live-behavior note:** per-strategy default profiles land in
  `_DEFAULT_STRATEGY_CONFIG.management_profiles` (run_hl.py). They take effect only on
  the next operator restart of `run_hl.py` — this epic does NOT touch the live stack.
