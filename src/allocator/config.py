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
    weights         : Per-setup_id weight ≥ 0 (default 1.0 when unknown).
    families        : Per-setup_id family tag (default "unknown" when unknown).
    """

    allocator_id: str
    ts_ms: int
    source: str  # "deterministic" | "floor"
    regime_by_symbol: dict[str, str]
    active: dict[str, bool]
    weights: dict[str, float]
    families: dict[str, str]

    # ------------------------------------------------------------------
    # Fail-safe accessors — always return a usable value
    # ------------------------------------------------------------------

    def is_active(self, setup_id: str) -> bool:
        """Return whether setup_id is enabled. Defaults to True for unknown IDs.

        True default = "no opinion → behave as today." Any consumer that does
        not yet read the allocator config stays fully active.
        """
        return self.active.get(setup_id, True)

    def weight_for(self, setup_id: str) -> float:
        """Return the allocation weight for setup_id. Defaults to 1.0 for unknown IDs.

        1.0 default = full weight, no attenuation. Unknown setups are unaffected
        by the allocator until they appear in the published config.
        """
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
                "weights": self.weights,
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

            return cls(
                allocator_id=allocator_id,
                ts_ms=ts_ms,
                source=source,
                regime_by_symbol=regime_by_symbol,
                active=active,
                weights=weights,
                families=families,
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
