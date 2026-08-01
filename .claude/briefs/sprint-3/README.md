# Sprint 3 — Brief Breakdown

**Source:** [Notion Sprint 3 — Regime Classifier + Narrative RAG (no Orchestrator)](https://app.notion.com/p/Feature-Sprint-3-Regime-Classifier-Narrative-RAG-no-Orchestrator-3538d7681ede81a6bfe5f0b708158bf3)  
**Date:** 2026-06-05  
**Verdict:** `split` — 4 final stories (originally 3)  
**Recommended order:** `231 -> 232 -> 233a -> 233b`

## Final stories

| ID | Title | Track | Effort | Depends on | Brief |
|---|---|---|---|---|---|
| 231 | Regime Classifier service (replaces proposed HLOrchestratorAgent) | HL | M | — | [story-231-hl-regime-classifier.md](story-231-hl-regime-classifier.md) |
| 232 | Regime-aware MetaLearner weight profiles (AGT-09) | Polymarket | M | — | [story-232-regime-aware-metalearner.md](story-232-regime-aware-metalearner.md) |
| 233a | OpenRouter complete_with_tools primitive + tool registry + cost-per-decision key | Polymarket | M | — | [story-233a-openrouter-tools-primitive.md](story-233a-openrouter-tools-primitive.md) |
| 233b | Bounded RAG loop + NarrativeAgent wiring + cost-per-decision metric (AGT-08) | Polymarket | L | 233a | [story-233b-bounded-rag-loop-narrative-wiring.md](story-233b-bounded-rag-loop-narrative-wiring.md) |

## Why split (verdict rationale)

Two of the three stories (231 Regime Classifier, 232 Regime-aware MetaLearner) are genuinely single cohesive vertical slices and must stay whole — splitting either would manufacture a dead-code intermediate PR (an unused key helper or an unused classifier with no reader/writer), which is busywork, not a deliverable. Only Story 233 (Narrative RAG + tool use) warrants a split. It is the one story the scoping agent flagged as `splittable`, it is the only L-effort item, it touches the widest surface (6 modify + 4 create files spanning two distinct subsystems — the openrouter SDK-isolation layer and the narrative layer), and it has a clean fault line: a behavior-neutral, reusable LLM tool-calling primitive (complete_with_tools + tools.py + cost key — additive, existing complete() path untouched, zero runtime change) versus the live-flipping bounded RAG loop whose 4-branch neutral-fallback matrix (cap mid-loop / timeout / turn-limit / parse-failure) carries the real reviewer cognitive load and silently degrades narrative to neutral if any branch is wrong. Splitting 233 into 233a (foundation) -> 233b (wiring) lets the risk-free primitive land first and gives the loop PR a tested base, concentrating review on the failure-safe semantics the repo mandates. The decisive cross-story fact, verified against code: Story 232 reads system:regime:current (Polymarket key, already in KEY_REGISTRY and already read at learner_agent.py:92/149) while Story 231 writes a brand-new HL key regime:current:{symbol} that exists nowhere in the repo today and ships with zero readers — so the two are on different tracks with NO code coupling in either direction within this sprint. The learner is already regime-aware in its math layer (weight_updater.py REGIME_BASELINES + regime param at lines 12/74, untouched by 232), so 232 is pure storage routing. Net result: 4 balanced stories, not count inflation — three independent foundations that can run in parallel plus one dependent wiring PR.

## Sprint shape & dependencies

Dependency graph: 233a -> 233b is the only hard edge. 231, 232, and 233a are mutually independent and can be built in parallel (different tracks/subsystems, only soft-shared file is src/redis_layer/keys.py + KEY_REGISTRY where all edits are purely additive — rebase-check only, no logical collision). 231 (HL) and 232 (Polymarket) are confirmed independent by code: 232 consumes the already-shipped Polymarket system:regime:current; 231 produces a net-new HL regime:current:{symbol} with zero readers on first ship (its future consumer would be a regime-aware HL MetaLearner, out of this sprint). Cross-track boundary is respected: 231 lives in src/strategy + src/agents (neutral, no contracts/venues imports); 232 and 233* are Polymarket-only with no HL/domain imports. The split keeps every brief to one comfortable, independently-reviewable, independently-testable PR: 231 ~300 LOC across 2 src + 2 test files; 232 two production files (keys.py additive + learner_agent.py routing) + 1 new test; 233a additive openrouter primitive + tools.py + 2 test files with zero runtime change; 233b one ~100-line RAG loop module + agent wiring + config flag + 1 test file, flipping rag_enabled=true on merge. Why this shape and not keep-3: 233 as a single brief would force a reviewer to hold both the SDK-isolation primitive AND the failure-safe loop matrix AND the agent integration seam in one sitting at the upper bound of L — the split isolates the only high-cognitive-load, runtime-flipping part (233b) behind a tested foundation (233a). Why not split 231/232: their acceptance criteria are facets of one change with no seam where half ships usefully, and their isolated units (key helpers, pure classifier) are dead code alone.

## Superseded drafts

These flat drafts in `.claude/briefs/` are superseded by the briefs above and can be archived:

- `hlstory231regimeclassifier.md` -> `story-231-*` (kept whole)
- `story232regimeawaremetalearner.md` -> `story-232-*` (kept whole)
- `story233narrativeragtooluse.md` -> split into `story-233a-*` + `story-233b-*`
