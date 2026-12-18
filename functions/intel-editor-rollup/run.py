"""intel-editor-rollup — Sanctum cross-day Top Signal & Multi-Day Arc synthesizer.

Pure C-ZONE function with graceful Light Core no-op:
  - Checks briefing.yaml harness.editor_rollup (skips cleanly if false unless --force true)
  - Attempts Hermes 'editor' role via <stack-dir>/run-role.sh when harness.mode == 'hermes'
  - Gracefully falls back to local Ollama /api/chat with think:false + GBNF JSON Schema
  - Emits frozen out/intel/rollup-latest.json + dated snapshot with SHA-256 logged to receipt
"""

import datetime
import hashlib
import json
import re
import subprocess
import time
import urllib.request
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None

DEFAULT_SOUL = (
    "You are the Sanctum Daily Intel Editor. Synthesize today's verified entries against "
    "recent multi-day history into a sharp, strictly grounded executive rollup. Never invent "
    "facts or IDs not present in the provided entries. Output concise valid JSON only."
)

ROLLUP_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "top_signal": {
            "type": "object",
            "properties": {
                "headline": {"type": "string"},
                "why_it_matters": {"type": "string"},
                "source_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["headline", "why_it_matters", "source_ids"],
        },
        "multi_day_arcs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "theme": {"type": "string"},
                    "trend": {"type": "string"},
                    "entry_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["theme", "trend", "entry_ids"],
            },
        },
        "watch_items": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["top_signal", "multi_day_arcs", "watch_items"],
}


def _load_harness_cfg(config_path: Path) -> dict:
    if not config_path.exists() or yaml is None:
        return {}
    try:
        doc = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        return doc.get("harness", {}) if isinstance(doc, dict) else {}
    except Exception:
        return {}


def _load_entries(path: Path) -> list:
    if not path.exists():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            return doc.get("entries") or doc.get("items") or []
        return doc if isinstance(doc, list) else []
    except Exception:
        return []


def _compact_entry(e: dict) -> dict:
    return {
        "id": e.get("id", ""),
        "date": e.get("date", ""),
        "category": e.get("category", ""),
        "title": (e.get("title") or e.get("headline") or "")[:140],
        "summary": (e.get("summary") or e.get("tldr") or e.get("brief") or "")[:260],
        "domain": e.get("domain", ""),
    }


def _extract_json_obj(text: str) -> dict:
    raw = (text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end > start:
            return json.loads(raw[start : end + 1])
        raise


def _build_prompt(latest_date: str, today_entries: list, recent_entries: list) -> str:
    schema_hint = {
        "top_signal": {
            "headline": "One-sentence highest-signal takeaway of the day",
            "why_it_matters": "Two concise sentences grounded strictly in today's entries",
            "source_ids": ["INT-..."],
        },
        "multi_day_arcs": [
            {
                "theme": "Short recurring theme label",
                "trend": "How today's items connect to recent history",
                "entry_ids": ["INT-..."],
            }
        ],
        "watch_items": ["Short actionable item to monitor next"],
    }
    return (
        f"Synthesize the Daily Intel rollup for {latest_date}.\n"
        "Return ONLY concise valid JSON (max 2 multi_day_arcs, max 3 watch_items) matching this schema:\n"
        f"{json.dumps(schema_hint, indent=2)}\n\n"
        f"TODAY'S VERIFIED ENTRIES ({len(today_entries)}):\n"
        f"{json.dumps([_compact_entry(e) for e in today_entries[:12]], indent=2, ensure_ascii=False)}\n\n"
        f"RECENT HISTORY ({len(recent_entries)} entries):\n"
        f"{json.dumps([_compact_entry(e) for e in recent_entries[:10]], indent=2, ensure_ascii=False)}\n"
    )


def _call_hermes(stack_dir: Path, prompt: str) -> str:
    """Delegate to pure C-ZONE function `czone hermes-run` (with fallback to stack_dir/run-role.sh)."""
    cz_root = Path(__file__).resolve().parent.parent.parent
    czone_bin = cz_root / "czone"
    profile_dir = Path.home() / ".hermes" / "profiles" / "sanctum-editor"
    if czone_bin.is_file() and profile_dir.is_dir():
        import tempfile
        with tempfile.TemporaryDirectory(prefix="cz-hermes-") as td:
            p_in = Path(td) / "prompt.txt"
            p_out = Path(td) / "out.json"
            p_in.write_text(prompt, encoding="utf-8")
            proc = subprocess.run(
                [
                    str(czone_bin), "hermes-run",
                    "--profile", "sanctum-editor",
                    "--session-policy", "weekly",
                    "--prompt-file", str(p_in),
                    "--output", str(p_out),
                    "--expect-json", "true",
                ],
                capture_output=True,
                text=True,
                timeout=130,
                cwd=str(cz_root),
            )
            if proc.returncode == 0 and p_out.is_file():
                return p_out.read_text(encoding="utf-8")
            raise RuntimeError(f"czone hermes-run rc={proc.returncode}: {(proc.stderr or proc.stdout).strip()[:240]}")

    runner = stack_dir / "run-role.sh"
    if not runner.is_file():
        raise FileNotFoundError(f"run-role.sh not found at {runner}")
    proc = subprocess.run(
        [str(runner), "editor"],
        input=prompt,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(f"hermes rc={proc.returncode}: {proc.stderr.strip()[:240]}")
    return proc.stdout


def _call_ollama_chat(ollama_url: str, model: str, soul: str, prompt: str) -> str:
    # Normalize /api/generate -> /api/chat if user passed generate URL
    chat_url = ollama_url.replace("/api/generate", "/api/chat")
    payload = json.dumps({
        "model": model,
        "stream": False,
        "think": False,
        "format": ROLLUP_JSON_SCHEMA,
        "options": {"temperature": 0, "num_predict": 1200},
        "messages": [
            {"role": "system", "content": soul},
            {"role": "user", "content": prompt},
        ],
    }).encode("utf-8")
    req = urllib.request.Request(
        chat_url,
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return (data.get("message") or {}).get("content") or ""


def main(args, ctx):
    input_path = Path(getattr(args, "input", "out/intel/briefs-verified.json"))
    existing_path = Path(getattr(args, "existing_briefs", "out/daily-intel-portal/docs/data/briefs.json"))
    config_path = Path(getattr(args, "config", "briefing.yaml"))
    output_path = Path(getattr(args, "output", "out/intel/rollup-latest.json"))
    model = str(getattr(args, "model", "qwen3.5:4b")).strip()
    ollama_url = str(getattr(args, "ollama_url", "http://127.0.0.1:11434/api/chat")).strip()
    stack_dir = Path(str(getattr(args, "stack_dir", "~/sanctum-agent-stack"))).expanduser()
    force = str(getattr(args, "force", "false")).strip().lower() == "true"

    harness = _load_harness_cfg(config_path)
    enabled = bool(harness.get("editor_rollup", False))
    mode = str(harness.get("mode", "direct")).strip().lower()
    if harness.get("stack_dir"):
        stack_dir = Path(str(harness["stack_dir"])).expanduser()

    ctx.log("init", enabled=enabled, force=force, mode=mode, model=model, stack_dir=str(stack_dir))

    if not enabled and not force:
        ctx.log("skipped", reason="harness.editor_rollup is false")
        return {"status": "skipped", "reason": "harness.editor_rollup is false", "outputs": []}

    today_entries = _load_entries(input_path)
    archive_entries = _load_entries(existing_path)

    # Determine target date & build today vs recent split
    if today_entries:
        latest_date = today_entries[0].get("date") or datetime.date.today().isoformat()
        today_ids = {e.get("id") for e in today_entries if e.get("id")}
        recent_entries = [
            e for e in archive_entries
            if e.get("id") not in today_ids and (e.get("date", "") < latest_date or not latest_date)
        ][:12]
    elif archive_entries:
        dates = sorted({e.get("date", "") for e in archive_entries if e.get("date")}, reverse=True)
        latest_date = dates[0] if dates else datetime.date.today().isoformat()
        today_entries = [e for e in archive_entries if e.get("date") == latest_date]
        recent_entries = [e for e in archive_entries if e.get("date") and e.get("date") < latest_date][:12]
    else:
        ctx.log("skipped", reason="no entries available")
        return {"status": "skipped", "reason": "no entries available", "outputs": []}

    soul_candidates = [
        stack_dir / "agents" / "editor" / "SOUL.md",
        Path(__file__).resolve().parent.parent.parent / "prompts" / "intel-editor.soul.md",
    ]
    soul_path = next((p for p in soul_candidates if p.is_file()), None)
    soul = soul_path.read_text(encoding="utf-8").strip() if soul_path else DEFAULT_SOUL
    prompt = _build_prompt(latest_date, today_entries, recent_entries)

    t0 = time.monotonic()
    engine = "ollama-gbnf"
    raw_out = ""
    fallback_err = ""

    if mode == "hermes":
        try:
            raw_out = _call_hermes(stack_dir, prompt)
            parsed = _extract_json_obj(raw_out)
            engine = "hermes"
        except Exception as exc:
            fallback_err = str(exc)[:220]
            ctx.log("hermes_fallback", error=fallback_err)
            raw_out = _call_ollama_chat(ollama_url, model, soul, prompt)
            parsed = _extract_json_obj(raw_out)
            engine = "ollama-gbnf-fallback"
    else:
        raw_out = _call_ollama_chat(ollama_url, model, soul, prompt)
        parsed = _extract_json_obj(raw_out)
        engine = "ollama-gbnf"

    duration_ms = int((time.monotonic() - t0) * 1000)

    # Normalize output contract
    top_signal = parsed.get("top_signal") or {}
    arcs = (parsed.get("multi_day_arcs") or [])[:3]
    watch = (parsed.get("watch_items") or [])[:4]

    rollup = {
        "schema_version": "1.0",
        "date": latest_date,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "generated_by": f"sanctum-editor ({engine})",
        "model": model,
        "today_count": len(today_entries),
        "history_count": len(recent_entries),
        "top_signal": {
            "headline": str(top_signal.get("headline", "")).strip(),
            "why_it_matters": str(top_signal.get("why_it_matters", "")).strip(),
            "source_ids": [str(x) for x in (top_signal.get("source_ids") or [])],
        },
        "multi_day_arcs": [
            {
                "theme": str(a.get("theme", "")).strip(),
                "trend": str(a.get("trend", "")).strip(),
                "entry_ids": [str(x) for x in (a.get("entry_ids") or [])],
            }
            for a in arcs if isinstance(a, dict) and a.get("theme")
        ],
        "watch_items": [str(w).strip() for w in watch if str(w).strip()],
    }

    encoded = json.dumps(rollup, indent=2, ensure_ascii=False) + "\n"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(encoded, encoding="utf-8")

    dated = output_path.parent / f"rollup-{latest_date.replace('-', '')}.json"
    if dated.resolve() != output_path.resolve():
        dated.write_text(encoded, encoding="utf-8")

    sha = hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]
    ctx.log(
        "rollup_written",
        engine=engine,
        date=latest_date,
        duration_ms=duration_ms,
        arcs=len(rollup["multi_day_arcs"]),
        watch=len(rollup["watch_items"]),
        sha256=sha,
        output=str(output_path),
    )

    return {
        "status": "ok",
        "date": latest_date,
        "engine": engine,
        "duration_ms": duration_ms,
        "top_signal_headline": rollup["top_signal"]["headline"],
        "arcs_count": len(rollup["multi_day_arcs"]),
        "watch_count": len(rollup["watch_items"]),
        "sha256": sha,
        "outputs": [str(output_path)],
    }
