# PolyScalper AI — Developer Setup Guide

**Purpose:** Get a new developer running the stack and tests quickly. No keys or secrets in repo.

**References:** [SPEC-008](../Architecture_Specs/SPEC-008-infrastructure-deployment.md), [SPEC-000](../Architecture_Specs/SPEC-000-architecture-foundation.md), [Integration Technical Document](./Integration_Technical_Document.md).

---

## 1. Prerequisites

| Requirement | Version | Purpose |
|-------------|---------|---------|
| **Python** | 3.10+ | Agent runtime |
| **Redis** | 6.x+ | Message bus and shared state |
| **Docker** (optional) | 20.x+ | Full-stack deployment; Redis + agents |
| **Git** | — | Repository |

### Optional (for full integration)

| Requirement | Purpose |
|-------------|---------|
| **Node.js** (if using JS tooling) | Some Polymarket/CLOB clients |
| **Polygon RPC URL** | TheGraph, Polymarket subgraph |
| **OpenRouter API key** | LLM routing (TA regime, Narrative) |
| **Polymarket wallet** | Live execution (paper mode does not require) |

---

## 2. Repository Structure

```
AI_Trading_Bot/
├── Docs/                    # PRDs, specs, this guide
│   ├── PolyScalper_Architecture_PRD.md
│   ├── PolyScalper_Strategy_PRD.md
│   ├── Integration_Technical_Document.md
│   ├── Developer_Setup_Guide.md
│   ├── Testing_Strategy.md
│   └── Roadmap.md
├── Architecture_Specs/      # SPEC-000 through SPEC-008
├── Strategy_Specs/          # STRAT-001 through STRAT-005
├── src/                     # (Implementation)
│   ├── agents/
│   ├── pipeline/
│   ├── shared/
│   └── ...
├── tests/
├── docker-compose.yml       # (Phase 6)
├── .env.example             # Template; never commit .env
└── requirements.txt
```

---

## 3. Environment Variables

Create `.env` from `.env.example`. **Never commit `.env` or any file containing secrets.**

| Variable | Required | Description |
|----------|----------|-------------|
| `REDIS_URL` | Yes | Redis connection (e.g. `redis://localhost:6379/0`) |
| `OPENROUTER_API_KEY` | For TA/Narrative | OpenRouter API key |
| `POLYGON_RPC_URL` | For Polymarket | Polygon RPC endpoint |
| `POLYMARKET_CLOB_API_URL` | For Executor | CLOB API base URL |
| `WALLET_PRIVATE_KEY` | For live only | User wallet (keystore or env); paper mode does not need |
| `MODE` | No | `paper` (default) \| `backtest` \| `live` |

### Config file

Per SPEC-000, config uses canonical parameter names. Example location: `config/defaults.yaml` or env overrides. Key params (see SPEC-000 Appendix):

- `max_position_pct`, `daily_loss_cap_pct`, `min_confidence_threshold`, `min_market_liquidity`, etc.

---

## 4. Local Setup (Development)

### Option A: Redis + Python (minimal)

1. **Install Redis**
   ```bash
   # macOS (Homebrew)
   brew install redis
   brew services start redis

   # Linux (apt)
   sudo apt install redis-server
   sudo systemctl start redis
   ```

2. **Clone and install**
   ```bash
   git clone <repo-url>
   cd AI_Trading_Bot
   python -m venv venv
   source venv/bin/activate   # Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. **Set env**
   ```bash
   cp .env.example .env
   # Edit .env: set REDIS_URL, OPENROUTER_API_KEY (if using TA/Narrative)
   ```

4. **Run agents** (when implemented)
   ```bash
   # Single agent (e.g. Data Pipeline)
   python -m src.agents.data_pipeline

   # Or via runner script
   python scripts/run_pipeline.py
   ```

### Option B: Docker (full stack)

```bash
# Bring up Redis + all agents
docker-compose up -d

# View logs
docker-compose logs -f

# Run in paper mode (default)
MODE=paper docker-compose up
```

---

## 5. Running Tests

Per [Testing_Strategy.md](./Testing_Strategy.md) and SPEC-000 NFR-08:

- **Unit:** `pytest tests/unit/`
- **Integration:** `pytest tests/integration/` (requires Redis)
- **E2E:** `pytest tests/e2e/` (full pipeline; mock or testnet)

```bash
# All unit tests
pytest tests/unit/ -v

# Integration (Redis must be running)
pytest tests/integration/ -v

# With coverage
pytest tests/ --cov=src --cov-report=term-missing
```

---

## 6. Paper Mode (Recommended for Dev)

- **Default:** `MODE=paper` — Full pipeline runs; Executor logs only; no CLOB submit.
- **Safe:** No real orders; Meta-Learner still receives trade log; learning loop exercises.
- **Gate:** 500+ paper trades before live (per SPEC-000, STRAT-003).

---

## 7. Minimum Local Deployment

Per PRD §1.2 and SPEC-008 NFR-02:

- **CPU:** Quad-core
- **RAM:** 8GB
- **Network:** Stable broadband

---

## 8. Common Issues

| Issue | Resolution |
|-------|------------|
| Redis connection refused | Ensure Redis is running; check `REDIS_URL` |
| OpenRouter timeout | Check API key; fallback to rule-based (LLM weight 0) |
| Polymarket data stale | Check Polygon RPC; `stale_data_threshold` (30s) triggers halt |
| Config not found | Use `config/defaults.yaml` or env; canonical names per SPEC-000 §9.2 |
| Keys in repo | Never commit `.env`; use `.env.example` as template |

---

## 9. Where to Go Next

| Goal | Document |
|------|----------|
| Understand system flows | [Integration_Technical_Document.md](./Integration_Technical_Document.md) |
| Implement an agent | [Architecture_Specs/](../Architecture_Specs/) (SPEC-001 through SPEC-008) |
| Strategy / signal contract | [Strategy_Specs/](../Strategy_Specs/), [PolyScalper_Strategy_PRD.md](./PolyScalper_Strategy_PRD.md) |
| Testing at gates | [Testing_Strategy.md](./Testing_Strategy.md) |
| Phase order | [Roadmap.md](./Roadmap.md) |
| Technical decisions | [ADRs/](./ADRs/) |
