#!/usr/bin/env bash
# A-09 OWNER-APPROVED CLEANUP PLAN: prepared, NOT executed.
#
# Provenance (independent audit, 2026-11-30): ~/.avatar_v2/managed_assets.json was created on
# 2026-11-27 18:54 UTC by implementation-team pytest runs that did not isolate HOME. In
# tests/test_sprint10_acceptance.py the journey fixture redirected 15 desktop paths but not
# MANAGED_ASSETS_PATH; that is fixed on fix/final-audit-remediation-20261130.
# All 52 records are keyed by /tmp/pytest-of-jd/... paths, and none is a genuine owner asset.
# The candidate UI shows 0 items for them and no JS errors; the records only persist.
#
# Run ONLY after the owner approves, with Avatar V2 closed. The script:
#   1. refuses to run if the registry changed since the audit (hash pin);
#   2. keeps a timestamped byte-for-byte backup next to the original;
#   3. removes ONLY records whose key starts with /tmp/pytest-of- and asserts exactly 52 were removed;
#   4. replaces the file atomically. It never deletes or detaches any owner media file.
set -euo pipefail
F="$HOME/.avatar_v2/managed_assets.json"
EXPECTED_SHA256=6d996af61b735a7fd51b4dfcef067db33de5eeb471b86e93986383093e5057b3
if pgrep -f "dist/AvatarV2/AvatarV2" >/dev/null 2>&1; then
  echo "Close Avatar V2 first." >&2; exit 1
fi
actual=$(sha256sum "$F" | cut -d' ' -f1)
if [ "$actual" != "$EXPECTED_SHA256" ]; then
  echo "Registry changed since the audit ($actual); re-inspect before any cleanup." >&2; exit 1
fi
backup="$F.pre-a09-cleanup-$(date +%Y%m%d-%H%M%S)"
cp -p "$F" "$backup"
python3 - "$F" <<'PY'
import json, os, sys, tempfile
path = sys.argv[1]
data = json.load(open(path, encoding="utf-8"))
keep = {k: v for k, v in data.items() if not str(k).startswith("/tmp/pytest-of-")}
removed = len(data) - len(keep)
assert removed == 52, f"expected 52 test records, found {removed}; aborting without changes"
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".managed_assets.", suffix=".tmp")
with os.fdopen(fd, "w", encoding="utf-8") as fh:
    json.dump(keep, fh, indent=2)
    fh.flush()
    os.fsync(fh.fileno())
os.replace(tmp, path)
print(f"removed {removed} test records; kept {len(keep)} records")
PY
echo "Backup kept at $backup"
