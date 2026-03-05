from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    # Server
    host: str = os.getenv("RSSAGG_HOST", "0.0.0.0")
    port: int = int(os.getenv("RSSAGG_PORT", "8787"))

    # Storage
    data_dir: str = os.getenv("RSSAGG_DATA_DIR", os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data")))
    db_path: str = os.getenv("RSSAGG_DB", os.path.join(data_dir, "rssagg.sqlite3"))

    # Feeds
    feeds_txt: str = os.getenv(
        "RSSAGG_FEEDS_TXT",
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "rss-digest", "feeds.txt")),
    )
    fetch_concurrency: int = int(os.getenv("RSSAGG_FETCH_CONCURRENCY", "8"))
    fetch_timeout_s: int = int(os.getenv("RSSAGG_FETCH_TIMEOUT_S", "25"))
    user_agent: str = os.getenv(
        "RSSAGG_USER_AGENT",
        "rssagg/0.1 (+https://docs.openclaw.ai; contact: admin)",
    )

    # Summarizer
    # Python 3.9 compat: use Optional
    openai_api_key: "str | None" = os.getenv("OPENAI_API_KEY")
    openai_base_url: "str | None" = os.getenv("OPENAI_BASE_URL")
    openai_model: str = os.getenv("RSSAGG_OPENAI_MODEL", "gpt-4o-mini")

    # Digest
    digest_top_n: int = int(os.getenv("RSSAGG_DIGEST_TOP_N", "10"))
    digest_trends_n: int = int(os.getenv("RSSAGG_DIGEST_TRENDS_N", "5"))
    digest_item_summary_len: int = int(os.getenv("RSSAGG_DIGEST_ITEM_SUMMARY_LEN", "88"))
    digest_max_chars: int = int(os.getenv("RSSAGG_DIGEST_MAX_CHARS", "3600"))

    # Telegram
    tg_channel: str = os.getenv("RSSAGG_TG_CHANNEL", "telegram")
    tg_target: str = os.getenv("RSSAGG_TG_TARGET", "-1003720217215")
    tg_thread_id: str = os.getenv("RSSAGG_TG_THREAD_ID", "255")

    # Public base URL (used in digest)
    public_base_url: str = os.getenv("RSSAGG_PUBLIC_BASE_URL", "http://<VPS_IP>:8787")


settings = Settings()
