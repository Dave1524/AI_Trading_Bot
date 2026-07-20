"""P5 config parity — live and research must resolve ONE config (HL PR-25 slice 3).

CLAUDE.md names this the train-serve-skew boundary: "any divergence is a failure,
not a tolerance to widen."  ``run_manifest.config_hash``'s docstring points here
explicitly: it pins only the dict the backtester resolves, NOT the live/backtest
divergences in ``defaults.yaml`` that the backtester never reads.

**What these tests do and do not pin.**  Once live and research share one owner,
comparing their *values* is largely tautological: moving the shared constant moves
both sides and nothing reddens.  That is the intended end state — the duplication is
gone — but it means most of the real coverage has to come from elsewhere:

- ``TestSizingParity`` / ``TestRegimeParity`` / ``TestStopFloorParity`` run one input
  through a real pure function under each side's *independently assembled* config.
  They pin the assembly, not the values, and only over the handful of keys their
  fixtures happen to exercise.
- ``TestLiveSourcesAgree`` is the one genuinely independent value comparison:
  ``defaults.yaml`` against the code fallback for the same live knob.
- ``TestDispositionCompleteness`` covers the open-ended half — a NEW material live
  key, or a key silently dropped from the research config, which no fixture-driven
  test can reach.

Two findings from mutation-testing this suite, both worth keeping in mind before
trusting anything here:

1. The first ``TestDispositionCompleteness`` derived its catalogue from
   ``material_runtime_keys()``, making the check ``material - f(material)`` — empty
   for every possible input.  A mutation adding a live key passed it while the
   docstring claimed it was what made new keys fail.  The catalogue is now a
   hand-maintained literal in ``config_adapter``.
2. A mutation deleting a key from the resolved research config survived the entire
   suite, because absence is invisible to a behavioural test: every consumer is a
   ``config.get(key, default)`` that quietly substitutes its own default.
   ``test_every_same_as_live_key_reaches_research_with_live_value`` exists for that.

Deliberately ambient-free (trap 2): no ``load_config()``, no cwd/clock/git read.
Every test builds ``GlobalConfig()`` in-process.  ``TestLiveSourcesAgree`` reads
``defaults.yaml`` by a path derived from ``__file__`` and parses it directly rather
than through the loader, which would apply env overrides.
"""

from __future__ import annotations

import pathlib

import pytest

from research import promotion_gate
from backtest.config_adapter import (
    OHLC_OVERLAYS,
    RESEARCH_OVERLAYS,
    RESEARCH_OVERLAYS_CONFIG_KEY,
    UnknownOverlayError,
    build_research_config,
    research_frame_keys,
    research_key_dispositions,
)
from backtest.pipeline_backtester import default_archive_config, default_backtest_config
from backtest.run_manifest import config_hash
from config.hl_runtime_defaults import (
    DEFAULT_HL_MAX_LEVERAGE,
    DEFAULT_HL_RISK_PER_TRADE_PCT,
    build_hl_runtime_defaults,
    material_runtime_keys,
)
from config.schema import GlobalConfig
from domain.types import Side
from exits.stop_engine import compute_stop_plan
from risk.hl_sizing import compute_size_from_stop
from strategy.base import Signal
from strategy.regime_classifier import RegimeClassifier

CAPITAL_USD = 10_000.0
ENTRY_PX = 50_000.0
STOP_DISTANCE = 500.0

# Every research path a run can actually take. The no-overlay config proves the
# builder plumbing; the two shipped presets prove what real runs resolve — a preset
# that re-introduced a hardcoded value would pass the first and fail the others.
RESEARCH_PATHS = {
    "no_overlay": lambda interval: build_research_config(
        _global_config(), bar_interval=interval
    ).values,
    "ohlc_preset": lambda interval: default_backtest_config(bar_interval=interval),
    "archive_preset": lambda interval: default_archive_config(bar_interval=interval),
}


def _global_config() -> GlobalConfig:
    """A GlobalConfig with no YAML and no env — the documented HL fallbacks govern.

    ``HyperliquidConfig.exits`` defaults to ``{}`` (schema.py), so every
    ``*_config()`` accessor hands back an empty sub-dict and the in-calculator /
    HL-isolated fallbacks decide.  That is the live behaviour when defaults.yaml
    omits a key, and it keeps this suite off the filesystem.
    """
    return GlobalConfig()


def _live_config() -> dict:
    return build_hl_runtime_defaults(_global_config())


def _research_config(**kwargs) -> dict:
    return build_research_config(_global_config(), **kwargs).values


def _signal() -> Signal:
    return Signal(
        symbol="BTC",
        side=Side.LONG,
        size=1.0,
        confidence=0.7,
        setup_id="hl_range_reversion",
        price=ENTRY_PX,
    )


@pytest.mark.parametrize("path", sorted(RESEARCH_PATHS))
class TestSizingParity:
    """Stop-derived sizing must resolve identically on every path.

    Red before slice 3: live risks ``risk_per_trade_pct`` 0.01 (defaults.yaml
    hyperliquid.exits.sizing, and the HLRiskAgent fallback when that block is
    absent) while ``default_backtest_config`` hardcoded 0.005 — the harness sized
    every research trade at HALF live's risk.  Net R is invariant (R normalises by
    stop distance) which is exactly why this went unseen; ``net_pnl_usd`` and the
    promotion gate's Monte-Carlo ruin input are not.
    """

    def test_same_signal_sizes_identically_live_and_research(self, path: str):
        live_size = compute_size_from_stop(
            _signal(), CAPITAL_USD, STOP_DISTANCE, _live_config()
        )
        research_size = compute_size_from_stop(
            _signal(), CAPITAL_USD, STOP_DISTANCE, RESEARCH_PATHS[path]("1d")
        )

        assert live_size > 0, "fixture must reach a real sizing path, not the 0.0 guard"
        assert research_size == pytest.approx(live_size)

    def test_leverage_cap_binds_at_the_same_stop_distance(self, path: str):
        """A tight stop must hit the notional cap on every path at the same point.

        Sizing has two regimes (fixed-fractional vs leverage-capped); parity on the
        risk fraction alone would leave ``max_leverage`` free to drift.
        """
        tight_stop = 1.0  # far inside the cap: raw_size is enormous, so the cap binds
        live_size = compute_size_from_stop(
            _signal(), CAPITAL_USD, tight_stop, _live_config()
        )
        research_size = compute_size_from_stop(
            _signal(), CAPITAL_USD, tight_stop, RESEARCH_PATHS[path]("1d")
        )

        risk_bound_size = (CAPITAL_USD * 0.01) / tight_stop
        assert live_size < risk_bound_size, "fixture must be cap-bound, not risk-bound"
        assert research_size == pytest.approx(live_size)


class TestRegimeParity:
    """Regime must be classified off the same clock on both paths.

    Red before slice 3: ``RegimeClassifier`` defaults to ``adx_1m``/``atr_1m`` and the
    backtest config supplied neither key, so the harness classified regime on the 1m
    clock while live reads ``adx_15m``/``atr_15m`` (HL-PR-06/07, the fix for the
    zero-trades regime deadlock).  Regime selects k_atr (trend 2.5 vs range 1.5), so
    the harness placed a 67%-wider stop than live on the same bar.

    The snapshot below is the point of the test: the two clocks DISAGREE (1m says
    trend, 15m says range).  A snapshot where they agree would pass under the bug
    and pin nothing.
    """

    DIVERGENT_SNAPSHOT = {
        "adx_1m": 45.0,     # 1m clock: strong trend
        "adx_15m": 12.0,    # 15m clock: range  (< adx_range_max 20)
        "atr_1m": 250.0,
        "atr_15m": 250.0,
        "oracle_px": ENTRY_PX,
        "spread_bps": 2.0,
    }

    #: Paths that make no regime-clock claim of their own. The OHLC preset is absent
    #: on purpose — it declares ``synthetic_regime_clock``, and its deviation is
    #: pinned by ``test_ohlc_clock_deviation_is_overlay_declared`` instead.
    PARITY_PATHS = ("no_overlay", "archive_preset")

    @pytest.mark.parametrize("path", PARITY_PATHS)
    def test_divergent_clocks_classify_identically_live_and_research(self, path: str):
        live = RegimeClassifier(_live_config()).classify(dict(self.DIVERGENT_SNAPSHOT))
        research = RegimeClassifier(RESEARCH_PATHS[path]("1d")).classify(
            dict(self.DIVERGENT_SNAPSHOT)
        )

        assert live is not None, "fixture must classify, not warm up"
        assert research is not None
        assert research.regime == live.regime

    def test_ohlc_clock_deviation_is_overlay_declared(self):
        """Track B reads the base clock — but only because an overlay says so.

        Pins that the deviation is exactly what ``synthetic_regime_clock`` declares,
        so it cannot widen into an undeclared one. Track B's synthetic uniform
        timestamps make ``adx_15m`` span 15 SOURCE bars rather than 15 minutes; Track
        A replays real timestamps and keeps live's key.
        """
        declared = RESEARCH_OVERLAYS["synthetic_regime_clock"].values
        ohlc = default_backtest_config()
        archive = default_archive_config()
        live = _live_config()

        assert {key: ohlc[key] for key in declared} == dict(declared)
        assert ohlc["regime_adx_key"] != live["regime_adx_key"]
        assert archive["regime_adx_key"] == live["regime_adx_key"]

    def test_fixture_actually_discriminates_the_two_clocks(self):
        """Guard the guard: if both clocks ever agree on this snapshot, the parity
        test above degrades to proving nothing and must be re-fixtured."""
        one_minute = RegimeClassifier({"regime_adx_key": "adx_1m", "regime_atr_key": "atr_1m"})
        fifteen = RegimeClassifier({"regime_adx_key": "adx_15m", "regime_atr_key": "atr_15m"})

        on_1m = one_minute.classify(dict(self.DIVERGENT_SNAPSHOT))
        on_15m = fifteen.classify(dict(self.DIVERGENT_SNAPSHOT))

        assert on_1m is not None and on_15m is not None
        assert on_1m.regime != on_15m.regime


class TestStopFloorParity:
    """The interval stop-floor table is live-owned; research must not restate a subset.

    Red before slice 3: ``DEFAULT_HL_RISK_CONFIG["stop_params_by_interval"]`` carries
    15m/1h/4h/1d floors; ``pipeline_backtester._STOP_PARAMS_BY_INTERVAL`` was a
    hand-copied 1h/1d subset, so a 15m or 4h research run silently fell back to the
    1m 10 bps floor instead of that interval's noise band.
    """

    WARMUP_SNAPSHOT = {"atr_1m": 1.0, "oracle_px": ENTRY_PX}
    # 3.0 min_stop_cost_mult x 12 bps round trip = a 36 bps floor under EVERY stop.
    # It dominates the 15m interval floor (20 bps), so a 15m behavioural comparison
    # passes whatever the interval table says — see test_15m_divergence_is_masked.
    COST_FLOOR_DISTANCE = ENTRY_PX * 0.0036

    @pytest.mark.parametrize("path", sorted(RESEARCH_PATHS))
    @pytest.mark.parametrize("interval", ["1h", "4h", "1d"])
    def test_interval_floor_binds_identically_live_and_research(
        self, interval: str, path: str
    ):
        """A deliberately tiny ATR forces a floor to bind, so the plan reports the
        floor rather than k*ATR — otherwise the floor is invisible.

        15m is excluded on purpose: its 20 bps floor sits under the 36 bps cost
        floor, so this comparison could not fail for it either way.
        """
        live = compute_stop_plan(
            ENTRY_PX,
            Side.LONG.value,
            dict(self.WARMUP_SNAPSHOT),
            {"regime": "RANGE"},
            {**_live_config(), "bar_interval": interval},
        )
        research = compute_stop_plan(
            ENTRY_PX,
            Side.LONG.value,
            dict(self.WARMUP_SNAPSHOT),
            {"regime": "RANGE"},
            RESEARCH_PATHS[path](interval),
        )

        assert live is not None and research is not None
        assert live.stop_distance > self.COST_FLOOR_DISTANCE, (
            f"{interval} interval floor no longer clears the 36 bps cost floor — this "
            f"case is now masked like 15m and proves nothing; re-fixture it."
        )
        assert research.stop_distance == pytest.approx(live.stop_distance)

    def test_interval_table_is_shared_not_restated(self):
        """Structural pin for the intervals the cost floor masks.

        15m's divergence was invisible behaviourally, so compare the table itself.
        A research copy that drops or retunes a row fails here even when no fixture
        can observe the difference today.
        """
        live_table = _live_config()["stop_params_by_interval"]

        for name, build in RESEARCH_PATHS.items():
            research_table = build("1d")["stop_params_by_interval"]
            assert research_table == live_table, (
                f"{name} restates the interval stop-floor table: "
                f"{research_table} != {live_table}"
            )

    def test_15m_divergence_is_masked_by_the_cost_floor(self):
        """Pins WHY 15m is excluded above, so the exclusion cannot quietly become wrong.

        If the cost floor is ever lowered below the 15m interval floor, this fails and
        15m must move into the behavioural parametrisation.
        """
        live = _live_config()
        fifteen_min_floor = ENTRY_PX * live["stop_params_by_interval"]["15m"]["min_atr_pct"]

        assert fifteen_min_floor < self.COST_FLOOR_DISTANCE


class TestLiveSourcesAgree:
    """The two places live states its sizing policy must not drift apart.

    Every other test here compares one resolved config to another, so moving the
    shared constant moves both sides and nothing reddens. ``defaults.yaml`` is the
    one genuinely independent statement of the same live values: the YAML block the
    running process loads, versus the code fallback used when that block is absent.
    If they disagree, live's risk depends on whether the YAML happened to load.

    Reads the file by path relative to this module, never cwd, and does not go
    through ``load_config()`` — that applies ``RISK_PER_TRADE_PCT`` env overrides,
    which would make the assertion depend on the caller's environment.
    """

    @staticmethod
    def _yaml_sizing() -> dict:
        import yaml

        defaults = (
            pathlib.Path(__file__).resolve().parents[2] / "config" / "defaults.yaml"
        )
        loaded = yaml.safe_load(defaults.read_text(encoding="utf-8"))
        return loaded["hyperliquid"]["exits"]["sizing"]

    def test_yaml_risk_fraction_matches_the_code_fallback(self):
        assert self._yaml_sizing()["risk_per_trade_pct"] == pytest.approx(
            DEFAULT_HL_RISK_PER_TRADE_PCT
        )

    def test_yaml_max_leverage_matches_the_code_fallback(self):
        assert self._yaml_sizing()["max_leverage"] == pytest.approx(
            DEFAULT_HL_MAX_LEVERAGE
        )

    def test_promotion_gate_ruin_uses_the_live_risk_fraction(self):
        """The harness that GENERATES trades and the gate that JUDGES them must
        compound at the same risk, or the ruin estimate is optimistic by that ratio."""
        assert promotion_gate.DEFAULT_RISK_PER_TRADE_PCT == pytest.approx(
            DEFAULT_HL_RISK_PER_TRADE_PCT
        )


class TestOverlayContract:
    """Overlays are the ONLY sanctioned deviation, and each must earn its place."""

    def test_unknown_overlay_is_rejected(self):
        with pytest.raises(UnknownOverlayError, match="not_a_real_overlay"):
            build_research_config(_global_config(), overlays=("not_a_real_overlay",))

    def test_every_overlay_is_named_and_carries_a_reason(self):
        for name, overlay in RESEARCH_OVERLAYS.items():
            assert overlay.name == name
            assert overlay.reason.strip(), f"overlay {name} has no reason"
            assert overlay.values, f"overlay {name} overrides nothing"

    @pytest.mark.parametrize("name", sorted(RESEARCH_OVERLAYS))
    def test_no_overlay_is_dead(self, name: str):
        """An overlay that changes nothing is a lie in the manifest.

        It records an assumption the run did not actually make. This is the check
        that caught the first draft: ``ohlc_no_orderbook`` set
        ``require_microstructure_gates=False`` on a base that was already False.

        Compares against the resolved base rather than against live, because an
        overlay may legitimately introduce a research-frame key (one live has no
        counterpart for) — that is still a real override.
        """
        without = _research_config()
        with_overlay = _research_config(overlays=(name,))

        # The provenance key always changes ([] -> [record]); it is bookkeeping about
        # the overlay, not something the overlay claims to override. Excluding it is
        # what keeps "changed nothing" meaningful — otherwise every overlay, dead or
        # not, would look like it changed something.
        changed = {
            key
            for key in with_overlay
            if key != RESEARCH_OVERLAYS_CONFIG_KEY
            and without.get(key) != with_overlay[key]
        }
        assert changed, (
            f"overlay {name!r} is dead: applying it changes nothing. Delete it, or "
            f"it records an assumption in the manifest that the run did not make."
        )
        assert changed <= set(RESEARCH_OVERLAYS[name].values), (
            f"overlay {name!r} changed keys it does not declare: "
            f"{sorted(changed - set(RESEARCH_OVERLAYS[name].values))}"
        )

    def test_overlay_reasons_reach_the_persisted_config(self):
        """P5: every override must appear in the manifest WITH its reason.

        ``PipelineBacktester`` persists the config dict whole into
        ``backtest_runs.config_json`` and hashes it into ``config_sha256``, so
        embedding the records here puts them in the manifest and in the run's
        identity. Without this a reader could see that a run deviated but never why
        it was allowed to — the reason would live only in source, at whatever
        revision someone happened to read later.
        """
        resolved = default_backtest_config()[RESEARCH_OVERLAYS_CONFIG_KEY]

        assert [entry["name"] for entry in resolved] == list(OHLC_OVERLAYS)
        assert all(entry["reason"].strip() for entry in resolved)
        assert all(entry["values"] for entry in resolved)

    def test_two_presets_do_not_share_a_config_hash(self):
        """Track A and Track B must be distinguishable by run identity alone."""
        assert config_hash(default_backtest_config()) != config_hash(
            default_archive_config()
        )

    def test_applied_overlays_are_recorded_for_the_manifest(self):
        resolved = build_research_config(
            _global_config(), overlays=("ohlc_no_orderbook", "optional_vetoes_off")
        )

        entries = resolved.manifest_overlays()
        assert [entry["name"] for entry in entries] == [
            "ohlc_no_orderbook",
            "optional_vetoes_off",
        ]
        assert all(entry["reason"].strip() for entry in entries)
        assert all(entry["values"] for entry in entries)

    def test_archive_needs_no_microstructure_overlay(self):
        """Track A replays a recorded L2 book, so its gate matches live unaided.

        The gap between the two presets is exactly the OHLC source's missing book —
        if the archive ever needed its own overlay to reach the live setting, the
        base would have stopped resolving live's value.
        """
        live_gate = default_archive_config()["require_microstructure_gates"]
        ohlc_gate = default_backtest_config()["require_microstructure_gates"]

        assert live_gate is True
        assert ohlc_gate is False
        assert _research_config()["require_microstructure_gates"] is True


class TestDispositionCompleteness:
    """The open-ended half: a new material live key must not silently reach research.

    No value comparison can catch this — the key does not exist on the research side
    to compare against.  Deriving the universe from the live builder (not a
    hand-listed subset) is what makes a newly added live key fail here by default.
    """

    @pytest.mark.parametrize("path", sorted(RESEARCH_PATHS))
    def test_every_same_as_live_key_reaches_research_with_live_value(self, path: str):
        """A key ruled SAME_AS_LIVE must actually be PRESENT, holding live's value.

        Absence is not neutral: every consumer here is a ``config.get(key, default)``
        call, so a dropped key silently resolves to that function's own default
        instead of live's value — divergence that looks like agreement. Dropping
        ``management_profiles`` alone costs every strategy its tp_split ladder, and
        the run replays as single-target trades with no error anywhere.

        Added after a mutation that deleted a key from the resolved config survived
        the whole suite: the behavioural tests only cover the handful of keys their
        fixtures happen to exercise.
        """
        live = _live_config()
        resolved = RESEARCH_PATHS[path]("1d")
        same_as_live = [
            key
            for key, disposition in research_key_dispositions().items()
            if disposition == "SAME_AS_LIVE"
        ]

        assert same_as_live, "no SAME_AS_LIVE keys; this test would be vacuous"
        missing = [key for key in same_as_live if key not in resolved]
        assert not missing, f"{path} dropped material live keys: {sorted(missing)}"

        differing = {
            key: (live[key], resolved[key])
            for key in same_as_live
            if resolved[key] != live[key]
        }
        assert not differing, f"{path} diverges from live on: {differing}"

    def test_every_material_live_key_has_a_backtest_disposition(self):
        dispositioned = set(research_key_dispositions())
        undispositioned = set(material_runtime_keys()) - dispositioned

        assert not undispositioned, (
            f"material live config keys with no backtest disposition: "
            f"{sorted(undispositioned)}. Rule on each: leave it SAME_AS_LIVE, override "
            f"it through a named overlay with a reason, or — if a replay cannot honour "
            f"it — add it to _PROCESS_ONLY_KEYS with a comment saying why."
        )

    def test_catalogue_has_no_stale_entries(self):
        """A disposition for a key live no longer defines is dead documentation."""
        live_keys = set(_live_config())
        stale = set(research_key_dispositions()) - live_keys

        assert not stale, f"dispositions for keys live no longer defines: {sorted(stale)}"

    def test_every_resolved_research_key_is_live_or_declared_sim_frame(self):
        """Nothing may reach a run's config hash unaccounted for.

        A key that is neither a material live key nor a declared research-frame key
        is an undocumented assumption — exactly the shape of the divergences slice 3
        exists to close.
        """
        accounted = set(material_runtime_keys()) | research_frame_keys()

        for name, build in RESEARCH_PATHS.items():
            unaccounted = set(build("1d")) - accounted
            assert not unaccounted, (
                f"{name} resolves keys that are neither live nor declared sim-frame: "
                f"{sorted(unaccounted)}"
            )

    def test_a_new_material_live_key_fails_closed(self):
        """Proves the completeness check bites rather than passing vacuously.

        The first draft of this suite derived the disposition catalogue from
        ``material_runtime_keys()``, which made the check ``material - f(material)``
        — empty for every input. A mutation adding a live key passed it. The
        catalogue is now a hand-maintained literal, so simulating a new live key
        genuinely leaves it undispositioned.
        """
        assert material_runtime_keys(), "universe is empty; the checks above are vacuous"

        live_after_tuning = set(material_runtime_keys()) | {"newly_added_live_knob"}
        undispositioned = live_after_tuning - set(research_key_dispositions())

        assert undispositioned == {"newly_added_live_knob"}

    def test_dispositions_name_a_real_overlay_or_same_as_live(self):
        known = set(RESEARCH_OVERLAYS) | {"SAME_AS_LIVE"}

        for key, disposition in research_key_dispositions().items():
            assert disposition in known, (
                f"key {key!r} has disposition {disposition!r}, which is neither "
                f"SAME_AS_LIVE nor a registered overlay"
            )

    def test_disposition_catalogue_agrees_with_the_overlay_registry(self):
        """Cross-check two independently maintained sources.

        The catalogue is hand-written; the overlays declare their own keys. A key
        the catalogue attributes to an overlay that does not override it — or a key
        an overlay overrides while the catalogue still calls it SAME_AS_LIVE — means
        one of the two was edited alone.
        """
        claimed = {
            key: name
            for key, name in research_key_dispositions().items()
            if name != "SAME_AS_LIVE"
        }
        actual = {
            key: overlay.name
            for overlay in RESEARCH_OVERLAYS.values()
            for key in overlay.values
            if key in research_key_dispositions()
        }

        assert claimed == actual
