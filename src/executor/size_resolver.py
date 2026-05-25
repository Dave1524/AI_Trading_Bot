"""Size resolver — `max_size_pct × paper_capital` with PR-R paper-mode min-ticket floor."""

from __future__ import annotations

from dataclasses import dataclass

SIZE_ZERO_REASON = "size_zero"


@dataclass(frozen=True)
class SizeResolution:
    """Either a positive `size_usd` (rejection=None) or a `size_zero` rejection payload.

    `floor_applied` is True only when the PR-R paper-mode floor produced the size,
    so the caller can emit the `event=min_ticket_floor_applied` log line verbatim.
    """

    size_usd: float
    rejection: tuple[str, dict[str, float]] | None
    floor_applied: bool


def _is_floor_applicable(*, paper_mode: bool, risk_status: str, floor_usd: float) -> bool:
    return paper_mode and risk_status == "approved" and floor_usd > 0


def _size_zero_rejection(max_size_pct: float) -> tuple[str, dict[str, float]]:
    return SIZE_ZERO_REASON, {"max_size_pct": max_size_pct}


def resolve_size(
    *,
    max_size_pct: float,
    paper_capital_usd: float,
    paper_mode: bool,
    risk_status: str,
    floor_usd: float,
) -> SizeResolution:
    """Compute `size_usd` from `max_size_pct × paper_capital_usd`, applying PR-R floor.

    Returns a `SizeResolution`: either a sized order or a `size_zero` rejection.
    """
    size = max_size_pct * paper_capital_usd
    if size > 0:
        return SizeResolution(size_usd=size, rejection=None, floor_applied=False)

    if _is_floor_applicable(
        paper_mode=paper_mode, risk_status=risk_status, floor_usd=floor_usd
    ):
        return SizeResolution(size_usd=floor_usd, rejection=None, floor_applied=True)

    return SizeResolution(
        size_usd=0.0,
        rejection=_size_zero_rejection(max_size_pct),
        floor_applied=False,
    )
