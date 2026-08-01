# Brief: HL Regime Classifier service (Story 231)
**Spec:** Notion Sprint 3 / Story 231  **Track:** HL  **Date:** 2026-06-05

Replaces the proposed generalist `HLOrchestratorAgent` with a thin, publish-only classifier shipped as one cohesive vertical slice: **key contract → pure logic → thin BaseAgent → stack wiring**. ~300 LOC across 2 source + 2 test files. Reuses the existing 96-line `RegimeFilter` (`src/strategy/regimes.py`, boundary-clean) and adds a new per-symbol rolling ATR-percentile window. Net-new HL `regime:current:{symbol}` key with **zero readers** on first ship.

## Acceptance criteria
Verbatim from the story:
- `src/redis_layer/keys.py` gains a `regime_current(symbol)` helper plus a matching `KEY_REGISTRY` entry, following the established `hl_features`/`hl_signals` pattern. The exact key string (`hl:` prefix vs literal `regime:current:{symbol}`) is resolved at the pre-coding checkpoint before the helper is written — see riskFlags.
- `src/strategy/regime_classifier.py` defines a per-symbol stateful `RegimeClassifier` wrapping `RegimeFilter` plus a rolling ATR-percentile window; it returns a `RegimeDecision` dataclass and returns `None` during warmup (until `regime_atr_min_samples=20` samples accumulate). Pure logic, no Redis, fully exercisable with synthetic feature dicts.
- `src/agents/regime_classifier_agent.py` defines a `BaseAgent` (`RegimeClassifierAgent`) mirroring `HLTAAgent` scaffolding (`HeartbeatPublisher`/`SafeStateManager`/`RedisHealthGuard`/`SyncCycleLoop`) that gates on `is_data_fresh`, reads `hl_features(symbol)`, change-detects on `updated_ts_ms`, classifies, and writes `regime_current(symbol)` as JSON. HLTAAgent's feedback threshold, contrarian gate, and multi-strategy fusion are explicitly OUT of scope.
- Zero direct effect on TA/Risk/Executor on first ship: the agent is publish-only with no readers; a stale cycle (`system:data_stale=1`) writes nothing; the heartbeat key `system:health:hl_regime` is published on start/stop.
- `scripts/run_hl.py` gains a `_DEFAULT_REGIME_CONFIG` dict and starts `RegimeClassifierAgent` as a daemon thread inside `_run_decomposed_stack` (following the existing TA/Risk/Executor thread pattern). It is NOT added to `--pipeline-only`.

## SOLID mapping
| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | Pure classification logic (`RegimeClassifier`) is fully separate from the agent's I/O loop; the agent only gates → reads features → calls classifier → writes Redis. One reason to change each. | `src/strategy/regime_classifier.py` vs `src/agents/regime_classifier_agent.py` |
| O — OCP | Classifier *reuses* `RegimeFilter` unmodified and *adds* an ATR-percentile component; a different regime taxonomy = a new classifier class, no agent change. `RegimeFilter` semantics untouched. | `src/strategy/regime_classifier.py` |
| L — LSP | `RegimeClassifierAgent` is a drop-in `BaseAgent` like `HLTAAgent` (`_initialize`/`_run_loop`/`_cleanup`); substitutable in the `run_hl.py` daemon-thread start. | `src/agents/regime_classifier_agent.py` |
| I — ISP | Agent depends only on `RedisOperations` (read features / write regime) + the four lifecycle concerns; no fat interface, no exchange client. | `src/agents/regime_classifier_agent.py` |
| D — DIP | Agent depends on the pure `RegimeClassifier` (logic) and `self.redis_ops` (I/O abstraction); no SDK, no `hyperliquid`, no raw `redis`. | `src/agents/regime_classifier_agent.py` |

## Architecture layer map
| File | Layer | Depends on |
|---|---|---|
| `src/strategy/regime_classifier.py` | logic (pure) | `src/strategy/regimes.py` (`RegimeFilter`), `dataclasses` + `collections.deque` (stdlib only) |
| `src/agents/regime_classifier_agent.py` | agent | `agents.base.BaseAgent`, `agents.concerns.*` (`HeartbeatPublisher`/`SafeStateManager`/`RedisHealthGuard`/`SyncCycleLoop`), `agents.staleness_gate.is_data_fresh`, `strategy.regime_classifier.RegimeClassifier`, `redis_layer.keys`, `config.schema.GlobalConfig`, `venues.hyperliquid.config.HLConfig` |
| `src/redis_layer/keys.py` | shared interface | nothing |
| `scripts/run_hl.py` | transport/script | the agent + `HLConfig` + `GlobalConfig` |

Dependency arrows point inward: script → agent → (logic ← `RegimeFilter`) + redis-key interface. **No SDK anywhere; no `src/contracts/` import (HARD HL rule).**

## Files to modify
- **`src/redis_layer/keys.py`** — add a `regime_current(symbol) -> str` helper directly after `hl_signals` / before the HL `risk_approved` block (HL section, lines ~210–246), AND register the matching pattern in `KEY_REGISTRY` (the dict at line ~266) as `"string"`. Default form (per template gold standard): returns `f"regime:current:{symbol}"`, registry key `"regime:current:{symbol}": "string"`. **⚠️ Lock the namespace at the pre-coding checkpoint** (see riskFlags) — if the checkpoint chooses the HL convention, both the helper return and the registry key become `hl:regime:current:{symbol}`. Docstring must name the writer (`RegimeClassifierAgent`, HL, publish-only) and state "Readers: none on first ship."
- **`scripts/run_hl.py`** — (1) add a module-level `_DEFAULT_REGIME_CONFIG` dict after `_DEFAULT_STRATEGY_CONFIG` (line ~59) carrying the regime thresholds (see New interfaces). (2) Inside `_run_decomposed_stack` (line ~100), after the `HLExecutorAgent` thread start (line ~153) and before the "Decomposed HL stack running" log, construct `RegimeClassifierAgent(config=global_cfg, hl_config=cfg, redis_client=redis_client, regime_config=_DEFAULT_REGIME_CONFIG)` and start it as a daemon thread `name="hl-regime-agent"` calling `.start` (mirror the existing `threading.Thread(target=agent.start, daemon=True, name=...).start()` pattern; a `time.sleep(1)` stagger is optional). Add `from agents.regime_classifier_agent import RegimeClassifierAgent` to the local import block at the top of `_run_decomposed_stack` (lines 101–105). **Do NOT touch `_run_pipeline_only`** — the classifier is not part of `--pipeline-only`.

## Files to create
- **`src/strategy/regime_classifier.py`** — pure, per-symbol stateful `RegimeClassifier` wrapping a `RegimeFilter` instance + a `deque(maxlen=regime_atr_window)` ATR-percentile window; `classify(features) -> RegimeDecision | None`. Returns `None` during warmup (missing `adx_1m`/`atr_1m`/`oracle_px`). No Redis, no I/O, no logging side-effects.
- **`src/agents/regime_classifier_agent.py`** — `RegimeClassifierAgent(BaseAgent)`; name `"hl_regime"`; mirrors `HLTAAgent` scaffolding exactly. Reads `hl_features(symbol)`, change-detects via `updated_ts_ms`, classifies, writes `regime_current(symbol)` JSON via `self.redis_ops.string_set(...)`. 60s cadence; heartbeat on start/stop.
- **`tests/unit/test_hl_regime_classifier.py`** — pure-logic tests with synthetic feature dicts: warmup→`None`, high-ADX+rising-EMA→`TRENDING`, low-ADX→`RANGE`, lockout/high-ATR-percentile→`VOLATILE`, bounded-confidence assertions.
- **`tests/unit/test_hl_regime_agent.py`** — `fakeredis` + `RedisOperations`: seed `hl:features:BTC:latest`, set `system:data_stale=0`, run one `agent.run_cycle()`, assert `regime:current:BTC` JSON; assert a stale-data cycle (`system:data_stale=1`) writes nothing; assert start/stop publishes/clears `system:health:hl_regime`.

## New interfaces

```python
# src/strategy/regime_classifier.py
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from strategy.regimes import RegimeFilter

REGIME_TRENDING = "TRENDING"
REGIME_RANGE = "RANGE"
REGIME_VOLATILE = "VOLATILE"


@dataclass
class RegimeDecision:
    regime: str            # TRENDING | RANGE | VOLATILE
    adx: float             # adx_1m (proxy for 15m ADX — HL-PR-06 gap, inherited)
    atr_pct: float         # atr_1m / oracle_px * 10_000  (bps)
    atr_percentile: float  # 0..100 rank of atr_pct within rolling window; -1.0 until >= min_samples
    confidence: float      # bounded [0, 1]


class RegimeClassifier:
    """Per-symbol stateful classifier. ONE instance per symbol (RegimeFilter tracks
    EMA20-15m slope; this also tracks a rolling ATR%% window).

    config (dict, all optional — defaults match RegimeFilter / _DEFAULT_REGIME_CONFIG):
      adx_trend_min=25.0, adx_range_max=20.0, spread_bps_lockout=20.0,
      vol_lockout_atr_bps=100.0, vol_atr_percentile=80.0,
      regime_atr_window=100, regime_atr_min_samples=20
    """

    def __init__(self, config: dict) -> None:
        self._filter = RegimeFilter(config)
        self._vol_atr_percentile = float(config.get("vol_atr_percentile", 80.0))
        self._min_samples = int(config.get("regime_atr_min_samples", 20))
        window = int(config.get("regime_atr_window", 100))
        self._atr_window: deque[float] = deque(maxlen=window)

    def classify(self, features: dict) -> RegimeDecision | None:
        ...  # None during warmup; else a RegimeDecision (see algorithm below)


# src/redis_layer/keys.py  (namespace locked at checkpoint)
def regime_current(symbol: str) -> str:
    """JSON string: {regime, adx, atr_pct, atr_percentile, confidence, symbol, ts_ms}.

    Writer: RegimeClassifierAgent (HL, publish-only). Readers: none on first ship.
    """
    return f"regime:current:{symbol}"
# KEY_REGISTRY += {"regime:current:{symbol}": "string"}


# src/agents/regime_classifier_agent.py
class RegimeClassifierAgent(BaseAgent):
    def __init__(
        self,
        config: GlobalConfig,
        hl_config: HLConfig,
        redis_client: RedisClient,
        regime_config: dict,
    ) -> None:
        super().__init__("hl_regime", config, redis_client)
        # build HeartbeatPublisher / SafeStateManager / RedisHealthGuard / SyncCycleLoop
        # EXACTLY as HLTAAgent does (same kwargs from config.system); interval -> 60.0

    def _get_cycle_interval_sec(self) -> float:
        return 60.0

    def _run_loop(self) -> None:
        self._sync_loop.run()

    def _initialize(self) -> None:
        # one RegimeClassifier(self._regime_config) per self._hl_config.symbols;
        # self._last_processed_ts[symbol] = 0; then self._heartbeat.start()
        ...

    def run_cycle(self) -> None:
        if not is_data_fresh(self.redis_ops):
            return  # stale cycle writes nothing (AC: zero effect)
        for symbol in self._hl_config.symbols:
            raw = self.redis_ops.string_get(hl_features(symbol))
            if not raw:
                continue
            features = json.loads(raw)
            updated_ts = features.get("updated_ts_ms", 0) or 0
            if updated_ts <= self._last_processed_ts.get(symbol, 0):
                continue
            self._last_processed_ts[symbol] = updated_ts
            decision = self._classifiers[symbol].classify(features)
            if decision is None:
                continue  # warmup — no write
            payload = {
                "regime": decision.regime,
                "adx": decision.adx,
                "atr_pct": decision.atr_pct,
                "atr_percentile": decision.atr_percentile,
                "confidence": decision.confidence,
                "symbol": symbol,
                "ts_ms": int(time.time() * 1000),
            }
            self.redis_ops.string_set(regime_current(symbol), json.dumps(payload))

    def _cleanup(self) -> None:
        self._heartbeat.stop()
```

**Classification algorithm** (inside `RegimeClassifier.classify`, reusing `RegimeFilter` — `volatility_lockout` / `is_trend` / `is_range`):
1. **Warmup guard:** `adx = features.get("adx_1m")`, `atr_1m = features.get("atr_1m")`, `oracle_px = features.get("oracle_px")`. If `adx is None or atr_1m is None or not oracle_px` → `return None` (agent skips write). Do NOT push to the ATR window on this path.
2. `atr_pct = atr_1m / oracle_px * 10_000.0`; append to `self._atr_window`; compute `atr_percentile` = `100.0 * (count of samples in window <= atr_pct) / len(window)` **only once `len(window) >= self._min_samples`**, else `atr_percentile = -1.0`. (Percentile is computed on the post-append window, including the current sample — the spike must rank against the filled window; unit-test the off-by-one explicitly per riskFlags.)
3. **VOLATILE** if `self._filter.volatility_lockout(features)` **OR** (`atr_percentile >= 0.0` and `atr_percentile >= self._vol_atr_percentile`).
4. else **TRENDING** if `self._filter.is_trend(features)` (ADX > `adx_trend_min` AND `ema20_15m` slope > 0 — `RegimeFilter` owns the slope state).
5. else **RANGE** otherwise — this covers both `self._filter.is_range(features)` (ADX < `adx_range_max`) AND the in-between ADX band (no confirmed trend, not ranging). RANGE is the safe default label.
6. **confidence** (deterministic, bounded `[0, 1]`, unit-tested):
   - VOLATILE → `min(1.0, max(atr_percentile / 100.0 if atr_percentile >= 0 else 0.0, atr_pct / vol_lockout_atr_bps))`
   - TRENDING → `min(1.0, adx / 50.0)`
   - RANGE → `max(0.3, min(1.0, 1.0 - adx / adx_range_max))`
   - Exact arithmetic is at implementer discretion but MUST be deterministic, clamped to `[0, 1]`, and asserted in tests.

**Implementation note (TDD order):** write `test_hl_regime_classifier.py` first (drive each branch with synthetic dicts), implement the classifier to green; then `keys.py` helper; then mirror `HLTAAgent` for the agent and write `test_hl_regime_agent.py`; finally wire `run_hl.py`. The agent's heartbeat/safe-state/redis-health/sync-loop construction is a near-verbatim copy of `HLTAAgent.__init__` (lines 65–93) — reuse the same `config.system` kwargs.

`_DEFAULT_REGIME_CONFIG` for `run_hl.py` (regime thresholds live in a plain dict — HL convention, `HLConfig` holds only connection params; no `config/schema.py` change):
```python
_DEFAULT_REGIME_CONFIG = {
    "adx_trend_min": 25.0,
    "adx_range_max": 20.0,
    "spread_bps_lockout": 20.0,
    "vol_lockout_atr_bps": 100.0,
    "vol_atr_percentile": 80.0,
    "regime_atr_window": 100,
    "regime_atr_min_samples": 20,
}
```

## Test plan
Run with `make test-hl` (HL brief — collects `tests/unit/test_hl_*.py` only; **both new files MUST be named `test_hl_*`**). `make lint` clean.

**`tests/unit/test_hl_regime_classifier.py`** (pure logic, no Redis) — covers AC #2 + riskFlags:
- `test_warmup_returns_none` — a feature dict missing `adx_1m` (and/or `atr_1m`/`oracle_px`) → `classify(...) is None`.
- `test_trending` — high `adx_1m` (e.g. 35) with two successive calls where `ema20_15m` rises (slope > 0) → `regime == TRENDING`; the first call may be RANGE/None because `RegimeFilter` needs a prior EMA sample to establish slope — assert on the second call.
- `test_range` — `adx_1m` below `adx_range_max` (e.g. 15), flat EMA → `regime == RANGE`.
- `test_volatile_absolute_lockout` — `spread_bps` over `spread_bps_lockout` OR `atr_1m/oracle_px*1e4` over `vol_lockout_atr_bps`, BEFORE the window fills → `regime == VOLATILE` (proves VOLATILE is driven by the absolute lockout during warmup, per riskFlags).
- `test_volatile_atr_percentile` — **off-by-one guard:** feed `regime_atr_min_samples` low-ATR samples (each below the absolute lockout, low ADX so the baseline is RANGE), then feed one high-ATR spike that exceeds `vol_atr_percentile` rank but stays under the absolute `vol_lockout_atr_bps` → `regime == VOLATILE` and `0 <= atr_percentile <= 100`. Assert `atr_percentile == -1.0` on a call made before `min_samples` is reached.
- `test_confidence_bounded` — across all branches, `0.0 <= decision.confidence <= 1.0`.

**`tests/unit/test_hl_regime_agent.py`** (`fakeredis` + `RedisOperations`) — covers AC #3 + #4:
- `test_regime_current_key_format` — `regime_current("BTC")` returns the locked key string; `"regime:current:{symbol}"` (or HL-prefixed form) is present in `KEY_REGISTRY` mapped to `"string"`.
- `test_cycle_writes_regime` — seed a non-warmup `hl:features:BTC:latest` (include `adx_1m`, `atr_1m`, `oracle_px`, `ema20_15m`, fresh `updated_ts_ms`) and enough prior cycles (or a pre-filled classifier) to clear warmup; `system:data_stale=0`; run `agent.run_cycle()`; assert `regime:current:BTC` is valid JSON with `regime in {TRENDING, RANGE, VOLATILE}` and `0 <= confidence <= 1`.
- `test_stale_cycle_writes_nothing` — `system:data_stale=1`; run `agent.run_cycle()`; assert `regime:current:BTC` is absent (AC #4: stale cycle writes nothing).
- `test_change_detection_skips_unchanged` — run twice with the same `updated_ts_ms`; assert the second cycle does not overwrite (e.g. classifier `classify` not re-invoked / key timestamp unchanged).
- `test_heartbeat_published` — `agent.start()` on a thread (or call `_initialize()` directly), assert `system:health:hl_regime` is written; `agent.stop()` stops the heartbeat without error.

## Out of scope
- **No coupling to TA/Risk/Executor** — publish-only, zero readers on first ship. Do NOT make any agent read `regime:current:{symbol}` in this story. (Future consumer = a regime-aware HL MetaLearner, a different sprint.)
- HLTAAgent's **feedback threshold** (`hl:risk:feedback`), **contrarian gate** (`hl:executor:positions`), and **multi-strategy fusion / signal prioritization** — explicitly excluded; the classifier neither reads feedback nor publishes signals.
- The original `HLOrchestratorAgent` charter: **no** config pushing to other agents, **no** heartbeat-watching of peers, **no** reasoning/coordination loops. Single-responsibility, no authority.
- Do NOT modify `RegimeFilter` semantics (the `adx_1m`→15m-ADX proxy / HL-PR-06 gap is inherited, not fixed here). Only consume it.
- No `config/schema.py` change (thresholds live in `_DEFAULT_REGIME_CONFIG`). No `--pipeline-only` wiring. No exchange/SDK/raw-`redis` imports. No Polymarket types (`from contracts import …` MUST NOT appear — HARD HL boundary rule).

## Definition of done
- `make test-hl` passes (both new `test_hl_*` files green); `make test-unit` and `make lint` clean — no regression to existing HL tests.
- All five acceptance criteria met: `keys.py` helper + registry entry (namespace locked at checkpoint); pure `RegimeClassifier` returning `RegimeDecision`/`None` with the rolling ATR-percentile window; thin `RegimeClassifierAgent` mirroring `HLTAAgent` scaffolding (gate → read → change-detect → classify → write JSON); zero effect on TA/Risk/Executor (publish-only, stale cycle writes nothing, `system:health:hl_regime` on start/stop); `run_hl.py` `_DEFAULT_REGIME_CONFIG` + daemon-thread start in `_run_decomposed_stack`, not in `--pipeline-only`.
- **Pre-coding checkpoint resolved:** key namespace (`regime:current:{symbol}` per gold-standard template vs HL-convention `hl:regime:current:{symbol}`) decided and applied consistently to the helper, registry, agent write, and tests. Renaming after merge is a breaking contract change — lock it before writing the helper.
- On `/finish`: append to `memory/interfaces.md` (`RegimeClassifierAgent`, `RegimeClassifier`/`RegimeDecision`, the `regime:current:{symbol}` key contract, ISO date); add the key line to CLAUDE.md Redis schema (Hyperliquid section); add a DOC-004 implementation-log entry.