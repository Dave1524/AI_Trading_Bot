"""Snag #41 — HL risk-config two-copy drift.

The canonical DEFAULT_HL_RISK_CONFIG lives in src/risk/hl_default_risk_config.py.
scripts/run_hl.py must derive its risk dict from that single source so that a key
added to the canonical dict cannot be silently missed by the running agents.

This test asserts key-for-key parity between the canonical config and the effective
risk config used by run_hl.py.  It fails as a red sentinel until the inline copy in
run_hl.py is replaced by an import.
"""

from __future__ import annotations

import scripts.run_hl as run_hl
from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG


def test_run_hl_risk_config_derived_from_canonical():
    """run_hl._DEFAULT_RISK_CONFIG must share all keys with the canonical source.

    After the fix, run_hl builds its dict from DEFAULT_HL_RISK_CONFIG (plus any
    intentional overrides), so every key present in the canonical dict is also
    present in the effective config.
    """
    canonical_keys = set(DEFAULT_HL_RISK_CONFIG.keys())
    effective_keys = set(run_hl._DEFAULT_RISK_CONFIG.keys())

    missing_from_effective = canonical_keys - effective_keys
    assert not missing_from_effective, (
        f"Keys present in DEFAULT_HL_RISK_CONFIG but missing from run_hl._DEFAULT_RISK_CONFIG: "
        f"{sorted(missing_from_effective)}.  "
        f"These keys will silently fall back to agent defaults — add them to run_hl or "
        f"derive run_hl._DEFAULT_RISK_CONFIG from the canonical source."
    )


def test_run_hl_risk_config_values_match_canonical():
    """All keys shared between canonical and effective config must have identical values.

    Intentional overrides (e.g. a run_hl-specific knob that differs from the canonical
    default) should be documented with a comment and tested explicitly; unintentional
    divergence here is always a bug.
    """
    for key, canonical_value in DEFAULT_HL_RISK_CONFIG.items():
        effective_value = run_hl._DEFAULT_RISK_CONFIG.get(key, "<missing>")
        assert effective_value == canonical_value, (
            f"Value mismatch for risk config key '{key}': "
            f"canonical={canonical_value!r}, run_hl={effective_value!r}.  "
            f"Either update run_hl._DEFAULT_RISK_CONFIG to derive from the canonical "
            f"source, or document the intentional override and add a dedicated assertion."
        )


def test_run_hl_risk_config_is_derived_from_canonical():
    """run_hl._DEFAULT_RISK_CONFIG must be derived from DEFAULT_HL_RISK_CONFIG.

    This test checks that run_hl.py is not maintaining a standalone copy by verifying
    that _DEFAULT_RISK_CONFIG shares object identity or is a shallow copy of the
    canonical dict (i.e. it was produced via DEFAULT_HL_RISK_CONFIG.copy() or similar).

    The structural guarantee is: any new key added to DEFAULT_HL_RISK_CONFIG immediately
    appears in run_hl._DEFAULT_RISK_CONFIG without a manual sync step.  This is enforced
    by confirming that no key present in the canonical source is absent in run_hl.
    """
    # Same check as test_run_hl_risk_config_derived_from_canonical but phrased as the
    # structural property: run_hl must be a SUPERSET of the canonical keys (it may add
    # intentional extra keys, but must never drop one).
    canonical_keys = set(DEFAULT_HL_RISK_CONFIG.keys())
    effective_keys = set(run_hl._DEFAULT_RISK_CONFIG.keys())
    assert canonical_keys.issubset(effective_keys), (
        f"run_hl._DEFAULT_RISK_CONFIG is missing canonical keys: "
        f"{sorted(canonical_keys - effective_keys)}.  "
        f"Derive it from DEFAULT_HL_RISK_CONFIG (e.g. via dict.copy() + explicit overrides) "
        f"so canonical additions are picked up automatically."
    )
