# Hyperliquid Trading Integration

## Quick Reference
- **Official Docs**: https://hyperliquid.gitbook.io/hyperliquid-docs
- **Best TypeScript SDK**: nktkas/hyperliquid (86.6 score, 271 snippets)
- **Python SDK**: hyperliquid-dex/hyperliquid-python-sdk (89.1 score, 81 snippets)
- **API Endpoints**:
  - Info: https://api.hyperliquid.xyz/info (read-only)
  - Exchange: /api/v1/orders (requires signature)

## Architecture

### 1. Two-Client Model

**InfoClient** (Read-only, no wallet needed):
- Market data, order books, prices
- User positions and orders
- Trade history, candle data

**ExchangeClient** (Write operations, requires wallet):
- Place orders (limit, market, triggers)
- Cancel orders
- Modify orders
- Update leverage
- Transfer funds

### 2. Authentication
- Signature-based (not API keys)
- Uses private key signing (viem/ethers.js)
- Nonce + signature for each request
- Wallet can be: viem, ethers.js, or multi-sig

## TypeScript Integration (Recommended)

### Setup
```typescript
import { ExchangeClient, InfoClient, HttpTransport, WebSocketTransport } from "@nktkas/hyperliquid";
import { privateKeyToAccount } from "viem/accounts";

const wallet = privateKeyToAccount("0x...");
const transport = new HttpTransport();
const exchange = new ExchangeClient({ transport, wallet });
const info = new InfoClient({ transport });
```

### Place Orders
```typescript
// Limit Order (Good-til-Canceled)
await exchange.order({
  orders: [{
    a: 0,           // Asset ID (0=BTC, 1=ETH, etc.)
    b: true,        // Buy (true=long, false=short)
    p: "95000",     // Price
    s: "0.01",      // Size
    r: false,       // Not reduce-only
    t: { limit: { tif: "Gtc" } }, // Good-til-Canceled
  }],
  grouping: "na",
});

// Market Order (Immediate-or-Cancel)
await exchange.order({
  orders: [{
    a: 0,
    b: true,
    p: "100000",    // Slippage price
    s: "0.01",
    r: false,
    t: { limit: { tif: "Ioc" } }, // Immediate-or-Cancel
  }],
  grouping: "na",
});

// Stop Loss Trigger
await exchange.order({
  orders: [{
    a: 0,
    b: false,       // Sell to close
    p: "90000",
    s: "0.01",
    r: true,        // Reduce-only
    t: {
      trigger: {
        isMarket: true,
        triggerPx: "91000",
        tpsl: "sl",  // Stop-loss
      },
    },
  }],
  grouping: "positionTpsl",
});
```

### Query Data
```typescript
// All mid prices
const mids = await info.allMids();
// { "BTC": "97123.5", "ETH": "3456.78", ... }

// Order book snapshot
const book = await info.l2Book({ coin: "BTC", nSigFigs: 3 });
// { levels: [bids, asks], ... }

// User positions
const state = await info.clearinghouseState({ user: "0x..." });
// { marginSummary, assetPositions, ... }

// Open orders
const orders = await info.openOrders({ user: "0x..." });

// Candle data (for TradingView integration)
const candles = await info.candleSnapshot({
  coin: "BTC",
  interval: "1h",
  startTime: Date.now() - 86400000,
});
```

### Real-Time Subscriptions
```typescript
import { SubscriptionClient, WebSocketTransport } from "@nktkas/hyperliquid";

const subs = new SubscriptionClient({ transport: new WebSocketTransport() });

// Subscribe to price updates
await subs.allMids((data) => {
  console.log("Mids:", data.mids);
});

// Subscribe to order book
await subs.l2Book({ coin: "BTC" }, (data) => {
  console.log("Book:", data.levels);
});

// Subscribe to user orders
await subs.openOrders({ user: "0x..." }, (data) => {
  console.log("Orders:", data);
});

// Subscribe to fills
await subs.userFills({ user: "0x..." }, (data) => {
  console.log("Fill:", data);
});

// Subscribe to candles
await subs.candle({ coin: "BTC", interval: "1m" }, (data) => {
  console.log("Candle:", data);
});
```

### Order Cancellation
```typescript
// Cancel by order ID
await exchange.cancel({
  cancels: [{ a: 0, o: 12345 }],
});

// Cancel by client order ID
await exchange.cancelByCloid({
  cancels: [{ asset: 0, cloid: "0x0001" }],
});
```

## Python Integration

### Setup
```python
import eth_account
from hyperliquid.exchange import Exchange
from hyperliquid.info import Info
from hyperliquid.utils import constants

wallet = eth_account.Account.from_key("your_private_key")
info = Info(constants.MAINNET_API_URL, skip_ws=True)
exchange = Exchange(wallet, constants.MAINNET_API_URL)
```

### Trading Example
```python
# Get user state
user_state = info.user_state(address)
print(user_state["marginSummary"]["accountValue"])

# Set leverage
exchange.update_leverage(5, "ETH", is_cross=True)

# Place limit order
order_result = exchange.order("ETH", True, 0.1, 3000.0, {"limit": {"tif": "Gtc"}})

# Market order
market_result = exchange.market_open("ETH", True, 0.05, slippage=0.01)

# Close position
close_result = exchange.market_close("ETH")
```

## Key Features

### Supported Order Types
- **Limit Orders**: GTC (Good-til-Canceled), IOC (Immediate-or-Cancel), ALO (Auction Limit Order)
- **Trigger Orders**: Stop-loss (SL), Take-profit (TP)
- **Market Orders**: IOC orders with slippage
- **Reduce-only Orders**: For closing positions without opening reverse positions

### Leverage & Margin
- Max leverage varies by asset (typically 50x for majors)
- Cross-margin and Isolated margin modes
- Real-time margin calculations
- Funding rates for perpetuals

### Market Data
- Mark price vs. Oracle price
- Funding rates (1h, 7d, 30d, 90d)
- Open interest per asset
- Impact prices for execution
- L2 order book depth

## TradingView Integration Bridge

For TradingView charting with Hyperliquid trading:

1. **Datafeed from Hyperliquid**:
   - Use `info.candleSnapshot()` for OHLC bars
   - Use `info.l2Book()` for depth data
   - Real-time updates via WebSocket subscriptions

2. **Broker Implementation**:
   - Place orders via `exchange.order()`
   - Query positions via `info.clearinghouseState()`
   - Real-time P&L via `info.userFills()`

3. **Symbol Configuration**:
   - Mapping: TradingView symbols → Hyperliquid asset IDs
   - Leverage info from `info.meta()`
   - Supported resolutions from Hyperliquid API

## Testnet
```typescript
const TESTNET_URL = "https://testnet-api.hyperliquid.xyz/info";
// or use constants.TESTNET_API_URL in SDK
```

## Next Steps
1. Choose SDK: TypeScript (native) or Python (easier for backend)
2. Implement Hyperliquid as datasource for TradingView
3. Create order execution bridge between UI and exchange
4. Set up WebSocket for real-time updates
5. Test on testnet before mainnet
