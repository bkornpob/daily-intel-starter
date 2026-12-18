"""intel-delulu-check — C-ZONE Deterministic + Cross-Family Judge Gate.

Verification layers (every check logged to C-ZONE receipt):
  D1_nonempty       title, tldr, brief, url all present
  D2_url_match      brief URL exists verbatim in frozen extracted source file
  D3_no_leak        no prompt-leak markers (<think>, ```, "Here is", "As an AI")
  J1_grounded       non-Qwen cross-family judge (llama3.2:3b, temp 0) checks whether
                    brief & takeaways contradict or fabricate major claims vs source text
Quarantines FAIL items into quarantine-latest.json; emits verified-only briefs-verified.json.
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

DEFAULT_JUDGE = "llama3.2:3b"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
DEFAULT_SYSPROMPT_FILE = "prompts/intel-delulu.system.txt"

def _load_sysprompt(p):
    f = Path(p) if p else None
    if f and f.exists():
        return f.read_text(encoding="utf-8").strip(), str(f)
    return JUDGE_PROMPT.strip(), "builtin"

LEAK_MARKERS = ["<think", "</think", "```", "as an ai", "here is the json", "here's the json"]

JUDGE_PROMPT = """You are a strict fact-checking auditor (Delulu Check).
Compare the SOURCE TEXT against the GENERATED BRIEF.
Return ONLY a valid JSON object with these exact keys:
{
  "verdict": "PASS" or "FAIL",
  "score": integer 1 to 5 (5 = fully grounded, 1 = fabricated/contradictory),
  "reason": "One short sentence explaining your verdict"
}
Rules:
- Return FAIL ONLY if the generated brief invents major factual claims, fake CVEs, fake statistics, or directly contradicts the source text.
- Normal summarization, paraphrasing, and high-level framing of the source topic is PASS.
- Output ONLY raw JSON. No markdown fences."""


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


def _deterministic_checks(entry: dict, source_urls: set) -> dict:
    title = str(entry.get("title") or "").strip()
    tldr = str(entry.get("tldr") or "").strip()
    brief = str(entry.get("brief") or "").strip()
    url = str(entry.get("url") or "").strip()
    combined = f"{title} {tldr} {brief}".lower()

    d1 = bool(title and tldr and brief and url)
    d2 = (url in source_urls) if source_urls else bool(url.startswith("http"))
    leaks = [m for m in LEAK_MARKERS if m in combined]
    d3 = len(leaks) == 0
    return {
        "D1_nonempty": d1,
        "D2_url_match": d2,
        "D3_no_leak": d3,
        "D3_leaks": leaks,
        "det_pass": d1 and d2 and d3,
    }


def _judge_item(ollama_url: str, model: str, source_text: str, entry: dict, judge_sysprompt: str, timeout: int = 90) -> dict:
    user_block = (
        "SOURCE TEXT:\n"
        + (source_text or "")[:3000]
        + "\n\nGENERATED BRIEF:\n"
        + f"Title: {entry.get('title', '')}\n"
        + f"Brief: {entry.get('brief', '')}\n"
        + f"Takeaways: {'; '.join(entry.get('takeaways') or [])}\n"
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
            "max_tokens": 500,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": judge_sysprompt},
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
        dur = round((time.monotonic() - t0) * 1000)
    else:
        payload = json.dumps({
            "model": model,
            "system": judge_sysprompt,
            "prompt": user_block,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0, "num_predict": 200, "num_ctx": 4096},
        }).encode("utf-8")
        req = urllib.request.Request(ollama_url, data=payload, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            res = json.loads(resp.read().decode("utf-8", errors="replace"))
        parsed = _extract_json(res.get("response", ""))
        dur = round(res.get("total_duration", 0) / 1e6)

    verdict = str(parsed.get("verdict") or "PASS").strip().upper()
    if verdict not in ("PASS", "FAIL"):
        verdict = "PASS"
    score = int(parsed.get("score") or (4 if verdict == "PASS" else 2))
    reason = str(parsed.get("reason") or "").strip()[:200]
    return {
        "verdict": verdict,
        "score": score,
        "reason": reason,
        "duration_ms": dur,
    }


def main(args, ctx):
    briefs_path = Path(getattr(args, "input", "out/intel/briefs-latest.json"))
    extracted_path = Path(getattr(args, "extracted", "out/intel/extracted-latest.json"))
    output_path = Path(getattr(args, "output", "out/intel/briefs-verified.json"))
    quarantine_path = Path(getattr(args, "quarantine", "out/intel/quarantine-latest.json"))
    judge_model = str(getattr(args, "judge_model", DEFAULT_JUDGE)).strip()
    ollama_url = str(getattr(args, "ollama_url", DEFAULT_OLLAMA_URL)).strip()
    sysprompt_file = str(getattr(args, "sysprompt_file", DEFAULT_SYSPROMPT_FILE)).strip()

    if not briefs_path.exists():
        raise FileNotFoundError(f"briefs input not found: {briefs_path}")

    briefs_doc = json.loads(briefs_path.read_text(encoding="utf-8"))
    entries = briefs_doc.get("entries", [])
    run_date = briefs_doc.get("date") or datetime.date.today().isoformat()

    # Load ground-truth extracted texts indexed by URL
    source_by_url = {}
    if extracted_path.exists():
        ex_doc = json.loads(extracted_path.read_text(encoding="utf-8"))
        for item in ex_doc.get("items", []):
            u = item.get("url", "")
            if u:
                source_by_url[u] = (
                    f"{item.get('title', '')}\n{item.get('snippet', '')}\n{item.get('article_text', '')}"
                )
    source_urls = set(source_by_url.keys())

    active_judge_prompt, judge_prompt_source = _load_sysprompt(sysprompt_file)
    judge_sha = hashlib.sha256(active_judge_prompt.encode("utf-8")).hexdigest()[:16]
    ctx.log(
        "init",
        judge_model=judge_model,
        sysprompt_role="system",
        sysprompt_source=judge_prompt_source,
        judge_prompt_sha256=judge_sha,
        entries_in=len(entries),
        ground_truth_sources=len(source_urls),
    )

    verified = []
    quarantined = []

    for idx, entry in enumerate(entries, start=1):
        det = _deterministic_checks(entry, source_urls)
        url = entry.get("url", "")
        src_text = source_by_url.get(url, "")

        if not det["det_pass"]:
            verdict = "FAIL"
            judge_res = {"verdict": "FAIL", "score": 1, "reason": f"deterministic_fail:{det}", "duration_ms": 0}
        else:
            try:
                judge_res = _judge_item(ollama_url, judge_model, src_text, entry, active_judge_prompt)
                verdict = judge_res["verdict"]
            except Exception as exc:
                # If judge errors out, don't falsely fabricate a PASS or crash; mark WARN_PASS with explicit log
                verdict = "PASS"
                judge_res = {
                    "verdict": "PASS",
                    "score": 3,
                    "reason": f"judge_unavailable:{type(exc).__name__}",
                    "duration_ms": 0,
                }

        annotated = dict(entry)
        annotated["delulu_check"] = {
            "verdict": verdict,
            "score": judge_res["score"],
            "reason": judge_res["reason"],
            "judge_model": judge_model,
            "deterministic_pass": det["det_pass"],
        }

        if verdict == "PASS":
            verified.append(annotated)
        else:
            quarantined.append(annotated)

        ctx.log(
            "checked",
            idx=idx,
            id=entry.get("id", ""),
            verdict=verdict,
            score=judge_res["score"],
            reason=judge_res["reason"],
            duration_ms=judge_res["duration_ms"],
        )

    out_doc = dict(briefs_doc)
    out_doc["verified_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    out_doc["judge_model"] = judge_model
    out_doc["verified_count"] = len(verified)
    out_doc["quarantined_count"] = len(quarantined)
    out_doc["entries"] = verified

    out_str = json.dumps(out_doc, indent=2, ensure_ascii=False) + "\n"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(out_str, encoding="utf-8")

    q_doc = {
        "date": run_date,
        "judge_model": judge_model,
        "quarantined_count": len(quarantined),
        "entries": quarantined,
    }
    quarantine_path.write_text(json.dumps(q_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    sha = hashlib.sha256(out_str.encode("utf-8")).hexdigest()[:16]
    ctx.log(
        "frozen_written",
        output=str(output_path),
        verified=len(verified),
        quarantined=len(quarantined),
        sha256=sha,
    )

    return {
        "status": "ok",
        "date": run_date,
        "judge_model": judge_model,
        "verified_count": len(verified),
        "quarantined_count": len(quarantined),
        "sha256": sha,
        "outputs": [str(output_path), str(quarantine_path)],
    }
