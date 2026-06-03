"""Unit tests for the HL authoritative open-position read.

`load_open_position` reads hl:executor:positions — the source of truth for what the
executor believes is open — returning the per-symbol record or None when flat.
"""

from __future__ import annotations

import json

from dashboard_api.services.hl.positions import load_open_position

_KEY = "hl:executor:positions"


def test_load_open_position_none_when_ops_none():
    assert load_open_position(None, "BTC") is None


def test_load_open_position_none_when_flat(redis_ops):
    redis_ops.string_set(_KEY, "{}")
    assert load_open_position(redis_ops, "BTC") is None


def test_load_open_position_none_when_symbol_absent(redis_ops):
    redis_ops.string_set(_KEY, json.dumps({"ETH": {"side": "LONG", "size": 1.0, "entry_px": 2000.0}}))
    assert load_open_position(redis_ops, "BTC") is None


def test_load_open_position_returns_record(redis_ops):
    record = {"side": "SHORT", "size": 0.0004, "entry_px": 73979.0}
    redis_ops.string_set(_KEY, json.dumps({"BTC": record}))
    assert load_open_position(redis_ops, "BTC") == record


def test_load_open_position_none_on_garbage(redis_ops):
    redis_ops.string_set(_KEY, "not-json")
    assert load_open_position(redis_ops, "BTC") is None
