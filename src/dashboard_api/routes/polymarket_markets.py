"""Polymarket Markets endpoint — Serves multi-asset updown-5m markets from pipeline Redis data."""

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter

from data_pipeline.asset_mapping import slug_to_asset

logger = logging.getLogger("polyscalper.dashboard_api")

router = APIRouter()

GAMMA_API = "https://gamma-api.polymarket.com"
META_CACHE_TTL = 300   # 5 min — market questions/expiry don't change often
ODDS_CACHE_TTL = 10    # pass-through; pipeline writes every cycle anyway


def _get_redis_ops():
    from config.loader import load_config
    from redis_layer.client import RedisClient
    from redis_layer.operations import RedisOperations
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return client, RedisOperations(client)


def _fetch_metadata_batch(condition_ids: list[str]) -> dict[str, dict]:
    """Fetch market metadata (question, slug, end_date) from Gamma API in one call."""
    if not condition_ids:
        return {}
    try:
        with httpx.Client(timeout=10.0) as client:
            # Gamma API accepts repeated params: condition_ids=x&condition_ids=y
            params = [("condition_ids", cid) for cid in condition_ids]
            resp = client.get(f"{GAMMA_API}/markets", params=params)
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, list):
                return {}

            result: dict[str, dict] = {}
            for m in data:
                cid = m.get("conditionId") or m.get("id")
                if not cid:
                    continue

                # Parse expiry from endDate (full datetime) or endDateIso (date only)
                # Gamma API may omit "Z"; treat as UTC so expiry matches pipeline resolution_time
                end_date = m.get("endDate") or m.get("end_date_iso", "")
                expiry_str = "—"
                try:
                    from datetime import datetime, timezone
                    s = str(end_date).strip()
                    if s and "T" in s:
                        if not (s.endswith("Z") or "+" in s or (s.count("-") >= 2 and s.rfind("-") > 10)):
                            s = s + "+00:00"
                        else:
                            s = s.replace("Z", "+00:00")
                    expiry_dt = datetime.fromisoformat(s) if s else None
                    if expiry_dt and expiry_dt.tzinfo is None:
                        expiry_dt = expiry_dt.replace(tzinfo=timezone.utc)
                    if expiry_dt:
                        delta = expiry_dt - datetime.now(timezone.utc)
                        mins = int(delta.total_seconds() / 60)
                        if mins <= 0:
                            expiry_str = "expired"
                        elif mins < 60:
                            expiry_str = f"{mins}m"
                        elif mins < 1440:
                            expiry_str = f"{mins // 60}h"
                        else:
                            expiry_str = f"{mins // 1440}d"
                except Exception:
                    pass

                # Compute end_date epoch for filtering
                end_date_epoch: float | None = None
                try:
                    end_date_epoch = expiry_dt.timestamp()
                except Exception:
                    pass

                market_slug = m.get("slug", "")
                question_text = m.get("question", "")
                asset = slug_to_asset(market_slug, question_text)

                result[str(cid)] = {
                    "question": question_text,
                    "slug": market_slug,
                    "expiry": expiry_str,
                    "end_date_epoch": end_date_epoch,
                    "asset": asset,
                }
            return result
    except Exception as e:
        logger.warning("Gamma API metadata fetch failed: %s", e)
        return {}


@router.get("/polymarket/markets")
def get_polymarket_markets() -> dict[str, Any]:
    """
    Return active btc-updown-5m markets tracked by the data pipeline.

    Reads live odds/liquidity from Redis (written by PipelineAgent every cycle),
    enriches with market metadata from Gamma API (5-min cache).
    """
    try:
        _, ops = _get_redis_ops()

        # 1. Get active market IDs published by the pipeline
        raw_ids = ops.string_get("pipeline:active_market_ids")
        if not raw_ids:
            return {"markets": [], "count": 0, "timestamp": time.time(), "source": "pipeline"}

        market_ids: list[str] = json.loads(raw_ids)
        if not market_ids:
            return {"markets": [], "count": 0, "timestamp": time.time(), "source": "pipeline"}

        # 2. Load metadata cache from Redis
        meta_cache: dict[str, dict] = {}
        cached = ops.string_get("cache:polymarket_metadata")
        if cached:
            try:
                blob = json.loads(cached)
                if time.time() - blob.get("ts", 0) < META_CACHE_TTL:
                    meta_cache = blob.get("data", {})
            except Exception:
                pass

        # Fetch metadata for any IDs not yet cached
        missing = [mid for mid in market_ids if mid not in meta_cache]
        if missing:
            fetched = _fetch_metadata_batch(missing)
            meta_cache.update(fetched)
            try:
                ops.string_set(
                    "cache:polymarket_metadata",
                    json.dumps({"ts": time.time(), "data": meta_cache}),
                    ttl=META_CACHE_TTL,
                )
            except Exception:
                pass

        # 3. Build response from Redis odds + metadata
        now_epoch = time.time()
        all_markets = []
        for mid in market_ids:
            # Read live odds from Redis hash
            odds_raw = ops.hash_get(f"market:{mid}:odds")
            if not odds_raw:
                continue

            try:
                yes_price = float(odds_raw.get("mid", 0.5))
            except (TypeError, ValueError):
                yes_price = 0.5
            no_price = round(1.0 - yes_price, 4)

            # Read liquidity
            liq_str = ops.string_get(f"market:{mid}:liquidity")
            liq_usd = 0.0
            if liq_str:
                try:
                    liq_usd = json.loads(liq_str).get("available_liquidity_usd", 0.0)
                except Exception:
                    pass

            meta = meta_cache.get(mid, {})
            question = meta.get("question") or f"Market {mid[:12]}…"
            slug = meta.get("slug", "")
            expiry = meta.get("expiry", "—")
            end_date_epoch = meta.get("end_date_epoch")
            asset = meta.get("asset") or slug_to_asset(slug, question)

            trend = "flat"
            if yes_price > 0.6:
                trend = "up"
            elif yes_price < 0.4:
                trend = "down"

            vol_str = f"${liq_usd / 1000:.1f}K" if liq_usd >= 1000 else f"${liq_usd:.0f}"

            all_markets.append({
                "id": mid,
                "market": question[:80],
                "slug": slug,
                "yes": yes_price,
                "no": no_price,
                "volume": vol_str,
                "expiry": expiry,
                "trend": trend,
                "change": 0.0,
                "asset": asset,
                "end_date_epoch": end_date_epoch,
            })

        # 4. Filter: exclude expired, keep current + next upcoming per asset
        live_markets = [
            m for m in all_markets
            if m.get("end_date_epoch") is None or m["end_date_epoch"] > now_epoch
        ]
        # Group by asset, sort by end_date, take first 2 per asset
        by_asset: dict[str | None, list] = {}
        for m in live_markets:
            a = m.get("asset")
            by_asset.setdefault(a, []).append(m)
        filtered: list[dict] = []
        for a, group in by_asset.items():
            group.sort(key=lambda x: x.get("end_date_epoch") or float("inf"))
            filtered.extend(group[:2])

        return {
            "markets": filtered,
            "count": len(filtered),
            "timestamp": time.time(),
            "source": "pipeline",
        }

    except Exception as e:
        logger.error("Failed to get Polymarket markets: %s", e)
        return {"markets": [], "count": 0, "timestamp": time.time(), "source": "error"}
