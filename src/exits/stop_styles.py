"""Stop-management styles for the exit engine (North Star M0.3/M0.5).

``trail``   — legacy engine behavior: MFE-breakeven at ``breakeven_at_r`` then
              the Chandelier trail (SPEC-009 S3.3/S5.2).
``ratchet`` — DoopieCash manual ratchet: the stop moves ONLY on tranche fills
              (TP1 fill → entry, TPk fill → TP(k−1)); no continuous trailing.

An empty/unknown style is treated as ``trail`` so legacy signals keep today's
behavior at every hop.

NOTE — the ``trail`` path is NOT dead code, even though the live config
(``scripts/run_hl.py`` ``management_profiles``) currently sets every strategy to
``ratchet``. It is retained because it is reachable: (1) the fail-safe default
above (any empty/malformed wire value resolves here); (2)
``ManagementProfile.stop_style`` defaults to ``trail`` for a profile-less signal;
(3) ``chandelier_level`` is called directly by the live executor's
``_apply_chandelier_trail`` (shared by the ratchet-runner trail too); and (4)
``ChandelierTrail`` drives ``src/backtest/pipeline_backtester.py`` and
``chandelier_level`` drives ``src/exits/shadow_exit.py``. Guarded by
``tests/unit/test_hl_stop_styles.py``.
"""

from __future__ import annotations

STOP_STYLE_TRAIL = "trail"
STOP_STYLE_RATCHET = "ratchet"

STOP_STYLES = frozenset({STOP_STYLE_TRAIL, STOP_STYLE_RATCHET})


def normalize_stop_style(value: object) -> str:
    """Resolve a config/wire value to a known style; fail-safe to ``trail``."""
    token = str(value or "").strip().lower()
    return token if token in STOP_STYLES else STOP_STYLE_TRAIL
