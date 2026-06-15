"""Strategy registry — the plugin seam (North Star M1 §5).

"Add a strategy = register a plugin." A strategy subclasses ``BaseStrategy``,
declares a ``StrategyMeta``, and registers itself with the ``@register(meta)``
decorator. The registry is the one place that knows which strategies exist; the
kernel (TA agent) asks it for the *enabled* set instead of hardcoding a list.

Discovery: registration is a side effect of importing the module that defines the
strategy. The registry never holds a central list of strategies to edit — adding
one is a new module plus a single import in ``strategy.plugins`` (the discovery
package, imported once at startup). See that package's docstring.

capital_pct seam: the authored ceiling lives on the strategy's meta. A future AI
allocator supplies an ``overrides`` map (setup_id → capital_pct) that
``effective_capital_pct`` / ``build_enabled`` honour — the allocator may only ever
*lower* a strategy below its authored ceiling at the sizing layer; the registry
just plumbs the override through so the seam exists before the allocator does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from strategy.meta import StrategyMeta

if TYPE_CHECKING:
    from strategy.base import BaseStrategy

# setup_id -> (strategy class, its declared meta). Module-global by design: a
# registry is process-wide state, mirroring how the kernel runs one stack.
_REGISTRY: dict[str, tuple[type, StrategyMeta]] = {}


class StrategyNotRegisteredError(KeyError):
    """Raised when a setup_id is requested that no plugin has registered."""


def register(meta: StrategyMeta):
    """Class decorator: register ``cls`` under ``meta.setup_id``.

    Attaches ``meta`` to the class as ``cls.meta`` and returns the class
    unchanged. Raises ``ValueError`` on a duplicate setup_id so two plugins can
    never silently shadow each other.
    """

    def _decorator(cls: type) -> type:
        setup_id = meta.setup_id
        if setup_id in _REGISTRY:
            raise ValueError(f"Strategy setup_id already registered: {setup_id!r}")
        cls.meta = meta  # type: ignore[attr-defined]
        _REGISTRY[setup_id] = (cls, meta)
        return cls

    return _decorator


def get(setup_id: str) -> type:
    """Return the strategy class registered under ``setup_id``."""
    entry = _REGISTRY.get(setup_id)
    if entry is None:
        raise StrategyNotRegisteredError(setup_id)
    return entry[0]


def get_meta(setup_id: str) -> StrategyMeta:
    """Return the ``StrategyMeta`` registered under ``setup_id``."""
    entry = _REGISTRY.get(setup_id)
    if entry is None:
        raise StrategyNotRegisteredError(setup_id)
    return entry[1]


def list_registered() -> list[StrategyMeta]:
    """Return the meta of every registered strategy (registration order)."""
    return [meta for _cls, meta in _REGISTRY.values()]


def effective_capital_pct(
    setup_id: str, overrides: dict[str, float] | None = None
) -> float:
    """The capital ceiling in force for ``setup_id``: allocator override else authored.

    The allocator override seam — pass the allocator's ``{setup_id: capital_pct}``
    map; an entry for this setup_id wins, otherwise the meta's authored
    ``capital_pct`` is used.
    """
    authored = get_meta(setup_id).capital_pct
    if overrides and setup_id in overrides:
        return overrides[setup_id]
    return authored


def build_enabled(
    config: dict,
    *,
    capital_overrides: dict[str, float] | None = None,
) -> list[BaseStrategy]:
    """Instantiate the strategies named in ``config['strategies_enabled']``.

    Args:
        config: strategy config dict; ``strategies_enabled`` is a list of
            setup_ids (config order is preserved). The whole dict is passed to
            each strategy constructor (strategies read their own knobs from it).
        capital_overrides: optional allocator override map (setup_id →
            capital_pct). Plumbed through the build for the capital_pct seam;
            sizing downstream reads it via ``effective_capital_pct``. Building a
            strategy does not itself depend on the override.

    Returns:
        A list of instantiated strategies, one per enabled setup_id, in config
        order. Empty when ``strategies_enabled`` is absent or empty.

    Raises:
        StrategyNotRegisteredError: if an enabled setup_id has no plugin.
    """
    enabled = config.get("strategies_enabled") or []
    built: list[BaseStrategy] = []
    for setup_id in enabled:
        cls = get(setup_id)
        built.append(cls(config))
    return built
