#!/usr/bin/env python3
from __future__ import annotations

import logging
import os
import sys

# allow running without install
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from rssagg.config import settings
from rssagg.feeds import load_feed_urls
from rssagg.fetcher import fetch_all_sync

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main() -> None:
    urls = load_feed_urls(settings.feeds_txt)
    res = fetch_all_sync(urls)
    total_new = sum(r.new_entries for r in res)
    print(f"feeds={len(res)} new_entries={total_new}")


if __name__ == "__main__":
    main()
