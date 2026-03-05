#!/bin/sh
set -eu

# 1) fetch feeds
/usr/bin/python3 /root/.openclaw/workspace/rss-agg/scripts/fetch_once.py

# 2) (optional) future: batch enrich/summarize top entries

