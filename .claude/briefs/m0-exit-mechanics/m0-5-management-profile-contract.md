# M0.5 — Management profile on the strategy contract

> Story: Notion 301.5 · Parent: M0 Exit mechanics · Status: implementing

## What

Each strategy carries its own exit behaviour: a `management_profile` (stop style +
TPSplitPolicy) declared per strategy in config, attached to the `Signal` it emits,
delivered through the pipeline (signal stream → risk agent → pre-trade context), and
consumed by the exit engine per trade. Absent at any hop → exact legacy behaviour
(single net TP + MFE-breakeven/Chandelier trail).

## Acceptance (Notion, verbatim)

- `Signal` / strategy exposes a `management_profile` (stop style + TPSplitPolicy).
- Exit engine reads it per trade; falls back to a sane default if unset.

## Behavior

- **`ManagementProfile`** (`src/exits/management_profile.py`, frozen, pure):
  `stop_style` (normalized via `stop_styles.py`) + `tp_split: TPSplitPolicy | None`.
  JSON round-trip for the wire. `management_profile_from(...)` is the fail-safe
  parser (garbage → None = legacy); `resolve_management_profile(config, setup_id)`
  reads the per-strategy assignment from the strategy config's
  `management_profiles` dict.
- **Delivery chain** (every hop additive + fail-safe):
  1. strategies resolve their profile from config and attach it to emitted Signals
     (`BaseStrategy.management_profile_for(setup_id)`);
  2. `publish_signal` adds a `management_profile` JSON field when present;
  3. `UnifiedSignal` gains `management_profile: str = ""` (neutral wire string —
     the adapters layer stays venue-agnostic); the HL signal source maps it;
  4. `HLRiskAgent` parses it, hands `tp_split` to `compute_target_plan` (M0.1
     ladder) and the profile to `build_context_from_signal`, which stamps
     `exit_rules.stop_style` (M0.3 ratchet selector);
  5. the executor already consumes targets/partials/tranche_mode/stop_style.
- **Per-strategy defaults** (`_DEFAULT_STRATEGY_CONFIG.management_profiles`,
  run_hl.py — strategy config has a single source, unlike the dual risk dicts):
  trend_continuation → 30/30/40 + ratchet (bigger runner for trend conviction);
  mean_reversion → 40/40/20 + ratchet (counter-trend: bank fast per DoopieCash);
  breakout → 40/40/20 + ratchet. Removing an entry reverts that strategy to the
  legacy engine. Takes effect on the next operator restart of run_hl.py (this
  epic does not touch the live stack).
- The pre-trade completeness count (9 framework fields) is unchanged — profile
  data rides existing fields (`exit_rules`).

## Test scenarios (tests/unit/test_hl_management_profile.py)

- profile dict/JSON round-trip; preset-name tp_split; fail-safe parser (garbage,
  unknown preset, None) → None; stop_style normalization;
- `resolve_management_profile` per setup_id; missing key/section → None;
- `publish_signal` writes the JSON field only when a profile is attached;
- `HLSignalSource` maps the field into `UnifiedSignal` (and "" when absent);
- `build_context_from_signal(management_profile=...)` stamps stop_style;
- risk-agent e2e on fakeredis: a profiled signal produces an approved entry whose
  `pre_trade_context` carries tranche_mode, the 2-rung ladder, partials and
  stop_style="ratchet"; an unprofiled signal stays fully legacy;
- a live strategy (TrendContinuation) emits Signals carrying the configured
  profile; an empty config emits None.
