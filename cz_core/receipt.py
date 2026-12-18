"""
Receipt writing — the ONE canonical implementation.

Design intent (per project decision):
  - Receipts stay RAW / append-only / human-readable text, not JSON files —
    they're meant to be read verbatim in a terminal, and parsed properly
    later by a separate downstream tool. This module does not try to be
    that downstream tool.
  - Every line is still as ENRICHED as practical: ISO-8601 timestamps with
    timezone, the function tag, and a JSON blob of structured detail inline
    after the human-readable prefix. This gives a future parser a stable
    anchor (the JSON blob) without sacrificing "just read the file" utility.
  - No function script imports this directly. cz_core.cli is the only
    caller. This is what eliminates the "edit N files to change the
    receipt folder" problem: there is exactly one call site.
"""

import json
import subprocess
import traceback
from datetime import datetime
from pathlib import Path


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def _json(detail: dict) -> str:
    return json.dumps(detail, default=str, sort_keys=True)


def receipt_path(receipt_dir: Path, fn_tag: str) -> Path:
    """One timestamped receipt file per invocation. Matches the existing
    naming convention already in use: receipt-YYYYMMDD-HHMMSS-<fn_tag>.txt
    """
    receipt_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    return receipt_dir / f"receipt-{ts}-{fn_tag}.txt"


def _write(path: Path, line: str) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def start(path: Path, fn_tag: str, args_dict: dict, invocation: dict | None = None) -> None:
    detail = {"args": args_dict}
    if invocation:
        detail["invocation"] = invocation
    _write(path, f"[{_now()}] START {fn_tag} {_json(detail)}")


def intermediary(_path: Path, _fn_tag: str, _step: str, **detail) -> None:
    # Leading underscores on the fixed params (not just style) are load-bearing:
    # they keep this signature from colliding with a caller's own detail kwargs
    # like path=, step=, or fn_tag= — which is exactly the bug this comment
    # is here to stop someone from reintroducing.
    _write(_path, f"[{_now()}] STEP {_fn_tag}.{_step} {_json(detail)}")


def _stat_dump(path: Path, target: Path) -> None:
    """Verbatim `stat` output for a produced file — mirrors the format
    already in use in existing C-ZONE receipts (see uploaded example)."""
    if not target.exists():
        _write(path, f"  File: {target}  (MISSING — not found at receipt time)")
        return
    _write(path, f"  File: {target}")
    try:
        result = subprocess.run(
            ["stat", str(target)], capture_output=True, text=True, check=False
        )
        for line in result.stdout.rstrip("\n").splitlines():
            _write(path, "  " + line)
    except FileNotFoundError:
        # `stat` binary not available on this system — fall back to a
        # minimal enrichment via Python's own stat, still verbatim-ish.
        st = target.stat()
        _write(path, f"  size: {st.st_size}  mtime: {datetime.fromtimestamp(st.st_mtime).isoformat()}")


def end(path: Path, fn_tag: str, result: dict) -> None:
    _write(path, f"[{_now()}] END {fn_tag} {_json({'result': result})}")
    for out in result.get("outputs", []) or []:
        _stat_dump(path, Path(out))


def fail(path: Path, fn_tag: str, exc: BaseException) -> None:
    detail = {"error_type": type(exc).__name__, "error": str(exc)}
    _write(path, f"[{_now()}] FAIL {fn_tag} {_json(detail)}")
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    for line in tb.rstrip("\n").splitlines():
        _write(path, "  " + line)
