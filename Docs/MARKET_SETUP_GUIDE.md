# Market Setup Guide

## Quick Start: Finding Markets to Trade

### Option 1: Use the Market Explorer Script (Easiest)

```bash
# Activate the virtual environment
source .venv/bin/activate

# Browse all active markets
python scripts/explore_markets.py

# Filter by keyword
python scripts/explore_markets.py btc
python scripts/explore_markets.py trump
python scripts/explore_markets.py election

# Show detailed info (spread, min order size)
python scripts/explore_markets.py btc -v

# Limit results
python scripts/explore_markets.py --limit 20
```

### Option 2: Direct API Calls (Manual)

```bash
# List all active events
curl "https://gamma-api.polymarket.com/events?closed=false&limit=50" | python3 -m json.tool

# Search for specific market by slug
curl "https://gamma-api.polymarket.com/markets?slug=btc-above-100k" | python3 -m json.tool

# Get specific market by condition ID
curl "https://gamma-api.polymarket.com/markets/0x8213d395e079614d6c4d7f4cbb9be9337ab51648a21cc2a334ae8f1966d164b4" | python3 -m json.tool
```

### Option 3: Browse on Polymarket Website

1. Go to https://polymarket.com/
2. Search for topics (e.g., "Bitcoin", "BTC", "crypto")
3. Click on a market you want to trade
4. Look at the URL: `https://polymarket.com/event/microstrategy-sell-any-bitcoin-in-2025`
5. Use the **slug** from the URL or find the **conditionId** in the API

---

## Understanding Market Structure

### Event vs Market

- **Event**: A group of related binary markets (e.g., "MicroStrategy sells Bitcoin by ___?")
- **Market**: A single binary outcome within an event (e.g., "...by Dec 31, 2026?")

Each **market** has a unique `conditionId` — this is what you configure in `config/defaults.yaml`.

### Example from API Response:

```json
{
  "title": "MicroStrategy sells any Bitcoin by ___ ?",
  "slug": "microstrategy-sell-any-bitcoin-in-2025",
  "markets": [
    {
      "question": "MicroStrategy sells any Bitcoin by December 31, 2026?",
      "conditionId": "0x8213d395e079614d6c4d7f4cbb9be9337ab51648a21cc2a334ae8f1966d164b4",
      "outcomePrices": ["0.085", "0.915"],
      "closed": false
    }
  ]
}
```

---

## Configuring Markets

### Method 1: Specify Exact Markets (Recommended for Testing)

Edit `config/defaults.yaml`:

```yaml
data_pipeline:
  market_ids:
    - "0x8213d395e079614d6c4d7f4cbb9be9337ab51648a21cc2a334ae8f1966d164b4"  # MSTR sells BTC by Dec 2026
    - "0x9a4db724246b51cbfbc8000dbbd6b54d72b057767c3690e63d940b26d78c6cb0"  # MSTR sells BTC by Mar 2026
  market_slug_contains: []  # Ignored when market_ids is non-empty
```

**Pros**: Precise control, stable for testing
**Cons**: Manual updates when markets close

### Method 2: Dynamic Discovery by Keyword (Current Default)

```yaml
data_pipeline:
  market_ids: []  # Empty = dynamic discovery
  market_slug_contains: ["btc", "bitcoin"]  # Include any market matching these keywords
```

**Pros**: Automatically discovers new markets
**Cons**: May pick up irrelevant markets (e.g., "bitcoin ETF" when you want "BTC price")

### Method 3: Trade Everything (Not Recommended)

```yaml
data_pipeline:
  market_ids: []
  market_slug_contains: []  # Empty = all active markets
```

**Warning**: Will apply BTC price analysis to non-crypto markets (Trump, sports, etc.) — likely to fail.

---

## Current Limitations

### Single Price Feed Architecture

The bot currently has **one global price feed** (BTC from Binance). This means:

- ✅ Works: Trading BTC-related Polymarket markets
- ❌ Doesn't work: Trading ETH, SOL, or non-crypto markets without code changes

### To Trade Multiple Coins

You'd need to modify:

1. **Price feed** (`src/data_pipeline/price_feed_client.py`):
   - Connect to multiple WebSocket streams (e.g., `ethusdt@kline_1m`, `solusdt@kline_1m`)
   - Store in separate Redis keys (`price:eth:1m`, `price:sol:1m`)

2. **TA Agent** (`src/agents/ta_agent.py`):
   - Map each Polymarket market to its underlying asset (BTC vs ETH vs SOL)
   - Pull the corresponding price feed for analysis

3. **Config** (`config/defaults.yaml`):
   - Add `market_to_asset_mapping` or similar

---

## Example Workflows

### Scenario 1: Test with One Specific Market

```bash
# 1. Find an active BTC market
python scripts/explore_markets.py btc

# 2. Copy a conditionId (e.g., 0x8213...)

# 3. Edit config/defaults.yaml
market_ids:
  - "0x8213d395e079614d6c4d7f4cbb9be9337ab51648a21cc2a334ae8f1966d164b4"

# 4. Run the bot
docker-compose up
```

### Scenario 2: Auto-Discover BTC Markets

```bash
# 1. Keep default config (market_slug_contains: ["btc"])

# 2. Run the bot — it will discover BTC markets every 5 minutes
docker-compose up

# 3. Check what it found in Redis
redis-cli GET system:pipeline_active_market_ids
```

### Scenario 3: Find High-Liquidity Markets Only

```bash
# 1. Use the explorer with sorting (future enhancement)
python scripts/explore_markets.py --min-liquidity 50000

# 2. Or filter in Python:
curl "https://gamma-api.polymarket.com/events?closed=false&limit=100" | \
  python3 -c "
import json, sys
data = json.load(sys.stdin)
for e in sorted(data, key=lambda x: x.get('liquidity', 0), reverse=True)[:10]:
    print(f\"{e['title']}: \${e['liquidity']:,.0f}\")
"
```

---

## API Reference

### Gamma API Endpoints

| Endpoint | Description | Example |
|----------|-------------|---------|
| `/events` | List all events | `?closed=false&limit=50` |
| `/markets` | Get specific market | `/markets/0x8213...` |
| `/markets` | Search markets | `?slug=btc-above` |

### Key Fields

- `conditionId`: Unique market identifier (use this in `market_ids`)
- `outcomePrices`: Current YES/NO prices (e.g., `["0.65", "0.35"]`)
- `closed`: Whether market is still accepting orders
- `liquidity`: Total liquidity in USD
- `volume24hr`: 24-hour trading volume
- `spread`: Bid-ask spread (lower is better)
- `orderMinSize`: Minimum order size in USD

---

## Troubleshooting

### "No markets found"

- Check that markets aren't closed: `"closed": false`
- Verify keyword spelling: `"btc"` vs `"bitcoin"`
- Increase limit: `--limit 200`

### "Market not trading"

- Check `"acceptingOrders": true` in API response
- Some markets close before their official end date
- Use `market.get("ready", False)` to filter ready markets

### "Price feed doesn't match market"

- Ensure you're only trading BTC-correlated markets
- Check `market_slug_contains` includes `"btc"` or `"bitcoin"`
- Verify Binance WebSocket is connected (check logs)

---

## Next Steps

1. **Find your first market**: Run `python scripts/explore_markets.py btc`
2. **Copy a conditionId**: Pick an ACTIVE market with good liquidity ($5k+)
3. **Update config**: Add to `config/defaults.yaml` under `data_pipeline.market_ids`
4. **Test**: Run `docker-compose up` and watch the logs
5. **Monitor**: Check Redis to see if signals are being generated

For more info:
- API docs: https://docs.polymarket.com/ (unofficial, community-maintained)
- Gamma API explorer: https://gamma-api.polymarket.com/ (base URL)
- Discord: Polymarket Discord for support
