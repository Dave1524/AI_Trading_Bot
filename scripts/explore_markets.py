#!/usr/bin/env python3
"""Interactive Polymarket market explorer - find condition IDs for trading.

Usage:
    python scripts/explore_markets.py              # Browse all active markets
    python scripts/explore_markets.py btc          # Filter by keyword
    python scripts/explore_markets.py --help       # Show help
"""

import argparse
import json
import sys
from typing import Any

import requests


def fetch_active_events(limit: int = 100) -> list[dict[str, Any]]:
    """Fetch active events from Polymarket Gamma API."""
    url = "https://gamma-api.polymarket.com/events"
    params = {"closed": "false", "limit": limit}
    try:
        r = requests.get(url, params=params, timeout=10)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as e:
        print(f"Error fetching markets: {e}", file=sys.stderr)
        sys.exit(1)


def filter_events(events: list[dict], keyword: str | None = None) -> list[dict]:
    """Filter events by keyword in title/slug/question."""
    if not keyword:
        return events

    keyword_lower = keyword.lower()
    filtered = []

    for event in events:
        title = event.get("title", "").lower()
        slug = event.get("slug", "").lower()

        # Check event-level match
        if keyword_lower in title or keyword_lower in slug:
            filtered.append(event)
            continue

        # Check market-level match
        for market in event.get("markets", []):
            question = market.get("question", "").lower()
            if keyword_lower in question:
                filtered.append(event)
                break

    return filtered


def display_events(events: list[dict], verbose: bool = False):
    """Display events in a readable format."""
    print(f"\n{'='*80}")
    print(f"Found {len(events)} active events")
    print(f"{'='*80}\n")

    for i, event in enumerate(events, 1):
        print(f"{i}. {event.get('title', 'Unknown')}")
        print(f"   Slug: {event.get('slug', 'N/A')}")
        print(f"   Liquidity: ${event.get('liquidity', 0):,.2f}")
        print(f"   Volume (24h): ${event.get('volume24hr', 0):,.2f}")

        markets = event.get("markets", [])
        print(f"   Markets ({len(markets)}):")

        for j, market in enumerate(markets[:5], 1):  # Show max 5 markets per event
            question = market.get("question", "Unknown")
            condition_id = market.get("conditionId", "N/A")
            prices = market.get("outcomePrices", "N/A")
            volume = market.get("volumeNum", market.get("volume", 0))
            closed = market.get("closed", False)

            status = "CLOSED" if closed else "ACTIVE"

            print(f"      {j}. {question[:65]}")
            print(f"         ID: {condition_id}")
            print(f"         Prices: {prices} | Volume: ${float(volume):,.0f} | {status}")

            if verbose and not closed:
                spread = market.get("spread", 0)
                min_size = market.get("orderMinSize", 0)
                print(f"         Spread: {spread:.3f} | Min order: ${min_size}")

        if len(markets) > 5:
            print(f"      ... and {len(markets) - 5} more markets")

        print()


def main():
    parser = argparse.ArgumentParser(
        description="Explore Polymarket markets and find condition IDs",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scripts/explore_markets.py                  # All active markets
  python scripts/explore_markets.py btc              # BTC-related markets
  python scripts/explore_markets.py trump            # Trump-related markets
  python scripts/explore_markets.py --limit 20       # Limit to 20 events
  python scripts/explore_markets.py btc -v           # Verbose output
        """
    )

    parser.add_argument(
        "keyword",
        nargs="?",
        help="Filter by keyword (searches title, slug, question)"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Max events to fetch (default: 100)"
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Show detailed market info (spread, min size)"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output raw JSON instead of formatted text"
    )

    args = parser.parse_args()

    print(f"Fetching active markets from Polymarket...", file=sys.stderr)
    events = fetch_active_events(limit=args.limit)

    filtered = filter_events(events, args.keyword)

    if args.json:
        print(json.dumps(filtered, indent=2))
    else:
        display_events(filtered, verbose=args.verbose)

        print("\n" + "="*80)
        print("To use a market in your config, copy its conditionId to:")
        print("  config/defaults.yaml -> data_pipeline.market_ids")
        print("\nExample:")
        print("  market_ids:")
        print('    - "0x19ee98e348c0ccb341d1b9566fa14521566e9b2ea7aed34dc407a0ec56be36a2"')
        print("="*80 + "\n")


if __name__ == "__main__":
    main()
