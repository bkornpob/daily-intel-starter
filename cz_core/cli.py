"""
czone CLI — `czone <function> [--arg value ...]`

This is the ONLY code in the whole project that:
  - reads czone.config.json
  - opens/writes a receipt file
  - resolves which function folder to run

Everything else (function scripts) is pure logic, invoked through
this single call site. That is what makes "change the receipt
folder" a one-line edit to czone.config.json instead of an N-file
grep-and-replace.
"""

import argparse
import importlib.util
import os
import shutil
import sys
from pathlib import Path

from . import config as config_mod
from . import receipt as receipt_mod
from . import registry as registry_mod
from .context import Ctx


def _load_function_callable(manifest: dict):
    fn_path = Path(manifest["_path"])
    entry = manifest.get("entry", "run:main")
    mod_name, func_name = entry.split(":")
    mod_file = fn_path / f"{mod_name}.py"

    if not mod_file.exists():
        raise FileNotFoundError(f"entry module not found: {mod_file}")

    spec = importlib.util.spec_from_file_location(
        f"cz_function_{manifest.get('name', fn_path.name)}", mod_file
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return getattr(module, func_name)


def _build_arg_parser(fn_name: str, manifest: dict) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=f"czone {fn_name}", add_help=True)
    for p in manifest.get("params", []):
        kwargs = {
            "required": p.get("required", False),
            "help": (p.get("help", "") or "").replace("%", "%%"),
        }
        if "default" in p:
            kwargs["default"] = p["default"]
        if p.get("action"):
            kwargs["action"] = p["action"]
        parser.add_argument(f"--{p['name']}", **kwargs)
    return parser


def _print_help(registry: dict) -> None:
    print("czone — C-ZONE orchestration CLI")
    print()
    print("Usage:")
    print("  czone <function> [--arg value ...]   run a function, with a receipt")
    print("  czone list                            list available functions")
    print("  czone --help                          show this message")
    print()
    if registry:
        print("Available functions:")
        width = max(len(n) for n in registry) + 2
        for name, manifest in registry.items():
            desc = manifest.get("description", "")
            print(f"  {name:<{width}} {desc}")
    else:
        print("No functions discovered under functions/.")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv

    cfg = config_mod.load_config()
    root = Path(cfg["_root"])
    registry = registry_mod.discover_functions(root)

    if not argv or argv[0] in ("--help", "-h"):
        _print_help(registry)
        return 0

    if argv[0] == "list":
        for name in registry:
            print(name)
        from . import cchain as cchain_mod
        cchains = cchain_mod.discover_cchains(root)
        if cchains:
            print()
            print("cchain  (stack runner — run ./czone cchain for usage)")
            for name in cchains:
                print(f"{name}  (cchain: {cchains[name].get('description', '')})")
        return 0

    # ── cchain verb: `czone cchain <name> --input X [--workdir W] [--K V ...]`
    if argv[0] == "cchain":
        from . import cchain as cchain_mod
        if len(argv) < 2 or argv[1] in ("--help", "-h", "list"):
            cchains = cchain_mod.discover_cchains(root)
            print("usage: czone cchain <name> --input <path> [--workdir dir] [--KEY value ...]")
            print("available cchains:")
            for cname, d in cchains.items():
                print(f"  {cname:<20} {d.get('description', '')}")
            return 0
        cc_name, cc_args = argv[1], argv[2:]
        cchains = cchain_mod.discover_cchains(root)
        if cc_name not in cchains:
            print(f"czone: unknown cchain '{cc_name}'", file=sys.stderr)
            return 1

        # parse: --input/--workdir recognized, everything else becomes $VAR
        def _flag(flag):
            return cc_args[cc_args.index(flag) + 1] if flag in cc_args else None
        input_path = _flag("--input")
        if not input_path:
            print("czone cchain: --input is required", file=sys.stderr)
            return 1
        workdir = Path(_flag("--workdir") or "out")
        known = {"--input", "--workdir"}
        extra = {}
        i = 0
        while i < len(cc_args):
            a = cc_args[i]
            if a.startswith("--") and a not in known and i + 1 < len(cc_args):
                extra[a[2:].upper()] = cc_args[i + 1]
                i += 2
            else:
                i += 1

        receipt_dir = config_mod.resolve_path(cfg, "receipt_dir", "_receipts")
        r_path = receipt_mod.receipt_path(receipt_dir, f"cchain-{cc_name}")
        invocation = {"argv": ["cchain", cc_name, *cc_args],
                      "config_path": cfg["_config_path"]}
        args_dict = {"input": input_path, "workdir": str(workdir), **extra}
        receipt_mod.start(r_path, f"cchain-{cc_name}", args_dict,
                          invocation=invocation)
        ctx = Ctx(r_path, f"cchain-{cc_name}")

        try:
            result = cchain_mod.run_chain(
                cc_name, cchains[cc_name], root, input_path, workdir,
                extra_vars=extra, ctx=ctx) or {}
        except Exception as exc:
            receipt_mod.fail(r_path, f"cchain-{cc_name}", exc)
            print(f"czone: cchain {cc_name} FAILED — see {r_path}", file=sys.stderr)
            return 1
        receipt_mod.end(r_path, f"cchain-{cc_name}", result)
        print(f"czone: cchain {cc_name} OK — receipt: {r_path}")
        return 0 if result.get("status") != "FAIL" else 1

    fn_name, fn_args = argv[0], argv[1:]

    if fn_name not in registry:
        print(f"czone: unknown function '{fn_name}'", file=sys.stderr)
        print("run 'czone --help' to see available functions", file=sys.stderr)
        return 1

    # ── interpreter re-exec: a manifest may declare "interpreter" (e.g.
    # /usr/bin/python3, which carries heavy deps like torch) — re-exec
    # into it instead of duplicating those deps into the default venv.
    # Runs before the receipt opens, so no double receipts. One-shot
    # guard via CZONE_REEXEC prevents loops. Functions without the key
    # keep running under the current interpreter unchanged.
    want_interp = registry[fn_name].get("interpreter")
    if want_interp and not os.environ.get("CZONE_REEXEC"):
        target = shutil.which(want_interp) or want_interp
        if Path(target).resolve() != Path(sys.executable).resolve():
            os.environ["CZONE_REEXEC"] = "1"
            os.execv(target, [target, str(root / "czone"), *argv])

    manifest = registry[fn_name]
    parser = _build_arg_parser(fn_name, manifest)
    args_ns = parser.parse_args(fn_args)
    args_dict = vars(args_ns)

    receipt_dir = config_mod.resolve_path(cfg, "receipt_dir", "_receipts")
    r_path = receipt_mod.receipt_path(receipt_dir, fn_name)

    invocation = {"argv": [fn_name, *fn_args], "config_path": cfg["_config_path"]}
    receipt_mod.start(r_path, fn_name, args_dict, invocation=invocation)

    ctx = Ctx(r_path, fn_name)
    func = _load_function_callable(manifest)

    try:
        result = func(args_ns, ctx) or {}
    except Exception as exc:  # noqa: BLE001 - deliberately broad: any function failure is a FAIL receipt
        receipt_mod.fail(r_path, fn_name, exc)
        print(f"czone: {fn_name} FAILED — see {r_path}", file=sys.stderr)
        return 1

    # ── function-specific stdout (mirror receipt info for the user) ──────
    if fn_name == "serve-list":
        servers = result.get("servers", [])
        if not servers:
            print("no live HTTP servers found")
        else:
            # dedupe dual-stack (ipv4+ipv6 same pid/port) for readability
            seen = set()
            deduped = []
            for s in servers:
                key = (s["pid"], s["port"])
                if key in seen:
                    continue
                seen.add(key)
                deduped.append(s)
            print(f"{'PORT':<6} {'HOST':<16} {'PID':<8} PROCESS")
            for s in deduped:
                print(f"{s['port']:<6} {s['host']:<16} {s['pid']:<8} {s['proc']}")
            servers = deduped
        print(f"\n{len(servers)} server(s) — close one with: czone serve-stop --port <port>")

    receipt_mod.end(r_path, fn_name, result)
    rc = int(result.get("exit_code", 0))
    if rc == 0:
        print(f"czone: {fn_name} OK — receipt: {r_path}")
    else:
        print(f"czone: {fn_name} FAILED (exit {rc}) — receipt: {r_path}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
