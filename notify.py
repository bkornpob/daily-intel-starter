#!/usr/bin/env python3
"""Daily Intel Starter — Zero-Dependency Multi-Channel Notifier.

Sends a crisp run status + top-headline summary (or failure alert) using Python stdlib only.
Works identically in local runs (WSL2/macOS/Linux), cron/Task Scheduler, and GitHub Actions.

Supported channels (configured via .env or environment variables):
  1. Desktop Toast : NOTIFY_DESKTOP=true (WSL2 Windows Toast / macOS osascript / Linux notify-send)
  2. Discord       : NOTIFY_DISCORD_WEBHOOK=https://discord.com/api/webhooks/...
  3. Telegram      : NOTIFY_TELEGRAM_BOT_TOKEN=... & NOTIFY_TELEGRAM_CHAT_ID=...
  4. Email (SMTP)  : NOTIFY_SMTP_HOST, NOTIFY_SMTP_PORT (465/587), NOTIFY_SMTP_USER, NOTIFY_SMTP_PASS, NOTIFY_EMAIL_TO
  5. Webhook / ntfy: NOTIFY_WEBHOOK_URL=https://ntfy.sh/<topic> (or Slack / n8n / Zapier webhook)
"""

import argparse
import datetime
import json
import os
import platform
import re
import shutil
import smtplib
import ssl
import subprocess
import sys
import urllib.request
import xml.sax.saxutils as xml_escape
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent
UA = "daily-intel-starter/1.0"


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def _read_latest_portal_build_stats() -> tuple:
    receipts_dir = ROOT / "_receipts"
    if not receipts_dir.is_dir():
        return None, None
    files = sorted(receipts_dir.glob("receipt-*-intel-portal-build.txt"))
    if not files:
        return None, None
    try:
        for line in reversed(files[-1].read_text(encoding="utf-8", errors="replace").splitlines()):
            if "] END intel-portal-build " in line and "{" in line:
                res = json.loads(line[line.find("{"):]).get("result", {})
                return res.get("new_entries"), res.get("total_entries")
    except Exception:
        pass
    return None, None


def _collect_summary(status: str, exit_code: int, is_test: bool) -> dict:
    today = datetime.date.today().isoformat()
    port = os.environ.get("PORT", "8090")
    portal_url = (
        os.environ.get("PAGES_URL", "").strip()
        or f"http://localhost:{port}"
    )

    if is_test:
        return {
            "status": "TEST",
            "title": "Daily Intel — Test Notification",
            "short": f"Test notification OK ({today}). Channels are wired and ready!",
            "body": (
                f"Daily Intel — Test Notification ({today})\n"
                f"Status: TEST OK\n"
                f"Portal: {portal_url}\n"
                f"Your scheduled runs will deliver run summaries and failure alerts here."
            ),
            "new_entries": 0,
            "total_entries": 0,
            "portal_url": portal_url,
        }

    new_entries, total_entries = _read_latest_portal_build_stats()
    briefs_path = ROOT / "out/daily-intel-portal/docs/data/briefs.json"
    if not briefs_path.is_file():
        briefs_path = ROOT / "docs/data/briefs.json"

    portal_title = "DAILY INTEL"
    headlines = []
    if briefs_path.is_file():
        try:
            doc = json.loads(briefs_path.read_text(encoding="utf-8"))
            portal_title = doc.get("portal_title") or portal_title
            entries = doc.get("entries", []) if isinstance(doc, dict) else []
            if total_entries is None:
                total_entries = len(entries)
            for e in entries[:3]:
                t = (e.get("title") or e.get("headline") or "").strip()[:100]
                u = (e.get("url") or "").strip()
                if t:
                    headlines.append((t, u))
        except Exception:
            pass

    if status != "ok" or exit_code != 0:
        title = f"{portal_title} — Run FAILED (exit {exit_code})"
        short = f"Scheduled run failed (exit {exit_code}) on {today}. Check out/intel/last-scheduled-*.log"
        body = (
            f"{title}\n"
            f"Date: {today}\n"
            f"Exit code: {exit_code}\n"
            f"Check logs under: {ROOT / 'out/intel'}\n"
        )
    else:
        ne_str = f"+{new_entries} new" if new_entries is not None else "updated"
        tot_str = f"{total_entries} total" if total_entries is not None else ""
        counts = f"{ne_str}" + (f" ({tot_str})" if tot_str else "")
        title = f"{portal_title} — {today} ({ne_str})"
        short = f"Briefing ready: {counts}. Open {portal_url}"
        lines = [
            f"{title}",
            f"Status: OK | {counts}",
            f"Portal: {portal_url}",
        ]
        if headlines:
            lines.append("")
            lines.append("Top Headlines:")
            for idx, (ht, hu) in enumerate(headlines, 1):
                lines.append(f"  {idx}. {ht}" + (f"\n     {hu}" if hu else ""))
        body = "\n".join(lines)

    return {
        "status": "OK" if (status == "ok" and exit_code == 0) else "FAILED",
        "title": title,
        "short": short,
        "body": body,
        "new_entries": new_entries or 0,
        "total_entries": total_entries or 0,
        "portal_url": portal_url,
    }


def _send_desktop(msg: dict, dry_run: bool) -> str:
    is_wsl = False
    try:
        is_wsl = "microsoft" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
    except Exception:
        pass

    if is_wsl and shutil.which("powershell.exe"):
        if dry_run:
            return f"dry-run: Windows Toast ({msg['title']})"
        t_xml = xml_escape.escape(msg["title"])
        b_xml = xml_escape.escape(msg["short"])
        ps = (
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; "
            "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null; "
            "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument; "
            f"$xml.LoadXml('<toast><visual><binding template=\"ToastText02\"><text id=\"1\">{t_xml}</text><text id=\"2\">{b_xml}</text></binding></visual></toast>'); "
            "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Daily Intel Starter').Show($toast)"
        )
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=15,
            check=True,
        )
        return "sent (Windows Toast)"

    if platform.system() == "Darwin" and shutil.which("osascript"):
        if dry_run:
            return f"dry-run: macOS osascript ({msg['title']})"
        t = msg["title"].replace('"', "'")
        b = msg["short"].replace('"', "'")
        subprocess.run(
            ["osascript", "-e", f'display notification "{b}" with title "{t}"'],
            check=True,
            timeout=10,
        )
        return "sent (macOS)"

    if shutil.which("notify-send"):
        if dry_run:
            return f"dry-run: notify-send ({msg['title']})"
        subprocess.run(["notify-send", msg["title"], msg["short"]], check=True, timeout=10)
        return "sent (notify-send)"

    return "skipped (no desktop notifier available)"


def _http_post(url: str, data: bytes, headers: dict, timeout: int = 12) -> int:
    hdrs = {"User-Agent": UA}
    hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status


def _send_discord(url: str, msg: dict, dry_run: bool) -> str:
    content = f"**{msg['title']}**\n{msg['body']}"[:1950]
    if dry_run:
        return f"dry-run: POST {url[:40]}... ({len(content)} chars)"
    code = _http_post(
        url,
        json.dumps({"content": content}).encode("utf-8"),
        {"Content-Type": "application/json"},
    )
    return f"sent (HTTP {code})"


def _send_telegram(token: str, chat_id: str, msg: dict, dry_run: bool) -> str:
    api = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": msg["body"][:4000],
        "disable_web_page_preview": True,
    }
    if dry_run:
        return f"dry-run: Telegram chat_id={chat_id} ({len(payload['text'])} chars)"
    code = _http_post(
        api,
        json.dumps(payload).encode("utf-8"),
        {"Content-Type": "application/json"},
    )
    return f"sent (HTTP {code})"


def _send_webhook(url: str, msg: dict, dry_run: bool) -> str:
    is_ntfy = "ntfy.sh/" in url.lower() or "/ntfy/" in url.lower()
    if dry_run:
        kind = "ntfy" if is_ntfy else "json-webhook"
        return f"dry-run: {kind} POST {url[:45]}..."
    if is_ntfy:
        code = _http_post(
            url,
            msg["body"].encode("utf-8"),
            {
                "Title": re.sub(r"[^\x20-\x7E]", "", msg["title"])[:100] or "Daily Intel",
                "Tags": "newspaper" if msg["status"] != "FAILED" else "warning",
                "Content-Type": "text/plain; charset=utf-8",
            },
        )
        return f"sent ntfy (HTTP {code})"
    payload = {
        "text": msg["body"],
        "content": msg["body"],
        "title": msg["title"],
        "status": msg["status"],
        "new_entries": msg["new_entries"],
        "total_entries": msg["total_entries"],
        "portal_url": msg["portal_url"],
    }
    code = _http_post(
        url,
        json.dumps(payload).encode("utf-8"),
        {"Content-Type": "application/json"},
    )
    return f"sent webhook (HTTP {code})"


def _send_email(msg: dict, dry_run: bool) -> str:
    host = os.environ.get("NOTIFY_SMTP_HOST", "").strip()
    port = int(os.environ.get("NOTIFY_SMTP_PORT", "465").strip() or "465")
    user = os.environ.get("NOTIFY_SMTP_USER", "").strip()
    passwd = os.environ.get("NOTIFY_SMTP_PASS", "").strip()
    to_addr = os.environ.get("NOTIFY_EMAIL_TO", "").strip() or user
    from_addr = os.environ.get("NOTIFY_EMAIL_FROM", "").strip() or user

    if dry_run:
        return f"dry-run: SMTP {host}:{port} -> {to_addr} (Subject: {msg['title']})"

    em = EmailMessage()
    em["Subject"] = msg["title"]
    em["From"] = from_addr
    em["To"] = to_addr
    em.set_content(msg["body"])

    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=15) as srv:
            if user and passwd:
                srv.login(user, passwd)
            srv.send_message(em)
    else:
        with smtplib.SMTP(host, port, timeout=15) as srv:
            srv.starttls(context=ctx)
            if user and passwd:
                srv.login(user, passwd)
            srv.send_message(em)
    return f"sent email -> {to_addr}"


def main() -> int:
    ap = argparse.ArgumentParser(description="Send Daily Intel run notification to enabled channels.")
    ap.add_argument("--status", default="ok", choices=["ok", "failed"])
    ap.add_argument("--exit-code", type=int, default=0)
    ap.add_argument("--test", action="store_true", help="Send a test notification to all enabled channels")
    ap.add_argument("--dry-run", action="store_true", help="Print what would be sent without sending")
    args = ap.parse_args()

    _load_dotenv(ROOT / ".env")
    msg = _collect_summary(args.status, args.exit_code, args.test)

    channels = []
    if os.environ.get("NOTIFY_DESKTOP", "").strip().lower() in ("1", "true", "yes", "on"):
        channels.append(("desktop", lambda: _send_desktop(msg, args.dry_run)))
    if os.environ.get("NOTIFY_DISCORD_WEBHOOK", "").strip():
        url = os.environ["NOTIFY_DISCORD_WEBHOOK"].strip()
        channels.append(("discord", lambda u=url: _send_discord(u, msg, args.dry_run)))
    if os.environ.get("NOTIFY_TELEGRAM_BOT_TOKEN", "").strip() and os.environ.get("NOTIFY_TELEGRAM_CHAT_ID", "").strip():
        tok = os.environ["NOTIFY_TELEGRAM_BOT_TOKEN"].strip()
        cid = os.environ["NOTIFY_TELEGRAM_CHAT_ID"].strip()
        channels.append(("telegram", lambda t=tok, c=cid: _send_telegram(t, c, msg, args.dry_run)))
    if os.environ.get("NOTIFY_SMTP_HOST", "").strip() and os.environ.get("NOTIFY_SMTP_USER", "").strip():
        channels.append(("email", lambda: _send_email(msg, args.dry_run)))
    if os.environ.get("NOTIFY_WEBHOOK_URL", "").strip():
        wurl = os.environ["NOTIFY_WEBHOOK_URL"].strip()
        channels.append(("webhook", lambda u=wurl: _send_webhook(u, msg, args.dry_run)))

    if not channels:
        if args.test or args.dry_run:
            print("[notify] No notification channels enabled in .env (run ./setup.sh --notify to configure).")
        return 0

    failures = 0
    for name, fn in channels:
        try:
            detail = fn()
            print(f"[notify] {name}: {detail}")
        except Exception as exc:
            failures += 1
            print(f"[notify] WARN {name}: {type(exc).__name__}: {exc}", file=sys.stderr)

    return 1 if (args.test and failures > 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
