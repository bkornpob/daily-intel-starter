#!/usr/bin/env bash
set -euo pipefail

# Daily Intel Starter — Tier 3 Private Local-Only Setup Wizard
# No GitHub account required. Configures .env, installs lightweight deps, runs a first briefing,
# and optionally serves the static portal on http://localhost:8090.
# Re-run ./setup.sh anytime to switch LLM modes without losing briefing.yaml or past briefings.
#
# Usage:
#   ./setup.sh            # Interactive wizard (Enter = Quick No-LLM setup)
#   ./setup.sh --quick    # Non-interactive Quick Setup (No-LLM snippet mode)
#   ./setup.sh --ollama   # Non-interactive Local Ollama setup
#   ./setup.sh --serve    # Start local HTTP portal at http://localhost:8090

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [ -z "${PORT:-}" ] && [ -f "$ROOT/.env" ]; then
  SAVED_PORT="$(grep -E '^PORT=' "$ROOT/.env" | tail -n 1 | cut -d= -f2- || true)"
  [ -n "$SAVED_PORT" ] && PORT="$SAVED_PORT"
fi
PORT="${PORT:-8090}"
MODE=""
AUTO_RUN=""
AUTO_SERVE=""
NON_INTERACTIVE="false"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --quick)   MODE="1"; AUTO_RUN="y"; AUTO_SERVE="n"; NON_INTERACTIVE="true" ;;
    --ollama)  MODE="3"; AUTO_RUN="y"; AUTO_SERVE="n"; NON_INTERACTIVE="true" ;;
    --serve)   MODE="serve" ;;
    --port)
      shift
      if [[ "${1:-}" =~ ^[0-9]+$ ]] && [ "$1" -ge 1024 ] && [ "$1" -le 65535 ]; then
        PORT="$1"
      else
        echo "[setup] Invalid port '${1:-}' (use 1024-65535)" >&2
        exit 1
      fi
      ;;
    -h|--help)
      echo "Usage: ./setup.sh [--quick | --ollama | --serve] [--port 8090]"
      exit 0
      ;;
  esac
  shift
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

configure_local_ollama() {
  OLLAMA_URL="http://127.0.0.1:11434/api/generate"
  MODEL="qwen3.5:4b"
  JUDGE_MODEL="llama3.2:3b"

  # 1. Check if ollama binary is installed
  if ! command -v ollama >/dev/null 2>&1; then
    echo "[setup] Ollama is not installed on this machine."
    if [ "$NON_INTERACTIVE" = "false" ] && [ "$(uname -s)" = "Linux" ]; then
      read -r -p "Install Ollama now via official script (https://ollama.com/install.sh)? [y/N]: " DO_INSTALL
      if [[ "${DO_INSTALL:-n}" =~ ^[Yy]$ ]]; then
        curl -fsSL https://ollama.com/install.sh | sh
      else
        echo "[setup] Skipped install. Install Ollama from https://ollama.com and re-run ./setup.sh."
        return 0
      fi
    else
      echo "        Install Ollama from https://ollama.com/download and re-run ./setup.sh."
      return 0
    fi
  fi

  # 2. Ensure Ollama server is reachable on 127.0.0.1:11434
  if ! curl -fsS -m 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    echo "[setup] Ollama is installed but not running on http://127.0.0.1:11434."
    if [ "$NON_INTERACTIVE" = "false" ]; then
      read -r -p "Start 'ollama serve' in the background now? [Y/n]: " DO_START
      if [[ "${DO_START:-y}" =~ ^[Yy]$ ]]; then
        nohup ollama serve >/tmp/ollama-serve.log 2>&1 &
        for _ in $(seq 1 10); do
          curl -fsS -m 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break
          sleep 1
        done
      fi
    fi
  fi

  if ! curl -fsS -m 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    echo "[setup] WARNING: Ollama still not reachable — keeping defaults ($MODEL / $JUDGE_MODEL)."
    return 0
  fi

  echo "[setup] Local Ollama detected at http://127.0.0.1:11434"

  # 3. List installed models via `ollama list`
  mapfile -t INSTALLED_MODELS < <(ollama list 2>/dev/null | awk 'NR>1 && $1 != "" {print $1}')

  if [ "${#INSTALLED_MODELS[@]}" -eq 0 ]; then
    echo "[setup] No local Ollama models pulled yet."
    if [ "$NON_INTERACTIVE" = "false" ]; then
      read -r -p "Pull default models now (qwen3.5:4b + llama3.2:3b)? [Y/n]: " DO_PULL
      if [[ "${DO_PULL:-y}" =~ ^[Yy]$ ]]; then
        ollama pull qwen3.5:4b
        ollama pull llama3.2:3b
      fi
    fi
    return 0
  fi

  # Find sensible defaults among installed models
  local def_writer_idx=1
  local def_judge_idx=1
  for i in "${!INSTALLED_MODELS[@]}"; do
    local idx=$((i + 1))
    if [ "${INSTALLED_MODELS[$i]}" = "qwen3.5:4b" ]; then
      def_writer_idx="$idx"
    fi
    if [ "${INSTALLED_MODELS[$i]}" = "llama3.2:3b" ]; then
      def_judge_idx="$idx"
    fi
  done

  if [ "$NON_INTERACTIVE" = "true" ]; then
    MODEL="${INSTALLED_MODELS[$((def_writer_idx - 1))]}"
    JUDGE_MODEL="${INSTALLED_MODELS[$((def_judge_idx - 1))]}"
    echo "[setup] Auto-selected local models: writer=${MODEL}, judge=${JUDGE_MODEL}"
    return 0
  fi

  echo ""
  echo "Available local Ollama models (ollama list):"
  for i in "${!INSTALLED_MODELS[@]}"; do
    printf "  [%d] %s\n" "$((i + 1))" "${INSTALLED_MODELS[$i]}"
  done
  echo "  [0] Pull default models (qwen3.5:4b + llama3.2:3b)"
  echo ""

  read -r -p "Select Writer model [0-${#INSTALLED_MODELS[@]}] (Enter = ${def_writer_idx}: ${INSTALLED_MODELS[$((def_writer_idx - 1))]}): " W_CHOICE
  W_CHOICE="${W_CHOICE:-$def_writer_idx}"
  if [ "$W_CHOICE" = "0" ]; then
    ollama pull qwen3.5:4b
    ollama pull llama3.2:3b
    MODEL="qwen3.5:4b"
    JUDGE_MODEL="llama3.2:3b"
    return 0
  elif [[ "$W_CHOICE" =~ ^[0-9]+$ ]] && [ "$W_CHOICE" -ge 1 ] && [ "$W_CHOICE" -le "${#INSTALLED_MODELS[@]}" ]; then
    MODEL="${INSTALLED_MODELS[$((W_CHOICE - 1))]}"
  else
    MODEL="${INSTALLED_MODELS[$((def_writer_idx - 1))]}"
  fi

  read -r -p "Select Judge model  [1-${#INSTALLED_MODELS[@]}] (Enter = ${def_judge_idx}: ${INSTALLED_MODELS[$((def_judge_idx - 1))]}): " J_CHOICE
  J_CHOICE="${J_CHOICE:-$def_judge_idx}"
  if [[ "$J_CHOICE" =~ ^[0-9]+$ ]] && [ "$J_CHOICE" -ge 1 ] && [ "$J_CHOICE" -le "${#INSTALLED_MODELS[@]}" ]; then
    JUDGE_MODEL="${INSTALLED_MODELS[$((J_CHOICE - 1))]}"
  else
    JUDGE_MODEL="${INSTALLED_MODELS[$((def_judge_idx - 1))]}"
  fi

  echo "[setup] Selected local models: writer=${MODEL} | judge=${JUDGE_MODEL}"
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
  echo "  [3] Local Ollama (100% private, pick from installed models)"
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
    configure_local_ollama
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
PORT=${PORT}
EOF
chmod 600 "$ROOT/.env"

echo ""
echo "[setup] Saved .env (mode: ${PROVIDER_LABEL}, model: ${MODEL}, judge: ${JUDGE_MODEL})"

# 4. Run first briefing now?
if [ -z "$AUTO_RUN" ]; then
  read -r -p "Run your first local briefing now? [Y/n]: " AUTO_RUN
  AUTO_RUN="${AUTO_RUN:-y}"
fi

if [[ "$AUTO_RUN" =~ ^[Yy]$ ]]; then
  echo "[setup] Running ./run.sh ..."
  NO_SERVE_PROMPT=1 "$ROOT/run.sh"
fi

# 5. Serve local HTTP portal?
if [ -z "$AUTO_SERVE" ]; then
  read -r -p "Start local portal server on http://localhost:${PORT} now? [Y/n or enter port]: " AUTO_SERVE
  AUTO_SERVE="${AUTO_SERVE:-y}"
  if [[ "$AUTO_SERVE" =~ ^[0-9]+$ ]] && [ "$AUTO_SERVE" -ge 1024 ] && [ "$AUTO_SERVE" -le 65535 ]; then
    PORT="$AUTO_SERVE"
    sed -i "s/^PORT=.*/PORT=${PORT}/" "$ROOT/.env"
    AUTO_SERVE="y"
  fi
fi

if [[ "$AUTO_SERVE" =~ ^[Yy]$ ]]; then
  serve_portal
else
  echo ""
  echo "[setup] Done! Useful commands:"
  echo "  ./run.sh             # Refresh your local briefing"
  echo "  ./setup.sh --serve   # Open portal at http://localhost:${PORT}"
  echo "  ./setup.sh           # Re-run anytime to switch LLM mode/models"
fi
