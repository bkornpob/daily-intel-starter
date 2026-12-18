"""search-ddgs — Deterministic keyless search via DDGS (DuckDuckGo).

C-ZONE pure function:
  - Uses ddgs package (preferred) or duckduckgo_search fallback
  - Returns top-N results with canonicalized URLs
  - No API key required (keyless)
"""

import json
import urllib.parse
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


def _query_ddgs(query: str, max_results: int):
    results = []
    ddgs_cls = None
    try:
        from ddgs import DDGS as ddgs_cls
    except ImportError:
        try:
            from duckduckgo_search import DDGS as ddgs_cls
        except ImportError:
            return {"error": "ddgs_import_failed: neither ddgs nor duckduckgo_search installed"}

    try:
        with ddgs_cls() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                href = _canonical_url(r.get("href") or r.get("url") or "")
                title = _clean_text(r.get("title", ""))
                snippet = _clean_text(r.get("body") or r.get("snippet") or "")
                if href and title:
                    results.append({
                        "title": title,
                        "url": href,
                        "domain": _domain(href),
                        "snippet": snippet[:600],
                        "published": "",
                        "engine": "ddgs",
                    })
    except Exception as exc:
        return {"error": f"ddgs_query_failed:{type(exc).__name__}:{exc}"}

    return {"results": results}


def main(args, ctx):
    query = getattr(args, "query", "")
    max_results = int(getattr(args, "max_results", 10))
    use_fallback = str(getattr(args, "fallback", "true")).strip().lower() == "true"

    ctx.log("init", query=query, max_results=max_results, fallback=use_fallback)

    result = _query_ddgs(query, max_results)

    if "error" in result:
        ctx.log("error", detail=result["error"])
        return {"status": "error", "error": result["error"]}

    return {"status": "ok", "query": query, "engine": "ddgs", "results": result["results"]}
