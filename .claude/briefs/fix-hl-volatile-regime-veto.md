# Brief: HL VOLATILE-regime trade veto (risk-agent gate)
**Track:** Hyperliquid  **Date:** 2026-06-10  **Type:** interim risk gate (NOT North Star M1)
**Origin:** fill analysis of 27 closed HL trades (`data/hl_trading.db` → `hl_trade_journal`, 2026-06-09 19:49 → 2026-06-10 13:04 CEST).

## Why (evidence)
Net P&L by regime over the session:
- **VOLATILE: net −0.857R** (7 trades, 3 win) — includes the worst single trade −0.593R.
- TRENDING: +0.144R (11 trades, 7 win).
- RANGE: +0.225R (9 trades, 5 win).
- **Overall: −0.488R** (27 trades, 56% win rate). TRENDING + RANGE alone = **+0.369R**.

**The entire net loss is the VOLATILE regime.** Skipping VOLATILE flips the session from −0.49R to +0.37R on this sample. Root cause: the strategies (`trend.py`/`mean_reversion.py`/`breakout.py`) only check their own *absolute* `volatility_lockout` (`RegimeFilter`, atr/px > 100 bps); they ignore the `RegimeClassifier`'s *relative* VOLATILE label (ATR-percentile ≥ 80). A relative-vol spike under the absolute threshold gets labelled VOLATILE but is NOT locked out → the strategy trades it → wide ATR stops → big-R losses. SPEC-009 already *halves* size in VOLATILE (`reduce_size_signal`) and it is still the net loser.

Supporting patterns (same dataset): inverted payoff — avg win +0.060R vs avg loss −0.116R (winners clipped by tight TPs, losers run to full stop); `stop_hit` 9 trades −1.311R vs `target_hit` 8 trades +0.755R; the 30–120s hold bucket is −0.541R (fast stop-outs = bad entry location); `trend_continuation` (long-only) −0.588R is the worst setup; ETH −0.514R vs BTC +0.026R.

## What (the task)
Add a **VOLATILE-regime gate** to `HLRiskAgent` so the system does not take full-size entries while the symbol's regime is VOLATILE. Sibling to the just-shipped no-trade-zone veto (`src/risk/hl_no_trade_zone.py`) — same shape: pure, fail-safe module + agent wiring + config knobs in both dicts.

## Where (integration points — already in place)
- **Regime is already read.** `HLRiskAgent._read_regime(symbol)` parses `hl:regime:current:{symbol}` (used today for the stop multiplier). Reuse it — no new Redis read, no pipeline change.
- **Live key shape (verified):** `{"regime": "TRENDING"|"RANGE"|"VOLATILE", "adx":…, "atr_pct":…, "atr_percentile":…, "confidence":…, "symbol":…, "ts_ms":…}`. Regime constants in `src/strategy/regime_classifier.py` (`REGIME_VOLATILE = "VOLATILE"`).
- **Insertion point:** `hl_risk_agent._process_signal`, right beside the no-trade-zone veto (after `side` is determined, before sizing). Reject pattern to match the existing gates: `self._write_feedback(symbol, reason, conf)` + `self._metrics.increment("rejects_total")` + `return`.
- **Template to mirror:** `src/risk/hl_no_trade_zone.py` (pure, never raises, fail-open on missing data) + `TestNoTradeZoneVeto` in `tests/unit/test_hl_risk_agent.py`.
- **Config in BOTH dicts:** `src/risk/hl_default_risk_config.py` (`DEFAULT_HL_RISK_CONFIG`) AND `scripts/run_hl.py` (`_DEFAULT_RISK_CONFIG`). The agent reads via `self._risk_config.get(...)`.

## Design fork (the one real choice — implementer picks, recommend `veto`)
Add a knob `volatile_regime_mode` ∈ {`veto`, `reduce`, `off`}:
- **`veto`** (recommended default): skip the entry entirely while regime == VOLATILE. The data says VOLATILE is unprofitable even at the half-size SPEC-009 already applies.
- **`reduce`**: keep trading but apply a further size cut (knob, e.g. `volatile_size_mult` 0.5) on top of SPEC-009 — gentler, for if hard-veto feels too aggressive on a larger sample.
- **`off`**: disabled.
Keep the WHAT ("don't take full-size trades in VOLATILE") fixed; the mode is config. Fail-open: missing/unparseable/stale regime key → no gate (don't block on missing data).

## Tests (TDD)
- `tests/unit/test_hl_volatile_gate.py` — pure module: VOLATILE → veto reason; TRENDING/RANGE → None; missing/garbage regime → None (fail-open); mode `off` → None; mode `reduce` → size factor not veto.
- `TestVolatileRegimeVeto` in `tests/unit/test_hl_risk_agent.py` — wiring: publish a signal with `hl:regime:current:BTC` = VOLATILE → no `hl:risk_approved` entry, feedback reason set, `rejects_total` ≥ 1; with TRENDING → approved. Mirror `TestNoTradeZoneVeto`.
- Gate: `make test-hl` + `make lint`.

## Caveats (state these in the PR / don't over-fit)
- **Small sample (27 trades)**; a single −0.593R trade drives ~70% of the VOLATILE bucket. Confirm the pattern holds as trades accrue — `reduce` mode is the conservative choice if unsure.
- Absolute stakes tiny (net −$0.17, ~$30 notional positions — HL sizing looks well under the risk budget; separate issue, out of scope here).
- Paper slippage = 0 (live will be worse); confidence is the fixed 0.65 stub on every trade.

## Out of scope / don't
- Don't patch the legacy strategies or the data pipeline — risk-agent gate only.
- Don't touch the no-trade-zone veto (already shipped) or the TP/stop asymmetry (that's North Star M0 `TPSplitPolicy`, separate).

## Ops
Restart `run_hl.py` after merge for the gate to load (config is read at startup).
