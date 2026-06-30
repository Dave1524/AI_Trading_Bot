#!/usr/bin/env python
"""sync_hl_archive — backfill BTC/ETH L2 + OI from the official Hyperliquid archive.

Research-only (RESEARCH-001 Track-A, ADR-007). The official requester-pays bucket
``s3://hyperliquid-archive`` publishes two relevant prefixes:

  - ``market_data/{YYYYMMDD}/{H}/l2Book/{COIN}.lz4`` — hourly L2 depth snapshots;
  - ``asset_ctxs/{YYYYMMDD}.csv.lz4`` — daily per-minute funding / OI / mark /
    oracle context for all coins.

This downloader is **probe-first** (reports coverage, per-day byte size, and the
total egress estimate BEFORE any bulk pull), **gap-tolerant** (a missing date /
hour is logged and skipped, never fatal), pulls BTC+ETH over ``--start``/``--end``,
decompresses with ``lz4 -d``, and normalizes to the on-disk layout
``backtest.replay`` already reads:
``{--data-dir}/{l2book,oi}/{COIN}/{YYYY-MM-DD}.jsonl.gz``.

De-dupe on overlap: an existing target day is left intact (the VPS continuous
recording stays authoritative for the freshest weeks) unless ``--overwrite``.

The bucket is requester-pays → every call needs ``--request-payer requester`` and
only works on ``aws s3api`` (the high-level ``aws s3`` rejects the flag). Decompress
with ``lz4 -d`` (the ``raw`` field of an l2Book record is the verbatim WS envelope).

Examples:
    # probe only — cheap LIST/HEAD, no object egress:
    python scripts/sync_hl_archive.py --start 2026-05-30 --end 2026-05-31 --probe-only

    # backfill BTC+ETH for a window into a research data dir:
    python scripts/sync_hl_archive.py --start 2026-05-30 --end 2026-05-31 \
        --data-dir data/research/archive
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from backtest.archive_sync import (  # noqa: E402
    asset_ctxs_key,
    build_l2_day,
    build_oi_day,
    egress_estimate,
)
from backtest.archive_sync import write_jsonl_gz  # noqa: E402

log = logging.getLogger("sync_hl_archive")

BUCKET = "hyperliquid-archive"
_STREAM_BUILDERS = {"l2book": build_l2_day, "oi": build_oi_day}


# ---------------------------------------------------------------------------
# AWS / lz4 IO boundary (shelled out — matches the confirmed local setup)
# ---------------------------------------------------------------------------

def aws_get_text(key: str) -> str | None:
    """GET one requester-pays object, ``lz4 -d`` it, return text; ``None`` if absent."""
    with tempfile.TemporaryDirectory() as tmp:
        lz4_path = os.path.join(tmp, "obj.lz4")
        got = subprocess.run(
            ["aws", "s3api", "get-object", "--bucket", BUCKET, "--key", key,
             "--request-payer", "requester", lz4_path],
            capture_output=True, text=True,
        )
        if got.returncode != 0:
            return None
        out_path = os.path.join(tmp, "obj")
        dec = subprocess.run(
            ["lz4", "-d", "-f", lz4_path, out_path], capture_output=True, text=True
        )
        if dec.returncode != 0:
            log.warning("lz4 -d failed for %s: %s", key, dec.stderr.strip())
            return None
        return Path(out_path).read_text(encoding="utf-8")


def _aws_head_size(key: str) -> int | None:
    res = subprocess.run(
        ["aws", "s3api", "head-object", "--bucket", BUCKET, "--key", key,
         "--request-payer", "requester", "--query", "ContentLength", "--output", "text"],
        capture_output=True, text=True,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return None
    try:
        return int(res.stdout.strip())
    except ValueError:
        return None


def _aws_l2_day_bytes(dt: date, coins: list[str]) -> int:
    """One LIST over the day prefix, summing the BTC/ETH ``l2Book`` object sizes."""
    conds = "||".join(f"ends_with(Key,'/l2Book/{c}.lz4')" for c in coins)
    res = subprocess.run(
        ["aws", "s3api", "list-objects-v2", "--bucket", BUCKET,
         "--prefix", f"market_data/{dt:%Y%m%d}/", "--request-payer", "requester",
         "--query", f"Contents[?{conds}].Size", "--output", "text"],
        capture_output=True, text=True,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return 0
    return sum(int(tok) for tok in res.stdout.split())


# ---------------------------------------------------------------------------
# Probe (coverage + cost) — runs before any bulk pull
# ---------------------------------------------------------------------------

def run_probe(dates: list[date], coins: list[str]) -> int:
    """Report per-day byte size + total egress estimate; return total bytes."""
    log.info("PROBE %s..%s coins=%s — listing sizes (no object egress)",
             dates[0], dates[-1], ",".join(coins))
    total = 0
    for dt in dates:
        l2_bytes = _aws_l2_day_bytes(dt, coins)
        ctx_bytes = _aws_head_size(asset_ctxs_key(dt)) or 0
        day_bytes = l2_bytes + ctx_bytes
        total += day_bytes
        status = "OK" if day_bytes else "MISSING"
        log.info("  %s  l2=%6.1f MB  ctx=%5.1f MB  [%s]",
                 dt, l2_bytes / 1e6, ctx_bytes / 1e6, status)
    gb, usd = egress_estimate(total)
    log.info("PROBE total %.2f GB → est egress $%.2f (100 GB/mo free)", gb, usd)
    return total


# ---------------------------------------------------------------------------
# Pull + normalize
# ---------------------------------------------------------------------------

def pull_day(dt: date, coins: list[str], data_dir: str, overwrite: bool) -> None:
    for coin in coins:
        for stream in _STREAM_BUILDERS:
            _write_stream(stream, coin, dt, data_dir, overwrite)


def _write_stream(stream: str, coin: str, dt: date, data_dir: str, overwrite: bool) -> None:
    path = Path(data_dir) / stream / coin / f"{dt:%Y-%m-%d}.jsonl.gz"
    if path.exists() and not overwrite:
        log.info("skip existing %s (VPS authoritative; --overwrite to replace)", path)
        return
    dicts = _STREAM_BUILDERS[stream](dt, coin, aws_get_text)
    if not dicts:
        log.warning("no %s records for %s %s — not writing", stream, coin, dt)
        return
    count = write_jsonl_gz(path, dicts)
    log.info("wrote %7d %-6s lines → %s", count, stream, path)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _date_range(start: date, end: date) -> list[date]:
    days, current = [], start
    while current <= end:
        days.append(current)
        current += timedelta(days=1)
    return days


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill HL archive L2 + OI (Track-A A0).")
    parser.add_argument("--start", required=True, type=date.fromisoformat, help="YYYY-MM-DD")
    parser.add_argument("--end", required=True, type=date.fromisoformat, help="YYYY-MM-DD")
    parser.add_argument("--symbols", default="BTC,ETH", help="comma-separated coins")
    parser.add_argument("--data-dir", default="data/raw", help="on-disk replay root")
    parser.add_argument("--probe-only", action="store_true", help="report coverage + cost, do not pull")
    parser.add_argument("--overwrite", action="store_true", help="replace existing target days")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.end < args.start:
        log.error("--end %s precedes --start %s", args.end, args.start)
        return 2
    dates = _date_range(args.start, args.end)
    coins = [c.strip().upper() for c in args.symbols.split(",") if c.strip()]
    run_probe(dates, coins)
    if args.probe_only:
        return 0
    for dt in dates:
        pull_day(dt, coins, args.data_dir, args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
