#!/usr/bin/env python3
"""Print an LLM A/B experiment report for a feature over a trailing window.

Reads the per-call arm records (``system:metrics:llm_calls`` stream) and the
per-feature raw-return samples (``system:metrics:llm_returns:{feature}`` sorted
set), joins them by ``decision_id``, partitions by experiment arm, and prints
cost, Sharpe-on, Sharpe-off, p-value, and a recommendation (Story 227).

Usage (from project root):
  .venv/bin/python scripts/llm_experiment_report.py --feature narrative --window 7d
"""

import argparse
import sys

sys.path.insert(0, "src")

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from experiments.report import build_experiment_report, render_report

_WINDOW_UNITS = {"d": 86400, "h": 3600, "m": 60}


def _parse_window(window: str) -> int:
    """Parse a ``Nd`` / ``Nh`` / ``Nm`` window string into seconds.

    Examples: ``"7d"`` -> 604800, ``"12h"`` -> 43200, ``"30m"`` -> 1800.
    """
    window = window.strip().lower()
    if not window:
        raise ValueError("window must be a non-empty string like '7d', '12h', '30m'")
    unit = window[-1]
    if unit not in _WINDOW_UNITS:
        raise ValueError(
            f"window unit must be one of d/h/m, got {unit!r} (e.g. '7d')"
        )
    try:
        magnitude = int(window[:-1])
    except ValueError as exc:
        raise ValueError(f"invalid window magnitude in {window!r}") from exc
    if magnitude <= 0:
        raise ValueError(f"window magnitude must be positive, got {magnitude}")
    return magnitude * _WINDOW_UNITS[unit]


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Print an LLM A/B experiment report for a feature."
    )
    parser.add_argument(
        "--feature",
        default="narrative",
        help="experiment feature to report on (default: narrative)",
    )
    parser.add_argument(
        "--window",
        default="7d",
        help="trailing window as Nd/Nh/Nm (default: 7d)",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    window_sec = _parse_window(args.window)

    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    ops = RedisOperations(client)
    try:
        report = build_experiment_report(
            ops, feature=args.feature, window_sec=window_sec
        )
        print(render_report(report))
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
