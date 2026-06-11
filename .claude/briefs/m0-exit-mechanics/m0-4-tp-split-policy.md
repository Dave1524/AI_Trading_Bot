# M0.4 — TPSplitPolicy presets

> Story: Notion 301.4 · Parent: M0 Exit mechanics · Status: implementing

## What

Named scale-out presets as a pure domain type, so a strategy can pick an exit style
without hand-tuning: **40/40/20** (bank fast), **30/30/40** (bigger runner), **5x20**
(strongest trends). The policy is the foundation type the target planner (M0.1), the
runner (M0.2), and the management profile (M0.5) consume.

## Acceptance (Notion, verbatim)

- Presets selectable as a management-profile field; TP1 always retained.
- Tranche sizes validated to sum to 100%.

## Behavior

- A policy is an ordered tuple of tranche fractions of the INITIAL position size.
- `runner_last=True` (default, all three presets): the final tranche is the runner —
  it gets no TP price and is exempt from the ladder (M0.2 enforces the riding).
- Validation (constructor raises `ValueError` — programmer/config-file error):
  - non-empty, every fraction > 0, fractions sum to 1.0 ± 1e-6;
  - runner policy must keep at least one priced tranche ("always leave TP1").
- `tp_split_policy_from(value)` resolves a preset name, a dict
  (`{name, splits, runner_last}`), an existing policy, or None. Fail-safe: unknown
  name / malformed dict → None (= legacy single-TP), never raises into a trading path.
- Serialization round-trip (`to_dict`/`from_dict`) for the M0.5 wire format.

## Test scenarios (tests/unit/test_hl_tp_split_policy.py)

- each preset: splits sum to 1.0, expected priced fractions + runner fraction
  (40/40/20 → priced (0.4, 0.4), runner 0.2; 5x20 → 4 priced, runner 0.2).
- custom no-runner policy (e.g. 50/50, runner_last=False): runner_fraction 0.0,
  all tranches priced.
- ValueError: sum ≠ 1.0; a zero/negative fraction; empty splits; runner with a single
  tranche (violates "always leave TP1").
- parser: preset names resolve; case/whitespace tolerated; unknown name → None;
  dict round-trip; garbage dict → None; None → None.
