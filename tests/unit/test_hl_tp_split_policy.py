"""Unit tests for TPSplitPolicy — named multi-tranche TP split schemes (M0.4).

DoopieCash presets (40/40/20, 30/30/40, 5x20), sum-to-100% validation, the
"always leave TP1" invariant for runner policies, and the fail-safe parser
used by config/wire consumers.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from exits.tp_split_policy import (
    TP_SPLIT_PRESETS,
    TPSplitPolicy,
    tp_split_policy_from,
)


class TestPresets:
    @pytest.mark.parametrize(
        "name, splits, priced, runner",
        [
            ("40_40_20", (0.40, 0.40, 0.20), (0.40, 0.40), 0.20),
            ("30_30_40", (0.30, 0.30, 0.40), (0.30, 0.30), 0.40),
            ("5x20", (0.20,) * 5, (0.20,) * 4, 0.20),
        ],
    )
    def test_preset_shape(self, name, splits, priced, runner):
        policy = TP_SPLIT_PRESETS[name]
        assert policy.name == name
        assert policy.splits == splits
        assert policy.priced_fractions == priced
        assert policy.runner_fraction == pytest.approx(runner)
        assert policy.runner_last is True

    def test_presets_sum_to_one(self):
        for policy in TP_SPLIT_PRESETS.values():
            assert sum(policy.splits) == pytest.approx(1.0)

    def test_n_priced(self):
        assert TP_SPLIT_PRESETS["40_40_20"].n_priced == 2
        assert TP_SPLIT_PRESETS["5x20"].n_priced == 4


class TestCustomPolicies:
    def test_no_runner_policy_prices_every_tranche(self):
        policy = TPSplitPolicy(name="50_50", splits=(0.5, 0.5), runner_last=False)
        assert policy.priced_fractions == (0.5, 0.5)
        assert policy.runner_fraction == 0.0
        assert policy.n_priced == 2

    def test_single_tranche_without_runner_is_valid(self):
        policy = TPSplitPolicy(name="all_in", splits=(1.0,), runner_last=False)
        assert policy.priced_fractions == (1.0,)
        assert policy.runner_fraction == 0.0


class TestValidation:
    @pytest.mark.parametrize(
        "splits, runner_last",
        [
            ((0.4, 0.4, 0.4), True),       # sums to 1.2
            ((0.5, 0.4), True),            # sums to 0.9
            ((0.5, 0.0, 0.5), True),       # zero fraction
            ((0.5, -0.1, 0.6), True),      # negative fraction
            ((), True),                     # empty
            ((1.0,), True),                 # runner with no priced TP — violates "always leave TP1"
        ],
    )
    def test_invalid_splits_raise(self, splits, runner_last):
        with pytest.raises(ValueError):
            TPSplitPolicy(name="bad", splits=splits, runner_last=runner_last)


class TestParser:
    @pytest.mark.parametrize("raw", ["40_40_20", " 40_40_20 ", "40_40_20".upper()])
    def test_preset_name_resolves(self, raw):
        policy = tp_split_policy_from(raw)
        assert policy is not None
        assert policy.name == "40_40_20"

    def test_passthrough_policy(self):
        preset = TP_SPLIT_PRESETS["5x20"]
        assert tp_split_policy_from(preset) is preset

    def test_dict_round_trip(self):
        original = TP_SPLIT_PRESETS["30_30_40"]
        parsed = tp_split_policy_from(original.to_dict())
        assert parsed == original

    @pytest.mark.parametrize(
        "raw",
        [None, "", "nonsense", {"splits": [0.4, 0.4, 0.4]}, {"name": "x"}, 42, ["40_40_20"]],
    )
    def test_failsafe_returns_none(self, raw):
        assert tp_split_policy_from(raw) is None
