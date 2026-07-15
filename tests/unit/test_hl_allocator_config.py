"""Tests for the M3.0 allocation contract: AllocationConfig, family taxonomy, Redis key.

TDD: write failing tests first, then implement src/allocator/.
"""

import json
import pytest

from allocator import AllocationConfig, DEFAULT_FAMILIES, resolve_families
from redis_layer.keys import hl_allocator_config, KEY_REGISTRY


# ---------------------------------------------------------------------------
# AllocationConfig round-trip
# ---------------------------------------------------------------------------

class TestAllocationConfigRoundTrip:
    def _sample_config(self) -> AllocationConfig:
        return AllocationConfig(
            allocator_id="test-001",
            ts_ms=1718400000000,
            source="deterministic",
            regime_by_symbol={"BTC": "TRENDING", "ETH": "RANGE"},
            active={"hl_trend_continuation": True, "hl_mean_reversion": False},
            weights={"hl_trend_continuation": 1.0, "hl_mean_reversion": 0.5},
            families={"hl_trend_continuation": "momentum", "hl_mean_reversion": "reversion"},
        )

    def test_to_json_produces_valid_json(self):
        cfg = self._sample_config()
        raw = cfg.to_json()
        parsed = json.loads(raw)
        assert parsed["allocator_id"] == "test-001"
        assert parsed["source"] == "deterministic"
        assert parsed["active"]["hl_trend_continuation"] is True
        assert parsed["weights"]["hl_mean_reversion"] == 0.5

    def test_round_trip_exact(self):
        cfg = self._sample_config()
        restored = AllocationConfig.from_json(cfg.to_json())
        assert restored.allocator_id == cfg.allocator_id
        assert restored.ts_ms == cfg.ts_ms
        assert restored.source == cfg.source
        assert restored.regime_by_symbol == cfg.regime_by_symbol
        assert restored.active == cfg.active
        assert restored.weights == cfg.weights
        assert restored.families == cfg.families

    def test_frozen_dataclass_is_immutable(self):
        cfg = self._sample_config()
        with pytest.raises((AttributeError, TypeError)):
            cfg.allocator_id = "mutated"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# from_json fail-safe: None / garbage / empty object → floor config
# ---------------------------------------------------------------------------

class TestFromJsonFailSafe:
    def _assert_is_floor(self, cfg: AllocationConfig):
        """Floor must pass every accessor with defaults — for any arbitrary setup_id."""
        assert cfg.source == "floor"
        assert cfg.is_active("hl_trend_continuation") is True
        assert cfg.is_active("any_unknown_setup") is True
        assert cfg.weight_for("hl_trend_continuation") == 1.0
        assert cfg.weight_for("nonexistent") == 1.0
        assert cfg.family_for("hl_trend_continuation") == "unknown"
        assert cfg.family_for("nonexistent") == "unknown"
        # hl_v_reversal (M1 4th live strategy) is fully active at weight 1.0 on the
        # floor — the allocator-disabled rollback guarantee is unchanged by M1.
        assert cfg.is_active("hl_v_reversal") is True
        assert cfg.weight_for("hl_v_reversal") == 1.0

    def test_from_json_none_returns_floor(self):
        cfg = AllocationConfig.from_json(None)
        self._assert_is_floor(cfg)

    def test_from_json_garbage_string_returns_floor(self):
        cfg = AllocationConfig.from_json("this is not json at all!!")
        self._assert_is_floor(cfg)

    def test_from_json_empty_object_returns_floor(self):
        cfg = AllocationConfig.from_json("{}")
        self._assert_is_floor(cfg)

    def test_from_json_never_raises(self):
        """Any malformed input must not raise — fail-safe contract."""
        for bad in [None, "", "{}", "null", "[]", '{"source": "bad"}', "garbage"]:
            result = AllocationConfig.from_json(bad)
            assert isinstance(result, AllocationConfig)

    def test_floor_classmethod_returns_floor(self):
        cfg = AllocationConfig.floor()
        self._assert_is_floor(cfg)


# ---------------------------------------------------------------------------
# Accessor defaults for unknown setup_id
# ---------------------------------------------------------------------------

class TestAccessorDefaults:
    def _known_config(self) -> AllocationConfig:
        return AllocationConfig(
            allocator_id="test-002",
            ts_ms=0,
            source="deterministic",
            regime_by_symbol={},
            active={"hl_trend_continuation": False},
            weights={"hl_trend_continuation": 0.75},
            families={"hl_trend_continuation": "momentum"},
        )

    def test_is_active_returns_false_for_known_false(self):
        cfg = self._known_config()
        assert cfg.is_active("hl_trend_continuation") is False

    def test_is_active_returns_true_for_unknown(self):
        cfg = self._known_config()
        assert cfg.is_active("unknown_strategy") is True

    def test_weight_for_returns_known_value(self):
        cfg = self._known_config()
        assert cfg.weight_for("hl_trend_continuation") == 0.75

    def test_weight_for_returns_1_for_unknown(self):
        cfg = self._known_config()
        assert cfg.weight_for("unknown_strategy") == 1.0

    def test_family_for_returns_known_value(self):
        cfg = self._known_config()
        assert cfg.family_for("hl_trend_continuation") == "momentum"

    def test_family_for_returns_unknown_for_missing(self):
        cfg = self._known_config()
        assert cfg.family_for("not_in_families") == "unknown"


# ---------------------------------------------------------------------------
# resolve_families + DEFAULT_FAMILIES
# ---------------------------------------------------------------------------

class TestFamilyTaxonomy:
    def test_default_families_momentum_set(self):
        assert DEFAULT_FAMILIES["hl_trend_continuation"] == "momentum"
        assert DEFAULT_FAMILIES["hl_breakout"] == "momentum"

    def test_default_families_reversion(self):
        assert DEFAULT_FAMILIES["hl_mean_reversion"] == "reversion"

    def test_default_families_v_reversal_is_apa(self):
        # M1: V-Reversal gets its own risk family so allocator_max_family_heat_R
        # caps it independently of the momentum bucket.
        assert DEFAULT_FAMILIES["hl_v_reversal"] == "apa"

    def test_resolve_families_all_known_no_overrides(self):
        setup_ids = [
            "hl_trend_continuation",
            "hl_breakout",
            "hl_mean_reversion",
            "hl_v_reversal",
        ]
        result = resolve_families(setup_ids, {})
        assert result["hl_trend_continuation"] == "momentum"
        assert result["hl_breakout"] == "momentum"
        assert result["hl_mean_reversion"] == "reversion"
        assert result["hl_v_reversal"] == "apa"

    def test_resolve_families_unknown_returns_unknown(self):
        result = resolve_families(["brand_new_strategy"], {})
        assert result["brand_new_strategy"] == "unknown"

    def test_resolve_families_overrides_win(self):
        overrides = {"hl_trend_continuation": "hybrid"}
        result = resolve_families(["hl_trend_continuation", "hl_breakout"], overrides)
        assert result["hl_trend_continuation"] == "hybrid"
        # non-overridden still from default
        assert result["hl_breakout"] == "momentum"

    def test_resolve_families_override_for_unknown_setup(self):
        overrides = {"custom_setup": "custom_family"}
        result = resolve_families(["custom_setup"], overrides)
        assert result["custom_setup"] == "custom_family"

    def test_resolve_families_empty_input(self):
        result = resolve_families([], {})
        assert result == {}


# ---------------------------------------------------------------------------
# Redis key helper
# ---------------------------------------------------------------------------

class TestRedisKeyHelper:
    def test_hl_allocator_config_returns_exact_string(self):
        assert hl_allocator_config() == "hl:allocator:current_config"

    def test_key_registry_contains_allocator_key(self):
        assert "hl:allocator:current_config" in KEY_REGISTRY
        assert KEY_REGISTRY["hl:allocator:current_config"] == "string"


# ---------------------------------------------------------------------------
# WI-3 — per-symbol active map (active_by_symbol) + symbol-aware is_active
# ---------------------------------------------------------------------------

class TestPerSymbolActiveMap:
    def _per_symbol_config(self) -> AllocationConfig:
        return AllocationConfig(
            allocator_id="test-ps",
            ts_ms=1718400000000,
            source="deterministic",
            regime_by_symbol={"BTC": "RANGE", "ETH": "TRENDING"},
            # Flat fallback = union of both symbols' active sets.
            active={"hl_mean_reversion": True, "hl_ewmac": True},
            weights={"hl_mean_reversion": 0.5, "hl_ewmac": 0.5},
            families={},
            active_by_symbol={
                "BTC": {"hl_mean_reversion": True, "hl_ewmac": False},
                "ETH": {"hl_mean_reversion": False, "hl_ewmac": True},
            },
        )

    def test_is_active_routes_per_symbol(self):
        cfg = self._per_symbol_config()
        # BTC is RANGE → mean_reversion active, ewmac inactive
        assert cfg.is_active("hl_mean_reversion", symbol="BTC") is True
        assert cfg.is_active("hl_ewmac", symbol="BTC") is False
        # ETH is TRENDING → ewmac active, mean_reversion inactive
        assert cfg.is_active("hl_ewmac", symbol="ETH") is True
        assert cfg.is_active("hl_mean_reversion", symbol="ETH") is False

    def test_is_active_no_symbol_uses_flat_map(self):
        cfg = self._per_symbol_config()
        # No symbol → flat fallback (union)
        assert cfg.is_active("hl_mean_reversion") is True
        assert cfg.is_active("hl_ewmac") is True

    def test_is_active_unknown_symbol_falls_back_to_flat(self):
        cfg = self._per_symbol_config()
        # SOL not in per-symbol map → flat fallback
        assert cfg.is_active("hl_mean_reversion", symbol="SOL") is True
        assert cfg.is_active("hl_ewmac", symbol="SOL") is True

    def test_per_symbol_map_round_trips_through_json(self):
        cfg = self._per_symbol_config()
        restored = AllocationConfig.from_json(cfg.to_json())
        assert restored.active_by_symbol == cfg.active_by_symbol
        assert restored.is_active("hl_ewmac", symbol="BTC") is False
        assert restored.is_active("hl_ewmac", symbol="ETH") is True

    def test_to_json_includes_active_by_symbol(self):
        cfg = self._per_symbol_config()
        parsed = json.loads(cfg.to_json())
        assert "active_by_symbol" in parsed
        assert parsed["active_by_symbol"]["ETH"]["hl_ewmac"] is True


class TestPerSymbolBackCompat:
    def test_old_config_without_per_symbol_still_parses(self):
        # OLD config JSON (pre-WI-3, no active_by_symbol key) must still parse.
        old_json = json.dumps({
            "allocator_id": "old-001",
            "ts_ms": 1718400000000,
            "source": "deterministic",
            "regime_by_symbol": {"BTC": "TRENDING"},
            "active": {"hl_ewmac": True, "hl_mean_reversion": False},
            "weights": {"hl_ewmac": 1.0, "hl_mean_reversion": 0.0},
            "families": {},
        })
        cfg = AllocationConfig.from_json(old_json)
        assert cfg.source == "deterministic"
        assert cfg.active_by_symbol == {}
        # is_active(symbol=...) on an OLD config falls back to the flat map.
        assert cfg.is_active("hl_ewmac", symbol="BTC") is True
        assert cfg.is_active("hl_mean_reversion", symbol="BTC") is False
        # is_active without symbol unchanged.
        assert cfg.is_active("hl_ewmac") is True

    def test_floor_config_all_active_with_or_without_symbol(self):
        cfg = AllocationConfig.floor()
        assert cfg.active_by_symbol == {}
        # Fail-safe: floor → everything active, regardless of symbol.
        assert cfg.is_active("anything") is True
        assert cfg.is_active("anything", symbol="BTC") is True

    def test_active_by_symbol_default_empty_when_omitted(self):
        cfg = AllocationConfig(
            allocator_id="x",
            ts_ms=1,
            source="deterministic",
            regime_by_symbol={},
            active={},
            weights={},
            families={},
        )
        assert cfg.active_by_symbol == {}


# ---------------------------------------------------------------------------
# Per-symbol weights (weights_by_symbol) + symbol-aware weight_for
# ---------------------------------------------------------------------------

class TestPerSymbolWeights:
    def _per_symbol_config(self) -> AllocationConfig:
        return AllocationConfig(
            allocator_id="test-psw",
            ts_ms=1718400000000,
            source="deterministic",
            regime_by_symbol={"BTC": "RANGE", "ETH": "TRENDING"},
            active={"hl_mean_reversion": True, "hl_ewmac": True},
            # Flat split reflects the dominant regime only — the trap shape.
            weights={"hl_mean_reversion": 0.0, "hl_ewmac": 1.0},
            families={},
            active_by_symbol={
                "BTC": {"hl_mean_reversion": True, "hl_ewmac": False},
                "ETH": {"hl_mean_reversion": False, "hl_ewmac": True},
            },
            weights_by_symbol={
                "BTC": {"hl_mean_reversion": 1.0, "hl_ewmac": 0.0},
                "ETH": {"hl_mean_reversion": 0.0, "hl_ewmac": 1.0},
            },
        )

    def test_weight_for_routes_per_symbol(self):
        cfg = self._per_symbol_config()
        # BTC funds mean_reversion even though the flat map carries 0.0.
        assert cfg.weight_for("hl_mean_reversion", symbol="BTC") == 1.0
        assert cfg.weight_for("hl_mean_reversion", symbol="ETH") == 0.0
        assert cfg.weight_for("hl_ewmac", symbol="ETH") == 1.0

    def test_weight_for_no_symbol_uses_flat_map(self):
        cfg = self._per_symbol_config()
        assert cfg.weight_for("hl_mean_reversion") == 0.0
        assert cfg.weight_for("hl_ewmac") == 1.0

    def test_weight_for_unknown_symbol_falls_back_to_flat(self):
        cfg = self._per_symbol_config()
        assert cfg.weight_for("hl_ewmac", symbol="SOL") == 1.0
        assert cfg.weight_for("hl_mean_reversion", symbol="SOL") == 0.0

    def test_weight_for_unknown_setup_in_known_symbol_defaults_to_one(self):
        # Unknown setups stay unaffected by the allocator — same 1.0 default
        # as the flat map, so a new strategy is never silently zeroed.
        cfg = self._per_symbol_config()
        assert cfg.weight_for("hl_brand_new", symbol="BTC") == 1.0

    def test_per_symbol_weights_round_trip_through_json(self):
        cfg = self._per_symbol_config()
        restored = AllocationConfig.from_json(cfg.to_json())
        assert restored.weights_by_symbol == cfg.weights_by_symbol
        assert restored.weight_for("hl_mean_reversion", symbol="BTC") == 1.0

    def test_to_json_includes_weights_by_symbol(self):
        cfg = self._per_symbol_config()
        parsed = json.loads(cfg.to_json())
        assert parsed["weights_by_symbol"]["BTC"]["hl_mean_reversion"] == 1.0


class TestPerSymbolWeightsBackCompat:
    def test_old_config_without_field_parses_and_falls_back_to_flat(self):
        old_json = json.dumps({
            "allocator_id": "old-002",
            "ts_ms": 1718400000000,
            "source": "deterministic",
            "regime_by_symbol": {"BTC": "TRENDING"},
            "active": {"hl_ewmac": True},
            "weights": {"hl_ewmac": 0.7},
            "families": {},
        })
        cfg = AllocationConfig.from_json(old_json)
        assert cfg.weights_by_symbol == {}
        assert cfg.weight_for("hl_ewmac", symbol="BTC") == 0.7
        assert cfg.weight_for("hl_ewmac") == 0.7

    def test_malformed_weights_by_symbol_degrades_per_entry(self):
        # A stale-shape per-symbol map must never wedge the risk path: bad
        # entries are skipped (flat fallback), valid siblings are kept — the
        # same degradation contract as active_by_symbol.
        bad_json = json.dumps({
            "allocator_id": "bad-001",
            "ts_ms": 1718400000000,
            "source": "deterministic",
            "regime_by_symbol": {},
            "active": {},
            "weights": {"hl_ewmac": 0.7},
            "families": {},
            "weights_by_symbol": {"BTC": "not-a-dict", "ETH": {"hl_ewmac": 0.2}},
        })
        cfg = AllocationConfig.from_json(bad_json)
        assert cfg.weights_by_symbol == {"ETH": {"hl_ewmac": 0.2}}
        assert cfg.weight_for("hl_ewmac", symbol="BTC") == 0.7  # skipped → flat
        assert cfg.weight_for("hl_ewmac", symbol="ETH") == 0.2

    def test_whole_field_wrong_type_degrades_to_empty(self):
        bad_json = json.dumps({
            "allocator_id": "bad-003",
            "ts_ms": 1718400000000,
            "source": "deterministic",
            "regime_by_symbol": {},
            "active": {},
            "weights": {"hl_ewmac": 0.7},
            "families": {},
            "weights_by_symbol": "not-a-dict",
        })
        cfg = AllocationConfig.from_json(bad_json)
        assert cfg.weights_by_symbol == {}
        assert cfg.weight_for("hl_ewmac", symbol="BTC") == 0.7

    def test_non_numeric_weight_entries_dropped(self):
        bad_json = json.dumps({
            "allocator_id": "bad-002",
            "ts_ms": 1718400000000,
            "source": "deterministic",
            "regime_by_symbol": {},
            "active": {},
            "weights": {},
            "families": {},
            "weights_by_symbol": {"BTC": {"hl_ewmac": "high", "hl_v_reversal": 0.4}},
        })
        cfg = AllocationConfig.from_json(bad_json)
        assert cfg.weights_by_symbol == {"BTC": {"hl_v_reversal": 0.4}}
        # Dropped entry → falls back to flat → 1.0 default.
        assert cfg.weight_for("hl_ewmac", symbol="BTC") == 1.0

    def test_floor_config_full_weight_with_or_without_symbol(self):
        cfg = AllocationConfig.floor()
        assert cfg.weights_by_symbol == {}
        assert cfg.weight_for("anything") == 1.0
        assert cfg.weight_for("anything", symbol="BTC") == 1.0
