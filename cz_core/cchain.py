"""
cchain engine — declarative function stacks.

A cchain is a JSON definition in <root>/cchains/<name>.cchain.json:
data, not code. The engine resolves $VARIABLES, executes steps through
the same cz_core.cli dispatch as direct calls (so every step writes its
own receipt), links step receipts into one chain receipt, and fails fast.

Zone vibe: chains are data (auditable/diffable), the engine exists once,
discovery is native. Chain receipt contract identical to tts-cchain's.
"""

import json
import re
from pathlib import Path

from . import cli as cz_cli
from . import config as config_mod


def discover_cchains(root: Path) -> dict:
    """Scan cchains/*.cchain.json -> {name: definition}."""
    cc_dir = root / "cchains"
    out: dict[str, dict] = {}
    if not cc_dir.exists():
        return out
    for f in sorted(cc_dir.glob("*.cchain.json")):
        try:
            defn = json.loads(f.read_text())
            defn["_path"] = str(f)
            out[defn.get("name", f.stem.replace(".cchain", ""))] = defn
        except json.JSONDecodeError:
            continue
    return out


def _resolve(args: dict, vars: dict) -> list:
    """Flatten {--flag: value} args into argv with $VARS substituted.
    Unresolved variables are left as-is so the error is visible."""
    argv = []
    for k, v in args.items():
        val = str(v)
        def sub(m):
            return vars.get(m.group(1), m.group(0))
        val = re.sub(r"\$([A-Z_]+)", sub, val)
        argv += [f"--{k}", val]
    return argv


def run_chain(name: str, chain_def: dict, root: Path,
              input_path: str, workdir: Path,
              extra_vars: dict | None = None, ctx=None) -> dict:
    """Execute a cchain definition. Returns the chain result dict."""
    workdir.mkdir(parents=True, exist_ok=True)
    cfg = config_mod.load_config()
    receipt_dir = config_mod.resolve_path(cfg, "receipt_dir", "_receipts")

    vars = {
        "INPUT": str(input_path),
        "WORK": str(workdir),
        **(extra_vars or {}),
    }
    # apply param defaults for any $VAR not supplied
    for key, spec in (chain_def.get("params") or {}).items():
        if key not in vars and "default" in spec:
            vars[key] = spec["default"]

    steps = []
    last_resolved_output = None
    for i, step in enumerate(chain_def["steps"], 1):
        argv = _resolve(step["args"], vars)
        fn = step["fn"]

        # capture the resolved --output (post-$VAR substitution) so the chain
        # receipt reports the true absolute path the child wrote to
        for j in range(len(argv) - 1):
            if argv[j] == "--output":
                last_resolved_output = argv[j + 1]
                break

        before = set(receipt_dir.glob(f"receipt-*-{fn}.txt"))
        if ctx:
            ctx.log("step_start", index=i, fn=fn, argv=argv)
        code = cz_cli.main([fn, *argv])
        new = sorted(set(receipt_dir.glob(f"receipt-*-{fn}.txt")) - before)
        entry = {
            "index": i,
            "fn": fn,
            "exit_code": code,
            "status": "ok" if code == 0 else "FAIL",
            "receipt": str(new[-1]) if new else None,
        }
        steps.append(entry)
        if ctx:
            ctx.log("step_done", **entry)
        if code != 0:
            if ctx:
                ctx.log("chain_abort", failed_fn=fn)
            return {"status": "FAIL", "failed_at": fn,
                    "chain": name, "steps": steps, "outputs": []}

    # Report the child's true output path (resolved/absolute), so the receipt
    # verification finds the file. Fall back to workdir if no --output given.
    out_path = last_resolved_output or str(workdir / "output.mp3")
    return {"status": "ok", "chain": name, "steps": steps,
            "outputs": [out_path]}



