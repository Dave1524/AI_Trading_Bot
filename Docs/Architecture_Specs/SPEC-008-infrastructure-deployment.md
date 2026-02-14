# SPEC-008: Infrastructure and Deployment

> **Status:** Draft
> **Author:** PolyScalper Team
> **Date:** 2026-02-14
> **PRD Reference:** [DOC-002 PolyScalper Architecture PRD](../DOC-002-PolyScalper_Architecture_PRD.md) §4.8 (Feature 8)

---

## 1. Context & Goal

Infrastructure and Deployment provides the runtime environment for all PolyScalper agents: Docker and docker-compose for Redis and all agents, a dashboard (Grafana/Streamlit) for PnL, agent health, cost, trade log, and positions, documentation (setup, architecture, contribution, API reference), and alerts (Email/SMS/push for failures and periodic performance summaries). This enables 24/7 autonomy, monitoring, and operator visibility without a full frontend (CLI/Streamlit only initially per PRD).

---

## 2. Scope

### In Scope

- Docker + docker-compose: Redis, monitoring stack, all agents (Data Pipeline, TA, Risk, Executor, Narrative, Meta-Learner, OpenRouter wrapper) as services.
- Dashboard (Grafana/Streamlit): PnL, agent health (system:health:*), cost (LLM, execution), trade log, positions.
- Documentation: setup, architecture, contribution guide, API reference (per-agent or key contracts).
- Alerts: Email/SMS/push for failures (e.g. Redis down, OpenRouter > 5 min, drawdown, agent failure) and optional periodic performance summaries.

### Out of Scope

- Full web frontend (CLI/Streamlit only initially).
- Implementation of individual agents (SPEC-001–SPEC-007).
- Strategy or signal logic.

---

## 3. Functional Requirements

| ID | Requirement | Priority | Notes |
|----|-------------|----------|-------|
| FR-01 | Docker + docker-compose: define services for Redis, monitoring, and all agents; single command to bring up full stack | Must | Spec 8.1; 1.5 weeks |
| FR-02 | Redis available to all agents with host/port from env or compose; persistence and backup policy configurable | Must | SPEC-000 dependency |
| FR-03 | Dashboard: display PnL (from trade log or aggregated), agent health (read system:health:*), cost (LLM + execution), trade log, open positions | Must | Spec 8.2; 1 week; depends on Feature 4 for data |
| FR-04 | Dashboard technology: Grafana and/or Streamlit; CLI-first; optional Streamlit with light/dark themes (SPEC-000 NFR-06) | Should | 1 week |
| FR-05 | Documentation: setup (env, keys, Docker, first run), architecture (agent diagram, Redis schema ref to SPEC-000), contribution, API reference (key contracts) | Must | Spec 8.3; 1 week; all features |
| FR-06 | Alerts: Email/SMS/push for failures (Redis unavailable, OpenRouter > 5 min, drawdown safe mode, cascading agent failures, wallet nonce alert) and optional periodic performance summaries | Must | Spec 8.4; 0.5 weeks; depends on 8.2 for data |
| FR-07 | Hardware benchmark script and doc expected latencies (SPEC-000 FR-07) | Should | Validate latency budget |

---

## 4. Non-Functional Requirements

| ID | Requirement | Target | Notes |
|----|-------------|--------|-------|
| NFR-01 | System uptime | 99% (30-day rolling) | SPEC-000; deployment must support reliable host or cloud |
| NFR-02 | Minimum local deployment | Quad-core CPU, 8GB RAM, stable broadband | PRD §1.2 |
| NFR-03 | Accessibility | CLI-first; optional Streamlit; light/dark themes | SPEC-000 |
| NFR-04 | Security | No keys in images or docs; env/keystore only | SPEC-000 |

---

## 5. Data Model & Contracts

### Data Model

- **Reads (dashboard):** `system:health:*`, `learner:weights:current`, `learner:health`, `risk:portfolio` (optional), trade log (from Executor or aggregated store). No writes to agent keys; dashboard is read-only for monitoring.
- **Alert triggers:** Derived from SPEC-000 failure table (Redis down, OpenRouter > 5 min, drawdown, nonce, etc.) and agent health.

### API Contracts

- **Docker:** Compose file defines services; each agent may expose no port (internal) or a debug/metrics port. Redis port exposed for local dev or internal only; not public.
- **Streamlit (if used):** Local or bound host/port; auth optional (TBD). Endpoints: dashboard home, PnL, health, trade log, positions, cost.
- **Grafana (if used):** Data source for Redis or exported metrics; dashboards for health, PnL, cost.

### Events / Messages

- Alerts: outbound Email/SMS/push via configured provider (e.g. SendGrid, Twilio, webhook). Payload: alert type, message, timestamp. No Redis pub/sub required for alerts if dashboard/service polls and sends.

---

## 6. Edge Cases & Error Handling

| # | Scenario | Expected Behavior |
|----|----------|-------------------|
| 1 | Redis container down | Compose restart policy; agents reconnect per SPEC-000; alert emitted |
| 2 | Agent container crash | Restart policy; heartbeat stops; monitoring shows unhealthy; alert if 3x consecutive (SPEC-000) |
| 3 | Dashboard cannot read Redis | Show "disconnected" or cached last state; do not crash dashboard |
| 4 | Alert provider (Email/SMS) unreachable | Log failure; retry; do not block agent operations |
| 5 | Docker host resource exhaustion | Document min resources (8GB RAM); recommend monitoring; alert on OOM |

---

## 7. Acceptance Criteria

- **AC-01:** Given docker-compose up, when stack starts, then Redis and all agent services are running and agents can read/write Redis per SPEC-000.
- **AC-02:** Given dashboard is open, when agents are running, then PnL, agent health, cost, trade log, and positions are visible (read from Redis or Executor output).
- **AC-03:** Given a failure (e.g. Redis down, OpenRouter > 5 min), when detection triggers, then an alert is sent via configured channel (Email/SMS/push).
- **AC-04:** Given a new developer, when they follow setup docs, then they can run Docker, set env (no keys in repo), and run a full paper pipeline.
- **AC-05:** Given architecture docs, when read, then they reference SPEC-000 (Redis schema, latency, failure modes) and list all agents and their specs (SPEC-001–SPEC-008).
- **AC-06:** Given hardware benchmark script is run, when executed, then it documents expected latencies per component (SPEC-000).

---

## 8. Test Plan

### Unit Tests

- [ ] Compose file parses and all services have valid image/command.
- [ ] Alert payload builder produces correct message for each failure type.

### Integration Tests

- [ ] Docker Compose up: Redis accepts connections; at least one agent starts and writes heartbeat.
- [ ] Dashboard connects to Redis and displays mock health and trade log.
- [ ] Alert integration test: trigger condition (e.g. mock Redis down) and verify alert sent (or logged in test).

### E2E Tests

- [ ] Full stack up; run one paper cycle; dashboard shows trade log entry and agent health.
- [ ] Docs build or render (e.g. MkDocs or static site).

### Manual / Exploratory

- [ ] Onboarding: new dev follows setup and runs 500 paper trades (SPEC-000 gate).

---

## 9. Spec Mapping

| Spec | Relationship | Details |
|------|-------------|---------|
| SPEC-000: Architecture foundation | Depends on | Redis, failure table (alerts), NFRs (uptime, accessibility), latency doc |
| SPEC-001: Data acquisition pipeline | Blocks | Pipeline runs as container; monitoring reads its health |
| SPEC-002: Technical analyst agent | Blocks | TA runs as container |
| SPEC-003: Risk management agent | Blocks | Risk runs as container |
| SPEC-004: Trader/executor agent | Depends on | Dashboard shows PnL, trade log, positions from Executor; alerts for nonce/failures |
| SPEC-005: Narrative detection agent | Blocks | Narrative runs as container (optional) |
| SPEC-006: Meta-learner and backtester | Blocks | Learner runs as container; dashboard shows learner:health, weights, learning viz |
| SPEC-007: OpenRouter integration | Blocks | OpenRouter wrapper runs as service; alerts for > 5 min down |

All feature specs are deployed and monitored by SPEC-008; SPEC-008 does not implement agent logic, only packaging, dashboard, docs, and alerts.

---

## 10. Open Questions

| # | Question | Owner | Status |
|---|----------|-------|--------|
| 1 | Grafana vs Streamlit vs both for dashboard | Infra / Product | Open |
| 2 | Alert provider (SendGrid, Twilio, webhook) and config (no secrets in repo) | Infra | Open |
| 3 | Redis persistence (RDB/AOF) and backup schedule for production | Infra | Open |
| 4 | Whether to expose any agent HTTP/metrics ports for Prometheus/Grafana | Infra | Open |
