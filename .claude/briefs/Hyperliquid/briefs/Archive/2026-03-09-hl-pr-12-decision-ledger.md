# Brief: HL-PR-08 Baseline Strategies + Regime Filters + Signal Logging
**Spec:** N/A  **Date:** 2026-03-09

## Acceptance Criteria
1. All three strategies return `None` if regime filter rejects; no signal emitted regardless of entry conditions.
2. Trend: requires `5m EMA(9) > EMA(21)` AND `15m EMA(20) slope > 0` AND `15m ADX(14) > adx_threshold` AND `l2_imbalance > imbalance_threshold`.
3. MeanRev: requires `15m ADX(14) < adx_range_threshold` AND `realized_vol_1h < vol_cap` AND `1m close < VWAP - z * ATR(14)` with positive imbalance (improving).
4. Breakout: requires `ATR(14,5m) / rolling_ATR(14,5m,20) < compression_ratio` AND price within narrow range AND spread stable.
5. `Signal` dataclass: `symbol, side: Side, size: float, confidence: float, setup_id: str, metadata: dict, exchange_ts: int`.
6. Signals published to Redis Stream `hl:signals:{symbol}` with fields: `exchange_ts, setup_id, side, confidence, symbol`.
7. All strategies + regime filter covered by `tests/unit/test_hl_strategies.py`.

---

## Feature availability / approximations

The `OnlineFeatureEngine` feature snapshot (`hl:features:{symbol}:latest`) provides the following relevant keys:
- `ema9_5m`, `ema20_5m`, `ema21_5m` — 5-minute EMAs
- `ema20_15m`, `ema21_15m`, `ema9_15m` — 15-minute EMAs
- `adx_1m` — **ADX only on 1m** (no adx_5m / adx_15m in feature engine)
- `atr_1m`, `atr_5m`, `atr_15m` — ATR per timeframe
- `vwap_1m` — cumulative 1m VWAP
- `l2_imbalance`, `spread_bps`, `ofi` — microstructure
- `mark_px`, `oracle_px` — current price from activeAssetCtx
- `updated_ts_ms` — snapshot timestamp

**Approximations (document in code comments):**
- `15m ADX` → use `adx_1m` as proxy (adx_15m not in feature engine; note with `# ADX approximation: using 1m ADX, 15m not computed`)
- `15m EMA(20) slope` → `RegimeFilter` tracks `_prev_ema20_15m` internally; slope = `ema20_15m - _prev_ema20_15m > 0`
- `1m close` → use `oracle_px` (from activeAssetCtx; falls back to `mark_px`)
- `realized_vol_1h` → use `atr_1m / oracle_px * 10_000` (ATR-based vol in bps)
- `rolling_ATR(14,5m,20)` → `BreakoutStrategy` maintains `collections.deque(maxlen=20)` of `atr_5m` values; mean computed each bar

---

## Files to modify
- `src/redis_layer/keys.py` — add `hl_signals(symbol: str) → str` key function returning `"hl:signals:{symbol}"`; add entry to `KEY_REGISTRY`

## Files to create
- `src/strategy/__init__.py` — empty package init (re-export `Signal`, `BaseStrategy`, `publish_signal`)
- `src/strategy/base.py` — `Signal` dataclass + `BaseStrategy` abstract class + `publish_signal()` function
- `src/strategy/regimes.py` — `RegimeFilter` class
- `src/strategy/trend.py` — `TrendContinuationStrategy`
- `src/strategy/mean_reversion.py` — `MeanReversionStrategy`
- `src/strategy/breakout.py` — `BreakoutStrategy`
- `tests/unit/test_hl_strategies.py` — unit tests for all strategies + regime filter

---

## New interfaces

### `src/strategy/base.py`
```python
@dataclass
class Signal:
    symbol: str
    side: Side
    size: float
    confidence: float
    setup_id: str
    metadata: dict
    exchange_ts: int

class BaseStrategy(ABC):
    def __init__(self, config: dict) -> None: ...
    @abstractmethod
    def on_bar(self, features: dict) -> Signal | None: ...

def publish_signal(redis_ops: RedisOperations, signal: Signal) -> None:
    # stream_add(hl_signals(signal.symbol), {exchange_ts, setup_id, side, confidence, symbol})
    # all values as str for Redis Stream compatibility
```

### `src/strategy/regimes.py`
```python
class RegimeFilter:
    """Shared regime gate. Called by each strategy before entry logic.

    Config keys (all float, with defaults):
      adx_trend_min: 25.0        # ADX must exceed this for trend regime
      adx_range_max: 20.0        # ADX must be below this for range regime
      spread_bps_lockout: 20.0   # spread > this triggers volatility lockout
      vol_lockout_atr_bps: 100.0 # atr_1m/oracle_px*10000 > this triggers lockout
    """
    def __init__(self, config: dict) -> None: ...
    def is_trend(self, features: dict) -> bool:
        # adx_1m > adx_trend_min AND ema20_15m slope > 0 (vs stored prev)
        # Returns False if adx_1m or ema20_15m is None (warmup)
        # Updates _prev_ema20_15m on each call
    def is_range(self, features: dict) -> bool:
        # adx_1m < adx_range_max
        # Returns False if adx_1m is None
    def volatility_lockout(self, features: dict) -> bool:
        # True if spread_bps > spread_bps_lockout
        # OR (atr_1m is not None AND oracle_px is not None AND atr_1m/oracle_px*10000 > vol_lockout_atr_bps)
        # MANDATORY — non-optional per §6 Risk Notes
```

### `src/strategy/trend.py`
```python
SETUP_ID = "hl_trend_continuation"

class TrendContinuationStrategy(BaseStrategy):
    """Trend continuation: 5m EMA crossover + VWAP pullback + L2 imbalance.

    Config keys (with defaults):
      imbalance_min: 0.10        # l2_imbalance must exceed this
      confidence: 0.65           # fixed signal confidence
      default_size: 1.0          # placeholder size (position sizing in HL-PR-09)
    """
    def on_bar(self, features: dict) -> Signal | None:
        # 1. volatility_lockout → None
        # 2. is_trend → None
        # 3. ema9_5m > ema21_5m (None if either is None)
        # 4. l2_imbalance > imbalance_min (None if l2_imbalance is None)
        # 5. Signal(side=LONG, setup_id=SETUP_ID, confidence=config.confidence,
        #           size=config.default_size, exchange_ts=features["updated_ts_ms"])
        # metadata: {ema9_5m, ema21_5m, l2_imbalance, adx_1m}
```

### `src/strategy/mean_reversion.py`
```python
SETUP_ID = "hl_mean_reversion"

class MeanReversionStrategy(BaseStrategy):
    """Mean reversion: VWAP-deviation + exhaustion proxy.

    Config keys (with defaults):
      z_threshold: 1.5           # price must be > z*ATR below/above VWAP
      vol_cap_bps: 100.0         # realized vol proxy (ATR/px*10000) must be below this
      imbalance_min: 0.05        # l2_imbalance must be positive
      confidence: 0.60
      default_size: 1.0
    """
    def on_bar(self, features: dict) -> Signal | None:
        # 1. volatility_lockout → None
        # 2. is_range → None
        # 3. vol check: atr_1m / oracle_px * 10_000 < vol_cap_bps (→ None if None or exceeds)
        # 4. price < vwap_1m - z * atr_1m → LONG candidate; price > vwap_1m + z * atr_1m → SHORT candidate
        # 5. l2_imbalance > imbalance_min for LONG; l2_imbalance < -imbalance_min for SHORT
        # metadata: {oracle_px, vwap_1m, atr_1m, l2_imbalance, deviation_bps}
```

### `src/strategy/breakout.py`
```python
SETUP_ID = "hl_breakout"

class BreakoutStrategy(BaseStrategy):
    """Breakout/volatility expansion: ATR compression + range break.

    Config keys (with defaults):
      compression_ratio: 0.70    # current atr_5m / rolling_mean_atr < this
      atr_window: 20             # size of rolling ATR window (5m bars)
      spread_cap_bps: 15.0       # spread must be below this (stable)
      imbalance_threshold: 0.05  # direction gate
      confidence: 0.62
      default_size: 1.0
    """
    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self._atr_history: deque = deque(maxlen=config.get("atr_window", 20))

    def on_bar(self, features: dict) -> Signal | None:
        # 1. volatility_lockout → None
        # 2. atr_5m is not None → append to _atr_history
        # 3. len(_atr_history) < atr_window → None (insufficient history)
        # 4. rolling_mean = mean(_atr_history); current atr_5m / rolling_mean < compression_ratio → None if not compressed
        # 5. spread_bps < spread_cap_bps → None if spread wide
        # 6. Direction: LONG if l2_imbalance > imbalance_threshold; SHORT if < -threshold; else None
        # metadata: {atr_5m, rolling_mean_atr, compression_pct, spread_bps}
```

### `src/redis_layer/keys.py` addition
```python
def hl_signals(symbol: str) -> str:
    """Redis Stream for HL trading signals. Published by strategy layer."""
    return f"hl:signals:{symbol}"
```

---

## Test plan

**Unit:** `tests/unit/test_hl_strategies.py` using `fakeredis`

Helper: `make_features(**overrides)` builds a complete feature dict (all FEATURE_NAMES keys present, all None by default, then apply overrides). This tests None-safety in strategies.

Test cases:
1. `test_regime_filter_trend_true` — adx_1m=30, ema20_15m rising (two calls) → is_trend True
2. `test_regime_filter_trend_adx_low` — adx_1m=10 → is_trend False
3. `test_regime_filter_range_true` — adx_1m=15 → is_range True
4. `test_regime_filter_volatility_lockout_spread` — spread_bps=50 → lockout True
5. `test_regime_filter_volatility_lockout_atr` — atr_1m/oracle_px exceeds cap → lockout True
6. `test_trend_signal_long` — full trend conditions (ema9_5m > ema21_5m, adx=30, slope>0, imbalance=0.3) → Signal(side=LONG, setup_id="hl_trend_continuation")
7. `test_trend_returns_none_regime_fail` — adx_1m=5 → returns None
8. `test_trend_returns_none_lockout` — spread_bps=50 → returns None regardless of other conditions
9. `test_trend_returns_none_ema_bearish` — ema9_5m < ema21_5m → None
10. `test_meanrev_long_below_vwap` — oracle_px < vwap_1m - 2*atr_1m, range regime, pos imbalance → Signal(LONG, "hl_mean_reversion")
11. `test_meanrev_returns_none_trend_regime` — adx_1m=30 → None
12. `test_meanrev_returns_none_high_vol` — atr vol proxy > vol_cap → None
13. `test_breakout_signal_on_compression` — atr_5m=1.0, rolling_mean=2.0 → Signal returned after 20-bar warmup
14. `test_breakout_none_insufficient_history` — fewer than atr_window bars → None
15. `test_breakout_none_no_compression` — atr_5m = rolling_mean → ratio=1.0 > 0.7 → None
16. `test_publish_signal_writes_to_stream` — call publish_signal with fakeredis; read stream; assert keys exchange_ts, setup_id, side, confidence, symbol all present with correct values
17. `test_all_strategies_none_on_warmup` — all features=None → all strategies return None (no exception)

---

## Do not touch
- `src/features/` — do not add ADX to 5m/15m; that is a separate enhancement
- `src/market_data/` — read only
- `src/domain/` — do not modify
- `src/venues/` — do not modify
- `src/agents/` — out of scope for this PR
- `src/execution/` — out of scope
- `src/risk/` — out of scope
- `src/backtest/` — out of scope
- Any Polymarket source files

---

## Pre-conditions / notes

1. `OnlineFeatureEngine` (HL-PR-06) is merged and produces 30-key feature snapshots. Feature keys are in `FEATURE_NAMES` (features/registry.py). Strategies consume the snapshot dict directly.
2. `Side` enum is `from domain import Side` (LONG/SHORT).
3. `RedisOperations.stream_add(key, fields, maxlen)` is available for publishing.
4. No `adx_5m` / `adx_15m` in feature engine — strategies use `adx_1m` as proxy. This is a documented approximation; the comment reads: `# NOTE: using adx_1m as proxy for 15m ADX — adx_15m not computed by OnlineFeatureEngine (HL-PR-06 gap)`
5. `hl_signals` key (e.g. `hl:signals:BTC`) is a new Redis Stream key — must be added to `redis_layer/keys.py` and `KEY_REGISTRY`.
6. Tests use `fakeredis.FakeRedis()` → `RedisClient` → `RedisOperations` pattern (matching conftest.py style for other HL tests).
7. `volatility_lockout` is **mandatory and non-configurable to disable** per §6 Risk Notes. It must be evaluated first in each strategy's `on_bar()`.
8. Strategies are stateful (RegimeFilter tracks prev EMA, BreakoutStrategy tracks ATR deque) — instantiate one per symbol in production; tests instantiate fresh instances per test.
9. `size` field in Signal is a placeholder (1.0 default) — position sizing will be implemented in HL-PR-09.
10. Run `make test-hl` to verify; `tests/unit/test_hl_strategies.py` must pass with zero failures.
