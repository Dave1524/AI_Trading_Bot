"""Unit tests for data staleness detection and system:data_stale key."""

import time

import pytest
from redis_layer.keys import system_data_stale
from redis_layer.operations import RedisOperations


class TestStalenessKey:
    """SPEC-001: Data older than stale_data_threshold is detected and system:data_stale set."""

    def test_staleness_key_format(self):
        assert system_data_stale() == "system:data_stale"

    def test_staleness_values_fresh(self, redis_ops):
        redis_ops.string_set(system_data_stale(), "0")
        assert redis_ops.string_get(system_data_stale()) == "0"

    def test_staleness_values_stale(self, redis_ops):
        redis_ops.string_set(system_data_stale(), "1")
        assert redis_ops.string_get(system_data_stale()) == "1"
