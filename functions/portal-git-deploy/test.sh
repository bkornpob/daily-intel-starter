#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

PORTAL="$TMP/portal"
BARE="$TMP/origin.git"
EPDIR="$TMP/ep01"
mkdir -p "$PORTAL/docs" "$EPDIR"
echo "<h1>hello</h1>" > "$PORTAL/docs/index.html"
echo "<h1>lab1</h1>" > "$PORTAL/docs/silver-lab-1.html"
git init --bare -b main "$BARE" >/dev/null

echo "[test 1] Fail-closed when portal has no standalone .git and --init-if-needed false"
if "$ROOT/czone" portal-git-deploy --portal-root "$PORTAL" --render false --push false --verify-http false --dry-run false >/dev/null 2>&1; then
  echo "FAIL: expected PORTAL_NOT_STANDALONE_GIT"
  exit 1
fi

echo "[test 2] Init standalone repo, commit, push to bare origin, update publish-state.json"
"$ROOT/czone" portal-git-deploy \
  --portal-root "$PORTAL" \
  --episode-dir "$EPDIR" \
  --lab-num 1 \
  --init-if-needed true \
  --remote-url "$BARE" \
  --pages-url "https://your-user.github.io/silver-ai-red-teaming/" \
  --render false \
  --push true \
  --verify-http false \
  --dry-run false

test -d "$PORTAL/.git"
test -f "$EPDIR/publish-state.json"
grep -q "portal_commit_sha" "$EPDIR/publish-state.json"
grep -q "silver-lab-1.html" "$EPDIR/publish-state.json"

echo "[test 3] Idempotent second run -> working tree clean, skips duplicate commit"
OUT3="$("$ROOT/czone" portal-git-deploy \
  --portal-root "$PORTAL" \
  --render false \
  --push true \
  --verify-http false \
  --dry-run false)"
echo "$OUT3"
echo "$OUT3" | grep -q "committed=False"

echo "[PASS] portal-git-deploy self-tests passed!"
