# Brief: LLM cost + value instrumentation + A/B harness (Story 227 / Sprint 2.5)
**Spec:** Notion Sprint 2.5 / Story 227  **Track:** Polymarket + shared  **Date:** 2026-06-04  **Effort:** M (~3–5 days)  **Depends on:** Story 226 (per-feature budget dict + `budget_remaining(feature)`) — lands FIRST  **Gates:** Sprint 3 / Story 233 (ships with `experiments.narrative.arm_split = 0.5`)

## Acceptance criteria
Verbatim from the story:
- Each LLM call writes to a `system:metrics:llm_calls` Redis **STREAM** with fields: `feature`, `cost_usd`, `decision_id`, `timestamp`, `experiment_arm` (`"on" | "off" | "control"`).
- On trade settlement, the resulting realized PnL is attributed back to ALL `decision_id`s that influenced it → `system:metrics:llm_value_per_dollar:{feature}` (sorted **SET** scored by timestamp; value = rolling Sharpe / rolling cost).
- Feature flags in config: `experiments.{feature}.enabled` (bool) and `experiments.{feature}.arm_split` (0.0–1.0 = fraction of decisions in the "on" arm).
- When `arm_split < 1.0`, decisions are split **DETERMINISTICALLY** by `hash(decision_id) % 100 < arm_split*100`, so on/off is apples-to-apples on the same market conditions.
- CLI: `python scripts/llm_experiment_report.py --feature narrative --window 7d` prints cost, Sharpe-on, Sharpe-off, p-value, recommendation.
- Unit tests cover: attribution arithmetic, deterministic split, missing-feature fallback.
- Integration test: simulate 100 trades with narrative on/off, verify the report runs and produces sensible numbers.

**Explicitly NOT in scope:** web dashboard (CLI is enough); multi-armed bandit / Thompson sampling (deterministic split is fine for v1); cross-feature interaction effects (assume independence).

## SOLID mapping
| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | Four separate concerns: arm assignment (pure hash split), call emission (stream writer), value attribution (settlement → sorted set), and reporting (read + stats). Each is its own module; the wrapper just calls the emitter, settlement just calls the attributor. | `src/experiments/arm.py`, `src/experiments/llm_call_log.py`, `src/experiments/value_attribution.py`, `src/experiments/report.py` |
| O — OCP | A new experiment feature = add an `experiments.{feature}` block in YAML; arm-split, emission and reporting are feature-keyed and need no code change. New stat = add a function in `report.py`. | `src/experiments/arm.py`, `config/defaults.yaml` |
| L — LSP | The instrumentation is purely additive: `complete()` keeps its `(content, cost, from_fallback)` contract; `analyze_sentiment` keeps returning `NarrativeSignal`; `_close_position` keeps returning `bool`. Instrumentation failures never change those return values. | `src/openrouter/wrapper.py`, `src/narrative/sentiment.py`, `src/executor/paper_settlement.py` |
| I — ISP | The stream emitter depends only on `RedisOperations.stream_add`; the attributor only on `sorted_set_add`/`sorted_set_trim`/`sorted_set_rev_range_by_rank`/`stream_range`; the report reads via `stream_range`/`sorted_set_range`. No module depends on the whole wrapper or settlement service. | `src/experiments/llm_call_log.py`, `src/experiments/value_attribution.py` |
| D — DIP | Arm-split and emission depend on the `ExperimentsConfig` dataclass abstraction, not on YAML. Value math depends on a plain `list[float]` of returns/costs, not on `TradeLog`/SQLite. The wrapper still owns the only `requests` import. | `src/config/schema.py`, `src/experiments/value_attribution.py` |

## Architecture layer map
| File | Layer | Depends on |
|---|---|---|
| `src/config/schema.py` | shared config | nothing (dataclasses) |
| `src/config/loader.py` | shared config | `schema.ExperimentsConfig`, `_SECTION_CLASSES` |
| `config/defaults.yaml` | shared config (data) | nothing |
| `src/redis_layer/keys.py` | shared interface | nothing |
| `src/experiments/arm.py` | logic (pure) | `ExperimentsConfig` |
| `src/experiments/llm_call_log.py` | logic (emission) | `RedisOperations`, `keys`, `arm` |
| `src/experiments/value_attribution.py` | logic (math + write) | `RedisOperations`, `keys` |
| `src/experiments/report.py` | logic (read + stats) | `RedisOperations`, `keys`, `value_attribution` |
| `src/openrouter/wrapper.py` | adapter facade (LLM boundary) | `OpenRouterClient`, `DailySpendTracker`, `experiments.llm_call_log` |
| `src/executor/paper_position_tracker.py` | executor (state) | `contracts`, `keys` |
| `src/executor/market_processor.py` | executor (open site) | `PaperPosition`, `market_context_reader.narrative_decision_id` |
| `src/executor/paper_settlement.py` | executor (settle site) | `experiments.value_attribution`, `PaperPosition` |
| `src/agents/narrative_agent.py` | agent | `experiments.llm_call_log` (passes `decision_id` to sentiment) |
| `src/narrative/sentiment.py` | logic | `OpenRouterWrapper` (threads `decision_id` only) |
| `scripts/llm_experiment_report.py` | CLI entrypoint | `config.loader`, `RedisClient`, `experiments.report` |

## Files to modify
- `src/config/schema.py` — add two dataclasses near `LLMConfig` (lines 73–82): `ExperimentConfig` (fields `enabled: bool = True`, `arm_split: float = 1.0`) and `ExperimentsConfig` (field `features: dict[str, ExperimentConfig] = field(default_factory=dict)`). Add `experiments: ExperimentsConfig = field(default_factory=ExperimentsConfig)` to `GlobalConfig` (the `llm` field is wired the same way at schema.py:284 per the map).
- `src/config/loader.py` — (1) add `ExperimentsConfig` to the `from .schema import (...)` block (loader.py:11–30); (2) add `"experiments": ExperimentsConfig` to `_SECTION_CLASSES` (loader.py:77–95). **Gotcha:** `cls(**section_data)` (loader.py:179) passes the raw YAML `experiments:` mapping straight into `ExperimentsConfig(**{"features": {...}})` — so the YAML must nest under a `features:` key, and the per-feature values must already be `ExperimentConfig` instances. They will NOT be: YAML gives plain dicts. Therefore add a `__post_init__` on `ExperimentsConfig` that coerces any `dict` value in `self.features` into `ExperimentConfig(**v)` (this also makes `cls(**section_data)` work without a custom loader branch). Add validation in `_validate_config` (loader.py:111) mirroring the existing `llm_daily_spend_cap_usd` check (loader.py:126–127): for each feature, `0.0 <= arm_split <= 1.0` else `raise ValueError`.
- `config/defaults.yaml` — add a top-level `experiments:` block (the `llm:` block is at lines 48–61; place `experiments:` adjacent). Seed `narrative` with `enabled: true`, `arm_split: 1.0` (full-on until Story 233 flips it to 0.5 — see Pre-conditions). Shape:
  ```yaml
  experiments:
    features:
      narrative:
        enabled: true
        arm_split: 1.0
  ```
- `src/redis_layer/keys.py` — add THREE helpers + three `KEY_REGISTRY` entries (`system_metrics_llm_calls` → stream, `system_metrics_llm_returns(feature)` → sorted_set, `system_metrics_llm_value_per_dollar(feature)` → sorted_set; see New interfaces; mirror `latency_events_stream` for the stream and `hl_latency` for the sorted sets).
- `src/openrouter/wrapper.py` — `complete()` gains an optional keyword `decision_id: str | None = None` and `feature: str | None = None` (default `None` ⇒ no emission, preserves every existing caller). After a **successful** call records cost (`self._spend_tracker.add(cost_usd)`, wrapper.py:68) AND after the cap-reached early return (wrapper.py:52–54), emit one `system:metrics:llm_calls` record via `experiments.llm_call_log.record_llm_call(...)`. **Constraint:** emission must be wrapped so a Redis failure NEVER changes the `(content, cost, from_fallback)` return (LSP). The wrapper has no `RedisOperations` today — inject one optional constructor arg `redis_ops: RedisOperations | None = None` (default `None` ⇒ emission is a no-op); see Pre-conditions for wiring. `feature` defaults to `task_type` when not given (task_type IS the feature dimension per the code map).
- `src/narrative/sentiment.py` — `analyze_sentiment(...)` gains `decision_id: str | None = None`. **Single source of the timestamp:** `analyze_sentiment` already stamps `timestamp=now_timestamp()` onto the returned `NarrativeSignal` (sentiment.py:93/150). The emitted call-record `decision_id` MUST be derived from that SAME timestamp so the executor can reconstruct a byte-equal id later. Because the signal timestamp is computed *after* the LLM call, derive the id at the call site from a single `now = now_timestamp()` captured at the TOP of `analyze_sentiment` and use that SAME `now` for both (a) `wrapper.complete(..., decision_id=f"narrative:{market_id}:{int(now*1000)}", feature="narrative")` and (b) every `NarrativeSignal(..., timestamp=now, ...)` it constructs (replace the internal `now_timestamp()` calls at lines 93/150 and the `_neutral_signal` timestamp with the captured `now`). When the caller passes an explicit `decision_id`, use it verbatim instead of minting. This guarantees `signal.timestamp` and the call-record id share one value, so `f"narrative:{market_id}:{int(signal.timestamp*1000)}"` reproduces the id offline. Return type unchanged. (NarrativeSignal stays schema-frozen — the id is NOT stored on the hash; it is *recomputable* from the already-present `timestamp` field.)
- `src/agents/narrative_agent.py` — `_analyze_market(self, cycle_id, market_id)` (verified signature) needs **no decision_id minting** under the option-(a) lifecycle above: it keeps calling `analyze_sentiment(market_id=..., market_context=..., wrapper=..., config=...)`, which now mints+emits the id internally from its own `now` (the value it also stamps onto `signal.timestamp`). `cycle_id` (`f"cycle_{int(time.time()*1000)}"`, line 118) is a latency-tracking handle and is NOT the per-decision id — do not use it. The id is never persisted by the agent; it is reconstructed at settlement from `narrative_signal.timestamp` (see executor + Pre-conditions).
- `src/executor/paper_position_tracker.py` — add ONE optional field to `PaperPosition`: `decision_ids: Optional[str] = None` (JSON array string, e.g. `'["narrative:m1:1717..."]'`), mirroring the existing PR-J `hypothesis_ids` field (paper_position_tracker.py:32). Serialize in `to_redis_hash()` only when not `None` (mirror lines 54–55) and deserialize in `from_redis_hash()` with the same `if "decision_ids" in data` guard (mirror line 83) — **backward-compat is mandatory**: a missing field must default to `None`, never `KeyError` (older open positions loaded post-deploy).
- `src/executor/market_context_reader.py` — add a module-level helper `narrative_decision_id(market_id: str, narrative_signal: NarrativeSignal | None) -> str | None` next to `narrative_bias_value` (line 39): returns `f"narrative:{market_id}:{int(narrative_signal.timestamp * 1000)}"`, or `None` when `narrative_signal is None`. Pure, no Redis. This is the single derivation used by both `market_processor` and the unit correlation guard, and it must produce the byte-equal id that `analyze_sentiment` minted from the same `signal.timestamp`.
- `src/executor/market_processor.py` — in `_build_paper_position` (line 516) populate `decision_ids` by DERIVING the narrative decision_id from the SAME source the narrative agent used — `market_ctx.narrative_signal.timestamp` (verified: `market_ctx.narrative_signal` is a `NarrativeSignal | None` with a `.timestamp` field, and `narrative_bias` is already read from `market_ctx.narrative_signal` at line 547). Concretely: if `market_ctx.narrative_signal is not None`, set `decision_ids = json.dumps([f"narrative:{market_id}:{int(market_ctx.narrative_signal.timestamp * 1000)}"])`; else `decision_ids=None`. **Do NOT use `entry_time`/`now_ts`** — that timestamp differs from the narrative signal's mint time (narrative runs on its own 30s loop; entry happens later on the 5-min cycle), so an `entry_time`-derived id would NEVER match the call-record id and every report join would be empty. Add a tiny helper `narrative_decision_id(market_id, narrative_signal) -> str | None` (mirroring `narrative_bias_value` in `market_context_reader.py:39`) so the same derivation is unit-testable and reusable.
- `src/executor/paper_settlement.py` — in `_close_position` (lines 98–123), AFTER the successful `_write_redis_log` and alongside `_write_hypothesis_outcome` (line 113), call `experiments.value_attribution.attribute_settlement(...)` via a new failure-isolated `_attribute_llm_value(market_id, position, net_pnl)` step. **Pass the fractional return as the Sharpe series:** `attribute_settlement(self._redis_ops, decision_ids=json.loads(position.decision_ids or "[]"), pnl_pct=net_pnl, realized_pnl_usd=net_pnl * position.size, ts=now_ts)`. `net_pnl` IS the per-trade `pnl_pct` (it is passed as `pnl_pct=net_pnl` into `build_trade_log` at line 153); `net_pnl * position.size` is the same `pnl_usdc` product computed at line 244 and is forwarded only for optional USD framing — it does NOT enter the Sharpe math (see value_attribution unit decision). Skip the call when `position.decision_ids` is `None`/empty. Place it AFTER the Redis log write (idempotency: the close re-runs next cycle if the Redis write fails) and wrap it so any failure is caught-and-logged like `_write_hypothesis_outcome` (lines 230–233) — attribution must never abort settlement.
- `src/openrouter/__init__.py` — no change required (helpers in `src/experiments/` are imported directly).

## Files to create
- `src/experiments/__init__.py` — package marker; re-export the four public functions (`assign_arm`, `record_llm_call`, `attribute_settlement`, plus the report's `build_experiment_report`).
- `src/experiments/arm.py` — pure, dependency-light arm assignment:
  - `assign_arm(decision_id: str, feature: str, config: ExperimentsConfig) -> str` — returns `"control"` when the feature is missing OR `enabled is False` (missing-feature fallback, AC); returns `"off"`/`"on"` via the deterministic split `int(hashlib.sha256(decision_id.encode()).hexdigest(), 16) % 100 < arm_split*100` ⇒ `"on"` else `"off"`. **Use `hashlib.sha256`, NOT Python's built-in `hash()`** — `hash()` is salted per-process (`PYTHONHASHSEED`) and is NOT deterministic across runs; the spec says "deterministically" and the report must reproduce the split offline. When `arm_split >= 1.0` → always `"on"`; `arm_split <= 0.0` → always `"off"`.
- `src/experiments/llm_call_log.py` — `record_llm_call(redis_ops, *, feature, cost_usd, decision_id, arm, ts=None, maxlen=1000) -> None`. Builds the dict `{"feature", "cost_usd", "decision_id", "timestamp", "experiment_arm"}` (all values stringified — `RedisOperations.stream_add` takes `dict[str, str]`) and calls `redis_ops.stream_add(system_metrics_llm_calls(), fields, maxlen=1000)`. `ts` defaults to `now_timestamp()`. Swallow + log exceptions (never raise into the LLM path).
- `src/experiments/value_attribution.py` — settlement → value math. **Unit decision (single, stated once):** the Sharpe **return series is `pnl_pct` — the fractional per-trade return** (the `net_pnl` value `_close_position` already holds; `build_trade_log(..., pnl_pct=net_pnl)` at paper_settlement.py:153). `realized_pnl_usd` (`net_pnl * position.size`, the `pnl_usdc` product at paper_settlement.py:244) is **only** carried for optional USD framing — it never enters the Sharpe math. This keeps Sharpe consistent with the repo definition (`src/backtest/reports.py:34`, which is over fractional returns) and makes `value_per_dollar` interpretable.
  - `attribute_settlement(redis_ops, *, decision_ids, pnl_pct, cost_usd=0.0, realized_pnl_usd=None, ts=None) -> None` — for each `decision_id`:
    1. parse its `feature` as `decision_id.split(":", 1)[0]` (see Pre-conditions);
    2. **append one raw sample** to the per-feature raw-returns store `system_metrics_llm_returns(feature)` (sorted set, score=`ts`, member=`f"{decision_id}|{pnl_pct:.6f}|{cost_usd:.6f}|{arm}"`) via `redis_ops.sorted_set_add(key, {member: ts})` then `redis_ops.sorted_set_trim(key, 1000)`. The `arm` is read back per-decision from the `llm_calls` stream at attribution time (helper below) so the raw store is self-describing; if the call record is not found, store `arm="control"`. **This store is the source of truth for the return/cost/arm series** — `attribute_settlement` and the report both read it.
    3. **recompute the rolling aggregate** by reading the WHOLE `system_metrics_llm_returns(feature)` sorted set back (`sorted_set_rev_range_by_rank(key, 0, -1)`), parsing each member into its `pnl_pct` and `cost_usd`, then `vpd = compute_value_per_dollar(returns, costs)`;
    4. write `vpd` into `system_metrics_llm_value_per_dollar(feature)` via `redis_ops.sorted_set_add(key, {member: ts})` then `redis_ops.sorted_set_trim(key, 1000)`, with **member encoding** `member = f"{decision_id}|{vpd:.6f}"` (the SCORE is the timestamp per the AC — "scored by timestamp"; the magnitude lives IN the member). This sorted set is the AC-mandated rolling-Sharpe/cost snapshot series; the *raw* per-decision data lives in `system_metrics_llm_returns` (step 2).
    - Wrap all Redis I/O so any failure is swallowed+logged (never raises into settlement).
  - `_lookup_arm(redis_ops, decision_id) -> str` — read `system:metrics:llm_calls` via `stream_range`, find the record whose `decision_id` matches, return its `experiment_arm`; `"control"` if absent. Used by `attribute_settlement` to stamp the arm onto the raw sample so the report's per-arm partition does not need a second cross-store join.
  - `compute_value_per_dollar(returns: list[float], costs: list[float]) -> float` — pure: `rolling_sharpe(returns) / max(sum(costs), 1e-9)`. Guard divide-by-zero.
  - `rolling_sharpe(returns: list[float]) -> float` — pure, numpy-based, **matching the existing repo definition** in `src/backtest/reports.py:34`: `0.0 if std == 0 else mean/std * sqrt(n)`, `std = np.std(returns, ddof=0)`, rf=0, no annualization. (State this explicitly so it is not "corrected" to ddof=1.) Operates on the per-trade `pnl_pct` return series, NOT an equity curve.
- `src/experiments/report.py` — read + stats + render:
  - `build_experiment_report(redis_ops, *, feature, window_sec, now=None) -> ExperimentReport` — concrete read/join over two concrete keys (`now` defaults to `now_timestamp()`; `lo = now - window_sec`):
    1. **arm map** — read `system_metrics_llm_calls()` via `stream_range`, keep only records with `feature == feature` AND `lo <= float(timestamp) <= now`, build `{decision_id: experiment_arm}`. (Stale, out-of-window calls are dropped here — the integration test asserts this.)
    2. **return/cost samples** — read the per-feature raw-returns store `system_metrics_llm_returns(feature)` windowed by SCORE via `redis_ops.sorted_set_range(system_metrics_llm_returns(feature), lo, now)` (returns `list[tuple[member, score]]` with scores — `sorted_set_range` always returns scores; do NOT pass `withscores`). Parse each member `f"{decision_id}|{pnl_pct}|{cost_usd}|{arm}"` → `{decision_id: (pnl_pct, cost_usd, arm)}`.
    3. **join + partition** — for each decision_id present in BOTH maps, take its `pnl_pct`/`cost_usd` and partition by arm (prefer the arm from the returns sample; fall back to the call-record arm). Build `on_returns`/`off_returns` (lists of `pnl_pct`) and `on_costs`/`off_costs` (lists of `cost_usd`) for arms `"on"`/`"off"` (ignore `"control"` for the A/B comparison).
    4. **stats** — `sharpe_on = rolling_sharpe(on_returns)`, `sharpe_off = rolling_sharpe(off_returns)`, `cost_on_usd = sum(on_costs)`, `cost_off_usd = sum(off_costs)`, `p_value = welch_p_value(on_returns, off_returns)`, `n_on = len(on_returns)`, `n_off = len(off_returns)`.
    5. **recommendation** — a human string keyed off the winning arm and significance, e.g. `"narrative ON wins (Sharpe {sharpe_on:.2f} vs {sharpe_off:.2f}, p={p_value:.3f})"` when `sharpe_on > sharpe_off`, the symmetric OFF message otherwise, and an "insufficient data" message when `n_on < 2 or n_off < 2`.
    - **Why this join works now:** the arm + raw `pnl_pct` + `cost_usd` are all persisted per-decision in `system_metrics_llm_returns` (see value_attribution), and the call→trade decision_id is byte-equal at both mint sites (see Pre-conditions — derived from `narrative_signal.timestamp`), so the partition populates both arms for real A/B data.
  - `welch_p_value(a: list[float], b: list[float]) -> float` — **hand-rolled, zero new deps** (scipy is NOT installed — see Pre-conditions): Welch's t-statistic + a two-sided normal-approximation p-value via `math.erf` (`p = 2 * (1 - 0.5*(1+erf(|t|/sqrt(2))))`). Return `1.0` when either arm has < 2 samples (cannot test). Document it as a normal-approx (exact only for large N) in the docstring.
  - `render_report(report: ExperimentReport) -> str` — pretty multi-line string for the CLI (mirror the plain-text style of `src/backtest/reports.py:render_report`).
  - `@dataclass ExperimentReport` fields: `feature: str`, `window_sec: int`, `n_on: int`, `n_off: int`, `cost_on_usd: float`, `cost_off_usd: float`, `sharpe_on: float`, `sharpe_off: float`, `p_value: float`, `recommendation: str`.
- `scripts/llm_experiment_report.py` — CLI entrypoint (mirror `scripts/reset_hl_trading_halt.py` shape: `sys.path.insert(0, "src")`, `load_config()`, `RedisClient(config.redis).connect()`, `RedisOperations(client)`, `try/finally: client.disconnect()`). `argparse` with `--feature` (default `"narrative"`) and `--window` (default `"7d"`; parse `Nd`/`Nh`/`Nm` → seconds via a small `_parse_window` helper). Calls `build_experiment_report` then prints `render_report`.
- `tests/unit/test_experiments_arm.py` — deterministic split + missing-feature fallback (AC):
  - same `decision_id` → same arm across repeated calls and across a fresh interpreter is implied by sha256 (assert identity within the test; document why `hash()` is wrong).
  - `arm_split=0.5` over many ids ≈ 50/50 (assert within tolerance, e.g. 40–60 of 100 ids on).
  - missing feature → `"control"`; `enabled=False` → `"control"`; `arm_split=1.0` → all `"on"`; `arm_split=0.0` → all `"off"`.
- `tests/unit/test_experiments_value_attribution.py` — attribution arithmetic (AC):
  - `rolling_sharpe([...])` matches the hand-computed `mean/std*sqrt(n)` (ddof=0); `std==0` → `0.0`.
  - `compute_value_per_dollar` = sharpe / total cost; zero-cost guard.
  - `attribute_settlement` writes a raw sample to `system_metrics_llm_returns(feature)` AND a vpd snapshot to `system_metrics_llm_value_per_dollar(feature)`. **Read back via the REAL API** — `redis_ops.sorted_set_rev_range_by_rank(key, 0, -1, withscores=True)` (rank-based, optional `withscores` flag) over fakeredis. (There is NO `sorted_set_reverse_range` method — that name would raise `AttributeError`.) Assert: the raw-store member parses to `decision_id|pnl_pct|cost_usd|arm` with the score == `ts`; the value member parses to `decision_id|value_per_dollar` with score == `ts`; and after two settlements for the same feature the recompute reflects BOTH samples (`vpd` recomputed over `[pnl_pct_1, pnl_pct_2]`).
  - `narrative_decision_id(market_id, signal)` returns `f"narrative:{market_id}:{int(signal.timestamp*1000)}"` and `None` for `signal=None`; assert it is **byte-equal** to the id `analyze_sentiment` would mint for the same `signal.timestamp` (the correlation guard).
- `tests/unit/test_experiments_report.py` — `welch_p_value` (two clearly-different samples → small p; identical → ~1.0; <2 samples → 1.0); `build_experiment_report` over a seeded `system:metrics:llm_calls` stream + `system:metrics:llm_returns:narrative` raw store produces sane numbers, BOTH `n_on>0` and `n_off>0`, and a non-empty `recommendation`.
- `tests/unit/test_llm_call_log.py` — `record_llm_call` writes one stream entry with exactly the five AC fields; Redis failure is swallowed (no raise).
- `tests/integration/test_llm_experiment_report.py` — `@pytest.mark.integration` (NOT `slow`, so it runs in `make test`). Seed a **KNOWN-good ON arm and a KNOWN-bad OFF arm** so the test validates the data flow, not just finiteness:
  - For 50 ids, `record_llm_call(arm="on", ...)` + `attribute_settlement(decision_ids=[id], pnl_pct=+<positive sample>, cost_usd=<small>, ts=recent)`; for 50 ids, `record_llm_call(arm="off", ...)` + `attribute_settlement(decision_ids=[id], pnl_pct=-<negative sample>, ...)`. Use the same `ts` (within window) and the same `narrative:{market_id}:{ts_ms}` id at BOTH the call-record and attribute sites so the join populates (this exercises the correlation fix end-to-end).
  - Also seed ONE stale ON call+sample at `ts = now - 30d` (outside a 7d window).
  - Assert: `n_on > 0 AND n_off > 0` (proves the decision_id join populated BOTH arms — guards against the silently-empty-join failure mode); `n_on + n_off == 100` (the stale one is excluded — proves windowing); `sharpe_on > sharpe_off` (directional — proves per-arm partition over RAW returns, not aggregate snapshots); `recommendation` names the ON arm as the winner; all of `sharpe_on/sharpe_off/p_value` finite. Use the `redis_ops` fixture from `tests/conftest.py`.

## New interfaces
```python
# src/config/schema.py
@dataclass
class ExperimentConfig:
    enabled: bool = True
    arm_split: float = 1.0  # fraction of decisions in the "on" arm (0.0–1.0)

@dataclass
class ExperimentsConfig:
    features: dict[str, ExperimentConfig] = field(default_factory=dict)
    def __post_init__(self) -> None:
        # YAML hands us plain dicts; coerce so cls(**section_data) works in loader.
        self.features = {
            k: v if isinstance(v, ExperimentConfig) else ExperimentConfig(**v)
            for k, v in (self.features or {}).items()
        }
# GlobalConfig gains:  experiments: ExperimentsConfig = field(default_factory=ExperimentsConfig)

# src/redis_layer/keys.py  (mirror latency_events_stream:115 and hl_latency:155)
def system_metrics_llm_calls() -> str:
    """Redis Stream of per-call LLM cost records (rolling 1000-entry window).
    Fields: feature, cost_usd, decision_id, timestamp, experiment_arm (on|off|control)."""
    return "system:metrics:llm_calls"

def system_metrics_llm_returns(feature: str) -> str:
    """Sorted set per feature: raw per-decision return/cost/arm samples (the source
    of truth for rolling Sharpe + per-arm A/B series). score=timestamp,
    member='{decision_id}|{pnl_pct:.6f}|{cost_usd:.6f}|{arm}'. Capped at 1000."""
    return f"system:metrics:llm_returns:{feature}"

def system_metrics_llm_value_per_dollar(feature: str) -> str:
    """Sorted set per feature: rolling-Sharpe/cost SNAPSHOT series.
    member='{decision_id}|{value_per_dollar:.6f}', score=timestamp. Capped at 1000."""
    return f"system:metrics:llm_value_per_dollar:{feature}"
# Registry entries (THREE new keys):
#     "system:metrics:llm_calls": "stream",
#     "system:metrics:llm_returns:{feature}": "sorted_set",
#     "system:metrics:llm_value_per_dollar:{feature}": "sorted_set",

# src/experiments/arm.py
def assign_arm(decision_id: str, feature: str, config: ExperimentsConfig) -> str:
    """Deterministic arm: 'control' if feature missing or disabled; else 'on'/'off'
    via sha256(decision_id) % 100 < arm_split*100. NEVER uses builtin hash()."""

# src/experiments/llm_call_log.py
def record_llm_call(redis_ops: RedisOperations, *, feature: str, cost_usd: float,
                    decision_id: str, arm: str, ts: float | None = None,
                    maxlen: int = 1000) -> None:
    """Append one record to system:metrics:llm_calls. Swallows+logs all errors."""

# src/experiments/value_attribution.py
def attribute_settlement(redis_ops: RedisOperations, *, decision_ids: list[str],
                         pnl_pct: float, cost_usd: float = 0.0,
                         realized_pnl_usd: float | None = None,
                         ts: float | None = None) -> None:
    """Per decision_id: append raw sample to system:metrics:llm_returns:{feature}
    (score=ts, member='{decision_id}|{pnl_pct:.6f}|{cost_usd:.6f}|{arm}'), recompute
    rolling Sharpe/cost over the whole feature store, and append the vpd snapshot to
    system:metrics:llm_value_per_dollar:{feature}. pnl_pct is the Sharpe return;
    realized_pnl_usd is USD framing only and never enters Sharpe. Swallows+logs all errors."""
def _lookup_arm(redis_ops: RedisOperations, decision_id: str) -> str:
    """Read system:metrics:llm_calls; return the matching record's experiment_arm, else 'control'."""
def compute_value_per_dollar(returns: list[float], costs: list[float]) -> float: ...
def rolling_sharpe(returns: list[float]) -> float:
    """ddof=0, rf=0, no annualization — matches src/backtest/reports.py:34."""

# src/experiments/report.py
@dataclass
class ExperimentReport:
    feature: str; window_sec: int; n_on: int; n_off: int
    cost_on_usd: float; cost_off_usd: float
    sharpe_on: float; sharpe_off: float; p_value: float; recommendation: str
def build_experiment_report(redis_ops: RedisOperations, *, feature: str,
                            window_sec: int, now: float | None = None) -> ExperimentReport: ...
def welch_p_value(a: list[float], b: list[float]) -> float:
    """Welch t-stat + math.erf normal-approx two-sided p. 1.0 if either arm <2 samples."""
def render_report(report: ExperimentReport) -> str: ...

# src/openrouter/wrapper.py  (additive, defaults preserve every existing caller)
def complete(self, task_type: str, messages: list[dict[str, Any]],
             max_tokens: int = 1024, temperature: float = 0.3,
             *, decision_id: str | None = None, feature: str | None = None
             ) -> tuple[str | None, float, bool]: ...
# OpenRouterWrapper.__init__(config: GlobalConfig, redis_ops: RedisOperations | None = None)

# src/narrative/sentiment.py  (additive)
def analyze_sentiment(market_id: str, market_context: dict, wrapper: OpenRouterWrapper,
                      config: NarrativeAgentConfig, *, decision_id: str | None = None
                      ) -> NarrativeSignal:
    """Captures one now=now_timestamp() at the top; mints
    decision_id=f'narrative:{market_id}:{int(now*1000)}' (unless caller passed one),
    emits the call record with it, AND stamps the SAME now onto NarrativeSignal.timestamp
    (replacing the internal now_timestamp() at sentiment.py:93/150) so the id is
    byte-reconstructable from signal.timestamp later. Return type unchanged."""

# src/executor/market_context_reader.py  (additive helper, mirrors narrative_bias_value:39)
def narrative_decision_id(market_id: str, narrative_signal: NarrativeSignal | None) -> str | None:
    """f'narrative:{market_id}:{int(narrative_signal.timestamp*1000)}', or None if signal is None.
    Byte-equal to the id analyze_sentiment minted for the same signal.timestamp."""

# src/executor/paper_position_tracker.py — PaperPosition gains:
#     decision_ids: Optional[str] = None   # JSON array string
```
**Existing call idioms to mirror (verified):**
- Stream write: `redis_ops.stream_add(key, fields_dict, maxlen=1000)` (executor_agent.py:522, latency_writer.py:30). `stream_add(self, key, fields: dict[str,str], maxlen=1000)`.
- Stream read: `redis_ops.stream_range(key)` (latency_writer.py:72).
- Sorted-set write: `redis_ops.sorted_set_add(key, {member: score})` then `redis_ops.sorted_set_trim(key, 1000)` (risk_agent.py:314–315, caps at 500 there — Story 227 uses 1000).
- Sorted-set read by SCORE range (time-windowed): `redis_ops.sorted_set_range(key, start, end)` — positional `start`/`end` are scores; **always returns `list[tuple[member, score]]`** (scores are always on; there is NO `withscores` param). Signature: `sorted_set_range(self, key, start: float, end: float)` (operations.py:88). Use this for the report's time-window read.
- Sorted-set read by RANK (newest-first, full set): `redis_ops.sorted_set_rev_range_by_rank(key, 0, -1, withscores=False)` — rank-based, optional `withscores` flag (operations.py:108; this is what `dashboard_api/routes/risk.py:33` actually calls — there is **no** `sorted_set_reverse_range` method on `RedisOperations`). Use this for `attribute_settlement`'s whole-set recompute read.

## Implementation order (TDD)
1. **keys.py** — write the THREE helpers (`system_metrics_llm_calls`, `system_metrics_llm_returns`, `system_metrics_llm_value_per_dollar`) + three registry entries. Update `tests/unit/test_redis_keys.py:98` `assert len(KEY_REGISTRY) == 46` → `== 49` (HARD trip-wire — verified count is exactly 46 today; 46 + 3 = 49). Add a `test_llm_metrics_keys_in_registry` assertion mirroring `test_hl_executor_pause_keys_in_registry` (lines 93–95) that asserts all three: `KEY_REGISTRY["system:metrics:llm_calls"] == "stream"`, `KEY_REGISTRY["system:metrics:llm_returns:{feature}"] == "sorted_set"`, `KEY_REGISTRY["system:metrics:llm_value_per_dollar:{feature}"] == "sorted_set"`. Run `make test-unit -k redis_keys` → green.
2. **config** — write `test_config` assertions first (loaded `experiments.features["narrative"].arm_split == 1.0`; missing-feature returns no entry; `arm_split` out of `[0,1]` raises). Then add `ExperimentConfig`/`ExperimentsConfig` to `schema.py`, wire `GlobalConfig`, add to loader imports + `_SECTION_CLASSES` + `_validate_config`, add the `experiments:` block to `defaults.yaml`. **Do NOT touch `llm_daily_spend_cap_usd`** — that is Story 226's field and lands first; this story only adds the orthogonal `experiments` section.
3. **arm.py** — `test_experiments_arm.py` first (deterministic split, 50/50 distribution, missing/disabled → control, edge `arm_split` 0/1). Implement `assign_arm` with `hashlib.sha256`.
4. **llm_call_log.py** — `test_llm_call_log.py` first (five-field record over fakeredis; error swallowed). Implement `record_llm_call`.
5. **value_attribution.py** — `test_experiments_value_attribution.py` first (rolling_sharpe ddof=0, value_per_dollar, zero-cost guard, sorted-set write member/score). Implement the three functions.
6. **report.py** — `test_experiments_report.py` first (welch_p_value cases; `build_experiment_report` over a seeded stream+sorted-set). Implement `welch_p_value`, `build_experiment_report`, `render_report`, `ExperimentReport`.
7. **wrapper + sentiment + agent wiring** — extend `complete()` (optional `decision_id`/`feature`, optional `redis_ops`, emit on success AND on cap-reached path, failure-isolated); in `analyze_sentiment`, capture ONE `now` at the top, mint+emit `decision_id=f"narrative:{market_id}:{int(now*1000)}"` (unless caller passed one), and stamp that SAME `now` onto every `NarrativeSignal.timestamp` it returns (replace the internal `now_timestamp()` at sentiment.py:93/150). `narrative_agent._analyze_market` needs NO id minting (the function mints internally). Add `market_context_reader.narrative_decision_id` + its byte-equal correlation unit test. Keep `tests/unit/test_openrouter_wrapper.py` + `test_narrative_sentiment.py` GREEN (defaults make emission a no-op when `redis_ops=None`; the timestamp is now a single captured `now`, so any test asserting `signal.timestamp` still sees a valid epoch — adjust only if a test pins the exact call to `now_timestamp()`).
8. **settlement attribution** — add `decision_ids` to `PaperPosition` (+ serializers, backward-compat guard) with a unit test in `tests/unit/` (round-trip `to_redis_hash`/`from_redis_hash` incl. missing-field default `None`); populate in `market_processor._build_paper_position` via `narrative_decision_id(market_id, market_ctx.narrative_signal)` (NOT `entry_time`); call `attribute_settlement(..., pnl_pct=net_pnl, realized_pnl_usd=net_pnl*size, ...)` in `paper_settlement._close_position` (failure-isolated, after Redis log write), which writes the raw sample to `system:metrics:llm_returns:{feature}` and recomputes the vpd snapshot. Keep existing `paper_settlement`/`paper_position_tracker` tests green.
9. **CLI** — `scripts/llm_experiment_report.py`; smoke-run against fakeredis is covered by the integration test.
10. **integration** — `tests/integration/test_llm_experiment_report.py` (100 calls on/off → report runs, finite numbers). Runs under `make test`.

## Test plan
- `make test-unit` — fast inner loop for steps 1–8 (new unit suites + unchanged wrapper/sentiment/settlement/config suites stay green).
- `make test` — full Polymarket gate; **must include** the new `@pytest.mark.integration` `test_llm_experiment_report.py` (integration is run by default `make test`; only `slow` is excluded). Use a generous Bash timeout.
- `make test-hl` — MUST stay green: `src/config/*`, `src/redis_layer/*`, `src/openrouter/*` are shared by both tracks; the additions are purely additive (optional fields, new section, new keys). Run it as a regression gate.
- `make lint` — clean (import/syntax).
- Targeted: `make test-unit -k "experiments or redis_keys or config or openrouter_wrapper or narrative_sentiment or paper_settlement"`.
- **scipy guard:** the p-value path uses only `math.erf` + numpy (numpy is already a dep). Do NOT `import scipy` — it is not installed and will ImportError in CI.

## Documentation updates
- `memory/interfaces.md` — append `assign_arm`, `record_llm_call`, `attribute_settlement`, `narrative_decision_id`, `build_experiment_report`/`welch_p_value`, the three new keys (`system:metrics:llm_calls`, `system:metrics:llm_returns:{feature}`, `system:metrics:llm_value_per_dollar:{feature}`), and the additive `complete(..., decision_id=, feature=)` / `analyze_sentiment(..., decision_id=)` / `PaperPosition.decision_ids` (ISO date 2026-06-04).
- `CLAUDE.md` Redis Key Schema (Polymarket section) — add `system:metrics:llm_calls`, `system:metrics:llm_returns:{feature}`, and `system:metrics:llm_value_per_dollar:{feature}` with one-line descriptions.
- `Docs/DOC-004-Development_Plan.md` — implementation-log entry for Story 227.
- `Docs/DOC-009-Lessons_Learned.md` — add a lesson if the `hash()`-vs-`sha256` determinism or the scipy-free p-value surfaces anything (session end, after tests pass).
- `Docs/Operator-Commands.md` (untracked, in working tree) — add the `python scripts/llm_experiment_report.py --feature narrative --window 7d` invocation.

## Do not touch
- **NarrativeAgent output schema is FROZEN** (Sprint 2.5 rule + AC): do not change `NarrativeSignal` (`src/contracts/narrative_signal.py`) or `write_narrative_signal`. `decision_id` propagation must NOT alter the `signal:narrative:{market_id}` hash fields the executor already reads — if a decision_id must persist via that hash, treat it as a NON-schema-breaking decision and confirm at checkpoint (see Pre-conditions; default avoids it).
- **Critical path is untouched** (Sprint 2.5 rule): Data→TA→Risk→Executor stays sync and <500ms. All instrumentation is on the Narrative (async) + settlement paths only; emission/attribution are best-effort and failure-isolated.
- **SDK isolation:** only `src/openrouter/*` may import `requests` / touch the LLM HTTP API. `src/experiments/*` depends on `RedisOperations` and numpy only — never `requests`.
- **Track boundary:** `src/experiments/*` is Polymarket+shared logic; do NOT import `src/venues/*` or `domain.*` into it, and do NOT import `src/contracts/*` into HL code. Shared edits (`config`, `redis_layer`, `openrouter`) must keep `make test-hl` green.
- **Story 226's field:** do not rework `llm_daily_spend_cap_usd` / `DailySpendTracker` here — 226 lands first and owns the per-feature budget. 227 only adds the orthogonal `experiments` section and reuses (does not modify) whatever budget API 226 leaves.
- **Out of scope (spec):** no web dashboard (CLI only); no bandit/Thompson sampling (deterministic split only); no cross-feature interaction modeling (assume independence).
- Do not "fix" the pre-existing `strategist_agent.complete(system_prompt=/user_prompt=)` signature mismatch — it is a known dead path (mocked in tests), out of scope; just don't assume the strategist is a live `complete()` caller when emitting.

## Pre-conditions / notes (each open question resolved with a concrete default)
- **Where does `complete()` get a `RedisOperations`?** The wrapper has none today and is built lazily inside `narrative_agent._initialize` as `OpenRouterWrapper(self.config)` (narrative_agent.py:80). **Default:** add an optional `redis_ops: RedisOperations | None = None` constructor arg (no-op emission when `None`, so every other construction site and all existing tests are unaffected), and pass `self.redis_ops` at the narrative_agent construction site. This keeps SDK isolation intact (the wrapper already lives in the LLM boundary layer and may hold a Redis handle for metrics; it still never lets `src/experiments` import `requests`).
- **Emit on the cap-reached / fallback path too?** **Default: yes** — emit a `cost_usd=0.0` record with the resolved `arm` on the cap-reached early return (wrapper.py:52) and on fallback returns, so the report's call counts reflect attempted decisions, not just billed ones. Skip emission only when `feature`/`decision_id` is `None`.
- **`feature` vs `task_type`.** The code map is explicit: there is no separate "feature" layer; `task_type` IS the feature dimension. **Default:** `feature` defaults to `task_type` inside `complete()`. The narrative path passes `feature="narrative"` explicitly (its task_type is `"sentiment"`, but the spec's experiment feature name is `narrative`) — so the experiment key uses the spec's feature taxonomy (`narrative`), while routing keeps using `task_type="sentiment"`. The two namespaces are intentionally distinct; only `narrative` is wired in v1.
- **What `decision_id` does PnL attribute to — narrative or strategist?** **Default: the per-market Narrative decision only** (it is the LLM input that influences a specific trade's direction/confidence via fusion). The strategist makes global param overrides, not per-trade decisions, and is currently a dead `complete()` path — out of scope for per-trade attribution. `decision_ids` on `PaperPosition` is a list (JSON array) to allow future many-to-many, but v1 holds 0 or 1 narrative id. **Trigger for populating it:** `market_ctx.narrative_signal is not None` (a signal was present at open), NOT `narrative_bias is not None` — a NEUTRAL signal yields `narrative_bias == 0.0` but is still a real LLM decision worth attributing. Use the `narrative_decision_id(market_id, narrative_signal)` helper, which returns `None` only when `narrative_signal is None`.
- **How does the narrative `decision_id` reach settlement, and how does the report join it back? (THE correlation — get this exactly right or every join is empty.)** `NarrativeSignal` is Redis-only, TTL 90s < 300s horizon, and is frozen by AC, so it cannot carry an extra id field to settlement. **The id is therefore not stored — it is RECONSTRUCTED, byte-equal, from the one field the signal already carries: `timestamp`.** Single source of the timestamp at BOTH mint sites:
  - **Mint (call record):** `analyze_sentiment` captures one `now = now_timestamp()` at the top, emits the call record with `decision_id = f"narrative:{market_id}:{int(now*1000)}"`, AND stamps that SAME `now` onto the returned `NarrativeSignal.timestamp` (replacing the internal `now_timestamp()` at sentiment.py:93/150). So `signal.timestamp` and the call-record id are derived from one value.
  - **Derive (position / settlement):** the executor reads `market_ctx.narrative_signal.timestamp` at open and stores `decision_ids = [f"narrative:{market_id}:{int(narrative_signal.timestamp*1000)}"]` on `PaperPosition` (survives to settlement on the position hash, same lifecycle as `narrative_bias`). At settlement, `attribute_settlement` writes that id into the returns store; the report reads the `llm_calls` arm map and the returns store and joins on this id.
  - **Why NOT `entry_time`:** narrative runs on its own 30s loop; entry happens later on the 5-min cycle, so `int(entry_time*1000) != int(signal.timestamp*1000)` and an `entry_time`-derived id would NEVER equal the call-record id — every report join would silently return empty and Sharpe would be computed over nothing. Using `narrative_signal.timestamp` (verified field, exposed via `market_ctx.narrative_signal.timestamp`) is what makes the ids byte-equal.
  - **Unit guard (required):** assert that, for a given signal timestamp `ts`, the agent-minted id (`analyze_sentiment` path) and the executor-derived id (`narrative_decision_id(market_id, signal)` helper) are byte-equal — otherwise the integration join is vacuous.
  - No `signal:narrative` hash field is added — the frozen schema is untouched; the id is purely recomputable from the existing `timestamp`.
- **`feature` lookup in `attribute_settlement`.** The decision_id is prefixed with its feature (`narrative:...`). **Default:** parse the feature as `decision_id.split(":", 1)[0]`. (Keeps attribution self-contained; no extra Redis read for the feature.) The per-decision `arm` is recovered by `_lookup_arm` reading the `llm_calls` stream once and stamped onto the raw-returns member so the report needs no second cross-store lookup.
- **Three sorted-set/stream stores, member vs score (resolves the "where do raw returns live?" gap):**
  - `system:metrics:llm_calls` (STREAM, AC): one record per LLM call — `{feature, cost_usd, decision_id, timestamp, experiment_arm}`. Holds the **arm** per decision_id. Read by the report (arm map) and by `_lookup_arm`.
  - `system:metrics:llm_returns:{feature}` (SORTED SET, **new — the raw-sample store this fix adds**): one record per settled decision — score=`ts`, member=`f"{decision_id}|{pnl_pct:.6f}|{cost_usd:.6f}|{arm}"`. Holds the **raw per-decision return + cost + arm**. This is the source of truth for the per-arm return/cost series; both `attribute_settlement` (recompute) and the report (per-arm partition) read it. Without this store there is nothing to recompute a rolling Sharpe FROM — that was the implementation-blocking gap.
  - `system:metrics:llm_value_per_dollar:{feature}` (SORTED SET, AC): the AC-mandated rolling-Sharpe/cost SNAPSHOT series — score=timestamp, member=`f"{decision_id}|{value_per_dollar:.6f}"` (aggregate magnitude in the member). Recomputed and appended by `attribute_settlement` after each settlement. (Note: do NOT feed this snapshot series into Welch's t-test — it is aggregate-of-aggregates; the t-test runs on the raw `pnl_pct` series from `llm_returns`.)
- **Caps.** **Default:** `system:metrics:llm_calls` stream `maxlen=1000` (matches `latency:events`/`executor:decisions`); both `system:metrics:llm_returns:{feature}` and `system:metrics:llm_value_per_dollar:{feature}` sorted sets trim to `1000` (matches `hl:latency`). All are constants in the writer modules, not config. (Note: the rolling-Sharpe recompute reads the WHOLE `llm_returns:{feature}` set — capped at 1000 — so "rolling" is bounded to the last 1000 settled decisions per feature, which is the intended window.)
- **Registry placeholder token.** **Default:** `{feature}` (matches the helper param). Documented because param-name and registry token are independent (the `system_health(agent_name)`→`{agent}` precedent).
- **p-value implementation.** scipy is NOT installed and is absent from `requirements.txt`/`pyproject.toml`. **Default:** hand-rolled Welch t-stat + `math.erf` normal-approx (zero new deps). Do not add scipy. `welch_p_value` returns `1.0` when either arm has < 2 samples.
- **Sharpe definition.** **Default:** reuse the repo's existing definition (`src/backtest/reports.py:34`): per-period, `ddof=0`, rf=0, no annualization — computed over the per-trade `pnl_pct` return series (NOT an equity curve). Stated so it is not silently "corrected" to ddof=1. (Note: `reports.py` is HL-track — do NOT import it; re-implement the one-line formula in `src/experiments/value_attribution.py` to respect the track boundary.)
- **Rolling window semantics.** **Default:** the report windows by TIME (`--window 7d` → trailing `window_sec` against the call `timestamp` / sorted-set score). "Rolling cost" = sum of `cost_usd` for that feature/arm within the window; "rolling Sharpe" = Sharpe over the windowed return series. (`src/metrics/cost_per_trade.py` does NOT window — re-implement real time-windowing in the report.)
- **What defines an arm in the test data?** **Default:** the `experiment_arm` field on each `system:metrics:llm_calls` record (set by `assign_arm` at call time). The integration test seeds 100 calls split ~50/50 via `record_llm_call(arm=...)`. No new field on `TradeLog` is needed.
- **`config/__init__.py`.** `ExperimentsConfig` follows the `from config.schema import X` convention (like `LLMConfig`); no `__init__.py` export change required.
- **`KEY_REGISTRY` count.** Verified exactly 46 today; Story 227 adds **3** keys (`system:metrics:llm_calls`, `system:metrics:llm_returns:{feature}`, `system:metrics:llm_value_per_dollar:{feature}`) → **49** (46 + 3). The `test_redis_keys.py:98` `== 46` assertion is a hard trip-wire — set it to `== 49`. Story 233's `system:metrics:llm_cost_per_decision` hash is a SEPARATE Sprint-3 story and is NOT added here (its brief bumps 49→50). Schema audit for the three new 227 keys: PASS.
