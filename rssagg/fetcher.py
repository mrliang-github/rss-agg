from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime

import aiohttp
import feedparser

from .config import settings
from .db import db, init_db, now_ts
from .feeds import normalize_space

log = logging.getLogger("rssagg.fetcher")


from typing import Optional


def _parse_http_date(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    try:
        dt = parsedate_to_datetime(s)
        return dt.isoformat()
    except Exception:
        return None


def _published_ts(entry: dict) -> Optional[int]:
    # feedparser provides published_parsed / updated_parsed as time.struct_time
    for k in ("published_parsed", "updated_parsed"):
        st = entry.get(k)
        if st:
            try:
                return int(datetime(*st[:6]).timestamp())
            except Exception:
                pass
    # fallback: try published/updated strings
    for k in ("published", "updated"):
        v = entry.get(k)
        if v:
            try:
                return int(parsedate_to_datetime(v).timestamp())
            except Exception:
                pass
    return None


def _dedup_hash(entry: dict) -> str:
    link = (entry.get("link") or "").strip()
    guid = (entry.get("id") or entry.get("guid") or "").strip()
    title = normalize_space(entry.get("title")) or ""
    pub = _published_ts(entry)

    base = None
    if link:
        base = f"link:{link}"
    elif guid:
        base = f"guid:{guid}"
    else:
        base = f"t:{title}|p:{pub or ''}"

    return hashlib.sha1(base.encode("utf-8")).hexdigest()


def _pick_text(entry: dict, key: str) -> Optional[str]:
    v = entry.get(key)
    if isinstance(v, str):
        return normalize_space(v)
    return None


def _pick_content(entry: dict) -> Optional[str]:
    # content is list of dicts with 'value'
    content = entry.get("content")
    if isinstance(content, list) and content:
        for c in content:
            if isinstance(c, dict) and c.get("value"):
                return c.get("value")
    return None


@dataclass
class FetchResult:
    feed_url: str
    new_entries: int
    status: str


async def _fetch_one(session: aiohttp.ClientSession, feed_url: str) -> FetchResult:
    init_db()
    with db() as con:
        row = con.execute("SELECT id, etag, modified FROM feeds WHERE url=?", (feed_url,)).fetchone()
        if row is None:
            con.execute("INSERT INTO feeds(url) VALUES(?)", (feed_url,))
            row = con.execute("SELECT id, etag, modified FROM feeds WHERE url=?", (feed_url,)).fetchone()
        feed_id = row["id"]
        etag = row["etag"]
        modified = row["modified"]

    headers = {"User-Agent": settings.user_agent}
    if etag:
        headers["If-None-Match"] = etag
    if modified:
        headers["If-Modified-Since"] = modified

    try:
        async with session.get(feed_url, headers=headers, timeout=settings.fetch_timeout_s) as resp:
            if resp.status == 304:
                with db() as con:
                    con.execute(
                        "UPDATE feeds SET last_fetched_at=? WHERE id=?",
                        (now_ts(), feed_id),
                    )
                return FetchResult(feed_url, 0, "not_modified")

            body = await resp.read()
            parsed = feedparser.parse(body)

            feed_title = normalize_space(getattr(parsed.feed, "title", None) or parsed.feed.get("title"))
            site_url = normalize_space(getattr(parsed.feed, "link", None) or parsed.feed.get("link"))
            new_etag = resp.headers.get("ETag") or etag
            new_modified = resp.headers.get("Last-Modified") or modified

            new_count = 0
            with db() as con:
                con.execute(
                    "UPDATE feeds SET title=?, site_url=?, etag=?, modified=?, last_fetched_at=? WHERE id=?",
                    (feed_title, site_url, new_etag, _parse_http_date(new_modified) or new_modified, now_ts(), feed_id),
                )

                for e in parsed.entries:
                    dh = _dedup_hash(e)
                    title = normalize_space(e.get("title"))
                    link = (e.get("link") or "").strip() or None
                    guid = (e.get("id") or e.get("guid") or "").strip() or None
                    pub_ts = _published_ts(e)
                    raw_summary = _pick_text(e, "summary")
                    raw_content = _pick_content(e)

                    try:
                        con.execute(
                            """
                            INSERT INTO entries(
                              feed_id, title, link, guid, published_at,
                              raw_summary, raw_content,
                              dedup_hash, created_at
                            ) VALUES(?,?,?,?,?,?,?,?,?)
                            """,
                            (feed_id, title, link, guid, pub_ts, raw_summary, raw_content, dh, now_ts()),
                        )
                        new_count += 1
                    except Exception:
                        # likely UNIQUE constraint on dedup_hash
                        continue

            return FetchResult(feed_url, new_count, f"ok:{resp.status}")

    except asyncio.TimeoutError:
        log.warning("timeout fetching %s", feed_url)
        return FetchResult(feed_url, 0, "timeout")
    except Exception as e:
        log.exception("error fetching %s: %s", feed_url, e)
        return FetchResult(feed_url, 0, "error")


async def fetch_all(feed_urls: list[str]) -> list[FetchResult]:
    timeout = aiohttp.ClientTimeout(total=settings.fetch_timeout_s)
    conn = aiohttp.TCPConnector(limit=settings.fetch_concurrency)
    async with aiohttp.ClientSession(timeout=timeout, connector=conn) as session:
        sem = asyncio.Semaphore(settings.fetch_concurrency)

        async def run(u: str) -> FetchResult:
            async with sem:
                return await _fetch_one(session, u)

        tasks = [asyncio.create_task(run(u)) for u in feed_urls]
        return await asyncio.gather(*tasks)


def fetch_all_sync(feed_urls: list[str]) -> list[FetchResult]:
    return asyncio.run(fetch_all(feed_urls))
