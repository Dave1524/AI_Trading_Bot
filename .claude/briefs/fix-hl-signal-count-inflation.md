# Diagnosis: HL signal count inflation and repeated chart markers
**Track:** Hyperliquid  **Date:** 2026-06-10
**Reported symptom:** Hyperliquid terminal shows thousands of signals, with many visually similar LONG markers on the chart. Question: "Do we have duplicates or something?"

## Reproduction
- UI: `http://localhost:5173/hyperliquid`
- Screenshot showed `Signals = 6625`, `Fills = 42`, `Rejects = 1473`.
- Live Redis check later showed:
  - `HGETALL hl:monitoring:metrics` => `signals_total=6891`, `fills_total=44`, `rejects_total=1513`, `churn_suppressed_total=2600`
  - `XLEN hl:signals:BTC` => about 1000 retained rows due to stream maxlen
  - `XLEN hl:risk_approved:BTC` => about 1000 retained rows due to stream maxlen
  - Only one stack process was running: `scripts/run_hl.py --config config/hyperliquid.yaml --capital 10000`
- Browser/API verification note: `curl` from this shell could not reach `http://localhost:5173/hyperliquid` or `http://localhost:8000`; the in-app browser attempt to open `http://localhost:5173/hyperliquid` and `http://127.0.0.1:5173/hyperliquid` returned `net::ERR_BLOCKED_BY_CLIENT`. UI reproduction therefore relies on the supplied screenshot plus Redis/source trace.

Read-only duplicate check:
```bash
python3 - <<'PY'
from collections import Counter
import redis
r = redis.Redis(decode_responses=True)
for key in ["hl:signals:BTC", "hl:risk_approved:BTC", "hl:signals:ETH", "hl:risk_approved:ETH"]:
    entries = r.xrevrange(key, "+", "-", count=1000)
    exact = Counter((f.get("exchange_ts"), f.get("setup_id"), f.get("side"), f.get("price")) for _, f in entries)
    dups = [(k, c) for k, c in exact.items() if c > 1]
    print(key, "sample", len(entries), "unique_ts", len({f.get("exchange_ts") for _, f in entries}), "duplicate_groups", len(dups))
PY
```

Observed result:
- `hl:signals:BTC`: 1000 sampled rows, 1000 unique `exchange_ts`, 0 exact duplicate groups
- `hl:risk_approved:BTC`: 1000 sampled rows, 1000 unique `exchange_ts`, 0 exact duplicate groups
- `hl:signals:ETH`: 1000 sampled rows, 1000 unique `exchange_ts`, 0 exact duplicate groups
- `hl:risk_approved:ETH`: 1000 sampled rows, 1000 unique `exchange_ts`, 0 exact duplicate groups

## Root cause
There is no evidence of exact Redis stream duplication in the retained sample and no evidence of multiple HL stacks publishing concurrently.

The high number comes from three separate issues:

1. The terminal displays a lifetime-ish cumulative counter, not the retained stream length or active signal count.
   - `frontend/components/hyperliquid/SignalsMetricsPanel.tsx:64` renders `systemStatus.metrics.signalsTotal`.
   - `src/dashboard_api/services/hl/status.py:143-145` maps that value directly from `hl:monitoring:metrics.signals_total`.
   - This counter is never windowed or reset by the dashboard path. Redis stream maxlen does not cap it.

2. `signals_total` is incremented twice for the same logical signal path.
   - `src/agents/hl_ta_agent.py:259-260` increments `signals_total` for every strategy candidate that passes the TA confidence gate.
   - `src/agents/hl_risk_agent.py:262` increments `signals_total` again after Risk consumes the signal and sizes it.
   - This makes the dashboard number larger than either the published signal stream or the risk-approved stream.

3. TA evaluates on every changed feature snapshot, not strictly on 1-minute bar close.
   - `src/agents/hl_ta_agent.py:123-148` processes whenever `hl:features:{symbol}:latest.updated_ts_ms` increases.
   - `src/agents/hl_data_pipeline.py:198-200` sends every WS event through the feature engine; updated snapshots can happen much more often than closed candles.
   - In a persistent trend, the same stateless strategy can legitimately emit repeated `hl_trend_continuation LONG` signals with new timestamps. The executor later suppresses many same-side refires as churn, visible in `churn_suppressed_total=2600` at `src/agents/hl_executor_agent.py:301-306`.

## Data flow trace
```
HL websocket event
  -> HLDataPipelineAgent._on_ws_event updates feature snapshot (OK, high-frequency)
  -> HLTAAgent.run_cycle sees updated_ts_ms increased (OK by current tests)
  -> strategy returns repeated hl_trend_continuation LONG in same regime (OK but noisy)
  -> HLTAAgent increments signals_total before publish (BROKEN metric semantics)
  -> hl:signals:{symbol} gets one retained stream row (OK, no exact duplicate in sample)
  -> HLRiskAgent consumes row and increments signals_total again (BROKEN double count)
  -> HLRiskAgent approves/rejects; executor suppresses many same-side refires as churn (OK guard, but confirms repeated proposals)
  -> API reads cumulative hl:monitoring:metrics.signals_total (MISLEADING UI)
  -> frontend labels it "Signals" (MISLEADING label)
```

## Affected files
- `src/agents/hl_ta_agent.py:123-148` - evaluates on every new feature snapshot.
- `src/agents/hl_ta_agent.py:259-260` - increments `signals_total` before winner publication, so suppressed candidates can inflate the metric.
- `src/agents/hl_risk_agent.py:262` - increments `signals_total` a second time for the same signal path.
- `src/dashboard_api/services/hl/status.py:143-145` - exposes cumulative Redis metric as `signalsTotal`.
- `frontend/components/hyperliquid/SignalsMetricsPanel.tsx:64` - labels the cumulative value as plain "Signals".
- `src/agents/hl_executor_agent.py:301-306` - churn suppression is working, but the rejected-for-churn volume reveals the upstream repeat-signal issue.

## Suggested fix
Recommended split:

1. Define metric semantics explicitly:
   - `signals_published_total`: increment exactly once when TA publishes the winner to `hl:signals:{symbol}`.
   - `signals_risk_processed_total`: optional, increment when Risk consumes a signal.
   - `signals_approved_total`: optional, increment when Risk writes to `hl:risk_approved:{symbol}`.
   - Keep `rejects_total`, `fills_total`, and `churn_suppressed_total` as separate outcomes.

2. Move/remove current increments:
   - In `HLTAAgent`, move the metric increment from candidate collection to `_publish`, after `publish_signal`.
   - In `HLRiskAgent`, remove the `signals_total` increment or rename it to a distinct risk-stage counter.

3. Make the terminal less misleading:
   - Either label the current tile `Signals total` and add a second `Recent signals` tile based on `XLEN` or a time-window count.
   - Better: show `Published`, `Approved`, `Fills`, `Rejects`, `Churn skipped`, with a 5m/15m window for operator usefulness.

4. Decide whether TA should emit on closed M1 candles only:
   - If yes, wire `HLTAAgent` to `hl:bar_close:{symbol}` or gate on candle close timestamp instead of feature `updated_ts_ms`.
   - If no, keep snapshot cadence but add a per-symbol/setup/side de-dupe cooldown before publishing repeated same-side strategy signals. The executor already suppresses many of these, but earlier suppression would reduce Redis noise and risk-agent work.

## Regression tests
- `tests/unit/test_hl_ta_agent.py`
  - Add a test that three firing strategies publish one winner and increment published-signal metric exactly once.
  - Add a test that suppressed candidates do not increment the published counter.
- `tests/unit/test_hl_risk_agent.py`
  - Add a test that consuming one `hl:signals:{symbol}` row does not increment the same TA published counter.
  - If adding stage-specific counters, assert the Risk counter increments separately.
- `tests/unit/test_hl_dashboard_api.py`
  - Assert `signalsTotal` semantics are either renamed or sourced from the intended counter.
  - Add coverage for any recent-window signal count if introduced.
- Optional behavior test:
  - If closed-bar-only is selected, assert multiple feature updates within the same M1 candle produce at most one published signal.

## Related concerns
- Redis currently held a persistent cumulative metric from earlier runtime state. The operator-facing number can remain scary even after the stream caps at 1000. A reset script or "since process start" timestamp would make live runs easier to reason about.
- The chart should probably avoid drawing every repeated same-side signal marker at full prominence. Even if the backend keeps high-frequency proposals, the UI should distinguish "new direction/setup" from "same-side refire".
