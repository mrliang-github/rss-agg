from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Optional

from .config import settings
from .db import db


def _beijing_tz() -> timezone:
    return timezone(timedelta(hours=8))


def _since_ts() -> int:
    # default: since last 24h
    return int((datetime.now(tz=_beijing_tz()) - timedelta(hours=24)).timestamp())


_STOP = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "this",
    "that",
    "what",
    "when",
    "your",
    "you",
    "are",
    "was",
    "were",
    "have",
    "has",
    "will",
    "just",
    "into",
    "about",
    "http",
    "https",
    "www",
    "com",
    "rss",
    "atom",
    "feed",
    "blog",
    "post",
    "posts",
    "new",
}


def _keywords(text: str) -> list[str]:
    toks = re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", text.lower())
    return [t for t in toks if t not in _STOP and not t.isdigit()]


def build_digest(public_url: Optional[str] = None) -> str:
    since = _since_ts()
    public_url = public_url or settings.public_base_url

    with db() as con:
        rows = con.execute(
            """
            SELECT e.id, e.title, e.link, e.published_at, e.created_at,
                   f.title as feed_title, f.url as feed_url
            FROM entries e
            JOIN feeds f ON f.id = e.feed_id
            WHERE e.created_at >= ?
            ORDER BY e.created_at DESC
            LIMIT 200
            """,
            (since,),
        ).fetchall()

    if not rows:
        return (
            "RSS 日报（近24h）\n\n"
            "今天没有抓到新增条目（可能是源静默/网络问题/首次运行）。\n\n"
            f"访问地址：{public_url}\n"
        )

    # Trends: naive keyword frequency over titles
    c = Counter()
    for r in rows:
        c.update(_keywords(r["title"] or ""))
    trends = [w for w, _ in c.most_common(settings.digest_trends_n)]

    lines: list[str] = []
    lines.append("RSS 日报（近24h）")
    lines.append("")

    if trends:
        lines.append("今日总览（趋势）")
        for w in trends[: settings.digest_trends_n]:
            lines.append(f"- {w}")
        lines.append("")

    lines.append(f"Top {settings.digest_top_n} 必读")
    for i, r in enumerate(rows[: settings.digest_top_n], start=1):
        title = (r["title"] or "(no title)").strip()
        feed = (r["feed_title"] or "").strip() or (r["feed_url"] or "")
        link = r["link"] or ""
        lines.append(f"{i}. {title} — {feed}\n{link}")

    lines.append("")
    lines.append(f"访问地址：{public_url}")
    return "\n".join(lines)
