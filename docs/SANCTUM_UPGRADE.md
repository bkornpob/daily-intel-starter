# Sanctum Upgrade Guide — Rebuilding from Light Core to Full Local Glory

This guide upgrades a **Tier 0 Lightweight Starter** (keyless feeds + direct HTTP + OpenAI-compatible API) into a **Tier 1 Local Sanctum** (100% local Ollama inference + Docker SearXNG & Firecrawl v2 + Hermes Specialist Agent-Stack + SQLite FTS5 cross-day memory).

Every layer below is **opt-in and degrades gracefully** — if any service is stopped, the core pipeline automatically falls back to Tier 0 without breaking.

---

## Layer 1 — Local Inference via Ollama (Zero Cloud API Costs)

1. Install Ollama (Linux / WSL2 Ubuntu with `systemd=true` in `/etc/wsl.conf`):
   ```bash
   curl -fsSL https://ollama.com/install.sh | sh
   sudo systemctl enable --now ollama
   ```
2. Pull the pinned writer + cross-family judge models:
   ```bash
   ollama pull qwen3.5:4b      # Fast midnight brief writer (or qwen3.5:9b for deeper synthesis)
   ollama pull llama3.2:3b     # Cross-family fact/hallucination judge
   ```
3. Point your pipeline at local Ollama (`http://127.0.0.1:11434/api/generate` or OpenAI-compat `http://127.0.0.1:11434/v1/chat/completions`).
4. **Cold-boot hardening:** In your wrapper script, poll `http://127.0.0.1:11434/api/tags` for up to 30s before invoking the chain so headless scheduled tasks never race against `systemd` startup.

---

## Layer 2 — Self-Hosted Scraping Stack (Docker: SearXNG + Firecrawl v2)

### SearXNG (`http://localhost:8080/search`)
- Run SearXNG in Docker with `formats: [html, json]` enabled in `settings.yml`.
- **Important:** Many IT/science engines ignore or return empty on `time_range=day`. The `intel-fetch` collector automatically widens `day -> week -> all` and combines SearXNG with direct keyless feeds (Hacker News, GitHub Search, arXiv).

### Firecrawl v2 (`http://localhost:3002/v2/scrape`)
- Self-host Firecrawl v2 for clean markdown extraction on JS-heavy or bot-guarded sites.
- Ensure your endpoint targets **`/v2/scrape`** (Firecrawl v2 removed `/v1/scrape` with HTTP 404). `intel-extract` probes `localhost:3002` once per run and falls back to parallel direct HTTP + thin-snippet filtering (`min_snippet_chars=220`) if Docker is off.

---

## Layer 3 — Reusable Hermes Specialist Agent-Stack

Install `hermes-agent` (`~/.local/bin/hermes`) and copy the `sanctum-agent-stack/` directory (`agents/` + `run-role.sh`) onto your host.

### 4-Role Architecture
| Role | Session Policy | Purpose |
| :--- | :--- | :--- |
| `scout` | Weekly rolling (`sanctum-scout-YYYY-Www`) | Cross-URL topic deduplication, query tuning, source quality audits |
| `editor` | Weekly rolling (`sanctum-editor-YYYY-Www`) | Cross-day synthesis & **"Top Signal / Multi-Day Arc"** banner (`rollup-latest.json`) |
| `skeptic` | **Stateless (none)** | Cross-family adversarial fact gate (zero persistent memory to prevent bias) |
| `ops` | Monthly rolling (`sanctum-ops-YYYY-MM`) | Receipt & log failure triage (`_receipts/` + `last-scheduled-run.log`) |

### Why Rolling Sessions Instead of One Infinite Session?
Never run a single `--continue` session forever — after 20-30 runs, context bloat degrades local 4B-9B models. Rotate sessions weekly/monthly and persist distilled takeaways into SQLite FTS5 (`memory-stack/`).

### Optional `briefing.yaml` Harness Switches
When integrating the Sanctum overlay into a workflow config:
```yaml
harness:
  mode: hermes           # "direct" (Light Core default) | "hermes" (Sanctum)
  memory: sqlite-fts5    # "none" (Light Core default) | "sqlite-fts5"
  editor_rollup: true    # Emit out/intel/rollup-latest.json for portal Top Signal banner
  scout_tuning: false    # Optional weekly query/domain audit
  ops_healer: true       # Run ops role automatically on non-zero exit
```

### Rollup JSON Contract (`out/intel/rollup-latest.json`)
`intel-portal-build` can optionally render a Top Signal banner whenever `rollup-latest.json` is present:
```json
{
  "schema_version": "1.0",
  "date": "2026-12-18",
  "generated_by": "sanctum-editor",
  "top_signal": {
    "headline": "One-sentence highest-signal takeaway of the day",
    "why_it_matters": "Two concise sentences grounded strictly in today's verified entries",
    "source_ids": ["INT-20261218-XXXXXX"]
  },
  "multi_day_arcs": [
    {
      "theme": "Short recurring theme label",
      "trend": "How today's items connect to the past 7-14 days",
      "entry_ids": ["INT-20261218-XXXXXX", "INT-20261214-YYYYYY"]
    }
  ],
  "watch_items": ["Short actionable item to monitor next"]
}
```

---

## Layer 4 — Reliable Unattended Scheduling & Alerts

- **Windows + WSL2:** Schedule `wsl.exe -d Ubuntu-22.04 -- /path/to/run-daily-intel.sh` in Windows Task Scheduler with **`StartWhenAvailable = True`** (automatic wake-up catch-up if PC was asleep at midnight).
- **Linux / VPS:** Standard `crontab` or `systemd` timer with `Persistent=true`.
- **Alerts:** Wire an `EXIT` trap + low-yield check (`new_entries < 3`) to native OS notifications or a Discord/Slack/n8n webhook via `~/.config/czone/daily-intel.env`.

---

## Quick 1-Command Hermes Setup (Included in Starter)

Once `hermes` and local `ollama` are installed, provision the isolated 64K `sanctum-editor` profile and enable the cross-day **Top Signal & Multi-Day Arc** banner in one step:

```bash
./setup.sh --hermes
```

Or invoke the pure C-ZONE Hermes functions directly for any custom specialist role:

```bash
# Provision any isolated Hermes profile backed by a 64K Ollama alias model
./czone hermes-profile-ensure --profile sanctum-editor --base-model qwen3.5:4b --num-ctx 65536 --soul prompts/intel-editor.soul.md

# Audit all Hermes profiles, 64K readiness, and session counts
./czone hermes-status

# Run any receipt-audited Hermes turn (weekly/monthly/stateless session)
./czone hermes-run --profile sanctum-editor --session-policy weekly --prompt "Summarize status" --output out/hermes-test.txt
```
