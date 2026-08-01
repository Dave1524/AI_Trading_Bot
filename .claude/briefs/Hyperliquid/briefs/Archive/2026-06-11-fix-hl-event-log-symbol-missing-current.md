# Current task: HLEventLogEntry missing `symbol` — entire dashboard blank

Full brief: `.claude/briefs/fix-hl-event-log-symbol-missing.md`

## One line

`HLEventLogEntry` Pydantic model is missing `symbol: str`. Pydantic strips it on serialization → Zod rejects the entire snapshot → store never populates → all dashboard fields show "–".

## Root cause

Commit `f080a9f` added `symbol: z.string()` to `hlEventLogEntrySchema` in the frontend but did not add `symbol: str` to the backend `HLEventLogEntry` Pydantic model. All builder functions write `"symbol"` into the raw dicts, but FastAPI/Pydantic drops unknown fields when it serializes `list[HLEventLogEntry]`.

## Fix

Add `symbol: str` to `HLEventLogEntry` in `src/dashboard_api/models/hl_terminal_models.py:73` (after `timestamp: int`). One line. No frontend change needed.
