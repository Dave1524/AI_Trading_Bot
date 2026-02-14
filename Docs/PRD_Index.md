# PRD Index — PolyScalper AI

Use the **split PRDs** for spec writing to keep context small and focused.

| Document | Use when writing specs for |
| --- | --- |
| **[Strategy PRD](PolyScalper_Strategy_PRD.md)** | Alpha hypotheses, Strategy Signal Contract, PA/Wyckoff playbook, cost/fee/spread/fill model, CLOB replay backtester, liquidity rules, break-even and EV |
| **[Architecture PRD](PolyScalper_Architecture_PRD.md)** | Agents, data pipeline, Redis, Executor/CLOB, Risk, Meta-Learner, OpenRouter, Docker/monitoring, failure modes, NFRs, roadmap, Appendix (keys, config) |
| **[Testing_Strategy](Testing_Strategy.md)** | Testing approach, gate types, phase-by-phase UAT framework; gate-specific scenarios built when each phase is reached |
| **[Integration_Technical_Document](Integration_Technical_Document.md)** | System flows, sequence diagrams, integration map, failure cascade; bridges specs and implementation |
| **[Developer_Setup_Guide](Developer_Setup_Guide.md)** | Prerequisites, env vars, local setup, Docker, running tests; onboarding for new developers |
| **[ADRs](ADRs/README.md)** | Architecture Decision Records (Redis, message-driven, paper mode, LLM off critical path) |

The combined **[PolyScalper_AI_PRD_v2.md](PolyScalper_AI_PRD_v2.md)** remains the single source of truth; Strategy and Architecture PRDs are derived from it for efficient spec workflow.
