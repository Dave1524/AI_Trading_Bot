"""Unit tests for deterministic A/B arm assignment (Story 227).

The split MUST be deterministic across processes — we use sha256, NOT the
builtin hash() (hash() is salted per-process via PYTHONHASHSEED, so the
report could not reproduce the split offline).
"""

from config.schema import ExperimentConfig, ExperimentsConfig
from experiments.arm import assign_arm


def _config(features: dict) -> ExperimentsConfig:
    return ExperimentsConfig(features=features)


class TestDeterminism:
    def test_same_id_same_arm_across_calls(self):
        config = _config({"narrative": ExperimentConfig(enabled=True, arm_split=0.5)})
        first = assign_arm("narrative:m1:1717000000000", "narrative", config)
        for _ in range(20):
            assert assign_arm("narrative:m1:1717000000000", "narrative", config) == first

    def test_arm_is_on_or_off_when_split_partial(self):
        config = _config({"narrative": ExperimentConfig(enabled=True, arm_split=0.5)})
        arm = assign_arm("narrative:m1:1717000000000", "narrative", config)
        assert arm in ("on", "off")


class TestSplitDistribution:
    def test_half_split_is_roughly_balanced(self):
        config = _config({"narrative": ExperimentConfig(enabled=True, arm_split=0.5)})
        on_count = sum(
            1
            for i in range(100)
            if assign_arm(f"narrative:m{i}:1717000000000", "narrative", config) == "on"
        )
        # sha256 over distinct ids should land near 50/50; allow a generous band.
        assert 40 <= on_count <= 60


class TestEdgeSplits:
    def test_full_on_all_on(self):
        config = _config({"narrative": ExperimentConfig(enabled=True, arm_split=1.0)})
        for i in range(50):
            assert assign_arm(f"narrative:m{i}:0", "narrative", config) == "on"

    def test_full_off_all_off(self):
        config = _config({"narrative": ExperimentConfig(enabled=True, arm_split=0.0)})
        for i in range(50):
            assert assign_arm(f"narrative:m{i}:0", "narrative", config) == "off"


class TestFallbacks:
    def test_missing_feature_is_control(self):
        config = _config({})
        assert assign_arm("narrative:m1:0", "narrative", config) == "control"

    def test_disabled_feature_is_control(self):
        config = _config({"narrative": ExperimentConfig(enabled=False, arm_split=1.0)})
        assert assign_arm("narrative:m1:0", "narrative", config) == "control"
