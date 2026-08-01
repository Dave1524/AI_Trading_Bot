# Brief: Unified Agents Phase 1 — Config, Abstractions & Decomposition Plan
**Spec:** PR-Unified-Agents-01 (Docs/PR-Unified-Agents-01-Config-and-Abstractions.md)  **Date:** 2026-03-20

## Acceptance criteria
(verbatim from PR doc "Definition of Done"):
- `trading.venues` is in config schema and defaults to `["polymarket"]`
- `POLYSCALPER_TRADING_VENUES` env override works (comma-separated)
- Validation rejects unknown venues, empty list, and deduplicates
- `src/adapters/` package exists with Protocols and canonical types
- Adapter package has zero imports from `contracts` or `venues.hyperliquid`
- DOC-004 updated with config and roadmap reference
- CLAUDE.md updated with `src/adapters/` paths and imports
- Unit tests for config, validation, and adapter imports pass
- All existing tests pass (`make test`); no behavior change
- DOC-010 #39 annotated: "Phase 1 complete — foundation only; remains open until Phase 5"
- This PR doc is linked from `Unified-Agents-Roadmap.md`

## Files to modify

### Config
- `src/config/schema.py` — Add `TradingConfig` dataclass with `venues: list[str]` (default `["polymarket"]`); add `trading: TradingConfig` field to `GlobalConfig`
- `src/config/loader.py` — Import `TradingConfig`; add `"trading": TradingConfig` to `_SECTION_CLASSES`; add `"TRADING_VENUES"` to `_ENV_OVERRIDES` with comma-split lambda; add venue validation in `_validate_config`
- `src/config/__init__.py` — Add `TradingConfig` to re-exports
- `config/defaults.yaml` — Add `trading:` section with `venues: ["polymarket"]`

### Documentation
- `Docs/DOC-004-Development_Plan.md` — Note `trading.venues` config and link to Unified-Agents-Roadmap.md
- `CLAUDE.md` — Add `src/adapters/` to Source Paths; add import convention `from adapters.interfaces import ExecutionAdapter`; add `TradingConfig` to config schema listing
- `Docs/DOC-010-Snag_List.md` — Annotate #39: "Phase 1 complete (config + interfaces) — remains open until Phase 5"
- `Docs/Unified-Agents-Roadmap.md` — Link Phase 1 PR doc (already references it at §6.1, verify)

## Files to create

### Adapter package (`src/adapters/`)
- `src/adapters/__init__.py` — Re-exports: `UnifiedSignal`, `UnifiedPosition`, `RiskDecision`, `OrderResult`, `MarketListSource`, `SignalSource`, `RiskSource`, `ExecutionAdapter`
- `src/adapters/interfaces.py` — Four `@runtime_checkable` Protocol classes:
  - `MarketListSource`: `get_active_ids() -> list[str]`
  - `SignalSource`: `get_signals() -> list[UnifiedSignal]`
  - `RiskSource`: `get_risk_state() -> RiskDecision`
  - `ExecutionAdapter`: `submit_order(order: UnifiedOrder) -> OrderResult`, `cancel_order(order_id: str) -> bool`, `get_positions() -> list[UnifiedPosition]`
- `src/adapters/types.py` — Four `@dataclass(frozen=True)` classes:
  - `UnifiedSignal(venue, symbol, direction, confidence, price, size, setup_id, timestamp_ms)`
  - `UnifiedPosition(venue, symbol, direction, size, entry_price, unrealized_pnl)`
  - `RiskDecision(approved, reason, max_size)` — NOTE: `adapters.types.RiskDecision` is distinct from `risk.hl_limits.RiskDecision`; different scope (unified vs HL-only)
  - `UnifiedOrder(venue, symbol, direction, size, price, order_type, signal_id)` — needed by `ExecutionAdapter.submit_order`
  - `OrderResult(filled, fill_price, size, reject_reason)`

### Tests
- `tests/unit/test_unified_config.py` — Config tests:
  - Load defaults → `trading.venues == ["polymarket"]`
  - Env override `POLYSCALPER_TRADING_VENUES=polymarket,hyperliquid` → `["polymarket", "hyperliquid"]`
  - Invalid venue `"binance"` → `ValueError`
  - Empty list `[]` → `ValueError`
  - Duplicates `["polymarket", "polymarket"]` → deduplicated to `["polymarket"]`
  - `GlobalConfig` has `trading` attribute of type `TradingConfig`
- `tests/unit/test_adapters.py` — Adapter tests:
  - Import check: `from adapters.interfaces import ExecutionAdapter, MarketListSource, SignalSource, RiskSource`
  - Import check: `from adapters.types import UnifiedSignal, UnifiedPosition, RiskDecision, OrderResult, UnifiedOrder`
  - `UnifiedSignal` is frozen (immutable)
  - Protocol runtime check: a conforming class `isinstance(impl, ExecutionAdapter)` returns True
  - Track boundary grep: `src/adapters/` has no imports from `contracts` or `venues.hyperliquid`

## New interfaces

### Config
```python
@dataclass
class TradingConfig:
    venues: list[str] = field(default_factory=lambda: ["polymarket"])
```
`GlobalConfig.trading: TradingConfig`

### Adapter Protocols
```python
MarketListSource.get_active_ids() -> list[str]
SignalSource.get_signals() -> list[UnifiedSignal]
RiskSource.get_risk_state() -> RiskDecision
ExecutionAdapter.submit_order(order: UnifiedOrder) -> OrderResult
ExecutionAdapter.cancel_order(order_id: str) -> bool
ExecutionAdapter.get_positions() -> list[UnifiedPosition]
```

### Canonical Types (all frozen dataclasses)
```python
UnifiedSignal(venue: str, symbol: str, direction: str, confidence: float, price: float, size: float, setup_id: str, timestamp_ms: int)
UnifiedPosition(venue: str, symbol: str, direction: str, size: float, entry_price: float, unrealized_pnl: float)
RiskDecision(approved: bool, reason: str, max_size: float)
UnifiedOrder(venue: str, symbol: str, direction: str, size: float, price: float, order_type: str, signal_id: str)
OrderResult(filled: bool, fill_price: float | None, size: float, reject_reason: str | None)
```

### Env override
`POLYSCALPER_TRADING_VENUES` (comma-separated) → `trading.venues: list[str]`

## Test plan
- unit: `tests/unit/test_unified_config.py` — config loading, env override, validation (invalid venue, empty list, deduplication)
- unit: `tests/unit/test_adapters.py` — imports, frozen types, Protocol conformance, track boundary grep
- regression: `make test` — full suite must pass with zero behavior change

## Do not touch
- `src/contracts/` — Polymarket-only contracts
- `src/venues/hyperliquid/` — HL-specific venue code
- `src/agents/` — No agent behavior changes in Phase 1
- `src/execution/` — OMS and paper sim unchanged
- `src/risk/` — Risk modules unchanged
- `src/domain/` — Domain events/types unchanged
- `run_hl.py` — Not deprecated until Phase 5+
- Any existing Redis key schema — no key migration

## Pre-conditions / notes
- `src/adapters/` is a new neutral package — must NOT import from `contracts` or `venues.hyperliquid` (track boundary rule)
- `adapters.types.RiskDecision` is intentionally separate from `risk.hl_limits.RiskDecision` — different scope (unified interface vs HL-specific risk model)
- The PR doc specifies `UnifiedOrder` is needed by `ExecutionAdapter.submit_order` but the PR doc doesn't define it explicitly — I infer `UnifiedOrder(venue, symbol, direction, size, price, order_type, signal_id)` from the field mapping and `OrderResult` shape
- `_ENV_OVERRIDES` uses a tuple `(section, field, type)` — for `TRADING_VENUES` the type/cast is a callable that splits on comma: `lambda v: [s.strip() for s in v.split(",")]`
- The existing `hyperliquid:` section in `defaults.yaml` (lines 211-214) is left as-is per PR doc — not promoted to `_SECTION_CLASSES`
- Deduplication happens during validation, not in the loader — keeps loader logic simple
- Config loads with `cls(**section_data)` so `TradingConfig(venues=["polymarket"])` must work from YAML list
- DOC updates are minimal annotations, not rewrites
