"""P7 golden traces: the committed reference run, compared byte-for-byte.

The failure this exists to catch is a SILENT one — a refactor of the exit
resolver, the fee accounting, or the ladder that keeps every behavioural test
green while quietly re-pricing history. Named assertions cannot catch that class,
because the thing that changed is the number nobody thought to assert.

Regenerating is a deliberate act::

    PYTHONPATH=src .venv/bin/python -m tests.unit.test_backtest_golden_traces

Do that ONLY when you intend the fill model to change, and review the resulting
diff line by line — it is a restatement of previously reported results.

The regeneration escape hatch is also why :meth:`test_no_gapped_trace_fills_at_or
_better_than_its_stop` exists: it asserts a SEMANTIC invariant over whatever the
golden file currently says, so a careless regeneration cannot launder an
optimistic fill into the reference data.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.unit.backtest_golden_traces import SCENARIOS, build_traces

GOLDEN_PATH = Path(__file__).with_name("golden") / "backtest_exit_traces.json"

_REGENERATE_HINT = (
    "Golden exit traces changed. If this is intentional, review the diff as a "
    "restatement of past results, then regenerate:\n"
    "  PYTHONPATH=src .venv/bin/python -m tests.unit.test_backtest_golden_traces"
)


def _serialize(traces: list[dict]) -> str:
    return json.dumps(traces, indent=2, sort_keys=True) + "\n"


def test_golden_traces_match_byte_for_byte() -> None:
    assert GOLDEN_PATH.exists(), f"missing golden file: {GOLDEN_PATH}"

    assert _serialize(build_traces()) == GOLDEN_PATH.read_text(encoding="utf-8"), _REGENERATE_HINT


def test_golden_file_covers_every_scenario_in_the_catalogue() -> None:
    """A scenario added to the catalogue but absent from the golden file would
    otherwise silently go unpinned."""
    committed = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))

    assert [row["scenario"] for row in committed] == [s.name for s in SCENARIOS]


def test_the_golden_run_is_reproducible_within_a_process() -> None:
    """No hidden ambient state (clock, uuid, git, cwd) leaks into a trace."""
    assert build_traces() == build_traces()


class TestGoldenDataObeysTheConservativePolicy:
    """Semantic invariants asserted over the COMMITTED data, so regenerating the
    file cannot quietly install an optimistic fill."""

    @pytest.fixture
    def committed(self) -> list[dict]:
        return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))

    def test_every_gapped_trace_fills_strictly_worse_than_its_active_stop(
        self, committed: list[dict]
    ) -> None:
        """Compares the CLOSING leg against the stop ACTIVE at exit.

        Not ``exit_px_blended`` vs ``initial_stop_px``: on a ladder the former is
        a VWAP across profitable rungs and the latter is not the level that was
        breached, so that pairing is meaningless (it produced a false failure the
        first time this was written).
        """
        gapped = [row for row in committed if row["assumption_flags"]["adverse_stop_gaps"] > 0]
        assert gapped, "the golden catalogue must exercise adverse stop gaps at all"

        for row in gapped:
            stop, fill = row["stop_px_at_exit"], row["final_leg_fill_px"]
            if row["side"] == "LONG":
                assert fill < stop, f"{row['scenario']}: long gap filled at/above its stop"
            else:
                assert fill > stop, f"{row['scenario']}: short gap filled at/below its stop"

    def test_no_ungapped_stop_trace_fills_away_from_its_stop(
        self, committed: list[dict]
    ) -> None:
        """The complement: a stop exit NOT flagged as gapped must fill exactly AT
        the active stop. Without this, dropping the gap detection entirely would
        leave the test above vacuous (no rows would be flagged, so nothing
        checked) — the exact shape of survivable mutation this pass is meant to
        catch."""
        stop_reasons = {"stop_hit", "ratchet_stop", "breakeven_stop", "runner_trail_stop"}
        ungapped = [
            row
            for row in committed
            if row["exit_reason"] in stop_reasons
            and row["assumption_flags"]["adverse_stop_gaps"] == 0
        ]
        assert ungapped, "the golden catalogue must exercise ungapped stops too"

        for row in ungapped:
            assert row["final_leg_fill_px"] == row["stop_px_at_exit"], row["scenario"]

    def test_every_gapped_single_exit_trace_loses_more_than_one_r(
        self, committed: list[dict]
    ) -> None:
        """A gapped stop with no banked tranche must be WORSE than -1R net.

        -1R is the no-gap, no-cost floor; a gap plus fees can only take it
        further. If any such trace ever reads better than -1R, the fill model has
        drifted back toward optimism.
        """
        for row in committed:
            is_gapped_single = (
                row["assumption_flags"]["adverse_stop_gaps"] > 0 and row["n_exits"] == 1
            )
            if is_gapped_single:
                assert row["net_realized_R"] < -1.0, row["scenario"]

    def test_no_trace_reports_an_impossible_exit_count(self, committed: list[dict]) -> None:
        for row in committed:
            assert row["n_exits"] >= 1, row["scenario"]

    def test_costs_always_make_net_worse_than_gross(self, committed: list[dict]) -> None:
        """Net R must sit below gross R in every trace — the fee/slippage legs are
        never zero here, so an equal pair would mean a cost leg stopped being
        charged."""
        for row in committed:
            assert row["net_realized_R"] < row["realized_R_gross"], row["scenario"]


def _regenerate() -> None:
    GOLDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN_PATH.write_text(_serialize(build_traces()), encoding="utf-8")
    print(f"wrote {GOLDEN_PATH}")


if __name__ == "__main__":
    _regenerate()
