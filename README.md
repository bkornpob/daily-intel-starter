# Daily Intel Starter

A lightweight, config-driven daily intelligence briefing generator & static portal — built on pure Python stdlib and native **C-ZONE** receipts.

Start in **2 minutes with zero API keys**, then upgrade step-by-step whenever you want AI summaries, local models, or a full Hermes specialist agent-stack.

| Tier | Setup | What You Get |
| :--- | :--- | :--- |
| **Tier 1 — Zero-Key Portal** | GitHub Pages only (**0 API keys, 0 installs**) | Live auto-updating portal from HN, GitHub, arXiv, RSS & DDGS (raw snippet cards) |
| **Tier 2 — Free Cloud AI** | Add 1 free **OpenRouter** or **Groq** key | Full AI briefs, 1-minute spoken scripts & cross-check fact gate |
| **Tier 3 — Private Setup** | Local-only (**0 GitHub account needed**) via `./setup.sh` | Private local portal (`http://localhost:8090`) with No-LLM, Cloud Free Key, Local Ollama, or Hermes Sanctum |

---

## Tier 1: Zero-Key Instant Portal (2 Minutes, Free on GitHub Pages)

### Step 1 — Create Your Repo
1. Click the green **Use this template** button at the top right → **Create a new repository**.
2. Name it anything (e.g. `my-daily-intel`), keep it **Public** (required for free GitHub Pages), and click **Create repository**.
3. *(Optional)* Edit `briefing.yaml` directly in GitHub to customize your topics, feeds, emoji badges, and hex colors.

### Step 2 — Run Your First Briefing Now
1. Click **Actions** (top tab bar).
2. In the left sidebar, click **Daily Intel Briefing**.
3. Click **Run workflow** (right side) → green **Run workflow** button.
4. Wait ~1–2 minutes for the green ✅ — it builds and commits `docs/index.html` and `docs/data/briefs.json` to `main`.

### Step 3 — Turn On GitHub Pages
1. Click **Settings** *(or **`More ▾` → Settings`** on narrower screens)* → left sidebar **Pages**.
2. Under **Build and deployment → Branch**:
   - Select **`main`** and folder **`/docs`**, then click **Save**.
3. Wait ~60 seconds and open your live portal:
   `https://<your-github-username>.github.io/<your-repo-name>/`

### Changing the Auto-Run Schedule (UTC)
GitHub Actions runs automatically on the cron schedule in `.github/workflows/daily-intel.yml` (line 5). Because GitHub reads `cron` statically in **UTC**, edit that single line to change your cadence:
- **Daily at 00:00 Bangkok (17:00 UTC — default):** `"0 17 * * *"`
- **Daily at 00:00 UTC:** `"0 0 * * *"`
- **Every 6 hours:** `"0 */6 * * *"`
- **Every hour:** `"0 * * * *"`

---

## Tier 2: Upgrade to AI Summaries with a Free Cloud Key

Ready for AI-written briefs, 1-minute scripts, and automated fact-checking? A daily run uses only **~18 small requests/day**, which fits comfortably inside free developer tiers (no credit card required):

### Zero-Variable Setup *(Just 1 Secret — Provider Auto-Detected!)*
1. Get a free API key from **Google AI Studio** (https://aistudio.google.com/api-keys), **OpenRouter** (https://openrouter.ai/keys — 50 free req/day), or **Groq** (https://console.groq.com/keys — 100 free req/day per model).
2. In your GitHub repo, go to **Settings → Secrets and variables → Actions**.
3. Under the **Secrets** tab, click **New repository secret**:
   - **Name:** `LLM_API_KEY`
   - **Secret:** *(paste your single API key)*
   - Click **Add secret**.
4. Re-run **Actions → Daily Intel Briefing → Run workflow** — the workflow automatically detects your provider from the key prefix:

| Key Prefix | Auto-Detected Provider | Default Writer (`LLM_MODEL`) | Default Judge (`JUDGE_MODEL`) |
| :--- | :--- | :--- | :--- |
| `sk-or-...` | **OpenRouter** (free tier) | `openrouter/free` | `openrouter/free` |
| `gsk_...` | **Groq** (free tier) | `openai/gpt-oss-120b` | `openai/gpt-oss-20b` |
| `AIza...` / `AQ....` | **Google Gemini** | `gemini-3.5-flash-lite` | `gemini-3.5-flash-lite` |

> **Using paid OpenAI (`sk-...`) or another endpoint?** Paid OpenAI keys are also auto-detected (`gpt-4o-mini`), or set `LLM_BASE_URL`, `LLM_MODEL`, and `JUDGE_MODEL` under **Settings → Secrets and variables → Actions → Variables tab** to override.

---

## Tier 3: Private Local-Only Setup *(No GitHub Account Needed)*

Want everything 100% private on your own machine with a local web dashboard (`http://localhost:8090`) and **no GitHub Pages**? Clone and run the interactive setup wizard:

```bash
git clone https://github.com/bkornpob/daily-intel-starter.git daily-intel
cd daily-intel
./setup.sh
```

The wizard mirrors Tiers 1 & 2 and lets you pick your mode:
1. **Quick Setup — No LLM *(default on Enter)***: Zero API keys, builds your local portal with raw snippets immediately.
2. **Cloud Free-Tier Key**: Paste a single free key from **Google AI Studio** (`AQ.*`/`AIza*`), **OpenRouter** (`sk-or-*`), or **Groq** (`gsk_*`) — provider auto-detected, saved privately to `.env` (`chmod 600`, gitignored).
3. **Local Ollama *(100% offline LLM)***: Lists your installed models via `ollama list` so you can pick Writer & Judge (or installs Ollama / pulls `qwen3.5:4b` + `llama3.2:3b` if missing).

> **Optional local scrapers:** The wizard automatically checks if Docker **SearXNG (`:8080`)** or **Firecrawl v2 (`:3002`)** are running and uses them automatically — see **[`docs/SANCTUM_UPGRADE.md`](docs/SANCTUM_UPGRADE.md)** to add local scrapers or the Hermes agent-stack anytime.

### Useful Private Local Commands
```bash
./setup.sh --quick    # Non-interactive Quick Setup (No-LLM)
./setup.sh --ollama   # Non-interactive Local Ollama setup
./setup.sh --schedule # Configure automatic cadence (WSL2 WinTask / crontab)
./setup.sh --notify   # Configure 5-channel alerts (Toast / Discord / Telegram / Email / ntfy)
./setup.sh --hermes   # Opt-in: provision 64K local Hermes profile + cross-day Top Signal banner
./run.sh              # Refresh your local briefing anytime
./serve.sh            # Serve your private portal at http://localhost:8090 (--bg / --stop / --status)
./setup.sh            # Re-run anytime to switch LLM mode or models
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

## Keeping Your Repo Updated (Without Losing Briefings or Config)
Because **Use this template** creates an independent repo (not a fork), use either method below to pull new improvements while keeping your `briefing.yaml` and `docs/data/briefs.json` 100% intact:

### Option A — 1-Click Browser Sync *(Recommended, Zero Terminal)*
1. Go to **Actions → Sync Starter Updates → Run workflow**.
2. It pulls all latest engine, prompt, and portal UI updates and pushes them safely — **never touching `briefing.yaml` or `docs/data/briefs.json`**.
3. Check the run summary: if `.github/workflows/daily-intel.yml` itself also changed upstream (GitHub blocks `GITHUB_TOKEN` from editing workflow files), click the link in the summary to copy-paste that single file in the browser.

### Option B — Full Sync via Git CLI *(Includes Workflow Files)*
```bash
# 1. One-time: add the starter template as upstream
git remote add upstream https://github.com/bkornpob/daily-intel-starter.git

# 2. Pull engine + workflow files (never overwrites briefing.yaml or docs/data/briefs.json)
git fetch upstream main
git checkout upstream/main -- functions cchains cz_core prompts .github/workflows/daily-intel.yml run.sh czone requirements.txt docs/SANCTUM_UPGRADE.md
git commit -m "Sync engine updates from daily-intel-starter"
git push
```
