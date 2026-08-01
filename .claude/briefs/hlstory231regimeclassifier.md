# Brief: HL Regime Classifier service (Story 231)
**Spec:** Notion Sprint 3 / Story 231 (replaces proposed HLOrchestratorAgent)  **Track:** HL  **Date:** 2026-06-03

## Acceptance criteria
Verbatim from the story:
- New file: `src/agents/regime_classifier_agent.py`
- Outputs `regime:current:{symbol}` = `TRENDING | RANGE | VOLATILE` based on **ADX threshold + ATR percentile**
- Updates every **60s**; writes a **heartbeat**
- Has **zero direct effect** on TA/Risk/Executor on first ship — they read regime only if/when they want to
- **Unit tests** with synthetic feature snapshots covering **all 3 regimes**

Explicitly NOT in scope: pushing config changes to other agents; heartbeat-watching other agents; reasoning loops. This is a single-responsibility, publish-only service — **no authority**.

## SOLID mapping
| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | Pure classification logic (`RegimeClassifier`) is separate from the agent's I/O loop; agent only reads features → calls classifier → writes Redis | `src/strategy/regime_classifier.py` vs `src/agents/regime_classifier_agent.py` |
| O — OCP | Classifier reuses `RegimeFilter` and adds an ATR-percentile component; a different regime taxonomy = a new classifier class, no agent change | `src/strategy/regime_classifier.py` |
| L — LSP | `RegimeClassifierAgent` is a drop-in `BaseAgent` like `HLTAAgent`; substitutable in `run_hl.py` thread-start | `src/agents/regime_classifier_agent.py` |
| I — ISP | Agent depends only on `RedisOperations` (read features / write regime) + `HeartbeatPublisher`; no fat interface | `src/agents/regime_classifier_agent.py` |
| D — DIP | Agent depends on the pure `RegimeClassifier` (logic) and `redis_ops` (I/O); no SDK, no exchange client | `src/agents/regime_classifier_agent.py` |

## Architecture layer map
| File | Layer | Depends on |
|---|---|---|
| `src/strategy/regime_classifier.py` | logic (pure) | `src/strategy/regimes.py` (`RegimeFilter`), stdlib only |
| `src/agents/regime_classifier_agent.py` | agent | `BaseAgent`, `agents.concerns.*`, `RegimeClassifier`, `redis_layer.keys`, `staleness_gate` |
| `src/redis_layer/keys.py` | shared interface | nothing |
| `scripts/run_hl.py` | transport/script | the agent + `HLConfig` |

Dependency arrows point inward: script → agent → (logic ← RegimeFilter) + redis interface. No SDK anywhere.

## Files to modify
- `src/redis_layer/keys.py` — add `regime_current(symbol) -> "regime:current:{symbol}"` helper + register `"regime:current:{symbol}": "string"` in `KEY_REGISTRY`.
- `scripts/run_hl.py` — add `_DEFAULT_REGIME_CONFIG` dict and start `RegimeClassifierAgent` as a daemon thread inside `_run_decomposed_stack` (after the data pipeline is up; alongside `HLTAAgent`). Publish-only, so it is safe to run; do **not** add to `--pipeline-only`.

## Files to create
- `src/strategy/regime_classifier.py` — pure `RegimeClassifier` (per-symbol stateful) wrapping `RegimeFilter` + a rolling ATR-percentile window; returns a `RegimeDecision`.
- `src/agents/regime_classifier_agent.py` — `RegimeClassifierAgent(BaseAgent)`; reads `hl:features:{symbol}:latest`, classifies, writes `regime:current:{symbol}`; 60s cadence; heartbeat.
- `tests/unit/test_hl_regime_classifier.py` — pure-logic tests: synthetic feature dicts → TRENDING / RANGE / VOLATILE + warmup `None`.
- `tests/unit/test_hl_regime_agent.py` — agent tests with `fakeredis`: seeds `hl:features:{symbol}:latest`, runs one cycle, asserts `regime:current:{symbol}` JSON + heartbeat key.

## New interfaces
```python
# src/strategy/regime_classifier.py
REGIME_TRENDING = "TRENDING"
REGIME_RANGE = "RANGE"
REGIME_VOLATILE = "VOLATILE"

@dataclass
class RegimeDecision:
    regime: str          # TRENDING | RANGE | VOLATILE
    adx: float
    atr_pct: float       # atr_1m / oracle_px * 10_000 (bps)
    atr_percentile: float  # 0..100 rank of atr_pct within rolling window (−1.0 if < min_samples)
    confidence: float    # 0..1

class RegimeClassifier:
    """Per-symbol stateful. One instance per symbol (RegimeFilter tracks EMA slope;
    classifier tracks a rolling ATR%% window). Config keys (dict, all optional):
      adx_trend_min=25.0, adx_range_max=20.0, spread_bps_lockout=20.0,
      vol_lockout_atr_bps=100.0, vol_atr_percentile=80.0,
      regime_atr_window=100, regime_atr_min_samples=20."""
    def __init__(self, config: dict) -> None: ...
    def classify(self, features: dict) -> RegimeDecision | None: ...
        # Returns None during warmup (adx_1m / atr_1m / oracle_px missing) → agent skips write.

# src/redis_layer/keys.py
def regime_current(symbol: str) -> str:
    """JSON string: {regime, adx, atr_pct, atr_percentile, confidence, symbol, ts_ms}.
    Writer: RegimeClassifierAgent (HL, publish-only). Readers: none on first ship."""
    return f"regime:current:{symbol}"

# src/agents/regime_classifier_agent.py
class RegimeClassifierAgent(BaseAgent):
    def __init__(self, config: GlobalConfig, hl_config: HLConfig,
                 redis_client: RedisClient, regime_config: dict) -> None: ...
    # name="hl_regime"; _get_cycle_interval_sec()->60.0; run_cycle() per symbol.
```

**Classification algorithm** (in `RegimeClassifier.classify`, reusing `RegimeFilter`):
1. Warmup guard: if `adx_1m is None or atr_1m is None or not oracle_px` → return `None`.
2. `atr_pct = atr_1m / oracle_px * 10_000`; push to rolling window; compute `atr_percentile` (percent of window samples ≤ current; `-1.0` until `>= regime_atr_min_samples`).
3. **VOLATILE** if `RegimeFilter.volatility_lockout(features)` is True **OR** (`atr_percentile >= 0` and `atr_percentile >= vol_atr_percentile`).
4. else **TRENDING** if `RegimeFilter.is_trend(features)` (ADX > `adx_trend_min` and `ema20_15m` slope > 0).
5. else **RANGE** if `RegimeFilter.is_range(features)` (ADX < `adx_range_max`); also the default for the in-between ADX band (no confirmed trend).
6. `confidence`: simple, deterministic — e.g. VOLATILE `min(1, atr_percentile/100 or atr_pct/vol_lockout_atr_bps)`, TRENDING `min(1, adx/50)`, RANGE `max(0.3, 1 - adx/adx_range_max)`. Keep it bounded [0,1]; exact formula at implementer's discretion but must be deterministic and unit-tested.

## Implementation order
1. **keys.py** — add `regime_current()` + registry entry (TDD: a trivial key-format test can live in `test_hl_regime_agent.py`).
2. **`RegimeClassifier`** (pure) — write `test_hl_regime_classifier.py` first; synthetic dicts driving each branch (warmup→None, high ADX+rising EMA→TRENDING, low ADX→RANGE, lockout/high-ATR-percentile→VOLATILE). Implement to green.
3. **`RegimeClassifierAgent`** — mirror `HLTAAgent` exactly: `super().__init__("hl_regime", config, redis_client)`, build `HeartbeatPublisher` / `SafeStateManager` / `RedisHealthGuard` / `SyncCycleLoop` (interval_sec_callable → `60.0`), `_initialize` creates one `RegimeClassifier(regime_config)` per `hl_config.symbols` + `self._heartbeat.start()`, `run_cycle` gates on `is_data_fresh(self.redis_ops)`, reads `hl_features(symbol)`, change-detects via `updated_ts_ms`, classifies, `string_set(regime_current(symbol), json.dumps(payload))`. Test with `fakeredis`.
4. **run_hl.py wiring** — `_DEFAULT_REGIME_CONFIG` + daemon thread in `_run_decomposed_stack`.

## Test plan
- `make test-hl` (HL brief — runs `tests/unit/test_hl_*.py` only; both new test files MUST be named `test_hl_*`).
- `test_hl_regime_classifier.py`: pure logic, no Redis — all 3 regimes + warmup `None` + ATR-percentile VOLATILE path (feed a window then a spike).
- `test_hl_regime_agent.py`: `fakeredis` + `redis_ops`; seed `hl:features:BTC:latest`, set `system:data_stale=0`, run `agent.run_cycle()`, assert `regime:current:BTC` JSON has `regime in {TRENDING,RANGE,VOLATILE}`; start/stop heartbeat writes `system:health:hl_regime`. Assert a stale-data cycle writes nothing.
- `make lint` clean.

## Documentation updates
- `memory/interfaces.md` — append on `/finish`: `RegimeClassifierAgent`, `RegimeClassifier`/`RegimeDecision`, and the `regime:current:{symbol}` key contract (ISO date stamp).
- CLAUDE.md Redis schema (Hyperliquid section) — add `regime:current:{symbol}` line.
- DOC-004 implementation-log entry on `/finish`.

## Do not touch
- No exchange/SDK imports anywhere (publish-only; reads Redis features that the pipeline already computed). No `hyperliquid`/`requests`/raw `redis` outside the existing adapter layers.
- Do **not** make TA/Risk/Executor read the regime in this story (zero behavioural coupling on first ship).
- Do not modify `RegimeFilter` semantics; only consume it.
- No Polymarket types — HL only (`from contracts import …` must not appear here).

## Pre-conditions / notes (decisions to confirm at checkpoint)
- **Key namespace**: story says literally `regime:current:{symbol}` (no `hl:` prefix). Implemented as written. ⚠️ Decision: keep `regime:current:{symbol}` vs. HL-convention `hl:regime:current:{symbol}`. Default = as written.
- **ADX source**: `hl:features` exposes `adx_1m` only (`adx_15m` not computed — documented HL-PR-06 gap; `RegimeFilter` already uses `adx_1m` as the 15m proxy). We inherit that approximation.
- **"ATR percentile"** is implemented as a rolling per-symbol window percentile (default 100 samples, 80th pct → VOLATILE), in addition to `RegimeFilter`'s absolute `vol_lockout_atr_bps`. Until `regime_atr_min_samples` (20) samples accumulate, only the absolute lockout drives VOLATILE.
- Regime thresholds live in a plain `regime_config` dict (HL convention — `HLConfig` holds only connection params; `_DEFAULT_STRATEGY_CONFIG` already carries `adx_trend_min`/`adx_range_max`/`spread_bps_lockout`/`vol_lockout_atr_bps`). No `config/schema.py` change.
- Redis keys referenced: `hl:features:{symbol}:latest` (exists, `hl_features()`), `system:data_stale` (exists), `system:health:{agent}` (exists), `regime:current:{symbol}` (**new — created in this brief**). Schema audit: PASS.
