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
#   ./setup.sh --schedule # Configure/update automatic run schedule (cron / Windows Task Scheduler)
#   ./setup.sh --notify   # Configure run notifications (Desktop / Discord / Telegram / Email / ntfy)
#   ./setup.sh --hermes   # Opt-in: provision local Hermes 64K profile + enable Top Signal banner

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
BRIEFING_CFG="briefing.yaml"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --quick)   MODE="1"; AUTO_RUN="y"; AUTO_SERVE="n"; NON_INTERACTIVE="true" ;;
    --ollama)  MODE="3"; AUTO_RUN="y"; AUTO_SERVE="n"; NON_INTERACTIVE="true" ;;
    --serve)   MODE="serve" ;;
    --schedule) MODE="schedule" ;;
    --notify)   MODE="notify" ;;
    --hermes)   MODE="hermes" ;;
    --config)
      shift
      if [ -n "${1:-}" ]; then
        BRIEFING_CFG="$1"
      else
        echo "[setup] Missing path after --config" >&2
        exit 1
      fi
      ;;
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
      echo "Usage: ./setup.sh [--quick | --ollama | --serve | --schedule | --notify | --hermes] [--config briefing.yaml] [--port 8090]"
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



_upsert_env() {
  local key="$1" val="$2" env_file="$ROOT/.env"
  touch "$env_file"
  chmod 600 "$env_file"
  python3 - "$env_file" "$key" "$val" <<'PYEOF'
import sys
from pathlib import Path
p, k, v = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
lines = p.read_text(encoding="utf-8", errors="replace").splitlines() if p.exists() else []
out = [l for l in lines if not l.startswith(k + "=")]
if v != "":
    out.append(f"{k}={v}")
p.write_text("\n".join(out) + "\n", encoding="utf-8")
PYEOF
}

_read_env() {
  local key="$1" env_file="$ROOT/.env"
  [ -f "$env_file" ] || return 0
  grep -E "^${key}=" "$env_file" 2>/dev/null | tail -n 1 | cut -d= -f2- || true
}

configure_notifications() {
  while true; do
    local d_desk d_disc d_tg d_mail d_wh
    d_desk="$(_read_env NOTIFY_DESKTOP)"
    d_disc="$(_read_env NOTIFY_DISCORD_WEBHOOK)"
    d_tg="$(_read_env NOTIFY_TELEGRAM_BOT_TOKEN)"
    d_mail="$(_read_env NOTIFY_SMTP_USER)"
    d_wh="$(_read_env NOTIFY_WEBHOOK_URL)"

    echo ""
    echo "Current notification channels (.env):"
    echo "  [1] Desktop Toast  : ${d_desk:-off}"
    echo "  [2] Discord        : $([ -n "$d_disc" ] && echo "ON (webhook set)" || echo "off")"
    echo "  [3] Telegram       : $([ -n "$d_tg" ] && echo "ON (bot configured)" || echo "off")"
    echo "  [4] Email (SMTP)   : $([ -n "$d_mail" ] && echo "ON (${d_mail})" || echo "off")"
    echo "  [5] Webhook / ntfy : $([ -n "$d_wh" ] && echo "ON (${d_wh:0:35}...)" || echo "off")"
    echo "  [6] Send Test Notification now"
    echo "  [7] Disable ALL notifications"
    echo "  [8] Done"
    echo ""
    read -r -p "Select [1-8] (Enter = 8): " N_CHOICE
    N_CHOICE="${N_CHOICE:-8}"

    case "$N_CHOICE" in
      1)
        if [ "${d_desk:-}" = "true" ]; then
          _upsert_env NOTIFY_DESKTOP ""
          echo "[notify] Desktop Toast disabled."
        else
          _upsert_env NOTIFY_DESKTOP "true"
          echo "[notify] Desktop Toast enabled."
        fi
        ;;
      2)
        read -r -p "Discord Webhook URL (blank to disable): " V_DISC
        _upsert_env NOTIFY_DISCORD_WEBHOOK "${V_DISC:-}"
        echo "[notify] Discord $([ -n "${V_DISC:-}" ] && echo 'saved.' || echo 'disabled.')"
        ;;
      3)
        echo "  Tip: Create a bot via @BotFather (/newbot), tap Start on your new bot, then get your Chat ID via @userinfobot"
        read -r -s -p "Telegram Bot Token from @BotFather (blank to disable): " V_TG_TOK
        echo ""
        if [ -z "${V_TG_TOK:-}" ]; then
          _upsert_env NOTIFY_TELEGRAM_BOT_TOKEN ""
          _upsert_env NOTIFY_TELEGRAM_CHAT_ID ""
          echo "[notify] Telegram disabled."
        else
          read -r -p "Telegram Chat ID: " V_TG_CID
          _upsert_env NOTIFY_TELEGRAM_BOT_TOKEN "$V_TG_TOK"
          _upsert_env NOTIFY_TELEGRAM_CHAT_ID "${V_TG_CID:-}"
          echo "[notify] Telegram saved."
        fi
        ;;
      4)
        echo "  Tip (Gmail): Enable 2-Step Verification, then create a 16-char App Password at https://myaccount.google.com/apppasswords"
        read -r -p "SMTP Host [smtp.gmail.com] (type 'off' to disable): " V_HOST
        if [ "${V_HOST:-}" = "off" ]; then
          _upsert_env NOTIFY_SMTP_HOST ""
          _upsert_env NOTIFY_SMTP_PORT ""
          _upsert_env NOTIFY_SMTP_USER ""
          _upsert_env NOTIFY_SMTP_PASS ""
          _upsert_env NOTIFY_EMAIL_TO ""
          echo "[notify] Email disabled."
        else
          V_HOST="${V_HOST:-smtp.gmail.com}"
          read -r -p "SMTP Port [465 for SSL, 587 for STARTTLS] (Enter = 465): " V_PORT
          V_PORT="${V_PORT:-465}"
          read -r -p "SMTP Username / From Email: " V_USER
          read -r -s -p "SMTP App Password (spaces auto-stripped): " V_PASS
          echo ""
          V_PASS="${V_PASS//[[:space:]]/}"
          read -r -p "Send To Email (Enter = ${V_USER}): " V_TO
          V_TO="${V_TO:-$V_USER}"
          _upsert_env NOTIFY_SMTP_HOST "$V_HOST"
          _upsert_env NOTIFY_SMTP_PORT "$V_PORT"
          _upsert_env NOTIFY_SMTP_USER "$V_USER"
          _upsert_env NOTIFY_SMTP_PASS "$V_PASS"
          _upsert_env NOTIFY_EMAIL_TO "$V_TO"
          echo "[notify] Email (SMTP) saved -> ${V_TO}."
        fi
        ;;
      5)
        echo "  Tip (ntfy.sh): Subscribe to a secret topic at https://ntfy.sh (or mobile app) and paste https://ntfy.sh/<topic>"
        read -r -p "Webhook or ntfy.sh URL (blank to disable): " V_WH
        _upsert_env NOTIFY_WEBHOOK_URL "${V_WH:-}"
        echo "[notify] Webhook $([ -n "${V_WH:-}" ] && echo 'saved.' || echo 'disabled.')"
        ;;
      6)
        echo "[notify] Sending test notification..."
        python3 "$ROOT/notify.py" --test || true
        ;;
      7)
        for k in NOTIFY_DESKTOP NOTIFY_DISCORD_WEBHOOK NOTIFY_TELEGRAM_BOT_TOKEN NOTIFY_TELEGRAM_CHAT_ID NOTIFY_SMTP_HOST NOTIFY_SMTP_PORT NOTIFY_SMTP_USER NOTIFY_SMTP_PASS NOTIFY_EMAIL_TO NOTIFY_EMAIL_FROM NOTIFY_WEBHOOK_URL; do
          _upsert_env "$k" ""
        done
        echo "[notify] All notification channels disabled."
        ;;
      8)
        break
        ;;
      *)
        echo "[notify] Unknown option '${N_CHOICE}'."
        ;;
    esac
  done
}

configure_schedule() {
  local is_wsl="false"
  if grep -qi microsoft /proc/version 2>/dev/null && command -v powershell.exe >/dev/null 2>&1; then
    is_wsl="true"
  fi
  local distro="${WSL_DISTRO_NAME:-Ubuntu-22.04}"
  local folder_slug cfg_slug
  folder_slug="$(basename "$ROOT" | tr -cd 'A-Za-z0-9_-')"
  cfg_slug="$(basename "${BRIEFING_CFG%.yml}" .yaml | tr -cd 'A-Za-z0-9_-')"

  local base_prefix="Daily Intel Starter"
  if [ -n "$folder_slug" ] && [ "$folder_slug" != "daily-intel-starter" ]; then
    base_prefix="Daily Intel Starter (${folder_slug})"
  fi
  local task_name="$base_prefix"
  if [ -n "$cfg_slug" ] && [ "$cfg_slug" != "briefing" ]; then
    task_name="${base_prefix} [${cfg_slug}]"
  fi

  local cron_prefix="# daily-intel-starter:${ROOT}"
  local cron_tag="${cron_prefix}:${cfg_slug}"
  local log_path="${ROOT}/out/intel/last-scheduled-${cfg_slug}.log"

  show_existing_schedules() {
    echo "Current active schedules:"
    local found="false"
    if [ "$is_wsl" = "true" ]; then
      local ps_list
      ps_list="$(powershell.exe -NoProfile -NonInteractive -Command "Get-ScheduledTask -TaskName '${base_prefix}*' -ErrorAction SilentlyContinue | ForEach-Object { \$i = Get-ScheduledTaskInfo -TaskName \$_.TaskName -TaskPath \$_.TaskPath; \$tr = (\$_.Triggers | ForEach-Object { \$_.CimClass.CimClassName.Replace('MSFT_Task','').Replace('Trigger','') + '@' + (\$_.StartBoundary -replace '^.*T','') }) -join ', '; Write-Output ('  - [WinTask] ' + \$_.TaskName + ' | ' + \$_.State + ' | ' + \$tr + ' | Next: ' + \$i.NextRunTime) }" </dev/null 2>/dev/null | tr -d '\r' || true)"
      if [ -n "$ps_list" ]; then
        echo "$ps_list"
        found="true"
      fi
    fi
    if command -v crontab >/dev/null 2>&1; then
      local cron_list
      cron_list="$(crontab -l 2>/dev/null | grep -F "$cron_prefix" || true)"
      if [ -n "$cron_list" ]; then
        while IFS= read -r line; do
          [ -n "$line" ] && echo "  - [crontab] ${line}"
        done <<< "$cron_list"
        found="true"
      fi
    fi
    if [ "$found" = "false" ]; then
      echo "  (none configured yet for ${ROOT})"
    fi
  }

  echo ""
  if [ "$is_wsl" = "true" ]; then
    echo "[schedule] Detected WSL2 (${distro}) -> Windows Task Scheduler (StartWhenAvailable = true)"
  else
    echo "[schedule] Detected $(uname -s) -> user crontab"
  fi
  echo "[schedule] Target config: ${BRIEFING_CFG} -> task '${task_name}'"
  echo ""
  show_existing_schedules
  echo ""
  echo "Choose automatic run cadence:"
  echo "  [1] Daily at 00:00 (midnight)             [Default]"
  echo "  [2] Daily at 07:00 (morning)"
  echo "  [3] Twice daily (07:00 & 19:00)"
  echo "  [4] Every 6 hours"
  echo "  [5] Custom (e.g. '08:30', 'weekdays 08:00', 'every 4h', or 5-field cron)"
  echo "  [6] Remove schedule ('${task_name}' or all for this repo)"
  echo "  [7] Exit without changes"
  echo ""
  read -r -p "Select [1-7] (Enter = 1): " CADENCE_CHOICE
  CADENCE_CHOICE="${CADENCE_CHOICE:-1}"

  local cron_expr=""
  local ps_triggers=""
  local human_desc=""

  case "$CADENCE_CHOICE" in
    1)
      cron_expr="0 0 * * *"
      ps_triggers="New-ScheduledTaskTrigger -Daily -At '00:00'"
      human_desc="Daily at 00:00"
      ;;
    2)
      cron_expr="0 7 * * *"
      ps_triggers="New-ScheduledTaskTrigger -Daily -At '07:00'"
      human_desc="Daily at 07:00"
      ;;
    3)
      cron_expr="0 7,19 * * *"
      ps_triggers="@((New-ScheduledTaskTrigger -Daily -At '07:00'), (New-ScheduledTaskTrigger -Daily -At '19:00'))"
      human_desc="Twice daily at 07:00 & 19:00"
      ;;
    4)
      cron_expr="0 */6 * * *"
      ps_triggers="New-ScheduledTaskTrigger -Once -At '00:00' -RepetitionInterval (New-TimeSpan -Hours 6)"
      human_desc="Every 6 hours"
      ;;
    5)
      read -r -p "Enter cadence ('HH:MM', 'weekdays HH:MM', 'every Nh', or 5-field cron): " CUSTOM_SPEC
      CUSTOM_SPEC="$(echo "${CUSTOM_SPEC:-}" | xargs)"
      if [ -z "$CUSTOM_SPEC" ]; then
        echo "[schedule] Empty cadence — cancelled."
        return 0
      fi
      if [[ "$CUSTOM_SPEC" =~ ^([0-1]?[0-9]|2[0-3]):([0-5][0-9])$ ]]; then
        local hh mm hh_pad
        hh=$((10#${BASH_REMATCH[1]}))
        mm=$((10#${BASH_REMATCH[2]}))
        hh_pad="$(printf '%02d:%02d' "$hh" "$mm")"
        cron_expr="${mm} ${hh} * * *"
        ps_triggers="New-ScheduledTaskTrigger -Daily -At '${hh_pad}'"
        human_desc="Daily at ${hh_pad}"
      elif [[ "$CUSTOM_SPEC" =~ ^[Ww]eekdays[[:space:]]+([0-1]?[0-9]|2[0-3]):([0-5][0-9])$ ]]; then
        local hh mm hh_pad
        hh=$((10#${BASH_REMATCH[1]}))
        mm=$((10#${BASH_REMATCH[2]}))
        hh_pad="$(printf '%02d:%02d' "$hh" "$mm")"
        cron_expr="${mm} ${hh} * * 1-5"
        ps_triggers="New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At '${hh_pad}'"
        human_desc="Weekdays (Mon-Fri) at ${hh_pad}"
      elif [[ "$CUSTOM_SPEC" =~ ^[Ee]very[[:space:]]+([0-9]+)[Hh]$ ]]; then
        local nh=$((10#${BASH_REMATCH[1]}))
        if [ "$nh" -lt 1 ] || [ "$nh" -gt 23 ]; then
          echo "[schedule] Invalid hour interval '${nh}' (use 1-23)." >&2
          return 1
        fi
        cron_expr="0 */${nh} * * *"
        ps_triggers="New-ScheduledTaskTrigger -Once -At '00:00' -RepetitionInterval (New-TimeSpan -Hours ${nh})"
        human_desc="Every ${nh} hour(s)"
      elif [ "$(echo "$CUSTOM_SPEC" | awk '{print NF}')" -eq 5 ]; then
        cron_expr="$CUSTOM_SPEC"
        human_desc="Custom cron (${cron_expr})"
        local c_min c_hr c_dom c_mon c_dow
        read -r c_min c_hr c_dom c_mon c_dow <<< "$cron_expr"
        if [ "$c_dom" = "*" ] && [ "$c_mon" = "*" ] && [ "$c_dow" = "*" ] && [[ "$c_min" =~ ^[0-9]+$ ]] && [[ "$c_hr" =~ ^[0-9]+$ ]]; then
          local hh_pad
          hh_pad="$(printf '%02d:%02d' "$((10#$c_hr))" "$((10#$c_min))")"
          ps_triggers="New-ScheduledTaskTrigger -Daily -At '${hh_pad}'"
        elif [ "$c_dom" = "*" ] && [ "$c_mon" = "*" ] && [ "$c_dow" = "1-5" ] && [[ "$c_min" =~ ^[0-9]+$ ]] && [[ "$c_hr" =~ ^[0-9]+$ ]]; then
          local hh_pad
          hh_pad="$(printf '%02d:%02d' "$((10#$c_hr))" "$((10#$c_min))")"
          ps_triggers="New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At '${hh_pad}'"
        elif [ "$c_dom" = "*" ] && [ "$c_mon" = "*" ] && [ "$c_dow" = "*" ] && [[ "$c_hr" =~ ^\*/([0-9]+)$ ]]; then
          local nh=$((10#${BASH_REMATCH[1]}))
          ps_triggers="New-ScheduledTaskTrigger -Once -At '00:00' -RepetitionInterval (New-TimeSpan -Hours ${nh})"
        else
          ps_triggers=""
        fi
      else
        echo "[schedule] Could not parse '${CUSTOM_SPEC}'. Use 'HH:MM', 'weekdays HH:MM', 'every Nh', or 5-field cron." >&2
        return 1
      fi
      ;;
    6)
      echo "Remove which schedule?"
      echo "  [1] Only '${task_name}' (this config: ${BRIEFING_CFG})"
      echo "  [2] ALL '${base_prefix}*' schedules for this repo"
      echo "  [3] Cancel"
      read -r -p "Select [1-3] (Enter = 1): " REM_SCOPE
      REM_SCOPE="${REM_SCOPE:-1}"
      if [ "$REM_SCOPE" = "3" ]; then
        echo "[schedule] Cancelled."
        return 0
      fi
      local rm_win_pattern="$task_name"
      local rm_cron_pattern="$cron_tag"
      if [ "$REM_SCOPE" = "2" ]; then
        rm_win_pattern="${base_prefix}*"
        rm_cron_pattern="$cron_prefix"
      fi
      if [ "${SCHEDULE_DRY_RUN:-0}" = "1" ]; then
        echo "[schedule:dry-run] Would remove WinTask '${rm_win_pattern}' and crontab matching '${rm_cron_pattern}'"
        return 0
      fi
      if [ "$is_wsl" = "true" ]; then
        powershell.exe -NoProfile -NonInteractive -Command "Get-ScheduledTask -TaskName '${rm_win_pattern}' -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:\$false" >/dev/null 2>&1 || true
        echo "[schedule] Removed Windows Task Scheduler match: '${rm_win_pattern}'."
      fi
      if command -v crontab >/dev/null 2>&1; then
        (crontab -l 2>/dev/null | grep -vF "$rm_cron_pattern" || true) | crontab -
        echo "[schedule] Removed crontab match: '${rm_cron_pattern}'."
      fi
      return 0
      ;;
    7)
      echo "[schedule] No changes made."
      return 0
      ;;
    *)
      echo "[schedule] Unknown option '${CADENCE_CHOICE}' — skipped."
      return 0
      ;;
  esac

  mkdir -p "${ROOT}/out/intel"

  if [ "$is_wsl" = "true" ] && [ -n "$ps_triggers" ]; then
    local wsl_cmd="mkdir -p ${ROOT}/out/intel && BRIEFING_CONFIG=${BRIEFING_CFG} NO_SERVE_PROMPT=1 ${ROOT}/run.sh >> ${log_path} 2>&1"
    local ps_script="\$a = New-ScheduledTaskAction -Execute 'wsl.exe' -Argument \"-d ${distro} -- bash -c '${wsl_cmd}'\"; \$t = ${ps_triggers}; \$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries; Register-ScheduledTask -TaskName '${task_name}' -Action \$a -Trigger \$t -Settings \$s -Force | Out-Null"
    if [ "${SCHEDULE_DRY_RUN:-0}" = "1" ]; then
      echo "[schedule:dry-run] Mode: Windows Task Scheduler (${distro})"
      echo "[schedule:dry-run] Task: ${task_name} | Config: ${BRIEFING_CFG} | Cadence: ${human_desc}"
      echo "[schedule:dry-run] PS: ${ps_script}"
      return 0
    fi
    if powershell.exe -NoProfile -NonInteractive -Command "$ps_script"; then
      echo "[schedule] Registered Windows Task Scheduler task: '${task_name}'"
      echo "           Config  : ${BRIEFING_CFG}"
      echo "           Cadence : ${human_desc} (StartWhenAvailable = true)"
      echo "           Log     : ${log_path}"
    else
      echo "[schedule] ERROR: Failed to register Windows Task Scheduler task." >&2
      return 1
    fi
  else
    if ! command -v crontab >/dev/null 2>&1; then
      echo "[schedule] 'crontab' not found. Schedule '${ROOT}/run.sh' manually with: ${cron_expr}" >&2
      return 1
    fi
    local cron_line="${cron_expr} mkdir -p '${ROOT}/out/intel' && BRIEFING_CONFIG='${BRIEFING_CFG}' NO_SERVE_PROMPT=1 '${ROOT}/run.sh' >> '${log_path}' 2>&1 ${cron_tag}"
    if [ "${SCHEDULE_DRY_RUN:-0}" = "1" ]; then
      echo "[schedule:dry-run] Mode: crontab"
      echo "[schedule:dry-run] Config: ${BRIEFING_CFG} | Cadence: ${human_desc}"
      echo "[schedule:dry-run] Line: ${cron_line}"
      return 0
    fi
    { crontab -l 2>/dev/null | grep -vF "$cron_tag" || true; echo "$cron_line"; } | crontab -
    echo "[schedule] Installed crontab entry (${human_desc}, config: ${BRIEFING_CFG}):"
    echo "           ${cron_line}"
  fi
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
if [ "$MODE" = "schedule" ]; then
  configure_schedule
  exit 0
fi
configure_hermes() {
  echo ""
  echo "============================================================"
  echo "  HERMES AGENT-STACK SETUP (Opt-In Local Power-Up)"
  echo "============================================================"
  echo "Provisions an isolated 'sanctum-editor' Hermes profile backed by"
  echo "a local 64K-context Ollama alias model to generate the cross-day"
  echo "'Top Signal & Multi-Day Arc' banner on your portal."
  echo ""

  if ! command -v hermes >/dev/null 2>&1; then
    echo "[hermes] 'hermes' CLI not found in PATH."
    echo "         Install Hermes Agent first, then re-run: ./setup.sh --hermes"
    exit 1
  fi
  if ! command -v ollama >/dev/null 2>&1; then
    echo "[hermes] 'ollama' CLI not found in PATH."
    echo "         Install local Ollama first (./setup.sh --ollama), then re-run: ./setup.sh --hermes"
    exit 1
  fi

  local def_model="qwen3.5:4b"
  if [ -f .env ]; then
    local env_m
    env_m=$(grep '^MODEL=' .env 2>/dev/null | head -n 1 | cut -d= -f2- | tr -d '"' | tr -d "'" || true)
    [ -n "$env_m" ] && [ "$env_m" != "none" ] && def_model="$env_m"
  fi

  printf "Base Ollama model for 64K alias [%s]: " "$def_model"
  read -r chosen_model
  chosen_model="${chosen_model:-$def_model}"

  echo ""
  echo "[hermes] Step 1/3: Provisioning isolated profile 'sanctum-editor' (num_ctx=65536)..."
  ./czone hermes-profile-ensure     --profile sanctum-editor     --base-model "$chosen_model"     --num-ctx 65536     --soul prompts/intel-editor.soul.md

  echo ""
  echo "[hermes] Step 2/3: Enabling harness.editor_rollup in ${BRIEFING_CONFIG}..."
  python3 - "$BRIEFING_CONFIG" <<'PYEOF'
import sys
from pathlib import Path
p = Path(sys.argv[1])
txt = p.read_text(encoding="utf-8") if p.is_file() else ""
if "
harness:
" in txt:
    import re
    txt = re.sub(r"(?m)^(\s*mode:\s*).*$", r"hermes", txt)
    txt = re.sub(r"(?m)^(\s*editor_rollup:\s*).*$", r"true", txt)
else:
    txt = txt.rstrip() + "

harness:
  mode: hermes
  editor_rollup: true
"
p.write_text(txt, encoding="utf-8")
PYEOF

  echo ""
  echo "[hermes] Step 3/3: Checking Hermes & Ollama readiness..."
  ./czone hermes-status

  echo ""
  echo "[hermes] Done! Next ./run.sh will generate the cross-day Top Signal banner."
  echo "         Test now : ./czone intel-editor-rollup --config ${BRIEFING_CONFIG}"
  echo "         Disable  : set editor_rollup: false in ${BRIEFING_CONFIG}"
}

if [ "$MODE" = "notify" ]; then
  configure_notifications
  exit 0
fi
if [ "$MODE" = "hermes" ]; then
  configure_hermes
  exit 0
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
  echo ""
  read -r -p "Select [1-3] (Enter = 1): " MODE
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
  3)
    PROVIDER_LABEL="Local Ollama"
    configure_local_ollama
    ;;
  *)
    echo "[setup] Unknown option '$MODE' — defaulting to Quick Setup (No LLM)."
    ;;
esac

# 3. Write private .env (gitignored, chmod 600) while preserving any NOTIFY_* settings
SAVED_NOTIFY=""
if [ -f "$ROOT/.env" ]; then
  SAVED_NOTIFY="$(grep -E '^NOTIFY_' "$ROOT/.env" || true)"
fi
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
if [ -n "$SAVED_NOTIFY" ]; then
  printf '%s\n' "$SAVED_NOTIFY" >> "$ROOT/.env"
fi
chmod 600 "$ROOT/.env"

echo ""
echo "[setup] Saved .env (mode: ${PROVIDER_LABEL}, model: ${MODEL}, judge: ${JUDGE_MODEL})"

# Optional local scrapers status (auto-used when running)
SX="off"; curl -fsS -m 1 http://localhost:8080/search >/dev/null 2>&1 && SX="ON (:8080)"
FC="off"; curl -fsS -m 1 http://localhost:3002/ >/dev/null 2>&1 && FC="ON (:3002)"
echo "[setup] Optional local scrapers: SearXNG=${SX} | Firecrawl=${FC} (see docs/SANCTUM_UPGRADE.md)"

# 4. Run first briefing now?
if [ -z "$AUTO_RUN" ]; then
  read -r -p "Run your first local briefing now? [Y/n]: " AUTO_RUN
  AUTO_RUN="${AUTO_RUN:-y}"
fi

if [[ "$AUTO_RUN" =~ ^[Yy]$ ]]; then
  echo "[setup] Running ./run.sh ..."
  NO_SERVE_PROMPT=1 "$ROOT/run.sh"
fi

# 5. Preview local HTTP portal first so user can inspect before scheduling
if [ -z "$AUTO_SERVE" ]; then
  echo ""
  read -r -p "Start local portal server on http://localhost:${PORT} to inspect now? [Y/n or enter port]: " AUTO_SERVE
  AUTO_SERVE="${AUTO_SERVE:-y}"
  if [[ "$AUTO_SERVE" =~ ^[0-9]+$ ]] && [ "$AUTO_SERVE" -ge 1024 ] && [ "$AUTO_SERVE" -le 65535 ]; then
    PORT="$AUTO_SERVE"
    sed -i "s/^PORT=.*/PORT=${PORT}/" "$ROOT/.env"
    AUTO_SERVE="y"
  fi
fi

if [[ "$AUTO_SERVE" =~ ^[Yy]$ ]]; then
  docs_dir="$ROOT/out/daily-intel-portal/docs"
  if [ -f "$docs_dir/index.html" ]; then
    echo "[setup] Serving Daily Intel Portal at http://localhost:${PORT} (press Ctrl+C when done inspecting to continue)"
    trap '' INT
    set +e
    (
      trap - INT
      exec python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$docs_dir"
    )
    set -e
    trap - INT
    echo ""
    echo "[setup] Portal preview stopped."
  else
    echo "[setup] Portal not built yet — skipping preview."
  fi
fi

# 6. Optional automatic schedule (after user has inspected the portal)
if [ "$NON_INTERACTIVE" = "false" ]; then
  echo ""
  read -r -p "Schedule automatic background runs? [y/N]: " DO_SCHED
  if [[ "${DO_SCHED:-n}" =~ ^[Yy]$ ]]; then
    configure_schedule
  fi
  echo ""
  read -r -p "Set up run notifications (Desktop / Discord / Telegram / Email / ntfy)? [y/N]: " DO_NOTIFY
  if [[ "${DO_NOTIFY:-n}" =~ ^[Yy]$ ]]; then
    configure_notifications
  fi
fi

echo ""
echo "[setup] Done! Useful commands:"
echo "  ./run.sh              # Refresh your local briefing"
echo "  ./setup.sh --serve    # Open portal at http://localhost:${PORT}"
echo "  ./setup.sh --schedule # Set or change automatic run cadence"
echo "  ./setup.sh --hermes   # Opt-in: enable Hermes 64K Top Signal rollup"
echo "  ./setup.sh            # Re-run anytime to switch LLM mode/models"
