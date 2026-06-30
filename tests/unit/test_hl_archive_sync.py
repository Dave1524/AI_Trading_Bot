"""Track-A Phase A0 — the official hyperliquid-archive backfill normalizer.

Covers the brief's test plan for ``scripts/sync_hl_archive.py`` /
``backtest.archive_sync``:
  - record-shape transform: one archive ``l2Book`` record → the exact ``L2Book``
    on-disk line (``{px,sz,n}`` → ``[px,sz]``), byte-compatible with RawWriter;
  - ``asset_ctxs`` CSV row → the ``OI`` on-disk line the engine's ``_on_oi``
    consumes (funding / mark / oracle / open_interest, real per-minute ts);
  - gap-skip tolerance: a missing hour/day or malformed line is WARN-skipped,
    never fatal;
  - round-trip: written ``l2book``/``oi`` days replay back through
    ``ReplayRunner`` as ``L2Book`` / ``OI`` events (the format the harness reads);
  - research isolation: the downloader imports nothing from the live engine
    (``agents`` / ``executor`` / ``scripts.run_hl``) nor the Polymarket
    ``contracts`` track (mirrors ``test_hl_research_isolation``).

Named ``test_hl_*`` so the ``make test-hl`` ``-k "test_hl"`` gate collects it.
No network: AWS / lz4 are the IO boundary, injected as a fake ``fetch_text``.
"""

from __future__ import annotations

import ast
import csv
import io
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from backtest.archive_sync import (
    asset_ctx_row_to_oi_dict,
    asset_ctxs_key,
    asset_ctxs_text_to_oi_dicts,
    build_l2_day,
    build_oi_day,
    egress_estimate,
    l2_object_key,
    l2book_record_to_dict,
    l2book_text_to_dicts,
    parse_iso_ms,
    write_jsonl_gz,
)
from backtest.replay import ReplayRunner
from domain.events import L2Book, OI

_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Real-shaped fixtures (captured from a live probe, 2026-05-15 BTC).
# ---------------------------------------------------------------------------

def _l2_record(ts_ms: int = 1778803209396, coin: str = "BTC") -> dict:
    """One archive ``l2Book`` JSONL record — ``raw`` is the verbatim WS envelope."""
    return {
        "time": "2026-05-15T00:00:10.048388896",
        "ver_num": 1,
        "raw": {
            "channel": "l2Book",
            "data": {
                "coin": coin,
                "time": ts_ms,
                "levels": [
                    [{"px": "81049.0", "sz": "17.51999", "n": 51},
                     {"px": "81048.0", "sz": "1.39991", "n": 6}],
                    [{"px": "81050.0", "sz": "2.0", "n": 3},
                     {"px": "81051.0", "sz": "1.5", "n": 4}],
                ],
            },
        },
    }


_CTX_HEADER = [
    "time", "coin", "funding", "open_interest", "prev_day_px", "day_ntl_vlm",
    "premium", "oracle_px", "mark_px", "mid_px", "impact_bid_px", "impact_ask_px",
]


def _ctx_row(coin: str = "BTC", t: str = "2026-05-15T00:00:00Z",
             funding: str = "-0.0000084089", oi: str = "27658.285",
             oracle: str = "81090", mark: str = "81044") -> dict:
    return {
        "time": t, "coin": coin, "funding": funding, "open_interest": oi,
        "prev_day_px": "79283", "day_ntl_vlm": "2933354126.397851",
        "premium": "-0.0005672709", "oracle_px": oracle, "mark_px": mark,
        "mid_px": "81043.5", "impact_bid_px": "81043", "impact_ask_px": "81044",
    }


def _ctx_csv_text(rows: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=_CTX_HEADER)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def _l2_jsonl_text(records: list[dict]) -> str:
    return "\n".join(json.dumps(r) for r in records) + "\n"


# ---------------------------------------------------------------------------
# 1. l2Book record-shape transform
# ---------------------------------------------------------------------------

class TestL2RecordTransform:
    def test_hl_l2book_record_maps_to_expected_line(self):
        out = l2book_record_to_dict(_l2_record())
        assert out == {
            "exchange_ts": 1778803209396,
            "market": "BTC",
            "bids": [[81049.0, 17.51999], [81048.0, 1.39991]],
            "asks": [[81050.0, 2.0], [81051.0, 1.5]],
        }

    def test_hl_l2book_levels_drop_n_and_floatify(self):
        out = l2book_record_to_dict(_l2_record())
        for level in out["bids"] + out["asks"]:
            assert len(level) == 2  # {px,sz,n} → [px, sz]; n dropped
            assert all(isinstance(v, float) for v in level)

    def test_hl_l2book_line_validates_as_domain_event(self):
        out = l2book_record_to_dict(_l2_record())
        event = L2Book.model_validate(out)
        assert event.market == "BTC"
        assert event.exchange_ts == 1778803209396

    def test_hl_l2book_non_book_record_returns_none(self):
        rec = {"raw": {"channel": "trades", "data": []}}
        assert l2book_record_to_dict(rec) is None

    def test_hl_l2book_text_skips_malformed_lines(self):
        text = _l2_jsonl_text([_l2_record(1000)]) + "{not json}\n\n" \
            + _l2_jsonl_text([_l2_record(2000)])
        dicts = l2book_text_to_dicts(text)
        assert [d["exchange_ts"] for d in dicts] == [1000, 2000]


# ---------------------------------------------------------------------------
# 2. asset_ctxs CSV → OI mapping
# ---------------------------------------------------------------------------

class TestAssetCtxsTransform:
    def test_hl_asset_ctx_row_maps_to_oi_line(self):
        out = asset_ctx_row_to_oi_dict(_ctx_row())
        expected_ts = int(datetime(2026, 5, 15, tzinfo=timezone.utc).timestamp() * 1000)
        assert out == {
            "exchange_ts": expected_ts,
            "market": "BTC",
            "open_interest": 27658.285,
            "funding_rate": pytest.approx(-8.4089e-06),
            "mark_px": 81044.0,
            "oracle_px": 81090.0,
        }

    def test_hl_asset_ctx_line_validates_as_domain_event(self):
        event = OI.model_validate(asset_ctx_row_to_oi_dict(_ctx_row()))
        assert event.market == "BTC"
        assert event.funding_rate == pytest.approx(-8.4089e-06)

    def test_hl_asset_ctx_blank_optional_becomes_none(self):
        out = asset_ctx_row_to_oi_dict(_ctx_row(funding="", mark=""))
        assert out["funding_rate"] is None
        assert out["mark_px"] is None
        assert out["open_interest"] == 27658.285  # required field still parsed

    def test_hl_asset_ctxs_text_filters_to_requested_coin(self):
        text = _ctx_csv_text([
            _ctx_row(coin="BTC", t="2026-05-15T00:00:00Z"),
            _ctx_row(coin="ETH", t="2026-05-15T00:00:00Z"),
            _ctx_row(coin="SOL", t="2026-05-15T00:00:00Z"),
            _ctx_row(coin="BTC", t="2026-05-15T00:01:00Z"),
        ])
        dicts = asset_ctxs_text_to_oi_dicts(text, "BTC")
        assert len(dicts) == 2
        assert {d["market"] for d in dicts} == {"BTC"}
        assert [d["exchange_ts"] for d in dicts] == sorted(d["exchange_ts"] for d in dicts)


class TestIsoMsParsing:
    @pytest.mark.parametrize("value,expected", [
        ("2026-05-15T00:00:00Z", datetime(2026, 5, 15, tzinfo=timezone.utc)),
        ("2026-05-15T00:00:00+00:00", datetime(2026, 5, 15, tzinfo=timezone.utc)),
        ("2026-05-15T00:00:00", datetime(2026, 5, 15, tzinfo=timezone.utc)),  # naive=UTC
    ])
    def test_hl_parse_iso_ms(self, value, expected):
        assert parse_iso_ms(value) == int(expected.timestamp() * 1000)


# ---------------------------------------------------------------------------
# 3. Gap-skip tolerance (missing hours / days, never fatal)
# ---------------------------------------------------------------------------

class TestGapTolerance:
    def test_hl_build_l2_day_skips_missing_hours_and_merges_sorted(self, caplog):
        present = {0: [_l2_record(5000)], 2: [_l2_record(1000), _l2_record(9000)]}

        def fetch(key: str):
            for hour, recs in present.items():
                if key == l2_object_key(date(2026, 5, 15), hour, "BTC"):
                    return _l2_jsonl_text(recs)
            return None  # all other hours absent

        with caplog.at_level("WARNING"):
            dicts = build_l2_day(date(2026, 5, 15), "BTC", fetch)
        assert [d["exchange_ts"] for d in dicts] == [1000, 5000, 9000]
        assert any("missing" in r.getMessage() for r in caplog.records)

    def test_hl_build_oi_day_missing_object_returns_empty(self, caplog):
        with caplog.at_level("WARNING"):
            dicts = build_oi_day(date(2026, 5, 15), "BTC", lambda key: None)
        assert dicts == []
        assert any("missing" in r.getMessage() for r in caplog.records)

    def test_hl_build_oi_day_maps_and_sorts(self):
        text = _ctx_csv_text([
            _ctx_row(coin="BTC", t="2026-05-15T00:02:00Z"),
            _ctx_row(coin="ETH", t="2026-05-15T00:00:00Z"),
            _ctx_row(coin="BTC", t="2026-05-15T00:00:00Z"),
        ])
        dicts = build_oi_day(date(2026, 5, 15), "BTC", lambda key: text)
        assert len(dicts) == 2
        assert [d["exchange_ts"] for d in dicts] == sorted(d["exchange_ts"] for d in dicts)


# ---------------------------------------------------------------------------
# 4. Round-trip: written days replay back through ReplayRunner
# ---------------------------------------------------------------------------

class TestReplayRoundTrip:
    def test_hl_written_l2book_day_replays_as_l2book_events(self, tmp_path):
        dicts = build_l2_day(
            date(2026, 5, 15), "BTC",
            lambda key: _l2_jsonl_text([_l2_record(1000), _l2_record(2000)])
            if key == l2_object_key(date(2026, 5, 15), 0, "BTC") else None,
        )
        write_jsonl_gz(tmp_path / "l2book" / "BTC" / "2026-05-15.jsonl.gz", dicts)

        events: list = []
        ReplayRunner(str(tmp_path)).replay(
            ["BTC"], (date(2026, 5, 15), date(2026, 5, 15)), events.append
        )
        assert events, "expected replayed events"
        assert all(isinstance(e, L2Book) for e in events)
        assert events[0].bids == [[81049.0, 17.51999], [81048.0, 1.39991]]

    def test_hl_written_oi_day_replays_as_oi_events(self, tmp_path):
        dicts = build_oi_day(
            date(2026, 5, 15), "BTC",
            lambda key: _ctx_csv_text([_ctx_row(coin="BTC")]),
        )
        write_jsonl_gz(tmp_path / "oi" / "BTC" / "2026-05-15.jsonl.gz", dicts)

        events: list = []
        ReplayRunner(str(tmp_path)).replay(
            ["BTC"], (date(2026, 5, 15), date(2026, 5, 15)), events.append
        )
        assert [type(e) for e in events] == [OI]
        assert events[0].funding_rate == pytest.approx(-8.4089e-06)
        assert events[0].open_interest == 27658.285


# ---------------------------------------------------------------------------
# 5. Object-key construction + egress estimate
# ---------------------------------------------------------------------------

class TestKeysAndCost:
    def test_hl_l2_object_key_format(self):
        assert l2_object_key(date(2026, 5, 15), 0, "BTC") == \
            "market_data/20260515/0/l2Book/BTC.lz4"

    def test_hl_asset_ctxs_key_format(self):
        assert asset_ctxs_key(date(2026, 5, 15)) == "asset_ctxs/20260515.csv.lz4"

    @pytest.mark.parametrize("gb,expected_usd", [
        (50.0, 0.0),     # within the 100 GB/mo free tier
        (100.0, 0.0),    # exactly the free tier
        (150.0, 4.5),    # 50 billable GB × $0.09
    ])
    def test_hl_egress_estimate(self, gb, expected_usd):
        out_gb, usd = egress_estimate(int(gb * 1e9))
        assert out_gb == pytest.approx(gb)
        assert usd == pytest.approx(expected_usd)


# ---------------------------------------------------------------------------
# 6. Research isolation — downloader never reaches the live engine / contracts
# ---------------------------------------------------------------------------

class TestResearchIsolation:
    _FORBIDDEN_TOP = {"agents", "executor", "contracts", "research"}

    def _imports(self, rel: str):
        path = _ROOT / rel
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    yield alias.name
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                yield node.module

    @pytest.mark.parametrize("rel", [
        "src/backtest/archive_sync.py",
        "scripts/sync_hl_archive.py",
    ])
    def test_hl_downloader_imports_no_live_engine(self, rel):
        offenders = [
            mod for mod in self._imports(rel)
            if mod.split(".")[0] in self._FORBIDDEN_TOP or mod.startswith("scripts.run_hl")
        ]
        assert not offenders, f"{rel} must not import the live engine/contracts: {offenders}"
