"""intel-extract — Deterministic full-article extractor (Firecrawl v2 primary, direct HTML fallback).

Pure C-ZONE extractor:
  - Primary: self-hosted Firecrawl (http://localhost:3002/v2/scrape) if reachable (auto-upgrades /v1/ -> /v2/ on 404)
  - Fallback: direct stdlib HTTP fetch + HTMLParser article body extraction
  - Parallelized across URLs (ThreadPoolExecutor) while preserving deterministic item order
  - Thin-snippet guard: drops ultra-thin snippet_only stubs (< min_chars) so LLM never extrapolates from 1-line teasers
  - Freezes enriched JSON with SHA-256 logged to receipt
"""

import concurrent.futures
import datetime
import hashlib
import html as html_lib
import json
import re
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "form", "iframe"}
BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "pre", "article", "section", "div"}


class _ArticleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self._skip_depth = 0
        self._in_para = False
        self._chunks = []
        self._all_chunks = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in SKIP_TAGS:
            self._skip_depth += 1
        elif t in ("p", "li", "blockquote", "h1", "h2", "h3"):
            self._in_para = True

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t in ("p", "li", "blockquote", "h1", "h2", "h3"):
            self._in_para = False
            self._chunks.append("\n")
        elif t in BLOCK_TAGS:
            self._all_chunks.append("\n")

    def handle_data(self, data):
        if self._skip_depth > 0:
            return
        text = data.strip()
        if not text:
            return
        if self._in_para:
            self._chunks.append(text + " ")
        self._all_chunks.append(text + " ")

    def get_text(self) -> str:
        primary = html_lib.unescape("".join(self._chunks))
        primary = re.sub(r"[ \t]+", " ", primary)
        primary = re.sub(r"\n{3,}", "\n\n", primary).strip()
        if len(primary) >= 200:
            return primary
        fallback = html_lib.unescape("".join(self._all_chunks))
        return re.sub(r"\s+", " ", fallback).strip()


def _try_firecrawl(fc_url: str, target_url: str, timeout: int) -> str:
    payload = json.dumps({
        "url": target_url,
        "formats": ["markdown"],
        "onlyMainContent": True,
    }).encode("utf-8")

    urls_to_try = [fc_url]
    if "/v1/scrape" in fc_url:
        urls_to_try.append(fc_url.replace("/v1/scrape", "/v2/scrape"))

    last_exc = None
    for endpoint in urls_to_try:
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            md = (data.get("data") or {}).get("markdown") or data.get("markdown") or ""
            return re.sub(r"\s+", " ", md).strip()
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code == 404 and endpoint != urls_to_try[-1]:
                continue
            raise
    if last_exc:
        raise last_exc
    return ""


def _try_direct_http(target_url: str, timeout: int) -> str:
    req = urllib.request.Request(
        target_url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        raw_bytes = resp.read(450_000)
        text = raw_bytes.decode("utf-8", errors="replace")
    if "html" in ctype or "<html" in text[:1000].lower():
        parser = _ArticleParser()
        parser.feed(text)
        return parser.get_text()
    return re.sub(r"\s+", " ", text).strip()


def _extract_one(idx: int, item: dict, firecrawl_alive: bool, fc_url: str, timeout: int, max_chars: int):
    url = item.get("url", "")
    article_text = ""
    method = "snippet_only"
    err = ""

    if firecrawl_alive and url:
        try:
            article_text = _try_firecrawl(fc_url, url, timeout)
            if len(article_text) >= 200:
                method = "firecrawl"
        except Exception as exc:
            err = f"fc:{type(exc).__name__}"

    if method == "snippet_only" and url:
        try:
            article_text = _try_direct_http(url, timeout)
            if len(article_text) >= 200:
                method = "direct_http"
            else:
                article_text = ""
        except Exception as exc:
            err = f"http:{type(exc).__name__}"

    if not article_text:
        article_text = item.get("snippet", "")
        method = "snippet_only"

    article_text = article_text[:max_chars]
    return idx, item, article_text, method, err


def main(args, ctx):
    source = Path(getattr(args, "input", "out/intel/raw-latest.json"))
    output = Path(getattr(args, "output", "out/intel/extracted-latest.json"))
    fc_url = str(getattr(args, "firecrawl_url", "http://localhost:3002/v2/scrape")).strip()
    max_chars = max(500, int(getattr(args, "max_chars", 3500)))
    timeout = max(3, int(getattr(args, "timeout", 15)))
    min_snippet_chars = max(0, int(getattr(args, "min_snippet_chars", 220)))

    if not source.exists():
        raise FileNotFoundError(f"raw intel input not found: {source}")

    doc = json.loads(source.read_text(encoding="utf-8"))
    items = doc.get("items", [])
    run_date = doc.get("date") or datetime.date.today().isoformat()

    # Probe Firecrawl once so we don't waste timeout on every URL if Docker is off
    firecrawl_alive = False
    try:
        base = re.split(r"/v\d+/", fc_url)[0].rstrip("/") + "/"
        urllib.request.urlopen(base, timeout=2).close()
        firecrawl_alive = True
    except Exception:
        firecrawl_alive = False

    ctx.log(
        "init",
        items_in=len(items),
        firecrawl_alive=firecrawl_alive,
        firecrawl_url=fc_url,
        max_chars=max_chars,
        min_snippet_chars=min_snippet_chars,
    )

    raw_results = []
    if items:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(items))) as ex:
            futures = [
                ex.submit(_extract_one, idx, item, firecrawl_alive, fc_url, timeout, max_chars)
                for idx, item in enumerate(items, start=1)
            ]
            raw_results = [f.result() for f in futures]
        raw_results.sort(key=lambda r: r[0])

    enriched = []
    dropped_thin = 0
    counts = {"firecrawl": 0, "direct_http": 0, "snippet_only": 0}

    for idx, item, article_text, method, err in raw_results:
        is_thin = method == "snippet_only" and len(article_text) < min_snippet_chars
        if is_thin:
            dropped_thin += 1
            ctx.log(
                "dropped_thin_snippet",
                idx=idx,
                domain=item.get("domain", ""),
                chars=len(article_text),
                err=err,
            )
            continue

        counts[method] += 1
        new_item = dict(item)
        new_item["article_text"] = article_text
        new_item["article_chars"] = len(article_text)
        new_item["extract_method"] = method
        new_item["low_content"] = method == "snippet_only"
        enriched.append(new_item)

        ctx.log(
            "extracted",
            idx=idx,
            domain=item.get("domain", ""),
            method=method,
            chars=len(article_text),
            err=err,
        )

    out_doc = dict(doc)
    out_doc["extracted_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    out_doc["extract_counts"] = counts
    out_doc["dropped_thin_snippets"] = dropped_thin
    out_doc["items"] = enriched

    encoded = json.dumps(out_doc, indent=2, ensure_ascii=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(encoded, encoding="utf-8")

    dated = output.parent / f"extracted-{run_date.replace('-', '')}.json"
    if dated.resolve() != output.resolve():
        dated.write_text(encoded, encoding="utf-8")

    sha = hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]
    ctx.log("frozen_written", output=str(output), counts=counts, dropped_thin=dropped_thin, sha256=sha)

    return {
        "status": "ok",
        "date": run_date,
        "total_items": len(enriched),
        "extract_counts": counts,
        "dropped_thin_snippets": dropped_thin,
        "sha256": sha,
        "outputs": [str(output)],
    }
