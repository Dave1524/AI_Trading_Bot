"""SPEC-009 S11 (Story 08): ValidationConfig wiring + SPEC-aligned gate thresholds."""

from config.loader import load_config
from config.schema import GlobalConfig, ValidationConfig


def test_global_config_has_validation_section():
    cfg = GlobalConfig()
    assert isinstance(cfg.validation, ValidationConfig)


def test_validation_defaults_match_spec_s11_2_ruin_thresholds():
    """SPEC-009 S11.2 overrides the brief: P(dd>10%)<0.05, P(dd>20%)<0.01, P(ruin@50%)<0.001."""
    v = ValidationConfig()
    assert v.max_ruin_10pct == 0.05
    assert v.max_ruin_20pct == 0.01
    assert v.max_ruin_50pct == 0.001


def test_validation_defaults_match_spec_s11_1_walk_forward():
    """SPEC-009 S11.1: 70/30 split, >=3 folds, ALL OOS folds net-positive (frac 1.0, not 0.60)."""
    v = ValidationConfig()
    assert v.in_sample_frac == 0.70
    assert v.min_windows == 3
    assert v.min_passing_windows_frac == 1.0


def test_load_config_reads_validation_section_from_yaml():
    cfg = load_config()
    assert cfg.validation.n_sims == 10_000
    assert cfg.validation.max_ruin_20pct == 0.01
    assert cfg.validation.min_passing_windows_frac == 1.0
    assert cfg.validation.fee_bps_taker == 10.0
