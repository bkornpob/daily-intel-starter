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

exec ./czone "${ARGS[@]}"
