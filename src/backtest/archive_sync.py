"""Normalize the official ``hyperliquid-archive`` into the on-disk replay layout.

Pure transforms for ``scripts/sync_hl_archive.py`` (Track-A Phase A0, ADR-007):
turn the requester-pays archive's hourly ``l2Book`` JSONL records and daily
``asset_ctxs`` CSV rows into the exact lines ``backtest.replay.ReplayRunner``
already reads — ``L2Book`` / ``OI`` ``model_dump(mode="json")`` dicts, written
under ``{l2book,oi}/{COIN}/{YYYY-MM-DD}.jsonl.gz`` byte-compatibly with the live
``RawWriter``.

IO (S3 GET, ``lz4 -d``) is the script's job and is injected here as a
``fetch_text`` callable returning already-decompressed text — so the record-shape
and gap-tolerance contracts are unit-testable without AWS. L2 records map through
the live ``normalize_message`` (single source of truth for the WS→``L2Book``
shape, since the archive ``raw`` field is the verbatim WS envelope) — no
train-serve skew on the book the entry gate reads.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import logging
from collections.abc import Callable, Iterable
from datetime import date, datetime, timezone
from pathlib import Path

from domain.events import L2Book, OI
from venues.hyperliquid.normalize import normalize_message

log = logging.getLogger(__name__)

# fetch_text(key) -> decompressed UTF-8 text, or None if the object is absent.
TextFetcher = Callable[[str], "str | None"]

_HOURS = range(24)

# AWS S3 data-transfer-out: first 100 GB/month free, then ~$0.09/GB.
FREE_EGRESS_GB = 100.0
EGRESS_USD_PER_GB = 0.09


# ---------------------------------------------------------------------------
# Object keys
# ---------------------------------------------------------------------------

def l2_object_key(dt: date, hour: int, coin: str) -> str:
    """``market_data/{YYYYMMDD}/{H}/l2Book/{COIN}.lz4`` — one coin-hour of depth."""
    return f"market_data/{dt:%Y%m%d}/{hour}/l2Book/{coin}.lz4"


def asset_ctxs_key(dt: date) -> str:
    """``asset_ctxs/{YYYYMMDD}.csv.lz4`` — one all-coin per-minute context day."""
    return f"asset_ctxs/{dt:%Y%m%d}.csv.lz4"


# ---------------------------------------------------------------------------
# Record-shape transforms (pure)
# ---------------------------------------------------------------------------

def parse_iso_ms(value: str) -> int:
    """ISO-8601 (``...Z`` / offset / naive=UTC) → epoch milliseconds."""
    dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def l2book_record_to_dict(record: dict) -> dict | None:
    """One archive ``l2Book`` record → an ``L2Book`` on-disk line dict.

    The archive ``raw`` field is the verbatim WS message, so the live
    ``normalize_message`` produces the canonical event (``{px,sz,n}`` → ``[px,sz]``).
    Returns ``None`` for any record that does not normalize to an ``L2Book``.
    """
    event = normalize_message(record.get("raw", {}))
    if not isinstance(event, L2Book):
        return None
    return event.model_dump(mode="json")


def asset_ctx_row_to_oi_dict(row: dict) -> dict:
    """One ``asset_ctxs`` CSV row → the ``OI`` on-disk line ``_on_oi`` consumes."""
    event = OI(
        exchange_ts=parse_iso_ms(row["time"]),
        market=row["coin"],
        open_interest=float(row["open_interest"]),
        funding_rate=_opt_float(row.get("funding")),
        mark_px=_opt_float(row.get("mark_px")),
        oracle_px=_opt_float(row.get("oracle_px")),
    )
    return event.model_dump(mode="json")


def _opt_float(value: str | None) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Text → ordered line dicts
# ---------------------------------------------------------------------------

def l2book_text_to_dicts(text: str) -> list[dict]:
    """Decompressed hourly ``l2Book`` JSONL → ``L2Book`` line dicts (malformed skipped)."""
    dicts: list[dict] = []
    for line in text.splitlines():
        record = _load_json_object(line)
        if record is None:
            continue
        out = l2book_record_to_dict(record)
        if out is not None:
            dicts.append(out)
    return dicts


def asset_ctxs_text_to_oi_dicts(text: str, coin: str) -> list[dict]:
    """Decompressed daily ``asset_ctxs`` CSV → that coin's ``OI`` line dicts (in file order)."""
    reader = csv.DictReader(io.StringIO(text))
    return [asset_ctx_row_to_oi_dict(row) for row in reader if row.get("coin") == coin]


def _load_json_object(line: str) -> dict | None:
    line = line.strip()
    if not line:
        return None
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return None
    return record if isinstance(record, dict) else None


# ---------------------------------------------------------------------------
# Per-day builders (gap-tolerant; sorted ascending by exchange_ts)
# ---------------------------------------------------------------------------

def build_l2_day(dt: date, coin: str, fetch_text: TextFetcher) -> list[dict]:
    """Merge a coin's 24 hourly ``l2Book`` objects for ``dt`` into ordered lines.

    Each missing hour is logged and skipped — the official archive may have gaps.
    """
    dicts: list[dict] = []
    for hour in _HOURS:
        text = fetch_text(l2_object_key(dt, hour, coin))
        if text is None:
            log.warning("archive: missing l2Book %s %s h%d — skipping", coin, dt, hour)
            continue
        dicts.extend(l2book_text_to_dicts(text))
    dicts.sort(key=lambda d: d["exchange_ts"])
    return dicts


def build_oi_day(dt: date, coin: str, fetch_text: TextFetcher) -> list[dict]:
    """A coin's ``OI`` lines for ``dt`` from the one daily ``asset_ctxs`` object."""
    text = fetch_text(asset_ctxs_key(dt))
    if text is None:
        log.warning("archive: missing asset_ctxs %s — skipping", dt)
        return []
    dicts = asset_ctxs_text_to_oi_dicts(text, coin)
    dicts.sort(key=lambda d: d["exchange_ts"])
    return dicts


# ---------------------------------------------------------------------------
# On-disk write + cost estimate
# ---------------------------------------------------------------------------

def write_jsonl_gz(path: Path, dicts: Iterable[dict]) -> int:
    """Write line dicts to ``path`` as compact gzipped JSONL (RawWriter format)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        for record in dicts:
            handle.write(json.dumps(record, separators=(",", ":")) + "\n")
            count += 1
    return count


def egress_estimate(total_bytes: int) -> tuple[float, float]:
    """``(GB, est USD)`` for a one-shot pull under AWS's 100 GB/month free tier."""
    gb = total_bytes / 1e9
    billable_gb = max(0.0, gb - FREE_EGRESS_GB)
    return gb, billable_gb * EGRESS_USD_PER_GB
