#!/usr/bin/env bash
set -euo pipefail

# Daily Intel Starter — Tier 3 Private Local-Only Setup Wizard
# No GitHub account required. Configures .env, installs lightweight deps, runs a first briefing,
# and optionally serves the static portal on http://localhost:8090.
#
# Usage:
#   ./setup.sh            # Interactive wizard (Enter = Quick No-LLM setup)
#   ./setup.sh --quick    # Non-interactive Quick Setup (No-LLM snippet mode)
#   ./setup.sh --ollama   # Non-interactive Local Ollama setup
#   ./setup.sh --serve    # Start local HTTP portal at http://localhost:8090

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

PORT="${PORT:-8090}"
MODE=""
AUTO_RUN=""
AUTO_SERVE=""

for arg in "$@"; do
  case "$arg" in
    --quick)   MODE="1"; AUTO_RUN="y"; AUTO_SERVE="n" ;;
    --ollama)  MODE="3"; AUTO_RUN="y"; AUTO_SERVE="n" ;;
    --serve)   MODE="serve" ;;
    -h|--help)
      echo "Usage: ./setup.sh [--quick | --ollama | --serve]"
      exit 0
      ;;
  esac
done

serve_portal() {
  local docs_dir="$ROOT/out/daily-intel-portal/docs"
  if [ ! -f "$docs_dir/index.html" ]; then
    echo "[setup] Portal not built yet — run ./run.sh first." >&2
    exit 1
  fi
  echo "[setup] Serving Daily Intel Portal at http://localhost:${PORT} (Ctrl+C to stop)"
  exec python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$docs_dir"
}

if [ "$MODE" = "serve" ]; then
  serve_portal
fi

echo "============================================================"
echo "  DAILY INTEL STARTER — Private Local-Only Setup Wizard"
echo "============================================================"

# 1. Python venv + lightweight dependencies
if [ ! -d "$ROOT/.venv" ]; then
  echo "[setup] Creating virtual environment (.venv)..."
  python3 -m venv "$ROOT/.venv"
fi
# shellcheck disable=SC1091
source "$ROOT/.venv/bin/activate"
echo "[setup] Installing lightweight dependencies (requirements.txt)..."
pip install -q -r "$ROOT/requirements.txt"

# 2. Choose LLM backend
if [ -z "$MODE" ]; then
  echo ""
  echo "Choose your LLM mode:"
  echo "  [1] Quick Setup — No LLM (Snippet Mode, instant, 0 keys)  [Default]"
  echo "  [2] Cloud Free-Tier Key (Google AI Studio / OpenRouter / Groq — auto-detected)"
  echo "  [3] Local Ollama (100% private, no cloud)"
  echo "  [4] Local Ollama + Hermes Agent-Stack (Full Sanctum)"
  echo ""
  read -r -p "Select [1-4] (Enter = 1): " MODE
  MODE="${MODE:-1}"
fi

OLLAMA_URL="http://127.0.0.1:1"
MODEL="none"
JUDGE_MODEL="none"
LLM_API_KEY=""
PROVIDER_LABEL="No-LLM (Snippet Mode)"

case "$MODE" in
  1)
    PROVIDER_LABEL="Quick Setup — No LLM (Snippet Mode)"
    ;;
  2)
    read -r -s -p "Paste your API key (Google AI Studio AQ.*/AIza*, OpenRouter sk-or-*, Groq gsk_*): " LLM_API_KEY
    echo ""
    if [ -z "$LLM_API_KEY" ]; then
      echo "[setup] Empty key entered — falling back to Quick Setup (No LLM)."
    else
      case "$LLM_API_KEY" in
        sk-or-*)
          PROVIDER_LABEL="OpenRouter (free tier)"
          OLLAMA_URL="https://openrouter.ai/api/v1/chat/completions"
          MODEL="openrouter/free"
          JUDGE_MODEL="openrouter/free"
          ;;
        gsk_*)
          PROVIDER_LABEL="Groq (free tier)"
          OLLAMA_URL="https://api.groq.com/openai/v1/chat/completions"
          MODEL="openai/gpt-oss-120b"
          JUDGE_MODEL="openai/gpt-oss-20b"
          ;;
        AIza*|AQ.*)
          PROVIDER_LABEL="Google AI Studio (Gemini)"
          OLLAMA_URL="https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
          MODEL="gemini-3.5-flash-lite"
          JUDGE_MODEL="gemini-3.5-flash-lite"
          ;;
        sk-*)
          PROVIDER_LABEL="OpenAI"
          OLLAMA_URL="https://api.openai.com/v1/chat/completions"
          MODEL="gpt-4o-mini"
          JUDGE_MODEL="gpt-4o-mini"
          ;;
        *)
          PROVIDER_LABEL="OpenRouter (default)"
          OLLAMA_URL="https://openrouter.ai/api/v1/chat/completions"
          MODEL="openrouter/free"
          JUDGE_MODEL="openrouter/free"
          ;;
      esac
    fi
    ;;
  3|4)
    PROVIDER_LABEL="Local Ollama"
    OLLAMA_URL="http://127.0.0.1:11434/api/generate"
    MODEL="qwen3.5:4b"
    JUDGE_MODEL="llama3.2:3b"
    if curl -fsS -m 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
      echo "[setup] Local Ollama detected at http://127.0.0.1:11434"
    else
      echo "[setup] WARNING: Local Ollama is not responding on http://127.0.0.1:11434."
      echo "        Install/start Ollama (https://ollama.com) and run:"
      echo "        ollama pull qwen3.5:4b && ollama pull llama3.2:3b"
    fi
    if [ "$MODE" = "4" ]; then
      PROVIDER_LABEL="Local Ollama + Hermes Agent-Stack (Sanctum)"
      if command -v hermes >/dev/null 2>&1; then
        echo "[setup] Hermes CLI detected: $(command -v hermes)"
      else
        echo "[setup] Hermes CLI not found yet — see docs/SANCTUM_UPGRADE.md to add the 4-role agent-stack."
      fi
    fi
    ;;
  *)
    echo "[setup] Unknown option '$MODE' — defaulting to Quick Setup (No LLM)."
    ;;
esac

# 3. Write private .env (gitignored, chmod 600)
cat <<EOF > "$ROOT/.env"
# Generated by setup.sh — Private Local-Only Mode (gitignored)
DEPLOY_DRY_RUN=true
OLLAMA_URL=${OLLAMA_URL}
MODEL=${MODEL}
JUDGE_MODEL=${JUDGE_MODEL}
LLM_API_KEY=${LLM_API_KEY}
BRIEFING_CONFIG=briefing.yaml
EOF
chmod 600 "$ROOT/.env"

echo ""
echo "[setup] Saved .env (mode: ${PROVIDER_LABEL}, DEPLOY_DRY_RUN=true)"

# 4. Run first briefing now?
if [ -z "$AUTO_RUN" ]; then
  read -r -p "Run your first local briefing now? [Y/n]: " AUTO_RUN
  AUTO_RUN="${AUTO_RUN:-y}"
fi

if [[ "$AUTO_RUN" =~ ^[Yy]$ ]]; then
  echo "[setup] Running ./run.sh ..."
  "$ROOT/run.sh"
fi

# 5. Serve local HTTP portal?
if [ -z "$AUTO_SERVE" ]; then
  read -r -p "Start local portal server on http://localhost:${PORT} now? [Y/n]: " AUTO_SERVE
  AUTO_SERVE="${AUTO_SERVE:-y}"
fi

if [[ "$AUTO_SERVE" =~ ^[Yy]$ ]]; then
  serve_portal
else
  echo ""
  echo "[setup] Done! Useful commands:"
  echo "  ./run.sh             # Refresh your local briefing"
  echo "  ./setup.sh --serve   # Open portal at http://localhost:${PORT}"
fi
