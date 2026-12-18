"""search-searxng — Deterministic search via local SearXNG JSON API.

C-ZONE pure function:
  - Queries local SearXNG JSON API (default http://localhost:8080/search)
  - Optional time_range filter
  - Returns canonicalized results with SHA-256 logged to receipt
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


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
            if k.lower() not in {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid", "ref", "source", "mc_cid", "mc_eid"}
        ]
        clean_query = urllib.parse.urlencode(qs)
        path = parsed.path.rstrip("/") or "/"
        return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), path, clean_query, ""))
    except Exception:
        return url.strip()


def _domain(url: str) -> str:
    try:
        host = urllib.parse.urlsplit(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _clean_text(s: str) -> str:
    return " ".join((s or "").split()).strip()


def _query_searxng(base_url: str, query: str, time_range: str, categories: str, max_results: int):
    params = {
        "q": query,
        "format": "json",
        "categories": categories,
        "language": "en",
        "safesearch": "0",
    }
    if time_range in ("day", "week", "month", "year"):
        params["time_range"] = time_range
    url = f"{base_url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "C-ZONE-search-searxng/1.0", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        return {"error": f"searxng:{type(exc).__name__}:{exc}"}

    results = []
    for r in payload.get("results", [])[:max_results]:
        href = _canonical_url(r.get("url", ""))
        title = _clean_text(r.get("title", ""))
        snippet = _clean_text(r.get("content", ""))
        if href and title:
            results.append({
                "title": title,
                "url": href,
                "domain": _domain(href),
                "snippet": snippet[:600],
                "published": _clean_text(str(r.get("publishedDate") or "")),
                "engine": "searxng",
            })
    return {"results": results}


def main(args, ctx):
    query = getattr(args, "query", "")
    base_url = getattr(args, "base_url", "http://localhost:8080/search")
    max_results = int(getattr(args, "max_results", 10))
    time_range = str(getattr(args, "time_range", "day")).strip().lower()
    categories = str(getattr(args, "categories", "it,science,news")).strip()

    ctx.log(
        "init",
        query=query,
        base_url=base_url,
        max_results=max_results,
        time_range=time_range,
        categories=categories,
    )

    result = _query_searxng(base_url, query, time_range, categories, max_results)

    if "error" in result:
        ctx.log("error", detail=result["error"])
        return {"status": "error", "error": result["error"]}

    return {"status": "ok", "query": query, "engine": "searxng", "results": result["results"]}
