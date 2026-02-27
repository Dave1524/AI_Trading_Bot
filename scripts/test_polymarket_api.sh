#!/bin/bash
# Quick test script to verify Polymarket API access

echo "====================================="
echo "Polymarket API Quick Test"
echo "====================================="
echo ""

echo "1. Testing API connectivity..."
if curl -s --max-time 5 "https://gamma-api.polymarket.com/events?limit=1" > /dev/null; then
    echo "✓ API is reachable"
else
    echo "✗ API is unreachable - check your internet connection"
    exit 1
fi
echo ""

echo "2. Fetching active events..."
EVENTS=$(curl -s "https://gamma-api.polymarket.com/events?closed=false&limit=5")
EVENT_COUNT=$(echo "$EVENTS" | python3 -c "import json, sys; print(len(json.load(sys.stdin)))" 2>/dev/null || echo "0")
echo "   Found $EVENT_COUNT active events"
echo ""

echo "3. Looking for BTC-related markets..."
echo "$EVENTS" | python3 << 'EOF'
import json, sys
try:
    data = json.load(sys.stdin)
    btc_count = 0
    for event in data:
        title = event.get('title', '').lower()
        slug = event.get('slug', '').lower()
        if 'btc' in title or 'bitcoin' in title or 'btc' in slug or 'bitcoin' in slug:
            btc_count += 1
            print(f"   ✓ {event['title'][:60]}")
            for market in event.get('markets', [])[:2]:
                if not market.get('closed', False):
                    print(f"      - {market['question'][:50]}")
                    print(f"        ID: {market['conditionId']}")
    if btc_count == 0:
        print("   ⚠ No active BTC markets found in first 5 events")
        print("     Try: python scripts/explore_markets.py btc --limit 50")
except:
    print("   ✗ Error parsing response")
EOF
echo ""

echo "4. Example market data structure..."
curl -s "https://gamma-api.polymarket.com/events?closed=false&limit=1" | python3 << 'EOF'
import json, sys
data = json.load(sys.stdin)
if data:
    event = data[0]
    print(f"   Event: {event.get('title', 'N/A')}")
    print(f"   Slug: {event.get('slug', 'N/A')}")
    print(f"   Liquidity: ${event.get('liquidity', 0):,.2f}")
    if event.get('markets'):
        m = event['markets'][0]
        print(f"   Sample Market:")
        print(f"     Question: {m.get('question', 'N/A')}")
        print(f"     Condition ID: {m.get('conditionId', 'N/A')}")
        print(f"     Prices: {m.get('outcomePrices', 'N/A')}")
        print(f"     Status: {'CLOSED' if m.get('closed') else 'ACTIVE'}")
EOF
echo ""

echo "====================================="
echo "Next steps:"
echo "  1. Find markets: python scripts/explore_markets.py btc"
echo "  2. Copy a conditionId from the output"
echo "  3. Add to config/defaults.yaml under data_pipeline.market_ids"
echo "  4. Run: docker-compose up"
echo "====================================="
