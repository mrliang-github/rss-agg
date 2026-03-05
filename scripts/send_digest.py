#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
import subprocess

# allow running without install
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from rssagg.config import settings
from rssagg.digest import build_digest


def main() -> None:
    msg = build_digest(public_url=settings.public_base_url)

    cmd = [
        "openclaw",
        "message",
        "send",
        "--channel",
        settings.tg_channel,
        "--target",
        settings.tg_target,
        "--thread-id",
        str(settings.tg_thread_id),
        "--message",
        msg,
    ]

    # Let systemd capture stdout/stderr
    subprocess.check_call(cmd)


if __name__ == "__main__":
    main()
