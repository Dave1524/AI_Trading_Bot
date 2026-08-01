# Brief: DIAGNOSE — hl_v_reversal missing from live P&L (Snag #47)
**Spec:** N/A  **Date:** 2026-06-16  **Type:** Diagnosis brief — feeds `/diagnose`, NOT `/implement`.

> This is an **investigation**, not an implementation. The root cause is not yet
> confirmed; do not write a fix until the diagnostic plan below has produced evidence.
> Output of this work = a confirmed root cause + a recommended fix (which then becomes
> its own implementation brief).

## Symptom
`hl_v_reversal` (V-Reversal / DoopieCash V-Vorm) shipped in M1, is in `strategies_enabled`,
and the allocator activates it in TRENDING (family `apa`, weight ~0.32, verified live
2026-06-15). Yet it shows **zero / near-zero in live P&L** (the `hl_trade_journal`
variant='live' rows, the `/hl/scorecard` per-setup view, and the leaderboard).

## Confirmed from code (do not re-derive)
1. **All four strategies emit at the same confidence 0.65.** `_DEFAULT_STRATEGY_CONFIG`
   (`scripts/run_hl.py`) sets `"confidence": 0.65`; the whole dict is passed to every
   strategy ctor. `VReversalStrategy` reads `config.get("confidence", 0.62)` →
   **gets 0.65** (the config value, not its 0.62 fallback). `TrendContinuation` reads
   `config.get("confidence", 0.65)` → 0.65. They tie.
2. **Publish is top-1 per symbol per cycle, tie-break alphabetical.**
   `HLTAAgent._evaluate_strategies` collects all firing signals then publishes only the
   winner of `_select_top_signal`: `sorted(signals, key=lambda s: (-s.confidence,
   s.setup_id))[0]` (`hl_ta_agent.py:289-299`). At equal 0.65, the tie-break is
   `setup_id` **ascending**. Order: `hl_breakout` < `hl_mean_reversion` <
   `hl_trend_continuation` < `hl_v_reversal`. **`hl_v_reversal` sorts LAST of the four —
   it loses every tie.** Suppressed signals are logged at INFO:
   `"Signal suppressed: ... setup=hl_v_reversal ... lost to setup=<winner>"`.
3. **v_reversal can only trade in TRENDING.** Its `valid_regimes={TRENDING, VOLATILE}`
   (`v_reversal.py:49`), but `HLRiskAgent` vetoes VOLATILE entirely
   (`volatile_regime_mode="veto"`, `hl_risk_agent.py:261`). So VOLATILE fills are
   impossible; only TRENDING remains.
4. **In TRENDING, `hl_trend_continuation` co-fires and outranks it.** The allocator's
   TRENDING active set is `{hl_trend_continuation, hl_breakout, hl_v_reversal}`.
   `trend_continuation` (valid_regimes={TRENDING}) fires frequently; whenever it and
   v_reversal both fire at 0.65, `hl_trend_continuation` ('t') beats `hl_v_reversal`
   ('v') → v_reversal is suppressed before it ever reaches Risk/Executor.
5. **v_reversal also fires rarely.** `_detect_v` (`v_reversal.py:142`) requires a
   strict-monotonic descent "wall" into a trough at a **fixed** offset (`impulse_candles`
   back) plus a consecutive impulse run; in a steady TRENDING tape sharp V-reversals are
   uncommon, and the fixed-offset trough under-fires on impulses longer than
   `impulse_candles` (a known M1 minor, fail-safe).

## Ranked hypotheses
- **H1 (primary) — emitted-but-suppressed.** v_reversal fires occasionally but the
  equal-confidence + alphabetical top-1 publish + TRENDING-only constraint means
  `trend_continuation` wins every co-firing cycle. Net: ~0 published, ~0 fills.
- **H2 — rarely-emits.** `_detect_v` under-fires; v_reversal almost never produces a
  Signal at all (independent of suppression).
- **H3 — regime-locked-out.** Eligible only in TRENDING (VOLATILE vetoed); if the live
  tape is mostly RANGE/VOLATILE, v_reversal is structurally idle regardless of H1/H2.
- **H4 — attribution/display.** v_reversal DOES trade but is invisible in P&L due to the
  scorecard's close-time regime fork, a `variant` filter, or a leaderboard empty-state —
  i.e. a reporting bug, not a no-trades bug.

## Diagnostic plan (ordered — run on the VPS; see notes)
Run these in order; each step narrows which hypothesis holds. **Stop when the cause is
unambiguous.**
1. **Journal query (decides "trades at all?" → splits H4 from H1/H2/H3).**
   Count `hl_trade_journal` rows where `setup_id='hl_v_reversal'` — both all-variants and
   `variant='live'`. Non-zero live rows → it trades; pivot to **H4** (attribution).
   Zero rows → it never fills; continue.
2. **Signal-stream count (decides published vs not).** `XLEN`/`XRANGE`
   `hl:signals:{BTC,ETH}` over the last N hours; count entries with
   `setup_id=hl_v_reversal` (these are *published winners*). Many published but no
   journal rows → a Risk/Executor veto downstream (check `allocator_inactive`,
   no-trade-zone, edge-vs-cost rejects for that setup). Near-zero published → continue.
3. **TA-log grep (decides H1 vs H2).** Grep the `hl_ta` logs for
   `"Signal suppressed: ... setup=hl_v_reversal"`. Frequent suppression lines → **H1**
   (it emits but loses the tie). Near-zero suppression AND near-zero published → **H2**
   (it barely emits — instrument `_detect_v`).
4. **Regime distribution (sizes H3).** From `hl:regime:current:{sym}` history / the
   regime table: fraction of time in TRENDING vs RANGE vs VOLATILE. Heavy
   RANGE/VOLATILE share amplifies H3.

## Candidate fixes per hypothesis (do NOT implement until diagnosed)
- **H1:** rethink the top-1 publish / tie-break (`_select_top_signal`). Options, in
  rough order of surgical-ness: (a) tie-break by a configured `strategy_priority` or by
  **family** instead of alphabetical, so a counter-trend APA snap-back isn't deterministically
  beaten by a momentum setup; (b) publish **top-1 per family** per symbol (momentum vs
  apa are different bets — but this changes the Story-212 "single unambiguous setup per
  symbol" contract, weigh that); (c) give APA snap-backs a small confidence edge
  (higher-conviction, rarer) — document it as intentional, not tie-break gaming.
- **H2:** fix `_detect_v` — replace the fixed trough offset with a sliding trough search
  over the window (the known M1 minor). Small, self-contained.
- **H3:** revisit `volatile_regime_mode` (`veto` → `reduce`) so v_reversal can trade its
  natural VOLATILE regime; this is COUPLED to the allocator VOLATILE rule (add
  `hl_v_reversal` to `allocator_regime_rules["VOLATILE"]` in BOTH config homes in the
  same change — the config comments already flag this coupling).
- **H4:** fix scorecard/journal attribution — the close-time regime fork, the `variant`
  default, or the leaderboard empty-state. Reporting-layer only.

## Acceptance criteria (diagnosis is "done" when)
- The dominant root cause is identified with **evidence** (a specific log/query result,
  not a guess), and the secondary contributors are ranked.
- A single recommended fix is named, scoped to one of the candidate-fix options above,
  with its blast radius noted (esp. if it touches the Story-212 publish contract).
- A follow-up implementation brief is proposed (slug + one-paragraph scope).

## Do not touch
- Do not change `_select_top_signal`, `_detect_v`, `volatile_regime_mode`, the allocator
  rules, or the scorecard **during diagnosis**. Investigation only.
- Polymarket code, `contracts/`, the feature engine.

## Notes
- **VPS-only data.** The live journal/regime data lives on `root@138.201.88.30`
  (`/root/AI_Trading_Bot`, `venv/` python, canonical DB `data/hl_trading.db`). No
  `sqlite3` CLI on the box — query via the venv python. Use `/vps` (read-only SSH).
- **Journal r_unit caveat:** pre-2026-06-12 rows have ~10× understated R (the r-unit
  cutover). Don't span the cutover when judging P&L magnitude. Always filter
  `variant='live'`.
- Related memory: [[project-hl-trade-analysis-20260615]] (TRENDING is the live bleeder,
  not VOLATILE — relevant to H3), [[project-north-star-ai-allocator]] (the v_reversal +
  allocator wiring history), and the M1 known-gaps note (the `_detect_v` minor).
