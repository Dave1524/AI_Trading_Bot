"""AllocationConfig — the published contract between the slow-loop allocator and consumers.

Frozen dataclass (domain value object, no I/O). JSON (de)serialization is hand-rolled
with fail-safe: any parse/validation error returns a floor config instead of raising.

Floor defaults:
  is_active  → True  (behave as today — don't suppress anything)
  weight_for → 1.0   (full weight — no reduction)
  family_for → "unknown"

These defaults mean every downstream consumer that does not yet read this key
continues to behave exactly as before M3.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field


@dataclass(frozen=True)
class AllocationConfig:
    """Published allocation snapshot from the slow-loop allocator (m3-1).

    Fields
    ------
    allocator_id    : Unique run ID for this allocation tick (for audit / dedup).
    ts_ms           : Wall-clock ms when the snapshot was computed.
    source          : "deterministic" (computed by kernel) | "floor" (fail-safe default).
    regime_by_symbol: Snapshot of the regime inputs consumed, keyed by symbol. Audit only.
    active          : Per-setup_id activation flag (default True when unknown).
                      Flat fallback / back-compat map — the union of every
                      symbol's active set (WI-3). Symbol-less callers use this.
    active_by_symbol: Per-symbol active map: symbol → {setup_id → bool} (WI-3).
                      ``is_active(setup_id, symbol)`` routes against this when the
                      symbol is present; otherwise it falls back to ``active``.
                      Empty {} on OLD configs (pre-WI-3) and on the floor config.
    weights         : Per-setup_id weight ≥ 0 (default 1.0 when unknown).
                      Flat portfolio-level split built from the dominant regime —
                      back-compat map for symbol-less callers (e.g. dashboard).
    weights_by_symbol: Per-symbol weight map: symbol → {setup_id → weight}.
                      ``weight_for(setup_id, symbol)`` routes against this when
                      the symbol is present — a setup active for ONE symbol's
                      regime carries that symbol's capital split even when the
                      dominant-regime flat map zeroes it (the weight-0 trap).
                      Empty {} on OLD configs and on the floor config.
    families        : Per-setup_id family tag (default "unknown" when unknown).
    """

    allocator_id: str
    ts_ms: int
    source: str  # "deterministic" | "floor"
    regime_by_symbol: dict[str, str]
    active: dict[str, bool]
    weights: dict[str, float]
    families: dict[str, str]
    # WI-3 per-symbol routing. Defaulted so OLD callers / configs that never set
    # it keep working unchanged (back-compat is mandatory).
    active_by_symbol: dict[str, dict[str, bool]] = field(default_factory=dict)
    weights_by_symbol: dict[str, dict[str, float]] = field(default_factory=dict)

    # ------------------------------------------------------------------
    # Fail-safe accessors — always return a usable value
    # ------------------------------------------------------------------

    def is_active(self, setup_id: str, symbol: str | None = None) -> bool:
        """Return whether setup_id is enabled, optionally for a specific symbol.

        WI-3 per-symbol routing: when ``symbol`` is supplied AND a per-symbol
        active map exists for it, the lookup is against THAT symbol's regime
        active set. Otherwise (no symbol, or symbol absent from the per-symbol
        map — e.g. an OLD/floor config) it falls back to the flat ``active`` map.

        True default = "no opinion → behave as today." Any consumer that does
        not yet read the allocator config — or a floor config — stays fully
        active, for every symbol. This preserves the fail-safe rollback.
        """
        if symbol is not None:
            per_symbol = self.active_by_symbol.get(symbol)
            if per_symbol is not None:
                return per_symbol.get(setup_id, True)
        return self.active.get(setup_id, True)

    def weight_for(self, setup_id: str, symbol: str | None = None) -> float:
        """Return the allocation weight for setup_id, optionally for a symbol.

        Per-symbol routing (mirrors ``is_active``): when ``symbol`` is supplied
        AND that symbol's weight map lists the setup, THAT weight wins — the
        flat map only reflects the dominant regime's split, so it reads 0.0 for
        a setup funded exclusively by a non-dominant symbol's regime.

        Fallback chain: per-symbol entry → flat map → 1.0. The 1.0 default =
        full weight, no attenuation: unknown setups are unaffected by the
        allocator until they appear in the published config.
        """
        if symbol is not None:
            per_symbol = self.weights_by_symbol.get(symbol)
            if per_symbol is not None and setup_id in per_symbol:
                return per_symbol[setup_id]
        return self.weights.get(setup_id, 1.0)

    def family_for(self, setup_id: str) -> str:
        """Return the family tag for setup_id. Defaults to "unknown" for unknown IDs."""
        return self.families.get(setup_id, "unknown")

    # ------------------------------------------------------------------
    # Serialization (hand-rolled, fail-safe)
    # ------------------------------------------------------------------

    def to_json(self) -> str:
        """Serialize to a JSON string. Always succeeds (no I/O, pure dict)."""
        return json.dumps(
            {
                "allocator_id": self.allocator_id,
                "ts_ms": self.ts_ms,
                "source": self.source,
                "regime_by_symbol": self.regime_by_symbol,
                "active": self.active,
                "active_by_symbol": self.active_by_symbol,
                "weights": self.weights,
                "weights_by_symbol": self.weights_by_symbol,
                "families": self.families,
            },
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, raw: str | None) -> "AllocationConfig":
        """Deserialize from a JSON string. Returns a floor config on any error.

        Handles: None, empty string, invalid JSON, missing required fields,
        wrong field types. Never raises.
        """
        if not raw:
            return cls.floor()
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                return cls.floor()
            # All required fields must be present with correct types.
            allocator_id = data.get("allocator_id")
            ts_ms = data.get("ts_ms")
            source = data.get("source")
            regime_by_symbol = data.get("regime_by_symbol")
            active = data.get("active")
            weights = data.get("weights")
            families = data.get("families")

            if not (
                isinstance(allocator_id, str)
                and isinstance(ts_ms, int)
                and isinstance(source, str)
                and isinstance(regime_by_symbol, dict)
                and isinstance(active, dict)
                and isinstance(weights, dict)
                and isinstance(families, dict)
            ):
                return cls.floor()

            # WI-3: active_by_symbol is OPTIONAL (back-compat). OLD configs omit
            # it → {} → is_active(symbol=...) falls back to the flat `active` map.
            # A malformed value (wrong type) degrades to {} rather than failing
            # the whole parse, so a stale-shape per-symbol map can never wedge
            # the risk path.
            raw_abs = data.get("active_by_symbol")
            active_by_symbol: dict[str, dict[str, bool]] = {}
            if isinstance(raw_abs, dict):
                for sym, m in raw_abs.items():
                    if isinstance(sym, str) and isinstance(m, dict):
                        active_by_symbol[sym] = {
                            k: bool(v) for k, v in m.items() if isinstance(k, str)
                        }

            # weights_by_symbol is OPTIONAL with the same degradation contract:
            # bad entries (wrong-type symbol map or non-numeric weight) are
            # skipped — weight_for falls back to the flat map for those — so a
            # stale-shape per-symbol map can never wedge the sizing path.
            raw_wbs = data.get("weights_by_symbol")
            weights_by_symbol: dict[str, dict[str, float]] = {}
            if isinstance(raw_wbs, dict):
                for sym, m in raw_wbs.items():
                    if isinstance(sym, str) and isinstance(m, dict):
                        weights_by_symbol[sym] = {
                            k: float(v)
                            for k, v in m.items()
                            if isinstance(k, str)
                            and isinstance(v, (int, float))
                            and not isinstance(v, bool)
                        }

            return cls(
                allocator_id=allocator_id,
                ts_ms=ts_ms,
                source=source,
                regime_by_symbol=regime_by_symbol,
                active=active,
                weights=weights,
                families=families,
                active_by_symbol=active_by_symbol,
                weights_by_symbol=weights_by_symbol,
            )
        except Exception:
            return cls.floor()

    # ------------------------------------------------------------------
    # Factory
    # ------------------------------------------------------------------

    @classmethod
    def floor(cls) -> "AllocationConfig":
        """Return the fail-safe floor config: source="floor", empty dicts.

        Every accessor on a floor config returns its default (active=True,
        weight=1.0, family="unknown"). Use when the allocator has not yet
        published, or when any error occurs reading its key.
        """
        return cls(
            allocator_id="floor",
            ts_ms=int(time.time() * 1000),
            source="floor",
            regime_by_symbol={},
            active={},
            weights={},
            families={},
        )
