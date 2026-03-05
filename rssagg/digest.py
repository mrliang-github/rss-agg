from __future__ import annotations

import html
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


def _clean_text(s: Optional[str], limit: int) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""
    if len(s) <= limit:
        return s
    return s[: max(1, limit - 1)] + "…"


def _extract_summary_line(r) -> str:
    if r["summary_json"]:
        try:
            obj = json.loads(r["summary_json"])
            bullets = [str(x).strip() for x in (obj.get("bullets") or []) if str(x).strip()]
            conclusions = [str(x).strip() for x in (obj.get("conclusions") or []) if str(x).strip()]
            if bullets:
                base = _clean_text(bullets[0], settings.digest_item_summary_len)
                if conclusions:
                    extra = _clean_text(conclusions[0], 34)
                    if extra:
                        return f"{base}（{extra}）"
                return base
        except Exception:
            pass

    for k in ("raw_summary", "raw_content", "extracted_text"):
        line = _clean_text(r[k], settings.digest_item_summary_len)
        if line:
            return line

    return "仅标题，暂无可用摘要"


def _safe_append(lines: list[str], block: str, max_chars: int) -> bool:
    if len("\n".join(lines + [block])) <= max_chars:
        lines.append(block)
        return True
    return False


def build_digest(public_url: Optional[str] = None) -> str:
    since = _since_ts()
    public_url = public_url or settings.public_base_url

    with db() as con:
        stats = con.execute(
            """
            SELECT
              COUNT(*) as total,
              COUNT(DISTINCT e.feed_id) as feed_count,
              SUM(
                CASE
                  WHEN e.summary_json IS NOT NULL
                    OR length(trim(coalesce(e.raw_summary, ''))) > 0
                    OR length(trim(coalesce(e.raw_content, ''))) > 0
                    OR length(trim(coalesce(e.extracted_text, ''))) > 0
                  THEN 1 ELSE 0
                END
              ) as summary_usable,
              SUM(CASE WHEN e.summary_json IS NOT NULL THEN 1 ELSE 0 END) as summary_ready
            FROM entries e
            WHERE e.created_at >= ?
            """,
            (since,),
        ).fetchone()

        rows = con.execute(
            """
            WITH ranked AS (
              SELECT
                e.id, e.feed_id, e.title, e.link, e.published_at, e.created_at,
                e.summary_json, e.raw_summary, e.raw_content, e.extracted_text,
                f.title as feed_title, f.url as feed_url,
                CASE
                  WHEN e.summary_json IS NOT NULL
                    OR length(trim(coalesce(e.raw_summary, ''))) > 0
                    OR length(trim(coalesce(e.raw_content, ''))) > 0
                    OR length(trim(coalesce(e.extracted_text, ''))) > 0
                  THEN 1 ELSE 0
                END as has_content,
                ROW_NUMBER() OVER (
                  PARTITION BY e.feed_id
                  ORDER BY COALESCE(e.published_at, e.created_at) DESC
                ) as rn
              FROM entries e
              JOIN feeds f ON f.id = e.feed_id
              WHERE e.created_at >= ?
            )
            SELECT *
            FROM ranked
            WHERE rn <= 3
            ORDER BY has_content DESC, COALESCE(published_at, created_at) DESC
            LIMIT 300
            """,
            (since,),
        ).fetchall()

    total = int(stats["total"] or 0)
    feed_count = int(stats["feed_count"] or 0)
    summary_usable = int(stats["summary_usable"] or 0)
    summary_ready = int(stats["summary_ready"] or 0)

    if total <= 0:
        return (
            "RSS 日报（近24h）\n\n"
            "【总】整体概览\n"
            "- 近24小时没有抓到新增条目\n\n"
            f"访问地址：{public_url}\n"
        )

    c = Counter()
    for r in rows:
        c.update(_keywords(r["title"] or ""))
    trends = [w for w, _ in c.most_common(settings.digest_trends_n)]

    now_str = datetime.now(tz=_beijing_tz()).strftime("%Y-%m-%d %H:%M")
    lines: list[str] = [
        "RSS 日报（近24h）",
        f"生成时间：{now_str} (Asia/Shanghai)",
        "",
        "【总】整体概览",
        f"- 新增条目：{total}",
        f"- 覆盖信源：{feed_count}",
        f"- 可用摘要：{summary_usable}/{total}（已结构化：{summary_ready}）",
        f"- 入选解读池：{len(rows)}",
    ]

    if trends:
        lines.append(f"- 热点关键词：{' / '.join('#' + t for t in trends)}")
    lines.extend(["", f"【分】重点解读（Top {settings.digest_top_n}）"])

    max_chars = max(1200, settings.digest_max_chars)
    shown = 0
    for i, r in enumerate(rows[: settings.digest_top_n], start=1):
        title = _clean_text((r["title"] or "(no title)").strip(), 90)
        feed = _clean_text((r["feed_title"] or "").strip() or (r["feed_url"] or ""), 32)
        link = (r["link"] or "").strip()
        summary_line = _extract_summary_line(r)

        block = f"{i}. {title}\n   来源：{feed}\n   摘要：{summary_line}\n   链接：{link}"
        if _safe_append(lines, block, max_chars):
            shown += 1
            continue

        rest = settings.digest_top_n - shown
        if rest > 0:
            _safe_append(lines, f"...其余 {rest} 条请在页面查看", max_chars)
        break

    tail = f"\n访问地址：{public_url}\n"
    msg = "\n".join(lines)
    if len(msg) + len(tail) <= max_chars:
        msg += tail
    return msg
