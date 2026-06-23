"""Strategy plugin discovery package (North Star M1 §5).

Importing this package registers every bundled strategy plugin as a side effect:
each submodule below calls ``@register(meta)`` at import time, populating
``strategy.registry._REGISTRY``. The kernel (TA agent) imports this package once
at startup, after which ``strategy.registry.build_enabled(config)`` can build any
plugin named in ``config['strategies_enabled']`` — no kernel edit per plugin.

To add a strategy:
  1. Write ``strategy/plugins/<name>.py`` — a ``BaseStrategy`` subclass decorated
     with ``@register(StrategyMeta(...))``.
  2. Add one ``from strategy.plugins import <name>  # noqa: F401`` line below.
  3. Enable it by adding its setup_id to ``strategies_enabled`` in the strategy
     config (run_hl.py / the agent's config dict). That is the only config change.

Nothing else — no central strategy list, no kernel change.
"""

from __future__ import annotations

from strategy.plugins import v_reversal  # noqa: F401
from strategy.plugins import abrupte_ontsnapping  # noqa: F401
from strategy.plugins import onderbreking  # noqa: F401
from strategy.plugins import hl_range_reversion  # noqa: F401
from strategy.plugins import ewmac  # noqa: F401
from strategy.plugins import funding_carry  # noqa: F401
from strategy import breakout  # noqa: F401
from strategy import mean_reversion  # noqa: F401
from strategy import trend  # noqa: F401
