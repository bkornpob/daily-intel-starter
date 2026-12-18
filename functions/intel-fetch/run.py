"""intel-fetch — Config-driven deterministic local search & direct-feed collector.

Reads topics, queries, feeds, and blocked_domains from briefing.yaml (with safe built-in defaults):
  - Default feed channel (`auto`): SearXNG (day -> week -> all widening) -> keyless DDGS fallback
  - Optional direct feeds per topic: `hn`, `github`, `arxiv:<cat>` (e.g. arxiv:cs.CR), or any RSS/Atom URL
  - Filters blocked domains and deduplicates canonical URLs against existing portal briefs.json
  - Freezes candidate records to JSON with SHA-256 logged to receipt
"""

import concurrent.futures
import datetime
import hashlib
import json
import re
import subprocess
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None


DEFAULT_TOPICS = [
    {
        "id": "redteam",
        "searxng_categories": "it,science",
        "feeds": ["hn", "arxiv:cs.CR", "auto"],
        "queries": [
            "LLM prompt injection red teaming security",
            "AI agent jailbreak vulnerability MCP security",
        ],
    },
    {
        "id": "tech",
        "searxng_categories": "news,it",
        "feeds": ["hn", "arxiv:cs.AI", "auto"],
        "queries": [
            "AI model release open source LLM",
            "cybersecurity developer tools tech news",
        ],
    },
    {
        "id": "trending",
        "searxng_categories": "it",
        "feeds": ["github", "hn", "auto"],
        "queries": [
            "trending AI agent framework GitHub open source",
            "new developer tool LLM CLI release",
        ],
    },
]

STRIP_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "ref", "source", "mc_cid", "mc_eid",
}

DEFAULT_BLOCKED_DOMAINS = {
    "taskade.com",
    "greenbaypressgazette.com",
    "pinterest.com",
    "quora.com",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "youtube.com",
    "youtu.be",
    "x.com",
    "twitter.com",
}

SEARCH_SEARXNG_FN = "search-searxng"
SEARCH_DDGS_FN = "search-ddgs"

HN_KEYWORDS = {
    "redteam": ("security", "vuln", "cve", "jailbreak", "injection", "red team", "exploit", "malware", "sandbox", "mcp", "breach", "zero-day", "phishing", "audit"),
    "tech": ("llm", "model", "ai", "claude", "gemini", "gpt", "qwen", "llama", "open source", "open-source", "compiler", "linux", "kernel", "rust", "python", "gpu", "cuda", "ollama"),
    "trending": ("agent", "cli", "tool", "framework", "mcp", "github", "show hn", "launch", "release", "benchmark", "coding", "ide", "workflow"),
}


def _load_briefing_config(config_path: Path) -> dict:
    if not config_path.is_file() or yaml is None:
        return {}
    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _canonical_url(url: str) -> str:
    if not url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        if parsed.scheme not in ("http", "https"):
            return ""
        qs = [
            (k, v)
            for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() not in STRIP_PARAMS
        ]
        clean_query = urllib.parse.urlencode(qs)
        path = parsed.path.rstrip("/") or "/"
        return urllib.parse.urlunsplit(
            (parsed.scheme.lower(), parsed.netloc.lower(), path, clean_query, "")
        )
    except Exception:
        return url.strip()


def _domain(url: str) -> str:
    try:
        host = urllib.parse.urlsplit(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _is_blocked_domain(domain: str, blocked: set) -> bool:
    d = (domain or "").lower().strip()
    if not d:
        return True
    return any(d == b or d.endswith("." + b) for b in blocked)


def _clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def _load_existing_urls(path: Path) -> set:
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        entries = data.get("entries", data) if isinstance(data, dict) else data
        urls = set()
        for item in entries:
            if isinstance(item, dict):
                if item.get("url"):
                    urls.add(_canonical_url(item["url"]))
                for src in item.get("sources", []):
                    if isinstance(src, dict) and src.get("url"):
                        urls.add(_canonical_url(src["url"]))
        return urls
    except Exception:
        return set()


def _http_get_json(url: str, timeout: int = 8):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "C-ZONE-intel-fetch/2.1",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _fetch_hn_top_stories(limit_ids: int = 40) -> list:
    try:
        ids = _http_get_json("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=8)[:limit_ids]
    except Exception:
        return []

    def _get_item(sid: int):
        try:
            item = _http_get_json(f"https://hacker-news.firebaseio.com/v0/item/{sid}.json", timeout=6)
            if not isinstance(item, dict) or item.get("type") != "story" or not item.get("url"):
                return None
            title = _clean_text(item.get("title", ""))
            href = _canonical_url(item.get("url", ""))
            if not title or not href:
                return None
            ts = item.get("time")
            pub = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).isoformat(timespec="seconds") if ts else ""
            score = item.get("score", 0)
            desc = item.get("descendants", 0)
            return {
                "title": title,
                "url": href,
                "domain": _domain(href),
                "snippet": f"Hacker News top story ({score} points, {desc} comments): {title}",
                "published": pub,
                "engine": "hn",
            }
        except Exception:
            return None

    stories = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(_get_item, ids):
            if res:
                stories.append(res)
    return stories


def _filter_hn_for_topic(hn_stories: list, topic_id: str, queries: list) -> list:
    kws = list(HN_KEYWORDS.get(topic_id, ()))
    if not kws:
        tokens = set()
        for q in queries:
            for tok in re.findall(r"[a-zA-Z0-9]{3,}", q.lower()):
                if tok not in {"the", "and", "for", "new", "top", "news", "open", "source"}:
                    tokens.add(tok)
        kws = list(tokens)
    if not kws:
        return hn_stories[:5]
    matched = []
    for s in hn_stories:
        hay = (s.get("title", "") + " " + s.get("domain", "")).lower()
        if any(k in hay for k in kws):
            matched.append(s)
    return matched


def _fetch_github_trending_repos(run_date: str, max_results: int = 6) -> list:
    try:
        dt = datetime.date.fromisoformat(run_date)
    except Exception:
        dt = datetime.date.today()
    since = (dt - datetime.timedelta(days=14)).isoformat()
    q = f"created:>={since} (ai OR llm OR agent OR mcp OR security) stars:>=20"
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode({
        "q": q,
        "sort": "stars",
        "order": "desc",
        "per_page": str(max_results),
    })
    try:
        data = _http_get_json(url, timeout=8)
    except Exception:
        return []
    out = []
    for repo in data.get("items", []):
        href = _canonical_url(repo.get("html_url", ""))
        name = _clean_text(repo.get("full_name", ""))
        desc = _clean_text(repo.get("description") or "")
        stars = repo.get("stargazers_count", 0)
        lang = repo.get("language") or "Unknown"
        if href and name:
            out.append({
                "title": f"{name} ({stars} stars, {lang})" + (f" — {desc[:120]}" if desc else ""),
                "url": href,
                "domain": _domain(href),
                "snippet": desc[:500] or f"Trending GitHub repository {name} ({stars} stars, {lang}).",
                "published": repo.get("created_at", ""),
                "engine": "github",
            })
    return out


def _fetch_arxiv_feed(arxiv_cat: str, max_results: int = 5) -> list:
    cat = (arxiv_cat or "cs.AI").strip()
    sq = f"cat:{cat} AND (all:LLM OR all:agent OR all:security OR all:reasoning)"
    url = (
        "https://export.arxiv.org/api/query?"
        + urllib.parse.urlencode({
            "search_query": sq,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
            "max_results": str(max_results),
        })
    )
    req = urllib.request.Request(url, headers={"User-Agent": "C-ZONE-intel-fetch/2.1"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
    except Exception:
        return []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out = []
    for entry in root.findall("a:entry", ns):
        title = _clean_text(entry.findtext("a:title", "", ns))
        summary = _clean_text(entry.findtext("a:summary", "", ns))
        href = _canonical_url(entry.findtext("a:id", "", ns))
        pub = _clean_text(entry.findtext("a:published", "", ns))
        if title and href:
            out.append({
                "title": title,
                "url": href,
                "domain": _domain(href),
                "snippet": summary[:600],
                "published": pub,
                "engine": "arxiv",
            })
    return out


def _fetch_rss_url(feed_url: str, max_results: int = 5) -> list:
    req = urllib.request.Request(feed_url, headers={"User-Agent": "C-ZONE-intel-fetch/2.1"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            root = ET.fromstring(resp.read())
    except Exception:
        return []
    out = []
    # RSS 2.0 <item>
    for item in root.findall(".//item")[:max_results]:
        title = _clean_text(item.findtext("title", ""))
        href = _canonical_url(item.findtext("link", ""))
        desc = _clean_text(re.sub(r"<[^>]+>", " ", item.findtext("description", "")))
        pub = _clean_text(item.findtext("pubDate", ""))
        if title and href:
            out.append({
                "title": title,
                "url": href,
                "domain": _domain(href),
                "snippet": desc[:600],
                "published": pub,
                "engine": "rss",
            })
    if out:
        return out
    # Atom <entry>
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for entry in root.findall("a:entry", ns)[:max_results]:
        title = _clean_text(entry.findtext("a:title", "", ns))
        link_el = entry.find("a:link", ns)
        href = _canonical_url((link_el.attrib.get("href") if link_el is not None else "") or entry.findtext("a:id", "", ns))
        summary = _clean_text(re.sub(r"<[^>]+>", " ", entry.findtext("a:summary", "", ns)))
        pub = _clean_text(entry.findtext("a:published", "", ns) or entry.findtext("a:updated", "", ns))
        if title and href:
            out.append({
                "title": title,
                "url": href,
                "domain": _domain(href),
                "snippet": summary[:600],
                "published": pub,
                "engine": "rss",
            })
    return out


def _run_search_function(fn_name: str, args: dict) -> list:
    cmd = ["./czone", fn_name]
    for key, value in args.items():
        cmd.extend(["--" + key, str(value)])
    result = subprocess.run(
        cmd, capture_output=True, text=True, cwd=str(Path(__file__).parent.parent.parent)
    )
    m = re.search(r"receipt:\s+(\S+)", result.stdout)
    if m:
        receipt_path = Path(m.group(1))
        if receipt_path.is_file():
            for line in reversed(receipt_path.read_text(encoding="utf-8", errors="replace").splitlines()):
                if f"END {fn_name} " in line:
                    idx = line.find("{")
                    if idx != -1:
                        try:
                            data = json.loads(line[idx:])
                            res = data.get("result", {})
                            if isinstance(res, dict) and isinstance(res.get("results"), list):
                                return res["results"]
                        except json.JSONDecodeError:
                            pass
                    break
    return []


def _fetch_searxng(categories: str, query: str, searxng_url: str, max_results: int, time_range: str = "day") -> list:
    widening = []
    for tr in (time_range, "week", ""):
        if tr not in widening:
            widening.append(tr)
    for tr in widening:
        args = {
            "query": query,
            "base_url": searxng_url,
            "max_results": str(max_results),
            "time_range": tr,
            "categories": categories,
        }
        res = _run_search_function(SEARCH_SEARXNG_FN, args)
        if res:
            return res
    return []


def _fetch_ddgs(query: str, max_results: int) -> list:
    args = {"query": query, "max_results": str(max_results)}
    return _run_search_function(SEARCH_DDGS_FN, args)


def _filter_and_dedupe(items: list, seen_urls: set, blocked: set) -> list:
    filtered = []
    for c in items:
        url = _canonical_url(c.get("url", ""))
        domain = c.get("domain") or _domain(url)
        if not url or url in seen_urls or _is_blocked_domain(domain, blocked):
            continue
        seen_urls.add(url)
        filtered.append({
            "title": _clean_text(c.get("title", "")),
            "url": url,
            "domain": domain,
            "snippet": _clean_text(c.get("snippet", "")),
            "published": _clean_text(c.get("published", "")),
            "engine": c.get("engine", "searxng"),
        })
    return filtered


def main(args, ctx):
    output = Path(getattr(args, "output", "out/intel/raw-latest.json"))
    config_path = Path(getattr(args, "config", "briefing.yaml"))
    searxng_url = getattr(args, "searxng_url", "http://localhost:8080/search")
    existing_path = Path(
        getattr(args, "existing_briefs", "out/daily-intel-portal/docs/data/briefs.json")
    )
    per_category_cli = max(1, int(getattr(args, "per_category", 3)))
    use_ddgs = str(getattr(args, "use_ddgs_fallback", "true")).strip().lower() == "true"
    time_range = str(getattr(args, "time_range", "day")).strip().lower()
    run_date = str(getattr(args, "date", "")).strip() or datetime.date.today().isoformat()

    cfg = _load_briefing_config(config_path)
    defaults = cfg.get("defaults") or {}
    default_feeds = defaults.get("feeds") or ["auto"]
    if isinstance(default_feeds, str):
        default_feeds = [default_feeds]
    blocked = set(DEFAULT_BLOCKED_DOMAINS)
    for bd in cfg.get("blocked_domains") or []:
        if isinstance(bd, str) and bd.strip():
            blocked.add(bd.strip().lower())

    topics = cfg.get("topics")
    if not isinstance(topics, list) or not topics:
        topics = DEFAULT_TOPICS

    seen_urls = _load_existing_urls(existing_path)
    ctx.log(
        "init",
        date=run_date,
        config=str(config_path),
        topics=len(topics),
        searxng_url=searxng_url,
        time_range=time_range,
        per_category=per_category_cli,
        use_ddgs_fallback=use_ddgs,
        existing_urls=len(seen_urls),
    )

    # Preload HN / GitHub only if referenced by at least one topic
    all_feeds_used = set()
    for t in topics:
        t_feeds = t.get("feeds") if isinstance(t, dict) and t.get("feeds") else default_feeds
        for f in t_feeds:
            all_feeds_used.add(str(f).strip().lower())

    hn_stories = _fetch_hn_top_stories(limit_ids=40) if "hn" in all_feeds_used else []
    gh_repos = _fetch_github_trending_repos(run_date, max_results=6) if "github" in all_feeds_used else []
    ctx.log("direct_feeds_loaded", hn_stories=len(hn_stories), gh_repos=len(gh_repos))

    items = []
    stats = {}

    for t in topics:
        if not isinstance(t, dict) or not t.get("id"):
            continue
        category = str(t["id"]).strip()
        queries = [str(q).strip() for q in (t.get("queries") or []) if str(q).strip()]
        searxng_cats = str(t.get("searxng_categories") or "it,news").strip()
        t_feeds = t.get("feeds") or default_feeds
        if isinstance(t_feeds, str):
            t_feeds = [t_feeds]
        t_feeds = [str(f).strip() for f in t_feeds if str(f).strip()] or ["auto"]
        cap = max(1, int(t.get("max_items") or per_category_cli))

        cat_items = []
        used_engines = set()
        errors = []

        # 1) Direct feeds (hn, github, arxiv:<cat>, http(s):// RSS/Atom)
        direct_candidates = []
        has_search_channel = False
        for feed in t_feeds:
            fl = feed.lower()
            if fl in ("auto", "search", "searxng", "ddgs"):
                has_search_channel = True
            elif fl == "hn":
                direct_candidates.extend(_filter_hn_for_topic(hn_stories, category, queries))
            elif fl == "github":
                direct_candidates.extend(gh_repos)
            elif fl.startswith("arxiv:"):
                direct_candidates.extend(_fetch_arxiv_feed(feed.split(":", 1)[1], max_results=4))
            elif fl.startswith("http://") or fl.startswith("https://"):
                direct_candidates.extend(_fetch_rss_url(feed, max_results=5))

        direct_cap = (max(1, cap - 1) if (has_search_channel and queries and cap >= 2) else cap)
        for c in _filter_and_dedupe(direct_candidates, seen_urls, blocked):
            if len(cat_items) >= direct_cap:
                break
            used_engines.add(c["engine"])
            cat_items.append({
                "category": category,
                "query": f"direct:{c['engine']}:{category}",
                "title": c["title"],
                "url": c["url"],
                "domain": c["domain"],
                "snippet": c["snippet"],
                "published": c["published"],
                "engine": c["engine"],
            })

        # 2) Universal default search channel (`auto`): SearXNG widening -> DDGS fallback
        if has_search_channel:
            for q in queries:
                if len(cat_items) >= cap:
                    break

                candidates = []
                try:
                    candidates = _fetch_searxng(searxng_cats, q, searxng_url, cap * 4, time_range)
                    if candidates:
                        used_engines.add("searxng")
                except Exception as exc:
                    errors.append(f"searxng:{type(exc).__name__}:{exc}")

                if not candidates and use_ddgs:
                    try:
                        candidates = _fetch_ddgs(q, cap * 3)
                        if candidates:
                            used_engines.add("ddgs")
                    except Exception as exc:
                        errors.append(f"ddgs:{type(exc).__name__}:{exc}")

                for c in _filter_and_dedupe(candidates, seen_urls, blocked):
                    if len(cat_items) >= cap:
                        break
                    cat_items.append({
                        "category": category,
                        "query": q,
                        "title": c["title"],
                        "url": c["url"],
                        "domain": c["domain"],
                        "snippet": c["snippet"],
                        "published": c["published"],
                        "engine": c["engine"],
                    })

        items.extend(cat_items)
        stats[category] = {
            "count": len(cat_items),
            "engines": sorted(used_engines),
            "errors": errors[:3],
        }
        ctx.log(
            "category_fetched",
            category=category,
            count=len(cat_items),
            engines=",".join(sorted(used_engines)) or "none",
            errors=len(errors),
        )

    payload = {
        "schema_version": "1.0",
        "date": run_date,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "searxng_url": searxng_url,
        "total_items": len(items),
        "stats": stats,
        "items": items,
    }

    encoded = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(encoded, encoding="utf-8")

    dated = output.parent / f"raw-{run_date.replace('-', '')}.json"
    if dated.resolve() != output.resolve():
        dated.write_text(encoded, encoding="utf-8")

    sha = hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]
    ctx.log("frozen_written", output=str(output), items=len(items), sha256=sha)

    return {
        "status": "ok" if items else "empty",
        "date": run_date,
        "total_items": len(items),
        "stats": stats,
        "sha256": sha,
        "outputs": [str(output)],
    }
