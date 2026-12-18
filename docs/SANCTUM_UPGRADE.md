# Sanctum Upgrade Guide (Optional Local Power-Ups)

The lightweight core works standalone with zero extra services. Because it already uses native **C-ZONE** (`cz_core/` + `_receipts/`), you can layer on heavy local infrastructure additively whenever you want:

1. **Local Scraping Stack (Auto-Detected):**
   - Start **SearXNG** on `http://localhost:8080/search` (auto-widens `day -> week -> all`).
   - Start **Firecrawl v2** on `http://localhost:3002/v2/scrape` (auto-detected by `intel-extract`).
2. **Local GPU Inference (Zero Cloud Cost):**
   - Install **Ollama** in Linux/WSL2 (`http://127.0.0.1:11434/api/generate`), pull `qwen3.5:4b` (or `9b`) + `llama3.2:3b` (cross-family fact judge).
3. **Unattended Local Scheduling & Alerts:**
   - Schedule `./run.sh` via cron, systemd timer, or Windows Task Scheduler (`StartWhenAvailable = true`).
4. **Future Agent-Stack & A2A Layer:**
   - Because `_receipts/` follow the native C-ZONE schema, you can plug in `memory-stack` (SQLite FTS5), `bridge/czone_mcp.py`, Hermes specialist profiles (`scout`, `editor`, `skeptic`, `ops`), and `_messages/` A2A coordination with zero core rewrites.
