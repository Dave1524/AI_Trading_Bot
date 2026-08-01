<!--
This template exists so the morning review is 30 seconds, not 30 minutes.
Every requirement must reach exactly one of three states before merge.
There is no fourth state called "the agent probably handled it."
-->

## Requirement

<!-- Spec / story / snag ID + link, and the brief this implements. -->

- **ID:**
- **Brief:** `.claude/briefs/<slug>.md`

## What changed

<!-- One paragraph, in terms of behaviour. Not a diff summary — the diff is right there. -->

## Evidence

<!--
"Tests pass" is not evidence. Paste the actual result line of each gate you ran.
Gate targets are defined in CLAUDE.md ## Verification.
-->

| Gate | Command | Result |
| --- | --- | --- |
| verify | `make test-hl` (HL) / `make test` (PM) | |
| e2e | `make test-e2e` | |
| lint | `make lint` | |
| typecheck | `make typecheck` (frontend diffs only) | |
| harness | `python scripts/run_backtest.py …` (strategy/edge only) | n/a |

## Closure

Every requirement in the brief is in exactly one of these states. Tick all that apply,
and make sure nothing in the brief is missing from all three.

- [ ] **Implemented and verified** — covered by a test that fails without the change.
- [ ] **Explicitly dropped** — listed below with the reason it is no longer wanted.
- [ ] **Deferred** — listed below with a link to where it is now tracked.
- [ ] I have re-read the brief's acceptance criteria and each one is accounted for above.

## Deferred / dropped items

<!-- "None" is a valid answer. Blank is not. -->

| Item | Why | Tracked where |
| --- | --- | --- |
| | | |

## Risk

- **Changes live trading behaviour?** yes / no
- If yes — what could go wrong on the live book, and what bounds it:
