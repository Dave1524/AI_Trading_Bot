"""Market Data endpoint — Live BTC/ETH/SOL candles from data pipeline."""

import json
import time
from typing import Any

from fastapi import APIRouter, Path, Query, HTTPException

router = APIRouter()


def _get_redis_ops():
    """Get Redis client and operations."""
    from config.loader import load_config
    from redis_layer.client import RedisClient
    from redis_layer.operations import RedisOperations
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return client, RedisOperations(client)


def _candle(time_ts: int, open_: float, high: float, low: float, close: float, volume: int) -> dict:
    return {"time": time_ts, "open": open_, "high": high, "low": low, "close": close, "volume": volume}


@router.get("/market-data/{asset}")
def get_market_data(
    asset: str = Path(..., pattern="^(BTC|ETH|SOL|btc|eth|sol)$"),
    timeframe: str = Query(default="1m", pattern="^(1m|5m)$")
) -> dict[str, Any]:
    """
    Get live OHLCV candles for BTC or ETH from data pipeline.

    Args:
        asset: Asset symbol (BTC or ETH)
        timeframe: Timeframe (1m or 5m)

    Returns:
        Dictionary with asset, timeframe, candles array, and last_updated timestamp
    """
    asset = asset.upper()

    try:
        client, ops = _get_redis_ops()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")

    # Fetch candles from Redis sorted set (price:{asset}:{timeframe})
    # Data pipeline stores: {timestamp} -> {json(ohlcv)}
    key = f"price:{asset.lower()}:{timeframe}"

    try:
        # Fetch last 100 candles from sorted set
        raw_entries = ops.sorted_set_rev_range_by_rank(key, 0, 99, withscores=True)

        if not raw_entries:
            raise HTTPException(
                status_code=404,
                detail=f"No data available for {asset}/{timeframe}"
            )

        # Parse candles (Redis client uses decode_responses=True so value is already str)
        candles = []
        for value, timestamp in reversed(raw_entries):
            raw = value.decode("utf-8") if isinstance(value, bytes) else value
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                try:
                    price = float(raw)
                except (TypeError, ValueError):
                    continue
                candles.append(_candle(int(timestamp), price, price, price, price, 0))
                continue
            try:
                if isinstance(data, dict) and "open" in data:
                    candles.append(_candle(
                        int(timestamp),
                        float(data.get("open", 0)),
                        float(data.get("high", 0)),
                        float(data.get("low", 0)),
                        float(data.get("close", 0)),
                        int(data.get("volume", 0)),
                    ))
                elif isinstance(data, (int, float)):
                    candles.append(_candle(int(timestamp), float(data), float(data), float(data), float(data), 0))
                else:
                    price = float(raw)
                    candles.append(_candle(int(timestamp), price, price, price, price, 0))
            except (TypeError, ValueError, KeyError):
                try:
                    price = float(raw)
                    candles.append(_candle(int(timestamp), price, price, price, price, 0))
                except (TypeError, ValueError):
                    continue

        if not candles:
            raise HTTPException(
                status_code=404,
                detail=f"Failed to parse data for {asset}/{timeframe}"
            )

        return {
            "asset": asset,
            "timeframe": timeframe,
            "candles": candles,
            "last_updated": time.time(),
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch market data: {str(e)}"
        )
