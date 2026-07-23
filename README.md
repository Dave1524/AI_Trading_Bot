# Hyperliquid AI Trader

An autonomous, multi-agent crypto trading system. A pipeline of cooperating agents ingests
live market data, produces trading signals, enforces risk, and executes orders on a 1-second
cadence — with a live monitoring dashboard, a fee-aware backtest harness, and a learning loop
on top.

> **Status:** Active R&D. Runs in **paper-trading mode** by default. This is a personal
> research project, not financial advice, and not a product. See [Disclaimer](#disclaimer).

---

## What it is

The system is built around one hard question:

> **Does any strategy have net-positive edge after fees (~12 bps honest round trip on
> Hyperliquid)?**

Everything is sequenced behind *"can we measure edge?"* — a strategy is not trusted on thesis
and unit tests alone; it has to clear a **backtest harness net of fees** before it goes near
real capital. That gate is the spine of the project.

There are two tracks in the repo:

- **Hyperliquid (ACTIVE)** — a real-time perpetuals adapter. WebSocket feed → canonical domain
  events → Redis streams → TA → Risk → Executor, running every second. All new work lives here.
- **Polymarket (PARKED)** — the original system: 5-minute binary-option scalping using
  Wyckoff / price-action, driven by 7 agents. The code and tests stay green, but it is on hold
  until Hyperliquid proves an edge.

The long-term destination is a **"fund-in-a-box"**: a strategy-agnostic execution substrate, a
registry of interchangeable strategies, and an **AI allocator** (portfolio manager) that decides
which strategies are live and how much capital each gets — under hard risk bounds, with a
learning loop that earns the allocator staged autonomy (manual → advisory → AI-led).

---

## Architecture

Agents are independent processes/threads that communicate only through **Redis streams and
keys** — no direct calls between them. Any failure fails safe to **HALT** (no trades).

```
Hyperliquid Exchange
        │  WebSocket (wss://api.hyperliquid.xyz/ws)
        ▼
  WsClient ──▶ FeedParser ──▶ StreamWriter ──▶  Redis Streams
  (reconnect,   (raw JSON →     (canonical      (shared bus)
   backoff)     domain events)  events →              │
                                 hl:stream:*)          │
                                                       ▼
        ┌──────────────────────┬───────────────────────┬─────────────────────┐
        ▼                      ▼                        ▼                     ▼
   TA Agent  ───────▶   Risk Agent  ──────────▶   Executor Agent      Regime Classifier
   (signals from        (position caps,          (paper/live orders,   (trend/vol regime
    price + book)        daily loss cap,          fill logging)          per symbol)
                         drawdown breaker,
                         allocator bounds)
        │                                                                     │
        └───────────────────────── Allocator Agent ◀──────────────────────────┘
                                    (~5-min slow loop: which strategies are
                                     live + capital weights, under risk bounds)
```

- **Data staleness > 30s → halt.** LLM calls have a 3s timeout with a rule-based fallback and a
  hard daily spend cap. A singleton engine lock prevents two engines from double-executing.
- Beyond the core loop: a **learner** (updates strategy weights from realized trades), an
  **exit engine**, a **backtest harness**, and a **meta-labeling research factory** that decides
  which trades to *skip* because they can't clear the fee floor.

For the full component-by-component walkthrough see [`Docs/HL-Architecture.md`](Docs/HL-Architecture.md).

---

## Tech stack

| Layer | Tech |
|---|---|
| Agents / core | **Python 3.10+**, asyncio, `redis` streams, `pandas` / `numpy`, `websockets`, `eth-account` (EIP-712 signing) |
| API | **FastAPI** + `uvicorn` (dashboard backend) |
| Dashboard | **React 19**, TypeScript, Vite, Tailwind, Zustand, `lightweight-charts`, Zod |
| Backtest / research | Custom harness (`src/backtest/`), CPCV, triple-barrier labeling, DSR/PF/ruin promotion gate |
| Infra | **Redis** (message bus + state), **Docker Compose**, systemd units on the VPS |
| CLI monitoring | `rich`-based TUI dashboard |

---

## Repository layout

```
src/
  domain/        Canonical event types + typed primitives (shared by both tracks)
  venues/        Exchange adapters (Hyperliquid WS/REST clients, order signing)
  agents/        The agents: hl_ta / hl_risk / hl_executor / hl_allocator / regime ...
  redis_layer/   Redis client + the single source of truth for all key patterns
  strategy/      Strategy plugins
  risk/          Risk limits and position sizing
  executor/      Order execution + fill logging
  backtest/      The fee-aware edge-validation harness (the keystone tool)
  research/      Meta-labeling research factory (isolated — never imported by live code)
  allocator/     Deterministic capital allocator (AI allocator's precursor)
  learner/       Weight-update learning loop
  config/        Layered config (YAML defaults + POLYSCALPER_* env overrides)
frontend/        React dashboard (Vite)
scripts/         run_hl.py, run_backtest.py, start.sh, operational tooling
Docs/            Specs (SPEC / STRAT / RESEARCH / ADR), architecture, roadmap
tests/           ~380 test files (unit tree is separate from src, by design)
```

---

## Getting started

**Prerequisites:** Python 3.10+, Node 20+, and Redis (local or via Docker).

```bash
# 1. Clone
git clone https://github.com/Dave1524/AI_Trading_Bot.git
cd AI_Trading_Bot

# 2. Python env
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # add -r requirements-dev.txt for tests

# 3. Config — copy the template and fill in what you need
cp .env.example .env                      # defaults work for local paper trading

# 4. Frontend (optional — for the dashboard)
npm install

# 5. Run the tests to confirm the setup
make test-hl                              # Hyperliquid track (active)
```

### Run it (paper mode)

```bash
# Full Docker stack (Redis + engine + dashboard API + frontend)
docker compose up

# — or — run the Hyperliquid stack directly (needs a running Redis)
python scripts/run_hl.py                  # data pipeline + TA + risk + executor
python scripts/run_hl.py --pipeline-only  # just keep feature snapshots fresh, no trading

# Live TUI monitoring
make tui
```

> Trading starts in **paper mode** — no real orders. Going live is deliberately gated behind a
> preflight checklist and wallet setup; see the docs before touching real capital.

### Prove an edge (the backtest harness)

```bash
python scripts/run_backtest.py --strategy hl_v_reversal --source yahoo \
  --symbols BTC-USD --start 2026-03-01 --end 2026-04-01   # net-of-fee edge check
```

A strategy only earns promotion toward the live book after it clears all three gates:
**DSR-implied Sharpe > 1 @95% confidence**, **Profit Factor ≥ 1.5 (net of 12 bps)**, and
**Monte-Carlo ruin ≤ 1%**.

---

## Testing

Always go through the Makefile (it sets `PYTHONPATH=src`), never raw `pytest`.

```bash
make test-unit    # fastest — active development
make test-hl      # whole unit suite for the Hyperliquid track
make test-slow    # e2e sims / docker / heartbeats — run before merge
make test-all     # full suite (CI)
make lint         # fast syntax/import check (~1s)
make typecheck    # frontend TS type-check
```

---

## Documentation

The repo is spec-driven. Start with the index and drill in:

- [`Docs/DOC-000-PRD-Index.md`](Docs/DOC-000-PRD-Index.md) — master index of all docs
- [`Docs/HL-Architecture.md`](Docs/HL-Architecture.md) — Hyperliquid pipeline, component by component
- [`Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md`](Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md) — the current research direction
- `Docs/Architecture_Specs/` — SPEC-000…008 (the "what")
- `Docs/Strategy_Specs/` — STRAT-001…005 (strategy specs)
- [`CLAUDE.md`](CLAUDE.md) — conventions, key schema, and operator notes (also the AI-agent guide)

---

## Disclaimer

This is an experimental research project for **educational and personal use**. It ships in
paper-trading mode. Automated trading carries substantial risk of financial loss. Nothing here
is financial advice, and the author accepts no liability for any use of this code. Trade only
with capital you can afford to lose, and only after your own review.
