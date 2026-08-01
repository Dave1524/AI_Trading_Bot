# Brief: EntryReadinessCard — Figma S1 visual alignment
**Date:** 2026-06-30   **Verify:** `npm run test:ui` (+ manual visual check against Figma)

## Context (why)
`hl-readiness-state-machine` (shipped) gave the terminal an honest 9-state readiness
posture and a **dumb per-state renderer** (`EntryReadinessCard` + `readinessState.ts`
spec map). That work styled the card from the **design tokens listed in the brief**
(`--color-*`, Space Grotesk labels, JetBrains Mono values) but **never read the actual
Figma node** — so the card is token-accurate and behaviorally correct, but its layout,
spacing, and visual hierarchy are an interpretation of prose, not a match to the mockup.

This brief is the **visual layer only**: pull the Figma S1 design and align the existing
card to it, per state. **No backend, no data-contract, no logic changes** — those are
done and must not be touched.

## Design source
- Figma file: `RuwlHM52uFY7T2lRklPopz`
- Primary node: `58:2` — **S1 · In-Position**
- Confidence `(stub)` treatment: node `64:62` — match exactly
- Use **`/figma-use`** to read nodes (read-only — do NOT push anything back to Figma).
  Use **`/frontend-design`** for the card build.
- Pull sibling frames if the file contains them (the other readiness states: warming_up /
  armed / blocked / suppressed / watching / halt states). If only S1 exists, derive the
  flat-branch states from S1's visual language (same tokens, same row rhythm).

## Tokens (already in `frontend/index.css`)
`--color-bg #08111e`, `--color-panel`, `--color-surface-2 #162337`,
text `#e8f0ff / #8ea0bf / #7185a4`, success `#00c853`, danger `#ff5252`,
accent `#3b82f6`, accent-2 `#0ea5a4`, warning `#f59e0b`;
fonts Space Grotesk (uppercase labels) + JetBrains Mono (values).

## Acceptance criteria
- `EntryReadinessCard` renders match the Figma S1 design per state — badge, headline,
  row layout, spacing, type ramp, and tone colours — using the existing `--color-*`
  tokens and `Badge`/`Card` primitives (no hardcoded hex, no inline SVG).
- The **per-state contract is unchanged**: the card still reads `signals.readinessState`
  and the `READINESS_SPEC` map (`label / tone / headline / visibleRows`). Only the
  presentation of those rows changes — keep the card a dumb renderer.
- Confidence still shows the **`(stub)` marker** when `confidenceIsStub`, styled per
  node `64:62`; never rendered as a trustworthy number.
- `in_position` still **defers** to `PositionCommandCenter` (no signal headline) — the
  S1 frame is the in-position posture, so match its "entries paused" treatment.
- Tone map preserved: feed_stale/halted = danger; paused/blocked = warning;
  warming_up = accent; armed = success; suppressed = muted; watching = neutral;
  in_position = success.
- All existing `EntryReadinessCard.test.tsx` behavioral assertions still pass (badge
  label per state, no success badge over stale/suppressed, `(stub)` present, regime +
  active-now visible in flat-branch states). Update only **styling**, not behavior — if a
  test asserts a static class it may need a token swap, but never weaken a behavioral test.

## Files likely touched
- `frontend/components/hyperliquid/EntryReadinessCard.tsx` — markup / token alignment.
- `frontend/components/hyperliquid/readinessState.ts` — only if a label/headline string
  changes to match the mockup copy (the map stays the single source of presentation truth).
- Possibly extract small dumb sub-components if the Figma layout warrants (e.g. a header
  block, a row group) — keep one concept per file.
- No new sub-components with logic; no changes under `src/` or `frontend/schemas/`.

## Out of scope / do not touch
- The readiness **data contract** and `derive_readiness_state` (shipped in
  `hl-readiness-state-machine`) — backend, model, schema, allocator/regime reads.
- `PositionCommandCenter` / `EngineStateChip` internals (the in-position branch exists).
- The StrategyLeaderboard overflow fix (already shipped).
- Producing a real model confidence (we only style the stub marker).

## Preconditions / notes
- Depends on `hl-readiness-state-machine` being merged (the four fields + spec map exist).
- Aligns with the broader `fable-hl-terminal-redesign.md` effort — this is its
  readiness/posture visual slice; reuse any shared shell/token decisions made there.
- The 2 pre-existing `npm run test:ui` file failures (`App.test.tsx`, `api/client.test.ts`,
  `localStorage.getItem is not a function`) are unrelated env breakage — not introduced
  here, not this brief's job to fix.
- Isolation: `branch` (default). HL brief naming applies on push.

-> /clear then /implement
