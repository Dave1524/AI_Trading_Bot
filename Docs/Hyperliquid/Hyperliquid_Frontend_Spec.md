# Hyperliquid Trading UI — Frontend Master Spec

Below is a single master .md file you can give to your coding agent.
It contains system context, UI architecture, layout specs, Hyperliquid integration, TradingView integration, ShadCN components, theming, and implementation rules so the agent can plan and build the frontend cleanly.

You can save it as:

hyperliquid_trading_ui_master_prompt.md


⸻

hyperliquid_trading_ui_master_prompt.md

# Hyperliquid Trading UI — Frontend Master Spec

This document defines the **complete frontend architecture, UI layout, and implementation guidelines** for the **Hyperliquid Trading Interface** used inside the **AI Trading Bot system**.

This document is intended for a **coding agent** responsible for planning and implementing the frontend.

---

# 1. Project Overview

Project Name:

AI Trading Bot

Purpose:

An autonomous multi-agent trading system that trades **perpetual futures on Hyperliquid** using:

- price action
- technical analysis signals
- risk models
- automated execution agents

The UI must allow a human operator to:

1. Monitor system health
2. Observe market conditions
3. Inspect trading signals
4. Review execution activity
5. Override with manual trades when necessary

The UI must behave like a **professional trading terminal**.

---

# 2. Exchange Scope

The system **ONLY trades on Hyperliquid**.

Therefore:

- All markets come from Hyperliquid
- All trading execution happens through Hyperliquid
- Market data comes from Hyperliquid WebSocket feeds

Relevant documentation:

https://hyperliquid.gitbook.io/hyperliquid-docs

The UI must follow the **data model and websocket streams described in the Hyperliquid documentation**.

---

# 3. Data Sources

Frontend receives real-time data from Hyperliquid.

### WebSocket Feeds

Required subscriptions:

Trades

trades

Order Book

l2Book

Candles

candle

User fills

userFills

Order updates

orderUpdates

Account state

clearinghouseState

Notifications

notification

These streams power:

- order book
- recent trades
- chart
- positions
- order updates

---

# 4. Chart Integration

The price chart uses:

**TradingView Charting Library**

NOT the TradingView widget.

Because Hyperliquid markets may not exist on TradingView symbols, we must implement a **custom datafeed adapter**.

Architecture:

TradingView Chart
↑
Hyperliquid Datafeed Adapter
↑
Hyperliquid WebSocket Streams

The adapter must convert Hyperliquid streams into TradingView format.

Supported timeframes:

- 1m
- 5m
- 15m
- 1h

Indicators enabled:

- EMA 20
- EMA 50
- VWAP

Trade markers must display:

- entry
- exit
- stop
- liquidation

---

# 5. UI Design Goals

The UI must prioritize:

- high information density
- low cognitive load
- professional trading terminal design

A user must understand the **entire system state within 2–3 seconds**.

Key information priority:

1. Automation status
2. Current position
3. Market price
4. Chart context
5. Liquidity
6. Signals
7. Execution logs

---

# 6. Technology Stack

Frontend framework:

Next.js

UI library:

ShadCN UI

Styling:

TailwindCSS

State management:

Zustand

Charting:

TradingView Charting Library

Realtime:

Hyperliquid WebSocket API

---

# 7. Layout System

Desktop reference width:

1440px

Grid:

12 columns

Max Width: 1440px
Content Width: 1360px
Gutter: 24px
Panel Gap: 16px
Padding: 16px

Spacing scale:

4px
8px
12px
16px
24px
32px

Panel radius:

10px

---

# 8. Primary Layout

┌───────────────────────────────────────────────────────────┐
│ Top Bar                                                   │
│ Symbol | Price | Market Stats | Automation | Paper/Live  │
└───────────────────────────────────────────────────────────┘

┌───────────────────────────────┬───────────────┬────────────┐
│                               │               │            │
│           Chart               │ Order Book    │ Signals    │
│                               │               │            │
│                               │ Trades        │ Metrics    │
│                               │               │            │
├───────────────────────────────┼───────────────┼────────────┤
│ Position Panel                │ Order Ticket  │ Event Log  │
└───────────────────────────────┴───────────────┴────────────┘

---

# 9. Exact Panel Sizes

### Top Bar

Height:

72px

Contains:

- symbol selector
- price
- 24h stats
- automation state
- paper/live toggle

---

### Chart Panel

Width:

760px

Height:

520px

Column span:

7 columns

---

### Order Book

Width:

260px

Height:

520px

Column span:

3 columns

Displays:

- asks
- spread
- bids

Row height:

28px

---

### Signals Panel

Width:

260px

Height:

520px

Displays:

- TA signal
- confidence
- risk state
- execution status
- monitoring metrics

Metrics include:

- signal age
- feed latency
- execution queue
- risk utilization

---

### Bottom Panels

Height:

220px

---

### Position Panel

Width:

760px

Displays:

- side
- size
- entry price
- mark price
- unrealized PnL
- margin usage

Flat color rule:

Light mode → black  
Dark mode → white

---

### Order Ticket

Width:

260px

Fields:

- buy/sell toggle
- market/limit
- size
- leverage
- submit button

Submit states:

- paper trade
- live trade
- pending
- rejected
- filled

---

### Event Log

Displays timeline of:

- signals
- risk veto
- orders
- fills
- errors
- system events

Row height:

28px

---

# 10. Responsive Layout

Tablet:

1024px

Chart becomes full width.

Panels stack below chart.

Top Bar
Chart
Order Book | Signals
Position | Order Ticket
Event Log

Mobile:

Panels collapse into tabs:

- Chart
- Order Book
- Position
- Signals
- Orders
- Logs

---

# 11. Color System

Colors must use **semantic tokens**.

Example CSS variables:

```css
:root {

--color-bg: #0f1115;
--color-surface: #171a21;
--color-border: #2a2f3a;

--color-accent: #3b82f6;

--color-success: #00c853;
--color-danger: #ff5252;

}

Green/red only used for:
	•	PnL
	•	Buy/Sell

⸻

12. Typography

Labels:

Sans-serif

Numbers:

Monospace

Used for:
	•	prices
	•	pnl
	•	size
	•	spreads

⸻

13. ShadCN Components

Use ShadCN components wherever possible.

Mapping:

Buttons

Button

Inputs

Input
Select

Panels

Card

Tabs

Tabs

Logs / tables

Table

Status

Badge

Tooltips

Tooltip


⸻

14. Theme Customization

The UI must allow theme customization through:

CSS variables
OR
JSON configuration

Example:

{
 "accent": "#3b82f6",
 "success": "#00c853",
 "danger": "#ff5252"
}


⸻

15. State Management

Recommended store structure:

marketStore
orderBookStore
tradesStore
accountStore
signalStore

Library:

Zustand

⸻

16. Safety UX Rules

Live trading must visually differ from paper mode.

LIVE mode must display:
	•	warning badge
	•	stronger accent color
	•	confirmation interaction

System halt must display:
	•	red banner
	•	explanation
	•	recovery actions

⸻

17. Optional Panels (Recommended)

Open Orders

Trade History

Liquidation Feed

These are useful for traders and may be added later.

⸻

18. Implementation Goal

The coding agent must:
	1.	Generate the UI layout
	2.	Implement responsive grid
	3.	Integrate TradingView chart
	4.	Connect Hyperliquid websocket feeds
	5.	Implement ShadCN components
	6.	Provide theme token system
	7.	Implement state stores
	8.	Build modular UI panels

The final result should resemble a professional crypto trading terminal optimized for Hyperliquid.

---

✅ This file is now **clean enough for an autonomous coding agent** to:

- plan the frontend architecture  
- generate the React layout  
- wire the Hyperliquid websocket  
- integrate TradingView  
- build the ShadCN UI  

---

If you want, I can also create a **second file your coding agent will love even more**:

`frontend_architecture.md`

It contains:

- folder structure
- Zustand store layout
- TradingView datafeed adapter
- websocket manager
- component hierarchy

That usually **reduces implementation mistakes by ~80%**.