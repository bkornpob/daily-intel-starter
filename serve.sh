#!/usr/bin/env bash
set -euo pipefail

# Daily Intel Starter — Local Web Portal Server
# Serves out/daily-intel-portal/docs on http://localhost:<PORT> (default 8090 or PORT from .env).
#
# Usage:
#   ./serve.sh               # Serve in foreground (Ctrl+C to stop)
#   ./serve.sh --port 8095   # Use a custom port
#   ./serve.sh --bg          # Start in background (writes PID to .serve.pid)
#   ./serve.sh --stop        # Stop background server
#   ./serve.sh --status      # Check if background server is running

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [ -z "${PORT:-}" ] && [ -f "$ROOT/.env" ]; then
  SAVED_PORT="$(grep -E '^PORT=' "$ROOT/.env" | tail -n 1 | cut -d= -f2- || true)"
  [ -n "$SAVED_PORT" ] && PORT="$SAVED_PORT"
fi
PORT="${PORT:-8090}"
BG="false"
ACTION="start"
PID_FILE="$ROOT/.serve.pid"
LOG_FILE="$ROOT/out/intel/serve.log"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --bg|-d)    BG="true" ;;
    --stop)     ACTION="stop" ;;
    --status)   ACTION="status" ;;
    --port|-p)
      shift
      if [[ "${1:-}" =~ ^[0-9]+$ ]] && [ "$1" -ge 1024 ] && [ "$1" -le 65535 ]; then
        PORT="$1"
      else
        echo "[serve] Invalid port '${1:-}' (use 1024-65535)" >&2
        exit 1
      fi
      ;;
    -h|--help)
      echo "Usage: ./serve.sh [--port 8090] [--bg | --stop | --status]"
      exit 0
      ;;
    *)
      echo "[serve] Unknown option '$1'. Run ./serve.sh --help" >&2
      exit 1
      ;;
  esac
  shift
done

is_running() {
  [ -f "$PID_FILE" ] || return 1
  local pid
  pid="$(cat "$PID_FILE" 2>/dev/null || true)"
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

case "$ACTION" in
  status)
    if is_running; then
      echo "[serve] Running (PID $(cat "$PID_FILE")) at http://localhost:${PORT}"
    else
      rm -f "$PID_FILE"
      echo "[serve] Not running."
    fi
    exit 0
    ;;
  stop)
    if is_running; then
      kill "$(cat "$PID_FILE")" 2>/dev/null || true
      rm -f "$PID_FILE"
      echo "[serve] Stopped background portal server."
    else
      rm -f "$PID_FILE"
      echo "[serve] No background portal server running."
    fi
    exit 0
    ;;
esac

DOCS_DIR="$ROOT/out/daily-intel-portal/docs"
if [ ! -f "$DOCS_DIR/index.html" ]; then
  if [ -f "$ROOT/docs/index.html" ]; then
    DOCS_DIR="$ROOT/docs"
  else
    echo "[serve] Portal not built yet — run ./run.sh first." >&2
    exit 1
  fi
fi

if [ "$BG" = "true" ]; then
  if is_running; then
    echo "[serve] Already running (PID $(cat "$PID_FILE")) at http://localhost:${PORT}"
    exit 0
  fi
  mkdir -p "$ROOT/out/intel"
  nohup python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$DOCS_DIR" >"$LOG_FILE" 2>&1 &
  echo "$!" > "$PID_FILE"
  echo "[serve] Started in background (PID $(cat "$PID_FILE")) at http://localhost:${PORT}"
  echo "        Stop anytime with: ./serve.sh --stop"
  exit 0
fi

echo "[serve] Serving Daily Intel Portal at http://localhost:${PORT} (Ctrl+C to stop)"
exec python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$DOCS_DIR"
