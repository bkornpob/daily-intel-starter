"""notify-dispatch — Reusable Zero-Dependency 5-Channel C-ZONE Notifier.

Pure stdlib C-ZONE function usable by any workflow, chain, cron, or MCP call:
  1. desktop  : NOTIFY_DESKTOP=true (WSL2 Windows Toast / macOS osascript / Linux notify-send)
  2. discord  : NOTIFY_DISCORD_WEBHOOK=https://discord.com/api/webhooks/...
  3. telegram : NOTIFY_TELEGRAM_BOT_TOKEN=... & NOTIFY_TELEGRAM_CHAT_ID=...
  4. email    : NOTIFY_SMTP_HOST, NOTIFY_SMTP_PORT (465/587), NOTIFY_SMTP_USER, NOTIFY_SMTP_PASS, NOTIFY_EMAIL_TO
  5. webhook  : NOTIFY_WEBHOOK_URL=https://ntfy.sh/<topic> (or Slack / n8n / Zapier; also honors DAILY_INTEL_WEBHOOK_URL)

All credentials stay in env / env-file and are NEVER written to C-ZONE receipts.
"""

import base64
import datetime
import json
import os
import platform
import re
import shutil
import smtplib
import ssl
import subprocess
import urllib.request
from email.message import EmailMessage
from pathlib import Path

UA = "C-ZONE-notify-dispatch/1.0"
PS_EXE = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
VALID_CHANNELS = ("desktop", "discord", "telegram", "email", "webhook")


def _load_dotenv_into(env: dict, path: Path) -> bool:
    if not path.is_file():
        return False
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in env:
            env[k] = v
    return True


def _http_post(url: str, data: bytes, headers: dict, timeout: int = 12) -> int:
    hdrs = {"User-Agent": UA}
    hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read(512)
        return resp.status


def _is_wsl() -> bool:
    try:
        return "microsoft" in platform.release().lower() or Path(PS_EXE).is_file()
    except Exception:
        return False


def _send_desktop(msg: dict, dry_run: bool) -> str:
    if dry_run:
        return f"dry-run: desktop toast ({len(msg['short'])} chars)"
    title = msg["title"][:120]
    body = msg["short"][:240]

    if _is_wsl() and os.access(PS_EXE, os.X_OK):
        b64_t = base64.b64encode(title.encode("utf-8")).decode("ascii")
        b64_b = base64.b64encode(body.encode("utf-8")).decode("ascii")
        ps_cmd = (
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; "
            "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null; "
            f"$t = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{b64_t}')); "
            f"$b = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{b64_b}')); "
            "$et = [System.Security.SecurityElement]::Escape($t); "
            "$eb = [System.Security.SecurityElement]::Escape($b); "
            "$xml = [Windows.Data.Xml.Dom.XmlDocument]::new(); "
            "$xml.LoadXml(\"<toast><visual><binding template='ToastText02'><text id='1'>$et</text><text id='2'>$eb</text></binding></visual></toast>\"); "
            "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
            "$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'; "
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)"
        )
        proc = subprocess.run(
            [PS_EXE, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"powershell rc={proc.returncode}: {proc.stderr.strip()[:160]}")
        return "sent (wsl2-windows-toast)"

    if platform.system() == "Darwin" and shutil.which("osascript"):
        esc_t = title.replace('"', '\\"')
        esc_b = body.replace('"', '\\"')
        subprocess.run(
            ["osascript", "-e", f'display notification "{esc_b}" with title "{esc_t}"'],
            check=True,
            timeout=10,
        )
        return "sent (macos-osascript)"

    if shutil.which("notify-send"):
        subprocess.run(["notify-send", title, body], check=True, timeout=10)
        return "sent (linux-notify-send)"

    raise RuntimeError("no desktop notifier available on host")


def _send_discord(webhook_url: str, msg: dict, dry_run: bool) -> str:
    content = f"**{msg['title']}**\n{msg['body']}"[:1950]
    if dry_run:
        return f"dry-run: discord webhook ({len(content)} chars)"
    code = _http_post(
        webhook_url,
        json.dumps({"content": content}).encode("utf-8"),
        {"Content-Type": "application/json"},
    )
    return f"sent (HTTP {code})"


def _send_telegram(token: str, chat_id: str, msg: dict, dry_run: bool) -> str:
    text = f"{msg['title']}\n\n{msg['body']}"[:4000]
    if dry_run:
        return f"dry-run: telegram chat_id={chat_id} ({len(text)} chars)"
    api = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    code = _http_post(
        api,
        json.dumps(payload).encode("utf-8"),
        {"Content-Type": "application/json"},
    )
    return f"sent (HTTP {code})"


def _send_email(env: dict, msg: dict, dry_run: bool) -> str:
    host = env.get("NOTIFY_SMTP_HOST", "").strip()
    port = int(env.get("NOTIFY_SMTP_PORT", "465").strip() or "465")
    user = env.get("NOTIFY_SMTP_USER", "").strip()
    passwd = env.get("NOTIFY_SMTP_PASS", "").strip().replace(" ", "")
    to_addr = env.get("NOTIFY_EMAIL_TO", "").strip() or user
    from_addr = env.get("NOTIFY_EMAIL_FROM", "").strip() or user

    if dry_run:
        return f"dry-run: smtp {host}:{port} -> {to_addr}"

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
    return f"sent ({host}:{port} -> {to_addr})"


def _send_webhook(url: str, msg: dict, dry_run: bool) -> str:
    is_ntfy = "ntfy.sh/" in url.lower() or "/ntfy/" in url.lower()
    if dry_run:
        return f"dry-run: {'ntfy' if is_ntfy else 'json-webhook'}"
    if is_ntfy:
        tag = "warning" if msg["status"] in ("failed", "warn") else "loudspeaker"
        code = _http_post(
            url,
            msg["body"].encode("utf-8"),
            {
                "Title": re.sub(r"[^\x20-\x7E]", "", msg["title"])[:100] or "C-ZONE",
                "Tags": tag,
                "Content-Type": "text/plain; charset=utf-8",
            },
        )
        return f"sent ntfy (HTTP {code})"
    payload = {
        "title": msg["title"],
        "status": msg["status"],
        "text": f"{msg['title']}\n{msg['body']}",
        "content": f"{msg['title']}\n{msg['body']}",
        "url": msg["url"],
        "timestamp": msg["timestamp"],
    }
    code = _http_post(
        url,
        json.dumps(payload).encode("utf-8"),
        {"Content-Type": "application/json"},
    )
    return f"sent webhook (HTTP {code})"


def main(args, ctx):
    title = str(getattr(args, "title", "C-ZONE Notification") or "C-ZONE Notification").strip()
    message = str(getattr(args, "message", "") or "").strip()
    short = str(getattr(args, "short", "") or "").strip()
    status = str(getattr(args, "status", "ok") or "ok").strip().lower()
    url = str(getattr(args, "url", "") or "").strip()
    channels_arg = str(getattr(args, "channels", "all") or "all").strip().lower()
    env_file = str(getattr(args, "env_file", "~/.config/czone/notify.env") or "").strip()
    dry_run = str(getattr(args, "dry_run", "false") or "false").strip().lower() in ("1", "true", "yes", "on")

    env = dict(os.environ)
    loaded_files = []
    candidates = []
    if env_file:
        candidates.append(Path(env_file).expanduser())
    candidates.extend([
        Path("~/.config/czone/daily-intel.env").expanduser(),
        Path.cwd() / ".env",
    ])
    seen_paths = set()
    for p in candidates:
        rp = str(p)
        if rp not in seen_paths and _load_dotenv_into(env, p):
            seen_paths.add(rp)
            loaded_files.append(rp)

    if channels_arg == "all":
        requested = set(VALID_CHANNELS)
    else:
        requested = {c.strip() for c in channels_arg.split(",") if c.strip() in VALID_CHANNELS}

    body_lines = [message] if message else [f"Status: {status.upper()}"]
    if url and url not in message:
        body_lines.append(f"URL: {url}")
    body = "\n".join(body_lines)
    short_text = short or (message[:220] if message else f"Status: {status.upper()}")

    msg = {
        "title": title,
        "body": body,
        "short": short_text,
        "status": status,
        "url": url,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    }

    dispatchers = []
    if "desktop" in requested and env.get("NOTIFY_DESKTOP", "").strip().lower() in ("1", "true", "yes", "on"):
        dispatchers.append(("desktop", lambda: _send_desktop(msg, dry_run)))
    if "discord" in requested and env.get("NOTIFY_DISCORD_WEBHOOK", "").strip():
        durl = env["NOTIFY_DISCORD_WEBHOOK"].strip()
        dispatchers.append(("discord", lambda u=durl: _send_discord(u, msg, dry_run)))
    if "telegram" in requested and env.get("NOTIFY_TELEGRAM_BOT_TOKEN", "").strip() and env.get("NOTIFY_TELEGRAM_CHAT_ID", "").strip():
        tok = env["NOTIFY_TELEGRAM_BOT_TOKEN"].strip()
        cid = env["NOTIFY_TELEGRAM_CHAT_ID"].strip()
        dispatchers.append(("telegram", lambda t=tok, c=cid: _send_telegram(t, c, msg, dry_run)))
    if "email" in requested and env.get("NOTIFY_SMTP_HOST", "").strip() and env.get("NOTIFY_SMTP_USER", "").strip():
        dispatchers.append(("email", lambda: _send_email(env, msg, dry_run)))
    wurl = env.get("NOTIFY_WEBHOOK_URL", "").strip() or env.get("DAILY_INTEL_WEBHOOK_URL", "").strip()
    if "webhook" in requested and wurl:
        dispatchers.append(("webhook", lambda u=wurl: _send_webhook(u, msg, dry_run)))

    ctx.log(
        "init",
        title=title,
        status=status,
        dry_run=dry_run,
        requested=sorted(requested),
        enabled=[name for name, _ in dispatchers],
        env_files=loaded_files,
    )

    results = {}
    sent = 0
    failed = 0

    for name, fn in dispatchers:
        try:
            detail = fn()
            results[name] = {"ok": True, "detail": detail}
            sent += 1
            ctx.log("channel_sent", channel=name, detail=detail)
        except Exception as exc:
            err = f"{type(exc).__name__}: {str(exc)[:180]}"
            results[name] = {"ok": False, "error": err}
            failed += 1
            ctx.log("channel_error", channel=name, error=err)

    overall = "no_channels" if not dispatchers else ("ok" if failed == 0 else ("partial" if sent > 0 else "error"))
    return {
        "status": overall,
        "dry_run": dry_run,
        "enabled_channels": [name for name, _ in dispatchers],
        "sent_count": sent,
        "failed_count": failed,
        "channels": results,
    }
