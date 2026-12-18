"""hermes-status — Read-Only Health & Inventory Audit for Local Hermes Profiles."""

import json
import shutil
import sqlite3
import urllib.request
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None


def _get_ollama_models(ollama_url: str) -> tuple[bool, set]:
    url = ollama_url.rstrip("/") + "/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        names = set()
        for m in data.get("models", []):
            n = m.get("name", "")
            if n:
                names.add(n)
                names.add(n.split(":")[0])
        return True, names
    except Exception:
        return False, set()


def _count_sessions(db_path: Path) -> int:
    if not db_path.is_file():
        return 0
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM sessions")
        val = int(cur.fetchone()[0])
        conn.close()
        return val
    except Exception:
        return -1


def main(args, ctx):
    ollama_url = str(getattr(args, "ollama_url", "http://127.0.0.1:11434") or "http://127.0.0.1:11434").strip()
    hermes_bin = shutil.which("hermes") or str(Path.home() / ".local" / "bin" / "hermes")
    hermes_ok = Path(hermes_bin).is_file()
    ollama_ok, ollama_models = _get_ollama_models(ollama_url)

    profiles_root = Path.home() / ".hermes" / "profiles"
    profiles = []

    if profiles_root.is_dir():
        for pdir in sorted(profiles_root.iterdir()):
            if not pdir.is_dir() or pdir.name.startswith("."):
                continue
            cfg_path = pdir / "config.yaml"
            model_name = ""
            provider = ""
            num_ctx = None
            toolsets = None
            if cfg_path.is_file() and yaml is not None:
                try:
                    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
                    m = cfg.get("model") or {}
                    if isinstance(m, dict):
                        model_name = str(m.get("default", ""))
                        provider = str(m.get("provider", ""))
                        num_ctx = m.get("ollama_num_ctx") or m.get("context_length")
                    pt = cfg.get("platform_toolsets") or {}
                    if isinstance(pt, dict) and "cli" in pt:
                        toolsets = pt["cli"]
                except Exception:
                    pass
            local_ready = (
                provider == "custom"
                and ollama_ok
                and (model_name in ollama_models or f"{model_name}:latest" in ollama_models)
                and (num_ctx is None or int(num_ctx) >= 64000)
            )
            entry = {
                "profile": pdir.name,
                "provider": provider,
                "model": model_name,
                "num_ctx": num_ctx,
                "cli_toolsets": toolsets,
                "has_soul": (pdir / "SOUL.md").is_file(),
                "sessions_count": _count_sessions(pdir / "state.db"),
                "local_ollama_ready": local_ready if provider == "custom" else None,
            }
            profiles.append(entry)
            ctx.log("profile", **entry)

    return {
        "status": "ok" if hermes_ok else "missing_hermes",
        "hermes_bin": hermes_bin if hermes_ok else "",
        "ollama_alive": ollama_ok,
        "profiles_count": len(profiles),
        "profiles": profiles,
    }
