from __future__ import annotations

import json
import logging
import re
import subprocess
import threading
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from .config import settings
from .db import db, init_db
from .extract import extract_fulltext
from .summarize import summarize

log = logging.getLogger("rssagg.app")

BASE_DIR = Path(__file__).resolve().parent.parent

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app = FastAPI(title="rssagg")

static_dir = BASE_DIR / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

_manual_fetch_lock = threading.Lock()
_fetch_script = BASE_DIR / "scripts" / "fetch_once.py"


@app.on_event("startup")
def _startup() -> None:
    init_db()


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "public_base_url": settings.public_base_url,
        },
    )


@app.get("/api/feeds")
def api_feeds(q: Optional[str] = None):
    init_db()
    with db() as con:
        rows = con.execute(
            "SELECT id, title, url, site_url, last_fetched_at FROM feeds ORDER BY COALESCE(title,url)"
        ).fetchall()

    items = []
    for r in rows:
        t = (r["title"] or r["url"]).strip()
        if q and q.lower() not in t.lower() and q.lower() not in (r["url"] or "").lower():
            continue
        items.append(
            {
                "id": r["id"],
                "title": t,
                "url": r["url"],
                "site_url": r["site_url"],
                "last_fetched_at": r["last_fetched_at"],
            }
        )
    return {"feeds": items}


@app.post("/api/fetch-now")
def api_fetch_now():
    if not _manual_fetch_lock.acquire(blocking=False):
        return {"ok": True, "status": "busy", "message": "抓取任务正在运行中"}

    try:
        proc = subprocess.run(
            ["/usr/bin/python3", str(_fetch_script)],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=300,
        )
        combined = "\n".join(x for x in [(proc.stdout or "").strip(), (proc.stderr or "").strip()] if x).strip()
        if proc.returncode != 0:
            tail = (combined[-600:] if combined else "unknown error")
            raise HTTPException(500, f"fetch failed: {tail}")

        new_entries = None
        feeds = None
        m_new = re.search(r"new_entries=(\d+)", combined)
        m_feeds = re.search(r"feeds=(\d+)", combined)
        if m_new:
            new_entries = int(m_new.group(1))
        if m_feeds:
            feeds = int(m_feeds.group(1))

        return {
            "ok": True,
            "status": "done",
            "new_entries": new_entries,
            "feeds": feeds,
            "message": "抓取完成",
        }
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "fetch timeout")
    finally:
        _manual_fetch_lock.release()


@app.get("/api/feeds/{feed_id}/entries")
def api_entries(feed_id: int, limit: int = 200):
    init_db()
    with db() as con:
        if feed_id == 0:
            rows = con.execute(
                """
                WITH ranked AS (
                  SELECT e.id, e.title, e.link, e.published_at, e.created_at, e.is_read,
                         f.title as feed_title, f.url as feed_url,
                         CASE
                           WHEN length(trim(coalesce(e.extracted_text, ''))) > 0
                             OR length(trim(coalesce(e.raw_content, ''))) > 0
                             OR length(trim(coalesce(e.raw_summary, ''))) > 0
                             OR e.summary_json IS NOT NULL
                           THEN 1 ELSE 0
                         END as has_content,
                         ROW_NUMBER() OVER (
                           PARTITION BY e.feed_id
                           ORDER BY COALESCE(e.published_at, e.created_at) DESC
                         ) AS rn
                  FROM entries e
                  JOIN feeds f ON f.id = e.feed_id
                )
                SELECT id, title, link, published_at, created_at, is_read, feed_title, feed_url, has_content
                FROM ranked
                WHERE rn <= 5
                ORDER BY COALESCE(published_at, created_at) DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        else:
            feed = con.execute("SELECT id FROM feeds WHERE id=?", (feed_id,)).fetchone()
            if not feed:
                raise HTTPException(404, "feed not found")
            rows = con.execute(
                """
                SELECT e.id, e.title, e.link, e.published_at, e.created_at, e.is_read,
                       f.title as feed_title, f.url as feed_url,
                       CASE
                         WHEN length(trim(coalesce(e.extracted_text, ''))) > 0
                           OR length(trim(coalesce(e.raw_content, ''))) > 0
                           OR length(trim(coalesce(e.raw_summary, ''))) > 0
                           OR e.summary_json IS NOT NULL
                         THEN 1 ELSE 0
                       END as has_content
                FROM entries e
                JOIN feeds f ON f.id = e.feed_id
                WHERE e.feed_id=?
                ORDER BY COALESCE(e.published_at, e.created_at) DESC
                LIMIT ?
                """,
                (feed_id, limit),
            ).fetchall()

    return {
        "entries": [
            {
                "id": r["id"],
                "title": (r["title"] or "(no title)").strip(),
                "link": r["link"],
                "published_at": r["published_at"],
                "created_at": r["created_at"],
                "is_read": bool(r["is_read"]),
                "feed_title": (r["feed_title"] or r["feed_url"] or "").strip(),
                "has_content": bool(r["has_content"]),
            }
            for r in rows
        ]
    }


@app.get("/api/entries/{entry_id}")
def api_entry(entry_id: int):
    init_db()
    with db() as con:
        r = con.execute(
            """
            SELECT e.*, f.title as feed_title, f.url as feed_url
            FROM entries e JOIN feeds f ON f.id=e.feed_id
            WHERE e.id=?
            """,
            (entry_id,),
        ).fetchone()
    if not r:
        raise HTTPException(404, "entry not found")

    summary = None
    if r["summary_json"]:
        try:
            summary = json.loads(r["summary_json"])
        except Exception:
            summary = None

    return {
        "id": r["id"],
        "title": (r["title"] or "(no title)").strip(),
        "link": r["link"],
        "feed_title": (r["feed_title"] or "").strip(),
        "feed_url": r["feed_url"],
        "published_at": r["published_at"],
        "created_at": r["created_at"],
        "is_read": bool(r["is_read"]),
        "extracted_text": r["extracted_text"],
        "raw_summary": r["raw_summary"],
        "summary": summary,
    }


@app.post("/api/entries/{entry_id}/read")
def api_mark_read(entry_id: int, read: bool = True):
    init_db()
    with db() as con:
        con.execute("UPDATE entries SET is_read=? WHERE id=?", (1 if read else 0, entry_id))
    return {"ok": True}


@app.post("/api/entries/{entry_id}/enrich")
def api_enrich(entry_id: int):
    init_db()
    with db() as con:
        r = con.execute(
            """
            SELECT e.id, e.title, e.link, e.extracted_text, e.raw_content, e.raw_summary, e.summary_json
            FROM entries e
            WHERE e.id=?
            """,
            (entry_id,),
        ).fetchone()
        if not r:
            raise HTTPException(404, "entry not found")

        link = r["link"]
        if not link:
            raise HTTPException(400, "no link")

        extracted = r["extracted_text"]
        if not extracted:
            extracted = extract_fulltext(link)
            if extracted:
                con.execute("UPDATE entries SET extracted_text=? WHERE id=?", (extracted, entry_id))

        summary_source = extracted or r["raw_content"] or r["raw_summary"]
        if summary_source and not r["summary_json"]:
            s = summarize(summary_source, title=r["title"], source=link)
            con.execute("UPDATE entries SET summary_json=? WHERE id=?", (s.to_json(), entry_id))
            return {"ok": True, "status": "generated"}

        if not summary_source and not r["summary_json"]:
            return {
                "ok": True,
                "status": "no_content",
                "message": "该条目仅提供标题/链接，源里无摘要，且正文抓取失败。",
            }

    return {"ok": True, "status": "already_present"}
