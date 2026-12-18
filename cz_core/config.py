"""
Config resolution — the ONE place czone.config.json is read.

Resolved relative to this file's location (C-ZONE root), NOT the
current working directory and NOT hardcoded per-machine paths.
This is what makes "copy the whole C-ZONE folder elsewhere" work:
nothing inside cz_core ever assumes an absolute path from outside
the folder tree.
"""

import json
from pathlib import Path

CONFIG_FILENAME = "czone.config.json"


def find_root() -> Path:
    """The C-ZONE root is the parent of the cz_core package itself."""
    return Path(__file__).resolve().parent.parent


def load_config(override_path: str | None = None) -> dict:
    root = find_root()
    cfg_path = Path(override_path).resolve() if override_path else root / CONFIG_FILENAME

    if not cfg_path.exists():
        raise FileNotFoundError(
            f"czone.config.json not found at {cfg_path}. "
            f"C-ZONE root was resolved as {root} — is the folder structure intact?"
        )

    cfg = json.loads(cfg_path.read_text())
    # Internal bookkeeping keys, not part of the user-facing schema.
    cfg["_root"] = str(root)
    cfg["_config_path"] = str(cfg_path)
    return cfg


def resolve_path(cfg: dict, key: str, default: str) -> Path:
    """Resolve a config path value relative to the C-ZONE root."""
    root = Path(cfg["_root"])
    rel = cfg.get(key, default)
    return (root / rel).resolve()
