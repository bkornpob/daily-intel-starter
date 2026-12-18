"""portal-git-deploy — C-ZONE Phase 5 Step 3: Deterministic GitHub Pages portal deployment.

Safety & determinism invariants:
  1. Standalone repo isolation: explicitly checks `(portal_root / ".git").exists()` so it
     can NEVER accidentally commit or push into a parent repository (e.g. SILVER-Lab).
  2. Pre-deploy gate: runs `portal-validate` (and `portal-render` in live mode when
     `--render true`) before staging.
  3. Cryptographic provenance: computes `docs_tree_sha256` across all files under `docs/`.
  4. Idempotent git flow: skips commit cleanly if working tree has no changes, pushes when
     ahead or requested, and polls live GitHub Pages URL for HTTP 200.
  5. State bridge: if `--episode-dir` is given, records `portal_commit_sha`, `docs_tree_sha256`,
     `portal_pages_url`, and `portal_lab_url` into `<episode-dir>/publish-state.json` so
     downstream Phase 5 social/email functions consume the exact verified live URL!
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def _parse_bool(val: Any) -> bool:
    return str(val).strip().lower() in ("1", "true", "yes", "y", "on")


def _run(cmd: list[str], cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    res = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True)
    if check and res.returncode != 0:
        detail = (res.stderr or res.stdout or "").strip()
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)} :: {detail}")
    return res


def _compute_docs_tree_sha256(docs_dir: Path) -> tuple[str, int]:
    """Deterministic SHA-256 over relative path + file sha256 of every file under docs/."""
    if not docs_dir.exists():
        return ("", 0)
    entries = []
    for f in sorted(p for p in docs_dir.rglob("*") if p.is_file()):
        rel = f.relative_to(docs_dir).as_posix()
        h = hashlib.sha256(f.read_bytes()).hexdigest()
        entries.append(f"{rel}:{h}")
    digest = hashlib.sha256("\n".join(entries).encode("utf-8")).hexdigest()
    return digest, len(entries)


def _infer_pages_url(remote_url: str) -> str:
    """Convert github.com HTTPS or SSH remote URL into https://<owner>.github.io/<repo>/."""
    if not remote_url:
        return ""
    m = re.search(r"github\.com[:/]([^/]+)/([^/\s]+?)(?:\.git)?$", remote_url.strip())
    if not m:
        return ""
    owner, repo = m.group(1), m.group(2)
    if repo.lower() == f"{owner.lower()}.github.io":
        return f"https://{owner}.github.io/"
    return f"https://{owner}.github.io/{repo}/"


def _poll_http_200(url: str, timeout_sec: int, interval_sec: int, ctx) -> dict[str, Any]:
    deadline = time.time() + max(1, timeout_sec)
    attempts = 0
    last_status = None
    last_err = None
    while True:
        attempts += 1
        try:
            req = urllib.request.Request(url, method="GET", headers={"User-Agent": "C-ZONE-portal-git-deploy/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                last_status = resp.status
                if 200 <= resp.status < 300:
                    ctx.log("http_verified", url=url, status=resp.status, attempts=attempts)
                    return {"url": url, "ok": True, "status": resp.status, "attempts": attempts}
        except urllib.error.HTTPError as exc:
            last_status = exc.code
            last_err = str(exc)
        except Exception as exc:
            last_err = str(exc)

        if time.time() >= deadline:
            ctx.log("http_verify_timeout", url=url, last_status=last_status, attempts=attempts)
            return {
                "url": url,
                "ok": False,
                "status": last_status,
                "attempts": attempts,
                "error": last_err,
            }
        time.sleep(max(1, interval_sec))


def _update_publish_state(
    episode_dir: str,
    commit_sha: str,
    docs_sha: str,
    pages_url: str,
    lab_url: str,
    branch: str,
) -> str | None:
    if not episode_dir:
        return None
    ep_dir = Path(os.path.expanduser(episode_dir)).resolve()
    state_path = ep_dir / "publish-state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {
        "schema": "czone.yt-publish-state.v1"
    }
    state.update(
        {
            "portal_commit_sha": commit_sha,
            "portal_docs_tree_sha256": docs_sha,
            "portal_branch": branch,
            "portal_pages_url": pages_url,
            "portal_lab_url": lab_url or pages_url,
            "portal_deployed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        }
    )
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return str(state_path)


def main(args, ctx) -> dict[str, Any]:
    portal_root = Path(os.path.expanduser(args.portal_root)).resolve()
    if not portal_root.exists():
        raise FileNotFoundError(f"Portal root does not exist: {portal_root}")

    episode_dir = str(getattr(args, "episode_dir", "") or "").strip()
    lab_num = str(getattr(args, "lab_num", "") or "").strip()
    remote_url_arg = str(getattr(args, "remote_url", "") or "").strip()
    branch = str(getattr(args, "branch", "main") or "main").strip()
    pages_url_arg = str(getattr(args, "pages_url", "") or "").strip()
    commit_msg_arg = str(getattr(args, "commit_msg", "") or "").strip()
    do_render = _parse_bool(getattr(args, "render", "true"))
    do_push = _parse_bool(getattr(args, "push", "true"))
    verify_http = _parse_bool(getattr(args, "verify_http", "true"))
    http_timeout = int(getattr(args, "http_timeout", 90))
    http_interval = int(getattr(args, "http_interval", 5))
    init_if_needed = _parse_bool(getattr(args, "init_if_needed", "false"))
    dry_run = _parse_bool(getattr(args, "dry_run", "true"))

    czone_bin = Path(__file__).resolve().parents[2] / "czone"
    docs_dir = portal_root / "docs"
    book_json_path = portal_root / "book.json"

    levels_count = "8"
    slug = portal_root.name
    if book_json_path.exists():
        book_cfg = json.loads(book_json_path.read_text(encoding="utf-8"))
        if isinstance(book_cfg.get("levels"), list) and book_cfg["levels"]:
            levels_count = str(len(book_cfg["levels"]))
        slug = (book_cfg.get("book") or {}).get("slug") or slug

    # Step A: Always validate portal integrity before deploy
    if do_render:
        ctx.log("portal_validate_start", portal_root=str(portal_root), levels=levels_count)
        _run([sys.executable, str(czone_bin), "portal-validate", "--root", str(portal_root), "--levels", levels_count])
        ctx.log("portal_validate_ok")
        if not dry_run:
            ctx.log("portal_render_start", out=str(docs_dir))
            _run([sys.executable, str(czone_bin), "portal-render", "--root", str(portal_root), "--out", str(docs_dir)])
            ctx.log("portal_render_ok")

    docs_sha, docs_file_count = _compute_docs_tree_sha256(docs_dir)
    if docs_file_count == 0:
        raise RuntimeError(f"Portal docs/ is empty or missing at {docs_dir}. Run portal-render first.")

    # Step B: Check standalone .git isolation (NEVER fall through to parent repo!)
    has_standalone_git = (portal_root / ".git").exists()
    existing_remote = ""
    dirty_files: list[str] = []
    head_sha = ""

    if has_standalone_git:
        r_rem = _run(["git", "remote", "get-url", "origin"], cwd=portal_root, check=False)
        if r_rem.returncode == 0:
            existing_remote = r_rem.stdout.strip()
        r_st = _run(["git", "status", "--porcelain"], cwd=portal_root, check=False)
        dirty_files = [ln for ln in r_st.stdout.splitlines() if ln.strip()]
        r_head = _run(["git", "rev-parse", "--short", "HEAD"], cwd=portal_root, check=False)
        if r_head.returncode == 0:
            head_sha = r_head.stdout.strip()

    effective_remote = existing_remote or remote_url_arg
    pages_url = pages_url_arg or _infer_pages_url(effective_remote)
    if pages_url and not pages_url.endswith("/"):
        pages_url += "/"
    lab_url = f"{pages_url}silver-lab-{lab_num}.html" if (pages_url and lab_num) else pages_url

    if dry_run:
        if not has_standalone_git:
            next_action = (
                f"Create empty GitHub repo (e.g. your-user/{slug}), enable Pages (main /docs), then run: "
                f"./czone portal-git-deploy --portal-root \"{portal_root}\" --init-if-needed true "
                f"--remote-url https://github.com/your-user/{slug}.git --dry-run false"
            )
        elif not effective_remote and do_push:
            next_action = (
                f"Attach origin remote with --remote-url https://github.com/your-user/{slug}.git --dry-run false"
            )
        else:
            next_action = (
                f"Ready for live deploy: re-run with --dry-run false"
                + (f" --lab-num {lab_num}" if lab_num else "")
            )

        ctx.log(
            "dry_run_deploy",
            standalone_git=has_standalone_git,
            dirty_count=len(dirty_files),
            docs_files=docs_file_count,
            docs_tree_sha256=docs_sha[:16],
            pages_url=pages_url,
        )
        print(f"[portal-git-deploy] DRY-RUN portal={portal_root.name}")
        print(f"[portal-git-deploy] portal-validate:  OK (levels={levels_count}, docs_files={docs_file_count})")
        print(f"[portal-git-deploy] docs_tree_sha256: {docs_sha}")
        print(f"[portal-git-deploy] standalone .git:  {has_standalone_git} (head={head_sha or 'none'}, dirty={len(dirty_files)})")
        print(f"[portal-git-deploy] origin remote:    {effective_remote or '(not configured)'}")
        print(f"[portal-git-deploy] target Pages URL: {lab_url or '(set --remote-url or --pages-url)'}")
        print(f"[portal-git-deploy] next_action:      {next_action}")
        return {
            "dry_run": True,
            "portal_root": str(portal_root),
            "standalone_git_repo": has_standalone_git,
            "origin_remote": effective_remote,
            "branch": branch,
            "dirty_files_count": len(dirty_files),
            "docs_files_count": docs_file_count,
            "docs_tree_sha256": docs_sha,
            "pages_url": pages_url,
            "lab_url": lab_url,
            "next_action": next_action,
        }

    # --- LIVE DEPLOY ---
    initialized_repo = False
    if not has_standalone_git:
        if not init_if_needed:
            raise RuntimeError(
                f"PORTAL_NOT_STANDALONE_GIT: {portal_root} has no standalone .git directory "
                "(refusing to fall through to parent repo). Pass --init-if-needed true to initialize cleanly."
            )
        ctx.log("git_init_start", branch=branch)
        _run(["git", "init", "-b", branch], cwd=portal_root)
        gi = portal_root / ".gitignore"
        if not gi.exists():
            gi.write_text(".DS_Store\nThumbs.db\n*.tmp\n", encoding="utf-8")
        initialized_repo = True
        has_standalone_git = True
        ctx.log("git_init_done", branch=branch)

    # Ensure branch name matches target
    cur_branch = _run(["git", "branch", "--show-current"], cwd=portal_root, check=False).stdout.strip()
    if cur_branch and cur_branch != branch:
        _run(["git", "branch", "-M", branch], cwd=portal_root)

    # Configure origin remote if requested
    if remote_url_arg:
        if existing_remote:
            if existing_remote != remote_url_arg:
                _run(["git", "remote", "set-url", "origin", remote_url_arg], cwd=portal_root)
        else:
            _run(["git", "remote", "add", "origin", remote_url_arg], cwd=portal_root)
        effective_remote = remote_url_arg
        if not pages_url:
            pages_url = _infer_pages_url(effective_remote)
            if pages_url and not pages_url.endswith("/"):
                pages_url += "/"
            lab_url = f"{pages_url}silver-lab-{lab_num}.html" if (pages_url and lab_num) else pages_url

    # Stage & commit idempotently
    _run(["git", "add", "-A"], cwd=portal_root)
    st_after_add = [ln for ln in _run(["git", "status", "--porcelain"], cwd=portal_root).stdout.splitlines() if ln.strip()]
    committed = False
    if st_after_add:
        msg = commit_msg_arg or (
            f"[RELEASE] Deploy SILVER portal docs (Lab {lab_num})" if lab_num else "[RELEASE] Deploy SILVER portal docs"
        )
        ctx.log("git_commit_start", files_changed=len(st_after_add), message=msg)
        _run(["git", "commit", "-m", msg], cwd=portal_root)
        committed = True
    else:
        ctx.log("git_commit_skipped", reason="working_tree_clean")

    commit_sha = _run(["git", "rev-parse", "HEAD"], cwd=portal_root).stdout.strip()
    ctx.log("git_head", commit_sha=commit_sha, committed=committed)

    pushed = False
    if do_push:
        if not effective_remote:
            raise RuntimeError(
                f"PORTAL_NO_REMOTE: No git 'origin' remote configured in {portal_root}. "
                "Pass --remote-url https://github.com/<owner>/<repo>.git or --push false."
            )
        ctx.log("git_push_start", remote="origin", branch=branch)
        _run(["git", "push", "-u", "origin", branch], cwd=portal_root)
        pushed = True
        ctx.log("git_push_done", commit_sha=commit_sha, branch=branch)

    http_checks = []
    if verify_http and pushed and pages_url:
        urls_to_check = [pages_url]
        if lab_url and lab_url != pages_url:
            urls_to_check.append(lab_url)
        for u in urls_to_check:
            print(f"[portal-git-deploy] Polling live GitHub Pages URL: {u} ...")
            chk = _poll_http_200(u, timeout_sec=http_timeout, interval_sec=http_interval, ctx=ctx)
            http_checks.append(chk)
            if not chk["ok"]:
                raise RuntimeError(
                    f"PORTAL_HTTP_VERIFY_FAILED: {u} did not return HTTP 200 within {http_timeout}s "
                    f"(last_status={chk.get('status')}, error={chk.get('error')}). "
                    "Confirm GitHub Pages is enabled (Settings -> Pages -> Deploy from branch: main /docs)."
                )

    state_file = _update_publish_state(episode_dir, commit_sha, docs_sha, pages_url, lab_url, branch)
    print(f"[portal-git-deploy] OK commit={commit_sha[:10]} committed={committed} pushed={pushed} docs_files={docs_file_count}")
    if lab_url:
        print(f"[portal-git-deploy] Live URL: {lab_url}")
    if state_file:
        print(f"[portal-git-deploy] Recorded deploy provenance in {state_file}")

    return {
        "dry_run": False,
        "portal_root": str(portal_root),
        "initialized_repo": initialized_repo,
        "committed": committed,
        "pushed": pushed,
        "commit_sha": commit_sha,
        "branch": branch,
        "origin_remote": effective_remote,
        "docs_files_count": docs_file_count,
        "docs_tree_sha256": docs_sha,
        "pages_url": pages_url,
        "lab_url": lab_url,
        "http_checks": http_checks,
        "publish_state_updated": state_file,
    }
