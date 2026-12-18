"""hermes-profile-ensure — Idempotent Sanctum Hermes Profile Provisioner.

Ensures:
  1. Local Ollama alias model exists with num_ctx >= 64000 (Hermes minimum)
  2. Isolated Hermes profile (~/.hermes/profiles/<profile>) exists (--no-credentials --no-skills)
  3. Profile config.yaml points to local Ollama with scoped platform_toolsets.cli
  4. Profile .env has OPENAI_API_KEY=ollama (never logged to receipts)
  5. Optional SOUL.md is synced into the profile directory
"""

import hashlib
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None


def _ollama_models(ollama_base_url: str) -> set:
    tags_url = ollama_base_url.rstrip("/")
    if tags_url.endswith("/v1"):
        tags_url = tags_url[:-3]
    tags_url += "/api/tags"
    try:
        with urllib.request.urlopen(tags_url, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        names = set()
        for m in data.get("models", []):
            n = m.get("name", "")
            if n:
                names.add(n)
                names.add(n.split(":")[0])
        return names
    except Exception:
        return set()


def main(args, ctx):
    if yaml is None:
        raise RuntimeError("PyYAML is required for hermes-profile-ensure")

    profile = str(getattr(args, "profile", "") or "").strip()
    if not profile or profile in ("default", ".", ".."):
        raise ValueError("profile must be a non-empty named profile (not 'default')")

    base_model = str(getattr(args, "base_model", "qwen3.5:4b") or "qwen3.5:4b").strip()
    model_alias = str(getattr(args, "model_alias", "") or "").strip() or f"{profile}-4b"
    num_ctx = max(64000, int(getattr(args, "num_ctx", 65536) or 65536))
    ollama_base_url = str(getattr(args, "ollama_base_url", "http://127.0.0.1:11434/v1") or "").strip()
    soul_arg = str(getattr(args, "soul", "") or "").strip()
    toolsets_arg = str(getattr(args, "toolsets", "") or "").strip()
    reasoning = str(getattr(args, "reasoning", "none") or "none").strip()
    max_turns = max(1, int(getattr(args, "max_turns", 2) or 2))
    force_model = str(getattr(args, "force_model", "false") or "false").strip().lower() in ("1", "true", "yes")

    toolsets = [t.strip() for t in toolsets_arg.split(",") if t.strip()]
    profile_dir = Path.home() / ".hermes" / "profiles" / profile

    ctx.log(
        "init",
        profile=profile,
        base_model=base_model,
        model_alias=model_alias,
        num_ctx=num_ctx,
        toolsets=toolsets,
        profile_exists=profile_dir.is_dir(),
    )

    # 1. Ensure Ollama 64K alias model exists
    existing_models = _ollama_models(ollama_base_url)
    model_created = False
    if force_model or (model_alias not in existing_models and f"{model_alias}:latest" not in existing_models):
        mf = Path(f"/tmp/Modelfile.{model_alias}")
        mf.write_text(f"FROM {base_model}\nPARAMETER num_ctx {num_ctx}\n", encoding="utf-8")
        try:
            proc = subprocess.run(
                ["ollama", "create", model_alias, "-f", str(mf)],
                capture_output=True,
                text=True,
                timeout=90,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"ollama create failed rc={proc.returncode}: {proc.stderr.strip()[:240]}")
            model_created = True
            ctx.log("ollama_model_created", model_alias=model_alias, base_model=base_model, num_ctx=num_ctx)
        finally:
            mf.unlink(missing_ok=True)
    else:
        ctx.log("ollama_model_present", model_alias=model_alias)

    # 2. Ensure isolated Hermes profile exists
    profile_created = False
    if not profile_dir.is_dir():
        hermes_bin = shutil.which("hermes") or str(Path.home() / ".local" / "bin" / "hermes")
        proc = subprocess.run(
            [hermes_bin, "profile", "create", profile, "--no-credentials", "--no-skills"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0 and not profile_dir.is_dir():
            raise RuntimeError(f"hermes profile create failed rc={proc.returncode}: {proc.stderr.strip()[:240]}")
        profile_created = True
        ctx.log("profile_created", profile=profile, path=str(profile_dir))

    # 3. Write config.yaml
    cfg_path = profile_dir / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    if not isinstance(cfg, dict):
        cfg = {}
    cfg["model"] = {
        "default": model_alias,
        "provider": "custom",
        "base_url": ollama_base_url,
        "context_length": num_ctx,
        "ollama_num_ctx": num_ctx,
    }
    cfg["platform_toolsets"] = {"cli": toolsets}
    cfg.setdefault("agent", {})
    cfg["agent"]["reasoning_effort"] = reasoning
    cfg["agent"]["max_turns"] = max_turns
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    # 4. Ensure .env has dummy key for local Ollama
    env_path = profile_dir / ".env"
    env_txt = env_path.read_text(encoding="utf-8") if env_path.is_file() else ""
    if "OPENAI_API_KEY=" not in env_txt:
        env_txt = env_txt.rstrip() + "\nOPENAI_API_KEY=ollama\n"
        env_path.write_text(env_txt, encoding="utf-8")
        try:
            env_path.chmod(0o600)
        except Exception:
            pass

    # 5. Optional SOUL.md sync
    soul_sha = ""
    if soul_arg:
        src_soul = Path(soul_arg).expanduser()
        if not src_soul.is_file():
            raise FileNotFoundError(f"SOUL.md not found: {src_soul}")
        content = src_soul.read_text(encoding="utf-8")
        (profile_dir / "SOUL.md").write_text(content, encoding="utf-8")
        soul_sha = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
        ctx.log("soul_synced", source=str(src_soul), sha256=soul_sha)

    return {
        "status": "ok",
        "profile": profile,
        "profile_dir": str(profile_dir),
        "profile_created": profile_created,
        "model_alias": model_alias,
        "model_created": model_created,
        "num_ctx": num_ctx,
        "toolsets": toolsets,
        "soul_sha256": soul_sha,
    }
