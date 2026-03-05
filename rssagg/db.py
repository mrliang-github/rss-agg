from __future__ import annotations

import os
import sqlite3
import time
from contextlib import contextmanager

from .config import settings


def _ensure_parent(path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)


def connect() -> sqlite3.Connection:
    _ensure_parent(settings.db_path)
    con = sqlite3.connect(settings.db_path, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL;")
    con.execute("PRAGMA synchronous=NORMAL;")
    con.execute("PRAGMA foreign_keys=ON;")
    con.execute("PRAGMA busy_timeout=30000;")
    return con


@contextmanager
def db() -> sqlite3.Connection:
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db() -> None:
    with db() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS feeds (
              id INTEGER PRIMARY KEY,
              title TEXT,
              url TEXT NOT NULL UNIQUE,
              site_url TEXT,
              etag TEXT,
              modified TEXT,
              last_fetched_at INTEGER
            );

            CREATE TABLE IF NOT EXISTS entries (
              id INTEGER PRIMARY KEY,
              feed_id INTEGER NOT NULL,
              title TEXT,
              link TEXT,
              guid TEXT,
              published_at INTEGER,
              raw_summary TEXT,
              raw_content TEXT,
              extracted_text TEXT,
              summary_json TEXT,
              is_read INTEGER NOT NULL DEFAULT 0,
              dedup_hash TEXT NOT NULL UNIQUE,
              created_at INTEGER NOT NULL,
              FOREIGN KEY(feed_id) REFERENCES feeds(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_entries_feed_pub ON entries(feed_id, published_at DESC);
            CREATE INDEX IF NOT EXISTS idx_entries_created ON entries(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_entries_read ON entries(is_read);
            """
        )


def now_ts() -> int:
    return int(time.time())
