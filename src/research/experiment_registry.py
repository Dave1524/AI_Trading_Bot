"""Append-only experiment registry — RESEARCH-001 §7 (the honest ``N`` behind DSR).

Research-only (§9): never imported by the live bot/engine. One JSONL row per evaluated
experiment config under ``data/research/`` (stdlib ``json``, the ``label_writer`` /
``label_reader`` persistence pattern — no SQLite, no pandas). Rows are never mutated or
deleted; appending an already-logged config (identified by the canonical, key-order-
independent ``config_hash``) is a no-op that keeps the existing row.

The reader supplies the deflation inputs §5 needs: ``n_trials`` (count of distinct config
hashes) and ``trial_sharpes`` (one OOS Sharpe per config — its mean over CPCV folds),
feeding ``deflated_sharpe.deflated_sharpe_ratio`` / ``expected_max_sharpe`` /
``sample_sufficiency.min_sufficient_trades`` with real registry history instead of
caller-invented placeholders.

Population discipline (§7 — procedural, not enforced by code): every CPCV eval run MUST
log its config here, or its trials silently don't count toward ``N`` and every downstream
DSR verdict is optimistically biased. "No config is counted toward a verdict unless it is
logged here."
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean

__all__ = [
    "UNKNOWN_GIT_SHA",
    "ExperimentRow",
    "append",
    "config_hash",
    "n_trials",
    "read",
    "trial_sharpes",
]

UNKNOWN_GIT_SHA = "unknown"
_GIT_TIMEOUT_S = 5.0


@dataclass(frozen=True)
class ExperimentRow:
    """One §7 ledger row: a config's identity, provenance, and CPCV outcome."""

    config_hash: str                # canonical hash of ``params`` (key-order independent)
    params: dict                    # full parameter snapshot (JSON-serializable)
    in_sample_sharpe: float | None
    oos_fold_sharpes: list[float]   # one per CPCV fold (see ``fold_sharpe``)
    n_trades: int
    timestamp: str                  # ISO-8601 UTC append time
    git_sha: str                    # resolved HEAD or ``UNKNOWN_GIT_SHA``
    git_dirty: bool | None          # None ⇒ unresolvable

    def to_dict(self) -> dict:
        """The JSONL row schema — one compact object per experiment config."""
        return {
            "config_hash": self.config_hash,
            "params": self.params,
            "in_sample_sharpe": self.in_sample_sharpe,
            "oos_fold_sharpes": self.oos_fold_sharpes,
            "n_trades": self.n_trades,
            "timestamp": self.timestamp,
            "git_sha": self.git_sha,
            "git_dirty": self.git_dirty,
        }


def config_hash(params: dict) -> str:
    """SHA-256 of the canonical (sorted-key, compact) JSON serialization of ``params``."""
    canonical = json.dumps(params, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def append(
    path: str | Path,
    params: dict,
    *,
    in_sample_sharpe: float | None,
    oos_fold_sharpes: Sequence[float],
    n_trades: int,
    git_sha: str | None = None,
    git_dirty: bool | None = None,
    timestamp: str | None = None,
) -> ExperimentRow:
    """Log one experiment config; idempotent no-op if its hash is already in the ledger.

    Returns the newly appended row, or the existing row for an already-logged config.
    ``git_sha``/``timestamp`` default to the resolved HEAD / now-UTC; pass them explicitly
    for deterministic replays.
    """
    target = Path(path)
    existing = {row.config_hash: row for row in read(target)} if target.exists() else {}
    key = config_hash(params)
    if key in existing:
        return existing[key]

    if git_sha is None:
        git_sha, git_dirty = _resolve_git_state()
    row = ExperimentRow(
        config_hash=key,
        params=params,
        in_sample_sharpe=in_sample_sharpe,
        oos_fold_sharpes=list(oos_fold_sharpes),
        n_trades=n_trades,
        timestamp=timestamp or datetime.now(timezone.utc).isoformat(),
        git_sha=git_sha,
        git_dirty=git_dirty,
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row.to_dict()) + "\n")
    return row


def read(path: str | Path) -> list[ExperimentRow]:
    """Read a ledger into ``ExperimentRow``s (one per non-blank line; [] if absent)."""
    target = Path(path)
    if not target.exists():
        return []
    with target.open("r", encoding="utf-8") as handle:
        return [ExperimentRow(**json.loads(line)) for line in handle if line.strip()]


def n_trials(rows: Sequence[ExperimentRow]) -> int:
    """The honest DSR ``N``: count of distinct config hashes in the ledger."""
    return len({row.config_hash for row in rows})


def trial_sharpes(rows: Sequence[ExperimentRow]) -> list[float]:
    """One OOS Sharpe per distinct config: its mean over CPCV folds, in ledger order.

    Feeds ``deflated_sharpe_ratio(trial_sharpes=…)`` directly; its cross-trial variance is
    what ``expected_max_sharpe`` / ``min_sufficient_trades(trial_sharpe_variance=…)``
    consume. Configs with no fold Sharpes carry no OOS evidence and are skipped.
    """
    seen: set[str] = set()
    sharpes: list[float] = []
    for row in rows:
        if row.config_hash in seen or not row.oos_fold_sharpes:
            continue
        seen.add(row.config_hash)
        sharpes.append(fmean(row.oos_fold_sharpes))
    return sharpes


def _resolve_git_state() -> tuple[str, bool | None]:
    """Best-effort ``(HEAD sha, dirty-tree flag)`` — degrades, never raises (§7 AC5)."""
    try:
        sha = _git_stdout("rev-parse", "HEAD")
    except Exception:
        return UNKNOWN_GIT_SHA, None
    try:
        dirty = bool(_git_stdout("status", "--porcelain"))
    except Exception:
        return sha, None
    return sha, dirty


def _git_stdout(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True, timeout=_GIT_TIMEOUT_S
    )
    return result.stdout.strip()
