from __future__ import annotations

import logging
from typing import Optional

import trafilatura

log = logging.getLogger("rssagg.extract")


def extract_fulltext(url: str, html: Optional[str] = None) -> Optional[str]:
    try:
        if html is None:
            downloaded = trafilatura.fetch_url(url)
            if not downloaded:
                return None
            text = trafilatura.extract(downloaded, include_comments=False, include_tables=False)
            return text
        else:
            return trafilatura.extract(html, include_comments=False, include_tables=False)
    except Exception as e:
        log.warning("extract failed for %s: %s", url, e)
        return None
