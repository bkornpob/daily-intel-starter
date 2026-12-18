"""intel-portal-build — Deterministic static portal builder for Daily Intel Briefing.

Reads topic metadata (id, label, emoji badge, hex color) and portal title/subtitle
from briefing.yaml (with safe built-in defaults), merges frozen briefs into
<portal-root>/docs/data/briefs.json (idempotent by URL/ID), renders
<portal-root>/docs/index.html from template.html, and writes docs/.nojekyll.
Logs docs_tree_sha256 to C-ZONE receipt.
"""

import datetime
from email.utils import format_datetime
from xml.sax.saxutils import escape as xml_escape
import hashlib
import json
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None

TEMPLATE_PATH = Path(__file__).resolve().parent / "template.html"

DEFAULT_PALETTE = ["#ff4d6d", "#ff9f43", "#a855f7", "#22d3ee", "#34d399", "#f472b6"]
DEFAULT_BADGE = "📡"
DEFAULT_TOPICS = [
    {"id": "redteam", "label": "RED-TEAM / SEC", "badge": "🛡️", "color": "#ff4d6d"},
    {"id": "tech", "label": "TECH NEWS", "badge": "⚡", "color": "#ff9f43"},
    {"id": "trending", "label": "TRENDING", "badge": "🚀", "color": "#a855f7"},
]


def _load_briefing_config(config_path: Path) -> dict:
    if not config_path.is_file() or yaml is None:
        return {}
    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _resolve_topics(cfg: dict) -> list:
    defaults = cfg.get("defaults") or {}
    fallback_badge = str(defaults.get("badge") or DEFAULT_BADGE)
    palette = defaults.get("palette") or DEFAULT_PALETTE
    if not isinstance(palette, list) or not palette:
        palette = DEFAULT_PALETTE

    raw_topics = cfg.get("topics")
    if not isinstance(raw_topics, list) or not raw_topics:
        return list(DEFAULT_TOPICS)

    resolved = []
    for idx, t in enumerate(raw_topics):
        if not isinstance(t, dict) or not t.get("id"):
            continue
        tid = str(t["id"]).strip()
        label = str(t.get("label") or tid.upper()).strip()
        badge = str(t.get("badge") or fallback_badge).strip()
        color = str(t.get("color") or palette[idx % len(palette)]).strip()
        resolved.append({
            "id": tid,
            "label": label,
            "badge": badge,
            "color": color,
        })
    return resolved or list(DEFAULT_TOPICS)


def _resolve_subscribe(cfg: dict) -> dict:
    sub = cfg.get("subscribe") if isinstance(cfg.get("subscribe"), dict) else {}
    return {
        "rss": bool(sub.get("rss", True)),
        "email_subscribe_url": str(sub.get("email_subscribe_url", "") or "").strip(),
        "email_form_action": str(sub.get("email_form_action", "") or "").strip(),
        "substack_url": str(sub.get("substack_url", "") or "").strip(),
        "telegram_url": str(sub.get("telegram_url", "") or "").strip(),
        "discord_url": str(sub.get("discord_url", "") or "").strip(),
        "ntfy_topic_url": str(sub.get("ntfy_topic_url", "") or "").strip(),
        "github_repo_url": str(sub.get("github_repo_url", "") or "").strip(),
    }


def _rss_pub_date(date_str: str) -> str:
    try:
        dt = datetime.datetime.fromisoformat(str(date_str).strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return format_datetime(dt)
    except Exception:
        return format_datetime(datetime.datetime.now(datetime.timezone.utc))


def _build_rss_xml(title: str, subtitle: str, entries: list, max_items: int = 30) -> str:
    now_rfc = format_datetime(datetime.datetime.now(datetime.timezone.utc))
    items_xml = []
    for e in entries[:max_items]:
        etitle = (e.get("headline") or e.get("title") or "Intel Brief").strip()
        elink = (e.get("url") or "").strip()
        eguid = (e.get("id") or elink or etitle).strip()
        ecat = (e.get("category") or "intel").strip()
        epdate = _rss_pub_date(e.get("date") or "")
        summary = (e.get("tldr") or e.get("brief") or e.get("summary") or "").strip()
        takeaways = e.get("takeaways") or []
        if takeaways:
            summary = summary + "\n\nKey takeaways:\n- " + "\n- ".join(str(t) for t in takeaways[:4])
        items_xml.append(
            "    <item>\n"
            f"      <title>{xml_escape(etitle)}</title>\n"
            f"      <link>{xml_escape(elink)}</link>\n"
            f'      <guid isPermaLink="false">{xml_escape(eguid)}</guid>\n'
            f"      <pubDate>{xml_escape(epdate)}</pubDate>\n"
            f"      <category>{xml_escape(ecat)}</category>\n"
            f"      <description>{xml_escape(summary)}</description>\n"
            "    </item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        "  <channel>\n"
        f"    <title>{xml_escape(title)}</title>\n"
        f"    <description>{xml_escape(subtitle)}</description>\n"
        "    <link>./</link>\n"
        f"    <lastBuildDate>{xml_escape(now_rfc)}</lastBuildDate>\n"
        "    <generator>C-ZONE intel-portal-build</generator>\n"
        + "\n".join(items_xml)
        + "\n  </channel>\n"
        "</rss>\n"
    )

def _hash_tree(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            h.update(p.read_bytes())
            h.update(b"\0")
    return h.hexdigest()[:16]


def main(args, ctx):
    source = Path(getattr(args, "input", "out/intel/briefs-latest.json"))
    portal_root = Path(getattr(args, "portal_root", "out/daily-intel-portal"))
    config_path = Path(getattr(args, "config", "briefing.yaml"))
    cfg = _load_briefing_config(config_path)
    portal_cfg = cfg.get("portal") or {}

    portal_title = str(
        getattr(args, "portal_title", "") or portal_cfg.get("title") or "DAILY INTEL"
    ).strip()
    portal_subtitle = str(
        getattr(args, "portal_subtitle", "")
        or portal_cfg.get("subtitle")
        or "Midnight Ops Feed — LLM Red-Teaming, Tech News & Emerging Trends"
    ).strip()
    max_archive = max(10, int(getattr(args, "max_archive", 300)))
    topics = _resolve_topics(cfg)
    subscribe_cfg = _resolve_subscribe(cfg)

    if not source.exists():
        raise FileNotFoundError(f"briefs input not found: {source}")

    incoming_doc = json.loads(source.read_text(encoding="utf-8"))
    incoming_entries = incoming_doc.get("entries", [])
    last_model = incoming_doc.get("model", "local")

    docs_dir = portal_root / "docs"
    data_dir = docs_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    briefs_path = data_dir / "briefs.json"

    existing_entries = []
    existing_topics = []
    if briefs_path.exists():
        try:
            old = json.loads(briefs_path.read_text(encoding="utf-8"))
            if isinstance(old, dict):
                existing_entries = old.get("entries", [])
                existing_topics = old.get("topics", []) if isinstance(old.get("topics"), list) else []
        except Exception:
            existing_entries = []
            existing_topics = []

    seen_urls = {e.get("url") for e in existing_entries if e.get("url")}
    seen_ids = {e.get("id") for e in existing_entries if e.get("id")}

    added = []
    for entry in incoming_entries:
        u = entry.get("url")
        eid = entry.get("id")
        if (u and u in seen_urls) or (eid and eid in seen_ids):
            continue
        if u:
            seen_urls.add(u)
        if eid:
            seen_ids.add(eid)
        added.append(entry)

    merged = (added + existing_entries)[:max_archive]
    merged.sort(key=lambda e: (e.get("date", ""), e.get("id", "")), reverse=True)

    # Union active config topics with any prior topics still referenced in merged entries
    active_cats = {e.get("category") for e in merged if e.get("category")}
    merged_topics = list(topics)
    seen_topic_ids = {t.get("id") for t in merged_topics if isinstance(t, dict) and t.get("id")}
    for t in existing_topics:
        if isinstance(t, dict):
            tid = t.get("id")
            if tid and tid not in seen_topic_ids and tid in active_cats:
                merged_topics.append(t)
                seen_topic_ids.add(tid)
    topics = merged_topics

    rollup_path = Path(str(getattr(args, "rollup", "out/intel/rollup-latest.json") or "").strip())
    rollup_doc = None
    if str(rollup_path) not in ("", ".") and rollup_path.is_file():
        try:
            cand = json.loads(rollup_path.read_text(encoding="utf-8"))
            if isinstance(cand, dict) and (cand.get("top_signal") or {}).get("headline"):
                rollup_doc = cand
        except Exception:
            rollup_doc = None

    master_doc = {
        "schema_version": "1.1",
        "portal_title": portal_title,
        "portal_subtitle": portal_subtitle,
        "updated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "last_model": last_model,
        "topics": topics,
        "total_entries": len(merged),
        "subscribe": subscribe_cfg,
        "rollup": rollup_doc,
        "entries": merged,
    }

    briefs_json_str = json.dumps(master_doc, indent=2, ensure_ascii=False) + "\n"
    briefs_path.write_text(briefs_json_str, encoding="utf-8")

    # Render index.html with safe inline JSON fallback so file:// preview also works
    inline_json = json.dumps(master_doc, ensure_ascii=False).replace("</", "<\\/")
    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    html = (
        tpl.replace("__PORTAL_TITLE__", portal_title)
        .replace("__PORTAL_SUBTITLE__", portal_subtitle)
        .replace("__INITIAL_BRIEFS_JSON__", inline_json)
    )
    index_path = docs_dir / "index.html"
    index_path.write_text(html, encoding="utf-8")

    # Generate RSS 2.0 feed (zero-PII self-serve subscription)
    feed_path = docs_dir / "feed.xml"
    rss_items = 0
    if subscribe_cfg.get("rss", True):
        rss_xml = _build_rss_xml(portal_title, portal_subtitle, merged, max_items=30)
        feed_path.write_text(rss_xml, encoding="utf-8")
        rss_items = min(len(merged), 30)

    # Ensure GitHub Pages serves static assets cleanly
    (docs_dir / ".nojekyll").write_text("", encoding="utf-8")

    tree_sha = _hash_tree(docs_dir)
    ctx.log(
        "portal_built",
        portal_root=str(portal_root),
        config=str(config_path),
        topics=len(topics),
        new_entries=len(added),
        total_entries=len(merged),
        docs_tree_sha256=tree_sha,
    )

    return {
        "status": "ok",
        "portal_root": str(portal_root),
        "index_html": str(index_path),
        "briefs_json": str(briefs_path),
        "topics_count": len(topics),
        "new_entries": len(added),
        "total_entries": len(merged),
        "docs_tree_sha256": tree_sha,
        "rss_items": rss_items,
        "outputs": [str(index_path), str(briefs_path)] + ([str(feed_path)] if subscribe_cfg.get("rss", True) else []),
    }
