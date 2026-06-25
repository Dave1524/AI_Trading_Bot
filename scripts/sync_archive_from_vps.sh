#!/usr/bin/env bash
# Pull the live HL raw-event archive from the VPS to local for Track-A backtests.
#
# Read-only: rsyncs the VPS data/raw/ tree (trade/l2book/candle/oi per symbol/day)
# DOWN to the local repo. Never writes to the VPS. The live engine archives
# continuously since ~2026-06-14; local dev runs cover ~2026-03-22..06-12 (gappy).
#
# Usage:
#   scripts/sync_archive_from_vps.sh            # mirror the whole archive
#   scripts/sync_archive_from_vps.sh --dry-run  # show what would transfer
#
# Note: L2 is ~3 MB gz/day/symbol; a month of two symbols is ~360 MB gz. Pull a
# window with rsync --include filters if disk is tight (see commented example).
set -euo pipefail

VPS="${VPS_HOST:-root@138.201.88.30}"
REMOTE_DIR="${VPS_RAW_DIR:-/root/AI_Trading_Bot/data/raw/}"
LOCAL_DIR="${LOCAL_RAW_DIR:-$(cd "$(dirname "$0")/.." && pwd)/data/raw/}"

mkdir -p "$LOCAL_DIR"

# -a archive, -z compress, -h human, --partial resumable, --info=progress2
rsync -azh --partial --info=progress2 "$@" "$VPS:$REMOTE_DIR" "$LOCAL_DIR"

# Window-scoped pull (uncomment + edit dates to bound disk/bandwidth):
#   rsync -azh --partial --info=progress2 \
#     --include='*/' --include='2026-06-2[0-9].jsonl.gz' --include='*.manifest.json' \
#     --exclude='*' "$VPS:$REMOTE_DIR" "$LOCAL_DIR"

echo "Archive synced → $LOCAL_DIR"
