"""hermes-run — Universal Receipt-Audited C-ZONE Runner for Hermes Agent.

Invokes `hermes -p <profile> chat --query-file - --oneshot -Q` with clean
weekly/monthly/named/stateless `--continue` session management (never passing
forbidden creation override flags on resume), optional JSON extraction, and
full receipt logging (profile, session, duration_ms, exit_code, output_sha256).
"""

import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path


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


def _resolve_session(profile: str, policy: str, explicit: str) -> str:
    if explicit:
        return explicit
    p = (policy or "weekly").strip().lower()
    if p == "stateless":
        return ""
    now = datetime.datetime.now()
    if p == "monthly":
        return f"{profile}-{now.strftime('%Y-%m')}"
    if p == "weekly":
        iso = now.isocalendar()
        return f"{profile}-{iso.year}-W{iso.week:02d}"
    return ""


def main(args, ctx):
    profile = str(getattr(args, "profile", "") or "").strip()
    prompt_inline = str(getattr(args, "prompt", "") or "")
    prompt_file = str(getattr(args, "prompt_file", "") or "").strip()
    output_arg = str(getattr(args, "output", "") or "").strip()
    session_policy = str(getattr(args, "session_policy", "weekly") or "weekly").strip().lower()
    session_explicit = str(getattr(args, "session", "") or "").strip()
    expect_json = str(getattr(args, "expect_json", "false") or "false").strip().lower() in ("1", "true", "yes")
    timeout = max(10, int(getattr(args, "timeout", 120) or 120))

    if not profile:
        raise ValueError("--profile is required")

    if prompt_file:
        pf = Path(prompt_file).expanduser()
        if not pf.is_file():
            raise FileNotFoundError(f"prompt file not found: {pf}")
        prompt_text = pf.read_text(encoding="utf-8")
    elif prompt_inline.strip():
        prompt_text = prompt_inline
    else:
        raise ValueError("Provide either --prompt or --prompt-file")

    hermes_bin = shutil.which("hermes") or str(Path.home() / ".local" / "bin" / "hermes")
    if not Path(hermes_bin).is_file():
        raise FileNotFoundError(f"hermes binary not found at {hermes_bin}")

    session_name = _resolve_session(profile, session_policy, session_explicit)
    cmd = [hermes_bin, "-p", profile, "chat", "--query-file", "-", "--oneshot", "-Q"]
    if session_name:
        cmd.extend(["--continue", session_name, "--create-if-missing"])

    prompt_sha = hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()[:16]
    ctx.log(
        "init",
        profile=profile,
        session=session_name or "stateless",
        session_policy=session_policy,
        expect_json=expect_json,
        prompt_chars=len(prompt_text),
        prompt_sha256=prompt_sha,
    )

    env = dict(os.environ)
    env["PATH"] = f"{Path.home() / '.local/bin'}:/usr/local/bin:/usr/bin:/bin:" + env.get("PATH", "")

    t0 = time.monotonic()
    proc = subprocess.run(
        cmd,
        input=prompt_text,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )
    duration_ms = int((time.monotonic() - t0) * 1000)

    resumed = "Resumed session" in (proc.stderr or "")
    sess_match = re.search(r"session_id:\s*(\S+)", proc.stderr or "")
    session_id = sess_match.group(1) if sess_match else ""

    if proc.returncode != 0 or not proc.stdout.strip():
        err_detail = (proc.stderr or proc.stdout or "").strip()[:300]
        ctx.log("failed", exit_code=proc.returncode, duration_ms=duration_ms, error=err_detail)
        raise RuntimeError(f"hermes rc={proc.returncode}: {err_detail}")

    out_text = proc.stdout.strip()
    if expect_json:
        parsed = _extract_json_obj(out_text)
        out_text = json.dumps(parsed, indent=2, ensure_ascii=False) + "\n"
    else:
        out_text = out_text + "\n"

    out_sha = hashlib.sha256(out_text.encode("utf-8")).hexdigest()[:16]
    outputs = []
    if output_arg:
        out_path = Path(output_arg).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(out_text, encoding="utf-8")
        outputs.append(str(out_path))

    ctx.log(
        "completed",
        profile=profile,
        session=session_name or "stateless",
        session_id=session_id,
        resumed=resumed,
        duration_ms=duration_ms,
        output_chars=len(out_text),
        output_sha256=out_sha,
    )

    return {
        "status": "ok",
        "profile": profile,
        "session": session_name or "stateless",
        "session_id": session_id,
        "resumed": resumed,
        "duration_ms": duration_ms,
        "output_chars": len(out_text),
        "output_sha256": out_sha,
        "outputs": outputs,
    }
