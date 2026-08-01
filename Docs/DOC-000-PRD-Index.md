# DOC-000: PRD Index — PolyScalper AI

Master index for project documentation. All core docs use the **DOC-XXX** numbering scheme (aligned with SPEC-XXX and STRAT-XXX).

## Document Index

| Code | Document | Purpose |
|------|----------|---------|
| **DOC-000** | [PRD Index](DOC-000-PRD-Index.md) | This file — master doc index |
| **DOC-001** | [PolyScalper AI PRD v2](DOC-001-PolyScalper_AI_PRD_v2.md) | Full product requirements (single source of truth) |
| **DOC-002** | [Architecture PRD](DOC-002-PolyScalper_Architecture_PRD.md) | Agents, pipeline, Redis, NFRs, failure modes, config |
| **DOC-003** | [Strategy PRD](DOC-003-PolyScalper_Strategy_PRD.md) | Alpha hypotheses, signal contract, playbook, cost/edge, liquidity |
| **DOC-004** | [Development Plan](DOC-004-Development_Plan.md) | Contracts registry, phase gates, implementation log, shared infra |
| **DOC-005** | [Roadmap](DOC-005-Roadmap.md) | Phase order, gates, dependencies |
| **DOC-006** | [Testing Strategy](DOC-006-Testing_Strategy.md) | Gate types, UAT framework, coverage |
| **DOC-007** | [Integration Technical Document](DOC-007-Integration_Technical_Document.md) | System flows, sequence diagrams, failure cascade |
| **DOC-008** | [Developer Setup Guide](DOC-008-Developer_Setup_Guide.md) | Prerequisites, env, Docker, running tests |
| **DOC-009** | [Lessons Learned](DOC-009-Lessons_Learned.md) | Per-spec learnings (read at session start; update at end) |
| **DOC-010** | [Snag List](DOC-010-Snag_List.md) | Open issues, tech debt, deviations |
| **DOC-011** | [Phase 1 UAT](UAT/DOC-011-Phase1-UAT.md) | Phase 1 UAT runbook and scenarios |
| **DOC-012** | [Phase 1 UAT Log](UAT/DOC-012-Phase1-UAT-Log.md) | Phase 1 UAT outcomes log |
| **DOC-017** | [Improvement Development Plan](DOC-017-Improvement-Development-Plan.md) | Phase 5 hardening (fix now) and post-MVP backlog |
| **DOC-019** | [Readiness Checklist](DOC-019-Readiness-Checklist.md) | Snag list, config, keys, wallet, security — go-live runbook |
| **DOC-020** | [Terminal Launcher & TUI](DOC-020-Terminal-Launcher-TUI.md) | `start.sh` launcher and `tui_dashboard.py` live monitoring dashboard |
| — | [Architecture_Specs](Architecture_Specs/README.md) | SPEC-000 through SPEC-008 (agents, pipeline, infra) |
| — | [Strategy_Specs](Strategy_Specs/README.md) | STRAT-001 through STRAT-008 (Polymarket signal contract/playbook/metrics; STRAT-006–008 HL 15m/1h middle book, Net-Edge Reset C3, DRAFT — awaiting sign-off) |
| — | [Research_Specs](Research_Specs/RESEARCH-001-meta-labeling-research-factory.md) | RESEARCH-001 meta-labeling research factory (governing HL quant overhaul: info-driven sampling, triple-barrier net-of-fee labels, CPCV, DSR/PF/ruin promotion gate) |
| — | [ADRs](ADRs/README.md) | Architecture Decision Records (ADR-001 … ADR-005) |
| — | [Reference/DoopieCash-Method](Reference/DoopieCash-Method.md) | External trading-method reference (DoopieCash _Traden doe je zo!_) — encodable risk/stop/TP rules for exit-engine & risk work |

## Use When Writing Specs

| Document | Use when writing specs for |
| --- | --- |
| **[DOC-003 Strategy PRD](DOC-003-PolyScalper_Strategy_PRD.md)** | Alpha hypotheses, Strategy Signal Contract, PA/Wyckoff playbook, cost/fee/spread/fill model, CLOB replay backtester, liquidity rules, break-even and EV |
| **[DOC-002 Architecture PRD](DOC-002-PolyScalper_Architecture_PRD.md)** | Agents, data pipeline, Redis, Executor/CLOB, Risk, Meta-Learner, OpenRouter, Docker/monitoring, failure modes, NFRs, roadmap, Appendix (keys, config) |
| **[DOC-006 Testing Strategy](DOC-006-Testing_Strategy.md)** | Testing approach, gate types, phase-by-phase UAT framework; gate-specific scenarios built when each phase is reached |
| **[DOC-007 Integration Technical Document](DOC-007-Integration_Technical_Document.md)** | System flows, sequence diagrams, integration map, failure cascade; bridges specs and implementation |
| **[DOC-008 Developer Setup Guide](DOC-008-Developer_Setup_Guide.md)** | Prerequisites, env vars, local setup, Docker, running tests; onboarding for new developers |
| **[DOC-017 Improvement Development Plan](DOC-017-Improvement-Development-Plan.md)** | Phase 5 hardening (fix-now tasks) and post-MVP backlog when planning sign-off or future work |

The combined **DOC-001** ([PolyScalper_AI_PRD_v2](DOC-001-PolyScalper_AI_PRD_v2.md)) remains the single source of truth; DOC-002 and DOC-003 are derived from it for efficient spec workflow.
