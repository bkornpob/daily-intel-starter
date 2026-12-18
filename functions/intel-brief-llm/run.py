"""intel-brief-llm — A-wrapped-in-C local Ollama daily briefing + 1-min script generator.

Wrapper discipline:
  - Pinned model tag (default qwen3.5:4b)
  - Frozen SYSPROMPT hashed into receipt
  - Temperature 0, think=False, JSON output mode
  - Consumes extracted full article_text (falls back to snippet if unavailable)
  - Generates BOTH concise portal briefing AND a ~155-185 word spoken narration script (~65-80s)
  - Preserves source URL, domain, and article_text deterministically for downstream delulu-check
"""

import datetime
import hashlib
import json
import os
import time
import re
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_MODEL = "qwen3.5:4b"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
DEFAULT_SYSPROMPT_FILE = "prompts/intel-brief.system.txt"

def _load_sysprompt(p):
    f = Path(p) if p else None
    if f and f.exists():
        return f.read_text(encoding="utf-8").strip(), str(f)
    return SYSPROMPT.strip(), "builtin"

SYSPROMPT = """You are a sharp technical intelligence analyst writing a daily briefing card and a 1-minute spoken audio script.
Given ONE extracted web article (category, title, domain, snippet, article_text), return ONLY a valid JSON object with these exact keys:
{
  "title": "Sharp, accurate headline under 85 characters",
  "tldr": "1 to 2 crisp sentences summarizing the core development (under 180 characters)",
  "brief": "Full concise story in 4 to 6 sentences covering what happened, concrete technical details from the source, and why it matters. Strictly grounded in the source text.",
  "takeaways": ["Concrete signal 1", "Concrete signal 2", "Concrete signal 3"],
  "tags": ["tag1", "tag2", "tag3"],
  "script": "A natural 150 to 185 word spoken narration script (about 65 to 80 seconds when read aloud) spoken by PAM (Protocol Aries Mode), a sharp, calm defense analysis librarian. Open with 'PAM online.' and a crisp hook, walk through the real details from the article in clean spoken sentences ending with proper punctuation (no markdown, no URLs, no bullets, no emojis), and close by citing the source domain."
}
Rules:
1. STRICT FACTUAL GROUNDING: Use ONLY facts explicitly present in the provided title, snippet, and article_text. Never invent numbers, CVEs, dates, benchmarks, names, or claims.
2. If article_text is short, keep brief and script faithful to what is actually there without padding with invented facts.
3. Keep tags lowercase, 1-2 words each, 2 to 4 tags total.
4. Output ONLY the raw JSON object. No markdown fences, no commentary."""


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _extract_json(text: str) -> dict:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except Exception:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise


def _call_ollama(ollama_url: str, model: str, item: dict, sysprompt: str, timeout: int = 180) -> dict:
    body = (item.get("article_text") or item.get("snippet") or "")[:3500]
    user_block = (
        f"Category: {item.get('category', 'tech')}\n"
        f"Source Domain: {item.get('domain', '')}\n"
        f"Title: {item.get('title', '')}\n"
        f"Snippet: {item.get('snippet', '')}\n"
        f"Extracted Article Text:\n{body}\n"
    )
    t0 = time.monotonic()
    is_openai = "/chat/completions" in ollama_url or "/v1" in ollama_url.rstrip("/")
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "daily-intel-starter/1.0"}
    api_key = os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
    if api_key and is_openai:
        headers["Authorization"] = f"Bearer {api_key}"

    if is_openai:
        endpoint = ollama_url if ollama_url.rstrip("/").endswith("/chat/completions") else ollama_url.rstrip("/") + "/chat/completions"
        is_gpt_oss = "gpt-oss" in model.lower()
        base_body = {
            "model": model,
            "temperature": 0,
            "max_tokens": 1800,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": sysprompt},
                {"role": "user", "content": user_block + "\nReturn ONLY valid JSON."},
            ],
        }
        if is_gpt_oss:
            base_body["reasoning_effort"] = "low"

        res = None
        for attempt in range(4):
            req = urllib.request.Request(endpoint, data=json.dumps(base_body).encode("utf-8"), headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    res = json.loads(resp.read().decode("utf-8", errors="replace"))
                break
            except urllib.error.HTTPError as e:
                if e.code == 400 and "response_format" in base_body:
                    base_body.pop("response_format", None)
                    continue
                if e.code == 429 and attempt < 3:
                    retry_after = e.headers.get("Retry-After") if e.headers else None
                    wait_s = min(30, max(5, int(float(retry_after)) + 1)) if retry_after and retry_after.replace(".", "", 1).isdigit() else (8 * (attempt + 1))
                    time.sleep(wait_s)
                    continue
                raise
        msg = ((res.get("choices") or [{}])[0].get("message") or {})
        content = msg.get("content") or msg.get("reasoning") or ""
        parsed = _extract_json(content)
        usage = res.get("usage") or {}
        return {
            "parsed": parsed,
            "eval_count": usage.get("completion_tokens", 0),
            "duration_ms": round((time.monotonic() - t0) * 1000),
        }

    payload = json.dumps({
        "model": model,
        "system": sysprompt,
        "prompt": user_block,
        "stream": False,
        "think": False,
        "format": "json",
        "options": {"temperature": 0, "num_predict": 900, "num_ctx": 8192},
    }).encode("utf-8")
    req = urllib.request.Request(ollama_url, data=payload, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        res = json.loads(resp.read().decode("utf-8", errors="replace"))
    parsed = _extract_json(res.get("response", ""))
    return {
        "parsed": parsed,
        "eval_count": res.get("eval_count", 0),
        "duration_ms": round(res.get("total_duration", 0) / 1e6),
    }


def _fallback_card(item: dict) -> dict:
    snippet = _clean(item.get("snippet", "")) or _clean(item.get("title", ""))
    return {
        "title": _clean(item.get("title", "Untitled"))[:85],
        "tldr": snippet[:180],
        "brief": snippet,
        "takeaways": [f"Source: {item.get('domain', 'web')}"],
        "tags": [item.get("category", "tech")],
        "script": f"{_clean(item.get('title', ''))}. {snippet}",
    }


def _make_id(run_date: str, url: str) -> str:
    ymd = run_date.replace("-", "")
    h = hashlib.sha256(url.encode("utf-8")).hexdigest()[:6].upper()
    return f"INT-{ymd}-{h}"


def main(args, ctx):
    source = Path(getattr(args, "input", "out/intel/extracted-latest.json"))
    output = Path(getattr(args, "output", "out/intel/briefs-latest.json"))
    model = str(getattr(args, "model", DEFAULT_MODEL)).strip()
    ollama_url = str(getattr(args, "ollama_url", DEFAULT_OLLAMA_URL)).strip()
    max_items = max(1, int(getattr(args, "max_items", 9)))
    sysprompt_file = str(getattr(args, "sysprompt_file", DEFAULT_SYSPROMPT_FILE)).strip()

    if not source.exists():
        raise FileNotFoundError(f"intel input not found: {source}")

    raw_doc = json.loads(source.read_text(encoding="utf-8"))
    run_date = raw_doc.get("date") or datetime.date.today().isoformat()
    raw_items = raw_doc.get("items", [])[:max_items]

    active_sysprompt, sysprompt_source = _load_sysprompt(sysprompt_file)
    prompt_sha = hashlib.sha256(active_sysprompt.encode("utf-8")).hexdigest()[:16]
    ctx.log(
        "init",
        model=model,
        temp=0,
        sysprompt_role="system",
        sysprompt_source=sysprompt_source,
        sysprompt_sha256=prompt_sha,
        items_in=len(raw_items),
        date=run_date,
    )

    entries = []
    llm_ok = 0
    fallback_count = 0

    for idx, item in enumerate(raw_items, start=1):
        mode = "llm"
        duration_ms = 0
        try:
            call = _call_ollama(ollama_url, model, item, active_sysprompt)
            parsed = call["parsed"]
            duration_ms = call["duration_ms"]
            title = _clean(parsed.get("title")) or _clean(item.get("title"))
            tldr = _clean(parsed.get("tldr")) or _clean(item.get("snippet"))[:180]
            brief = _clean(parsed.get("brief")) or tldr
            script = _clean(parsed.get("script")) or brief
            takeaways = [
                _clean(t) for t in (parsed.get("takeaways") or []) if _clean(t)
            ][:4]
            tags = [
                _clean(t).lower().replace("#", "")
                for t in (parsed.get("tags") or [])
                if _clean(t)
            ][:5]
            if not takeaways:
                takeaways = [tldr]
            if not tags:
                tags = [item.get("category", "tech")]
            llm_ok += 1
        except Exception as exc:
            if isinstance(exc, urllib.error.HTTPError):
                err_body = ""
                try:
                    err_body = exc.read(160).decode("utf-8", errors="replace").replace("\n", " ")
                except Exception:
                    pass
                mode = f"fallback:HTTP{exc.code}:{err_body[:120]}"
            else:
                mode = f"fallback:{type(exc).__name__}:{str(exc)[:100]}"
            fb = _fallback_card(item)
            title = fb["title"]
            tldr = fb["tldr"]
            brief = fb["brief"]
            script = fb["script"]
            takeaways = fb["takeaways"]
            tags = fb["tags"]
            fallback_count += 1

        url = item.get("url", "")
        domain = item.get("domain", "")
        entry = {
            "id": _make_id(run_date, url),
            "date": run_date,
            "category": item.get("category", "tech"),
            "title": title[:95],
            "tldr": tldr[:220],
            "brief": brief,
            "takeaways": takeaways,
            "tags": tags,
            "script": script,
            "script_words": len(script.split()),
            "url": url,
            "domain": domain,
            "engine": item.get("engine", "searxng"),
            "extract_method": item.get("extract_method", "snippet_only"),
            "article_chars": item.get("article_chars", len(item.get("snippet", ""))),
            "summary_mode": "ollama" if mode == "llm" else "fallback",
        }
        entries.append(entry)
        ctx.log(
            "item_summarized",
            idx=idx,
            id=entry["id"],
            category=entry["category"],
            mode=mode,
            extract_method=entry["extract_method"],
            script_words=entry["script_words"],
            duration_ms=duration_ms,
        )

    out_doc = {
        "schema_version": "1.1",
        "date": run_date,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "model": model,
        "sysprompt_sha256": prompt_sha,
        "count": len(entries),
        "llm_ok": llm_ok,
        "fallback_count": fallback_count,
        "entries": entries,
    }

    encoded = json.dumps(out_doc, indent=2, ensure_ascii=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(encoded, encoding="utf-8")

    dated_path = output.parent / f"briefs-{run_date.replace('-', '')}.json"
    if dated_path.resolve() != output.resolve():
        dated_path.write_text(encoded, encoding="utf-8")

    out_sha = hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]
    ctx.log(
        "frozen_written",
        output=str(output),
        count=len(entries),
        llm_ok=llm_ok,
        fallback_count=fallback_count,
        sha256=out_sha,
    )

    return {
        "status": "ok",
        "date": run_date,
        "model": model,
        "count": len(entries),
        "llm_ok": llm_ok,
        "fallback_count": fallback_count,
        "sha256": out_sha,
        "outputs": [str(output)],
    }
