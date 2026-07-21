"""Pure backtest-run provenance dataclasses, canonical hashing, and version constants.

No DB import — ``src/storage/backtest_run_repo.py`` is the sole persistence boundary
for the ``backtest_runs`` table this manifest maps onto. See that module's docstring
for why it is a plain function module (matching every other repo in this codebase),
and for the cross-reference to the UNRELATED ``storage.run_store.RunStore`` — a
different subsystem (the exit-engine validator's own decision ledger, its own SQLite
file, autoincrement int keys) that must never be conflated with this one.

Slice 1 (P2) stores start-time identity plus the run state machine ONLY — no metrics.
``equity_curve.iloc[-1]`` is stale-by-fees whenever a run ends mid-position (a real
bug, owned by slice 2's run-metrics service); this module intentionally has no seam
for it yet.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import Any

# The execution model a NEW run records (HL PR-25 slice 4 P1/P7; PR-27 R5).
#
# "ohlc-threshold-v0" was honestly named: it never read ``bar.open``, so a bar
# gapping clean through a stop still filled at the more favourable stop price.
# "ohlc-threshold-v1" added the conservative gap/target/ambiguity rules but only
# ever tested the stop as it stood at bar OPEN, so a level installed mid-bar by a
# ratchet, breakeven or trail advance did not bind until the NEXT bar.
# "ohlc-threshold-v2" adds R5: any stop the bar itself creates is re-resolved
# against that same bar. See ``bar_exit_resolver``'s module docstring.
#
# The version is bumped rather than the old behaviour patched in place precisely
# so pre-v2 rows stay DISTINGUISHABLE: they remain auditable, but they are not
# promotable. v1 was not merely less precise — it was optimistic in a way that
# GROWS WITH BAR WIDTH, so it is worst on exactly the HTF/daily re-basing the
# strategy pivot depends on. A v1 run must not retroactively become
# "conservative" by being re-read under v2's rules.
EXECUTION_MODEL_VERSION = "ohlc-threshold-v2"

# The versions the §5 promotion gate will compute a verdict for (P7: "promotion
# requires the accepted execution-model version and fails closed if that field is
# absent or unrecognised"). Deliberately EXCLUDES v0 and v1: both credit the
# trade with intrabar assumptions it did not earn, which is exactly the error
# that manufactures a strategy appearing to clear the ~12 bps fee floor. A run
# recorded under any other string — empty, legacy, or from a future model this
# build does not know — is refused rather than assumed compatible.
ACCEPTED_EXECUTION_MODEL_VERSIONS = frozenset({"ohlc-threshold-v2"})

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class BacktestRunError(Exception):
    """Base class for backtest-run manifest / state-machine errors."""


class RunNotCompletedError(BacktestRunError):
    """Raised by ``load_completed`` for an unknown, running, or failed run_id.

    The fail-closed read seam: the promotion gate, registry seed, CLI summary, and
    any run-metric reader must refuse anything but a genuinely completed manifest.
    """


@dataclass(frozen=True)
class BacktestSourceProvenance:
    """What produced the event stream, and with what parameters — in principle.

    NOT true of any run this slice ships: ``grep -rn "def provenance" src/``
    returns zero hits. None of ``YahooDataSource``, ``HLCandleSource``, or
    ``ArchiveDataSource`` implements ``provenance()``, so every real run falls
    through to ``source_provenance()``'s fallback and persists
    ``parameters={}``. Symbol and start/end date are NOT recoverable from the
    manifest either — ``scripts/run_backtest.py``'s ``_build_config`` never
    writes them into the config dict. A 2020 BTC Yahoo run and a 2025 ETH
    Yahoo run persist identical ``source``/``parameters`` apart from
    ``run_id``/timestamps. Slice 2 hardens the ``BacktestDataSource`` Protocol
    with a real ``provenance()`` method and closes this gap — until then, do
    not treat this field as identifying WHAT data a run replayed.
    """

    source: str
    parameters: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class BacktestRunManifest:
    """Start-time run identity — minted once per replay, immutable thereafter.

    Deliberately carries NO metrics (no equity, no R, no P&L): this is identity
    only, computed and persisted before a single event is consumed. Metrics are
    slice 2's ``BacktestRunMetrics`` / run-metrics service, read back from the
    completed manifest plus ``hl_trade_journal`` rows.
    """

    run_id: str
    strategy_id: str
    variant: str
    provenance: BacktestSourceProvenance
    config: dict[str, Any]
    config_sha256: str
    code_revision: str
    execution_model_version: str
    started_at: float


@dataclass(frozen=True)
class BacktestRunRecord:
    """A manifest PLUS its run-state-machine fields (status/counts/digest/flags).

    ``load`` / ``load_completed`` return this, not a bare ``BacktestRunManifest`` —
    readers need the status and counts to fail closed on an incomplete or
    mismatched run, not just the start-time identity.
    """

    manifest: BacktestRunManifest
    status: str
    event_digest: str | None
    event_count: int | None
    expected_trade_count: int | None
    persisted_trade_count: int | None
    finished_at: float | None
    assumption_flags: dict[str, int]
    error_summary: str | None
    #: MEASURED median bar spacing (HL PR-28) — the run's real cadence, as opposed
    #: to the ``bar_interval`` label in ``manifest.config``. None before completion,
    #: or for a run of fewer than two bars.
    observed_bar_ms: int | None = None


def _json_default(obj: object) -> object:
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def canonical_json(obj: object) -> str:
    """Deterministic JSON: sorted keys, tight separators, Enum/date coerced.

    Two dicts differing only in key order hash identically; any value change
    changes the hash. Used for both the config snapshot hash (``config_hash``)
    and the run's event-stream digest (folded per-event in
    ``PipelineBacktester.run``).
    """
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=_json_default)


def config_hash(cfg: dict) -> str:
    """SHA-256 hex digest of ``cfg``'s canonical JSON form.

    NOTE: this pins only the config dict the backtester actually resolves and
    reads (``PipelineBacktester``'s ``config`` argument). It does NOT yet cover
    live/backtest divergences that live in ``defaults.yaml:257-284``, which the
    backtester never reads today — slice 3's config-parity work closes that gap.
    A future reader must not treat this hash as proof of live/backtest parity,
    only as proof that a given run used exactly this resolved config.
    """
    return hashlib.sha256(canonical_json(cfg).encode("utf-8")).hexdigest()


def code_revision() -> str:
    """``HL_CODE_REVISION`` env override -> short git sha (+"-dirty" if unclean) -> "unknown".

    A dirty worktree hashes to the SAME sha as its last commit via plain
    ``git rev-parse``, which would silently conflate edited and committed code —
    the "-dirty" suffix is what actually distinguishes them.
    """
    env_revision = os.environ.get("HL_CODE_REVISION")
    if env_revision:
        return env_revision
    try:
        sha = _run_git(["rev-parse", "--short", "HEAD"])
        if not sha:
            return "unknown"
        dirty = _run_git(["status", "--porcelain"])
        return f"{sha}-dirty" if dirty else sha
    except (subprocess.SubprocessError, OSError):
        return "unknown"


def _run_git(args: list[str]) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    return result.stdout.strip()


def source_provenance(source: object) -> BacktestSourceProvenance:
    """Tolerant provenance extraction.

    Prefers ``source.provenance()`` when the source implements it; otherwise
    falls back to the bare type name with empty parameters. The fallback is
    NOT just for test doubles — it is the path EVERY shipped source takes
    today. ``YahooDataSource``, ``HLCandleSource``, and ``ArchiveDataSource``
    implement no ``provenance()`` method (``grep -rn "def provenance" src/``
    is empty), so every real backtest run records ``parameters={}`` via this
    fallback, same as the duck-typed test doubles. This also keeps those test
    doubles plus ``CleanCandleSource`` working without adding ``provenance()``
    to the ``BacktestDataSource`` Protocol — adding it there would break all
    of them. Slice 2 hardens the Protocol itself and gives the real sources a
    ``provenance()`` that actually reports symbol/date-range/interval.
    """
    provenance_fn = getattr(source, "provenance", None)
    if callable(provenance_fn):
        result = provenance_fn()
        if isinstance(result, BacktestSourceProvenance):
            return result
    return BacktestSourceProvenance(source=type(source).__name__, parameters={})
