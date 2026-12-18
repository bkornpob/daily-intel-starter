# Daily Intel Starter

A lightweight, config-driven daily intelligence briefing generator & static portal — built on pure Python stdlib and native **C-ZONE** receipts.

- **One config file (`briefing.yaml`):** Customize topics, emoji badges, hex colors, RSS/Atom/HN/GitHub/arXiv feeds, and blocked domains — zero code edits.
- **Zero Docker / server required:** Uses keyless direct feeds (`hn`, `github`, `arxiv`, RSS) + direct HTTP extraction by default (auto-upgrades to local SearXNG / Firecrawl v2 if running).
- **Full audit receipts:** Every run writes deterministic JSON receipts to `_receipts/`.

## What Do You Need?
- **Cloud (GitHub Pages — easiest):** **1 free Google Gemini API key** (no credit card required, takes 30 seconds) — or leave it blank to test immediately in zero-key snippet mode.
- **Local (100% private, no API key):** **Ollama** installed on your own machine.

---

## Option 1: Deploy Free on GitHub Pages (Click-by-Click, 3 Minutes)

### Step 1 — Create Your Repo
1. Click the green **Use this template** button at the top of this page → **Create a new repository**.
2. Give it any name (e.g. `my-daily-intel`), keep it **Public** (required for free GitHub Pages), and click **Create repository**.

### Step 2 — Add Your Free Gemini API Key *(only 1 Secret, 0 Variables)*
1. Get a free API key at **https://aistudio.google.com/apikey** (click **Create API key** and copy it).
2. In your new GitHub repo, click **Settings** (top tab bar, far right).
3. In the left sidebar, click **Secrets and variables** → **Actions**.
4. Under the **Secrets** tab, click **New repository secret**:
   - **Name:** `LLM_API_KEY`
   - **Secret:** *(paste your Gemini API key)*
   - Click **Add secret**.
   > *(Optional: Skip Step 2 if you just want to test the portal immediately with raw snippets and no AI summaries.)*

### Step 3 — Run Your First Briefing
1. Click **Actions** (top tab bar).
2. In the left sidebar, click **Daily Intel Briefing**.
3. Click **Run workflow** (right side) → green **Run workflow** button.
4. Wait ~1–2 minutes for the green ✅ — it will automatically commit `docs/index.html` and `docs/data/briefs.json` to `main`.

### Step 4 — Turn On GitHub Pages
1. Go to **Settings** → left sidebar **Pages**.
2. Under **Build and deployment → Branch**, select **`main`** and folder **`/docs`**, then click **Save**.
3. Wait ~60 seconds and open your live portal at:
   `https://<your-github-username>.github.io/<your-repo-name>/`

From now on, GitHub Actions will automatically refresh and accumulate your daily briefings every day!

---

## Using Another Cloud LLM Provider (Optional)
By default, GitHub Actions uses **Google Gemini (`gemini-2.5-flash`)** so you only need `LLM_API_KEY`.
To use **OpenAI**, **Groq**, or **OpenRouter** instead, go to **Settings → Secrets and variables → Actions → Variables tab** and add these 3 repository variables:

| Provider | `LLM_BASE_URL` | `LLM_MODEL` | `JUDGE_MODEL` |
| :--- | :--- | :--- | :--- |
| **OpenAI** | `https://api.openai.com/v1/chat/completions` | `gpt-4o-mini` | `gpt-4o-mini` |
| **Groq** | `https://api.groq.com/openai/v1/chat/completions` | `llama-3.3-70b-versatile` | `llama-3.1-8b-instant` |
| **OpenRouter** | `https://openrouter.ai/api/v1/chat/completions` | `google/gemini-2.5-flash` | `meta-llama/llama-3.1-8b-instruct` |

---

## Option 2: Run 100% Locally with Ollama (Zero API Keys)

Requires Python 3.10+ and [Ollama](https://ollama.com).

```bash
# 1. Clone your repo & install lightweight deps
git clone https://github.com/<your-username>/<your-repo>.git daily-intel
cd daily-intel
pip install -r requirements.txt

# 2. Pull the default local models (once)
ollama pull qwen3.5:4b
ollama pull llama3.2:3b

# 3. Run the pipeline locally (dry-run deploy by default)
./run.sh

# 4. Open your generated portal in a browser
open out/daily-intel-portal/docs/index.html   # macOS (or xdg-open on Linux)
```

---

## Customizing Topics, Feeds & Colors (`briefing.yaml`)
Edit `briefing.yaml` directly (even in the GitHub web editor) to change the portal title, add/remove topics, swap emoji badges & hex colors, or plug in custom RSS/Atom URLs:

```yaml
topics:
  - id: ai-sec
    label: "AI SECURITY"
    badge: "🛡️"
    color: "#ff4d6d"
    feeds: [hn, arxiv:cs.CR, "https://simonwillison.net/atom/everything/", auto]
    queries:
      - "LLM prompt injection red teaming security"
```

---

## Want Full Local Glory?
See [`docs/SANCTUM_UPGRADE.md`](docs/SANCTUM_UPGRADE.md) to layer on local Docker SearXNG + Firecrawl v2, WSL2 Ollama + Windows Task Scheduler, FTS5 cross-day memory, and a reusable Hermes specialist agent-stack without changing the core pipeline.
