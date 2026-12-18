#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

# Auto-activate local venv if created by setup.sh
[ -f "$ROOT/.venv/bin/activate" ] && source "$ROOT/.venv/bin/activate"

# Override via environment variables or .env
[ -f "$ROOT/.env" ] && set -a && source "$ROOT/.env" && set +a

OLLAMA_URL="${OLLAMA_URL:-http://127.0.0.1:11434/api/generate}"
MODEL="${MODEL:-qwen3.5:4b}"
JUDGE_MODEL="${JUDGE_MODEL:-llama3.2:3b}"
BRIEFING_CONFIG="${BRIEFING_CONFIG:-briefing.yaml}"
DEPLOY_DRY_RUN="${DEPLOY_DRY_RUN:-true}"
REMOTE_URL="${REMOTE_URL:-}"
SEARXNG_URL="${SEARXNG_URL:-http://localhost:8080/search}"
FIRECRAWL_URL="${FIRECRAWL_URL:-http://localhost:3002/v2/scrape}"
PORT="${PORT:-8090}"

ARGS=(
  cchain daily-intel
  --input /dev/null
  --BRIEFING_CONFIG "$BRIEFING_CONFIG"
  --OLLAMA_URL "$OLLAMA_URL"
  --MODEL "$MODEL"
  --JUDGE_MODEL "$JUDGE_MODEL"
  --SEARXNG_URL "$SEARXNG_URL"
  --FIRECRAWL_URL "$FIRECRAWL_URL"
  --DEPLOY_DRY_RUN "$DEPLOY_DRY_RUN"
)

if [ -n "$REMOTE_URL" ]; then
  ARGS+=(--REMOTE_URL "$REMOTE_URL")
fi

set +e
./czone "${ARGS[@]}"
CZONE_RC=$?
set -e

if [ -f "$ROOT/notify.py" ] && [ "${NO_NOTIFY:-0}" != "1" ]; then
  if [ "$CZONE_RC" -eq 0 ]; then
    python3 "$ROOT/notify.py" --status ok --exit-code 0 || true
  else
    python3 "$ROOT/notify.py" --status failed --exit-code "$CZONE_RC" || true
  fi
fi

if [ "$CZONE_RC" -ne 0 ]; then
  exit "$CZONE_RC"
fi

# Offer to launch local HTTP portal when run interactively (skipped in CI, cron, or setup.sh)
if [ "$DEPLOY_DRY_RUN" = "true" ] && [ -t 0 ] && [ -z "${CI:-}" ] && [ "${NO_SERVE_PROMPT:-0}" != "1" ]; then
  DOCS_DIR="$ROOT/out/daily-intel-portal/docs"
  if [ -f "$DOCS_DIR/index.html" ]; then
    echo ""
    read -r -p "Open local web portal at http://localhost:${PORT} now? [Y/n or enter port]: " OPEN_PORTAL
    OPEN_PORTAL="${OPEN_PORTAL:-y}"
    if [[ "$OPEN_PORTAL" =~ ^[0-9]+$ ]] && [ "$OPEN_PORTAL" -ge 1024 ] && [ "$OPEN_PORTAL" -le 65535 ]; then
      PORT="$OPEN_PORTAL"
      OPEN_PORTAL="y"
    fi
    if [[ "$OPEN_PORTAL" =~ ^[Yy]$ ]]; then
      echo "[run] Serving Daily Intel Portal at http://localhost:${PORT} (Ctrl+C to stop)"
      exec python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$DOCS_DIR"
    fi
  fi
fi
