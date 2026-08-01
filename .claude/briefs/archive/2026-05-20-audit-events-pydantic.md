# Brief: Audit — Convert src/domain/events.py to Pydantic models
**Spec:** N/A (audit issue #5)  **Date:** 2026-05-20

## Acceptance criteria
- Every event type in `src/domain/events.py` (`Trade`, `L2Book`, `Candle`, `Funding`, `OI`, `Fill`, `OrderAck`) is a Pydantic v2 `BaseModel`.
- Serialization uses `model_dump()` / `model_dump_json()`; deserialization uses `model_validate()` / `model_validate_json()`. No hand-rolled `to_dict` / `from_dict` methods remain on these types.
- No `dict[str, Any]` annotations remain in `src/domain/events.py`.
- All call sites (production and tests) are updated. The grep gate
  `grep -nE "\\.to_dict\\(\\)|\\.from_dict\\(" src/ | grep -E "events|Trade|L2Book|Candle|Funding|OI|Fill|OrderAck"` returns no domain-event hits (matches on `TradeLog`, `RiskPortfolioState`, etc. are OK — those are separate types).
- `make test-hl` passes.
- `make test` passes.
- `make lint` clean.

## Confirmed current state (verified, 2026-05-20)
- `src/domain/events.py` defines seven `@dataclass` event types, each with a hand-rolled `to_dict(self) -> dict[str, Any]` and `@classmethod from_dict(cls, d: dict[str, Any]) -> Self` — ~80 lines of boilerplate that duplicates Pydantic behavior.
- Pydantic v2 is already a runtime dependency: `src/dashboard_api/models/trade_log_models.py` and `src/dashboard_api/routes/hyperliquid.py` already use `from pydantic import BaseModel, Field`.
- Production call sites that build events: `src/venues/hyperliquid/normalize.py` (Trade, L2Book, Candle, OI), `src/venues/hyperliquid/exchange_client.py` (OrderAck × 4).
- Production call sites that serialize via `to_dict()`:
  - `src/venues/hyperliquid/stream_writer.py:49` — `_to_string_fields(event.to_dict())` (Trade/L2Book/Candle/OI before XADD).
  - `src/backtest/simulator.py:221` — `book.to_dict()` (L2Book).
- Production call sites that deserialize via `from_dict()`:
  - `src/backtest/replay.py:80` — `cls.from_dict(ev)` where `cls` ∈ {Trade, L2Book, Candle, OI}.
- Test call sites: `tests/unit/test_hl_domain_events.py` (the dedicated round-trip suite), plus incidental use in `test_hl_stream_writer.py`, `test_hl_agent.py`, `test_hl_features.py`, `test_hl_normalize.py`, `test_hl_exchange_client.py`, `test_hl_pre_trade_context.py`.
- `domain/types.Side` and `domain/types.Timeframe` are `str, Enum` — Pydantic v2 handles these natively in both `model_validate` and `model_dump` (round-trip to value strings).
- `Money` and `Symbol` are bare `float` / `str` aliases — Pydantic accepts them; no `Annotated` constraints required.
- The dataclass `from_dict` does explicit coercion (`int(...)`, `float(...)`) and accepts numeric strings. Pydantic v2 default mode (`strict=False`) does the same coercion automatically — no `field_validator` needed for the common case.

## Files to modify
- `src/domain/events.py` — full rewrite. Each event type:
  - Replace `from dataclasses import dataclass` with `from pydantic import BaseModel`.
  - Remove `@dataclass` and `to_dict` / `from_dict` methods.
  - Use `class Trade(BaseModel): ...` with the same field names, types, and defaults.
  - Keep `from __future__ import annotations` for type-hint readability.
  - Drop `from typing import Any` (no longer needed once dicts are gone).
  - Optional defaults that are `None` (e.g. `OI.funding_rate`, `OI.mark_px`, `OI.oracle_px`, `OrderAck.error`) become `Field(default=None)` or simply `funding_rate: float | None = None`.
  - For nested list-of-list fields (`L2Book.bids`, `L2Book.asks`): keep as `list[list[float]]` — Pydantic v2 coerces inner ints to floats automatically.
  - Add `model_config = ConfigDict(frozen=True)` to each class to preserve the immutability dataclasses gave us (events should be value objects). Verify no call site mutates an event after creation — if any does, drop `frozen=True` only for that class and note it in the PR description.
- `src/venues/hyperliquid/stream_writer.py:49` — `event.to_dict()` → `event.model_dump()` (or `event.model_dump(mode="json")` if the existing `_to_string_fields` helper chokes on enum values vs. strings — verify).
- `src/backtest/simulator.py:221` — `book.to_dict()` → `book.model_dump()`.
- `src/backtest/replay.py:80` — `cls.from_dict(ev)` → `cls.model_validate(ev)`.
- `src/domain/__init__.py` — exports list unchanged; verify imports still resolve.
- `tests/unit/test_hl_domain_events.py` — replace every `to_dict()` / `from_dict(...)` call:
  - `obj.to_dict()` → `obj.model_dump()` (or `obj.model_dump(mode="json")` for the JSON-serialization assertions — confirm `json.dumps` accepts the enum representation; `mode="json"` returns the enum `.value` string, which is what the existing serializable assertion expects).
  - `Trade.from_dict(d)` → `Trade.model_validate(d)`.
  - Round-trip equality `from_dict(to_dict(obj)) == obj` becomes `Type.model_validate(obj.model_dump()) == obj` — Pydantic v2 supports `__eq__` between same-class instances by comparing fields, so this works for frozen models.
- Other test files that call `.to_dict()` / `.from_dict()` on domain events: same mechanical replacement.

## Files to create
None.

## New interfaces
- `Trade(BaseModel)`, `L2Book(BaseModel)`, `Candle(BaseModel)`, `Funding(BaseModel)`, `OI(BaseModel)`, `Fill(BaseModel)`, `OrderAck(BaseModel)` — same field names and external behavior as today; methods now provided by Pydantic (`model_dump`, `model_validate`, `model_dump_json`, `model_validate_json`, `model_copy`, etc.).

## Test plan
- `make test-hl` — must pass.
- `make test` — must pass.
- `make test-unit` — must pass.
- `make lint` — must pass.
- Targeted: `pytest tests/unit/test_hl_domain_events.py -v` — every round-trip case must still pass; the assertions that `isinstance(..., int)` after reconstruction continue to hold because Pydantic coerces.
- Grep gate (boilerplate removed): `grep -nE "def to_dict|def from_dict" src/domain/events.py` returns empty.
- Grep gate (no Any): `grep -n "dict\[str, Any\]" src/domain/events.py` returns empty.
- Manual JSON round-trip sanity: in a REPL, `Trade.model_validate_json(t.model_dump_json()) == t` for a sample instance.

## Do not touch
- `src/contracts/` — Polymarket signal/risk/trade types are out of scope. Keep their existing dataclass + `to_redis_hash` / `from_redis_hash` pattern; the audit issue is scoped to `src/domain/events.py`.
- `src/domain/types.py` — keep `Side`, `Timeframe`, `Symbol`, `Money`, `Bps` as-is.
- `src/storage/`, `src/redis_layer/operations.py` — Redis serialization layer stays. The stream writer helper `_to_string_fields` already turns a dict into Redis-XADD-friendly flat strings; it works on `model_dump()` output the same way it worked on `to_dict()`.
- `tests/conftest.py` fixtures unrelated to events.
- Pydantic version bump — Pydantic v2 is already in `requirements.txt` (verified via existing imports). Do NOT bump.

## Pre-conditions / notes
- Pydantic v2 enum behavior: `model_dump()` returns enum members by default; `model_dump(mode="json")` returns enum `.value` strings. The current `Trade.to_dict()` returns `"side": self.side.value` (string), so JSON-serialization tests must use `mode="json"` OR call `model_dump_json()` directly. Check each test assertion against this — if the test asserts a JSON-friendly dict, use `mode="json"`; if it asserts the in-memory object equality, plain `model_dump()` is fine.
- `frozen=True` blocks attribute mutation. If any consumer (production or test) does `event.field = new_value` after construction, the conversion will surface that as a `ValidationError` — that's a feature, not a bug; fix the call site or drop `frozen=True` on that one class.
- `Candle.trades` stays `int` (count). CLAUDE.md explicitly calls out the prior pitfall that `Candle.trades` is not a list — preserve the existing type.
- `L2Book.bids/asks` stay as `list[list[float]]` per CLAUDE.md. Do not introduce a richer `LevelEntry` model — overscope for this audit issue.
- All event `exchange_ts` fields stay `int` (ms). Pydantic coerces numeric strings → int; no explicit validator needed.
- Single atomic commit — title: `refactor(domain): convert events to Pydantic; drop hand-rolled to_dict/from_dict`.
