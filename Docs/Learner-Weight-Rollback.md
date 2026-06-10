# Learner Weight Rollback

Story 242 makes learner weight updates auditable and reversible. Every successful `MetaLearnerAgent` weight update writes a provenance entry to Redis `learner:weights:history` and SQLite `learner_weight_history`.

Rollback does not require a process restart.

## Roll Back By Update ID

```bash
PYTHONPATH=src python scripts/rollback_learner_weights.py --update-id <update_id>
```

## Roll Back By SQLite Row ID

```bash
PYTHONPATH=src python scripts/rollback_learner_weights.py --row-id <id>
```

The script reads SQLite first and falls back to Redis history for `update_id`. It restores the pre-update weight set to `learner:weights:current:{regime}` when the provenance entry has a regime, and always mirrors the restored weights to `learner:weights:current`.

The rollback itself appends a new provenance entry with `trigger=rollback`.

Cloud persistent-volume verification is pending until the Story 241 engine host is actually deployed. Once available, run a paper-mode weight update, redeploy/restart the engine host, and confirm `trades` plus `learner_weight_history` rows remain present in the mounted SQLite volume.
