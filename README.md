# Daily Intel Starter

A lightweight, config-driven daily intelligence briefing generator & static portal — built on pure Python stdlib and native **C-ZONE** receipts.

- **One config file (`briefing.yaml`):** Customize topics, emoji badges, hex colors, RSS/Atom/HN/GitHub/arXiv feeds, and blocked domains with zero code edits.
- **Any LLM backend:** Works with **local Ollama** (`/api/generate`) or **any OpenAI-compatible API** (`/v1/chat/completions` — OpenAI, OpenRouter, Groq, Gemini, LM Studio).
- **Zero required Docker/infra:** Uses keyless direct feeds (`hn`, `github`, `arxiv`, RSS) + direct HTTP extraction by default; automatically upgrades to local SearXNG / Firecrawl v2 if running.
- **Full audit receipts:** Every run writes deterministic JSON receipts to `_receipts/`.

---

## 5-Minute Quickstart (Local Ollama)

```bash
git clone <your-repo-url> daily-intel && cd daily-intel
pip install -r requirements.txt   # optional: pyyaml + ddgs

# 1. Edit your topics, feeds, emojis, and colors
$EDITOR briefing.yaml

# 2. Run locally (dry-run deploy by default)
./run.sh

# 3. Open the generated static portal
open out/daily-intel-portal/docs/index.html   # or xdg-open / browser
```

### Using an OpenAI-Compatible API (No Local GPU Needed)

```bash
export LLM_API_KEY="sk-..."
export OLLAMA_URL="https://api.openai.com/v1/chat/completions"
export MODEL="gpt-4o-mini"
export JUDGE_MODEL="gpt-4o-mini"
./run.sh
```

### Zero-Server Automation (GitHub Actions + GitHub Pages)
1. Click **Use this template** (or fork) and enable **GitHub Pages** from `main` → `/docs`.
2. Add repository secret `LLM_API_KEY` (and optional variables `LLM_BASE_URL`, `LLM_MODEL`, `JUDGE_MODEL`).
3. Trigger **Actions → Daily Intel Briefing → Run workflow** (runs automatically every day).

---

## Want Full Local Glory?
See [`docs/SANCTUM_UPGRADE.md`](docs/SANCTUM_UPGRADE.md) to layer on local Docker SearXNG + Firecrawl v2, WSL2 Ollama + Windows Task Scheduler, FTS5 cross-day memory, and the Hermes specialist agent-stack without changing the core pipeline.
