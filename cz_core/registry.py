"""
Function discovery — scans functions/*/manifest.json.

Adding a new function never touches cz_core: drop a folder with a
manifest.json under functions/ and `czone list` picks it up.
"""

import json
from pathlib import Path


def discover_functions(root: Path) -> dict:
    fn_dir = root / "functions"
    registry: dict[str, dict] = {}
    if not fn_dir.exists():
        return registry

    for child in sorted(fn_dir.iterdir()):
        if not child.is_dir():
            continue
        manifest_path = child / "manifest.json"
        if not manifest_path.exists():
            continue
        manifest = json.loads(manifest_path.read_text())
        manifest["_path"] = str(child)
        name = manifest.get("name", child.name)
        registry[name] = manifest

    return registry
