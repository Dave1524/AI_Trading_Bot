"""M1 — strategy registry: plugins behind one contract (North Star §5).

"Add a strategy = register a plugin." A strategy subclasses BaseStrategy, declares
a StrategyMeta, and registers via the @register(meta) decorator. The registry
resolves setup_id → class/meta, lists what's registered, and builds the enabled
set from a config 'strategies_enabled' list. capital_pct is authored on the meta
but a future allocator may override it via build_enabled(..., overrides=...).
"""

from __future__ import annotations

import pytest

from strategy.base import BaseStrategy, Signal
from strategy.meta import StrategyMeta
from strategy.registry import (
    StrategyNotRegisteredError,
    build_enabled,
    effective_capital_pct,
    get,
    get_meta,
    list_registered,
    register,
)


@pytest.fixture(autouse=True)
def _isolate_registry():
    """Each test gets a clean registry; restored afterward so real plugins survive."""
    from strategy import registry as reg

    saved = dict(reg._REGISTRY)
    reg._REGISTRY.clear()
    yield
    reg._REGISTRY.clear()
    reg._REGISTRY.update(saved)


def _meta(setup_id: str, **overrides) -> StrategyMeta:
    base = dict(
        setup_id=setup_id,
        display_name=setup_id,
        family="trend",
        valid_regimes=("trending",),
        capital_pct=0.30,
        management_profile_key=setup_id,
    )
    base.update(overrides)
    return StrategyMeta(**base)


def _make_strategy(setup_id: str):
    @register(_meta(setup_id))
    class _S(BaseStrategy):
        def on_bar(self, features: dict) -> Signal | None:
            return None

    return _S


# ---------------------------------------------------------------------------
# Decorator + lookup
# ---------------------------------------------------------------------------

def test_register_returns_the_class_unchanged():
    cls = _make_strategy("hl_a")
    assert get("hl_a") is cls


def test_register_attaches_meta_to_class():
    cls = _make_strategy("hl_a")
    assert cls.meta.setup_id == "hl_a"  # type: ignore[attr-defined]
    assert get_meta("hl_a").setup_id == "hl_a"


def test_lookup_unknown_raises():
    with pytest.raises(StrategyNotRegisteredError):
        get("nope")
    with pytest.raises(StrategyNotRegisteredError):
        get_meta("nope")


def test_duplicate_setup_id_raises():
    _make_strategy("hl_a")
    with pytest.raises(ValueError):
        _make_strategy("hl_a")


def test_list_registered_returns_all_metas():
    _make_strategy("hl_a")
    _make_strategy("hl_b")
    ids = {m.setup_id for m in list_registered()}
    assert ids == {"hl_a", "hl_b"}


# ---------------------------------------------------------------------------
# build_enabled — config-driven instantiation
# ---------------------------------------------------------------------------

def test_build_enabled_instantiates_only_listed_strategies():
    a = _make_strategy("hl_a")
    b = _make_strategy("hl_b")
    _make_strategy("hl_c")
    config = {"strategies_enabled": ["hl_a", "hl_b"]}
    built = build_enabled(config)
    assert [type(s) for s in built] == [a, b]


def test_build_enabled_preserves_config_order():
    _make_strategy("hl_a")
    _make_strategy("hl_b")
    config = {"strategies_enabled": ["hl_b", "hl_a"]}
    built = build_enabled(config)
    assert [type(s).meta.setup_id for s in built] == ["hl_b", "hl_a"]


def test_build_enabled_passes_config_to_strategy():
    captured = {}

    @register(_meta("hl_cfg"))
    class _S(BaseStrategy):
        def __init__(self, config: dict) -> None:
            super().__init__(config)
            captured["config"] = config

        def on_bar(self, features: dict) -> Signal | None:
            return None

    config = {"strategies_enabled": ["hl_cfg"], "imbalance_min": 0.2}
    build_enabled(config)
    assert captured["config"] is config


def test_build_enabled_empty_when_no_enabled_list():
    _make_strategy("hl_a")
    assert build_enabled({}) == []
    assert build_enabled({"strategies_enabled": []}) == []


def test_build_enabled_unknown_setup_id_raises():
    _make_strategy("hl_a")
    with pytest.raises(StrategyNotRegisteredError):
        build_enabled({"strategies_enabled": ["hl_a", "ghost"]})


# ---------------------------------------------------------------------------
# capital_pct override seam (future allocator)
# ---------------------------------------------------------------------------

def test_effective_capital_pct_uses_authored_default():
    _make_strategy("hl_a")  # capital_pct = 0.30
    assert effective_capital_pct("hl_a") == 0.30


def test_effective_capital_pct_allocator_override_wins():
    _make_strategy("hl_a")
    overrides = {"hl_a": 0.10}
    assert effective_capital_pct("hl_a", overrides) == 0.10


def test_effective_capital_pct_override_absent_falls_back_to_authored():
    _make_strategy("hl_a")
    overrides = {"hl_b": 0.05}  # override for a different strategy
    assert effective_capital_pct("hl_a", overrides) == 0.30


def test_build_enabled_accepts_overrides_without_error():
    """build_enabled threads the allocator override map through; strategies still
    build. (The capital_pct is consumed by sizing downstream, not here.)"""
    _make_strategy("hl_a")
    built = build_enabled(
        {"strategies_enabled": ["hl_a"]}, capital_overrides={"hl_a": 0.05}
    )
    assert len(built) == 1


