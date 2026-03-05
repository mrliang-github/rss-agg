from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional

from .config import settings

log = logging.getLogger("rssagg.summarize")


@dataclass
class Summary:
    bullets: list[str]
    conclusions: list[str]
    actions: list[str]

    def to_json(self) -> str:
        return json.dumps(
            {"bullets": self.bullets, "conclusions": self.conclusions, "actions": self.actions},
            ensure_ascii=False,
        )


def _fallback(text: str) -> Summary:
    # crude but deterministic: pick first ~5 sentences and turn into bullets
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return Summary([], [], [])

    sents = re.split(r"(?<=[。.!?])\s+", text)
    sents = [s.strip() for s in sents if len(s.strip()) > 0]
    bullets = [s[:240] for s in sents[:5]]
    return Summary(bullets=bullets, conclusions=[], actions=[])


def _normalize_summary(data: dict) -> Summary:
    return Summary(
        bullets=list(map(str, data.get("bullets", []) or [])),
        conclusions=list(map(str, data.get("conclusions", []) or [])),
        actions=list(map(str, data.get("actions", []) or [])),
    )


def _extract_json_object(text: str) -> Optional[dict]:
    text = (text or "").strip()
    if not text:
        return None

    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

    try:
        return json.loads(text)
    except Exception:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except Exception:
            return None
    return None


def _prompt_instructions() -> str:
    return (
        "你是一个信息分析助手。请用中文严格输出一个JSON对象，字段固定为：\n"
        "- bullets: 3-6条要点（短句）\n"
        "- conclusions: 1-3条结论（如果有）\n"
        "- actions: 0-3条行动建议（如果有）\n\n"
        "要求：信息密度高，不要废话，不要编造。\n"
        "注意：只能输出JSON，不要使用Markdown代码块，不要添加任何解释。\n"
    )


def _prompt_content(text: str, title: Optional[str], source: Optional[str]) -> str:
    meta = f"标题: {title or ''}\n来源: {source or ''}\n\n"
    return (meta + text)[:12000]


def _openai_summary(text: str, title: Optional[str] = None, source: Optional[str] = None) -> Summary:
    from openai import OpenAI

    client = OpenAI(api_key=settings.openai_api_key, base_url=settings.openai_base_url)
    resp = client.responses.create(
        model=settings.openai_model,
        input=[
            {"role": "system", "content": _prompt_instructions()},
            {"role": "user", "content": _prompt_content(text, title, source)},
        ],
        temperature=0.2,
    )
    data = _extract_json_object(resp.output_text)
    if not data:
        raise ValueError("openai response is not valid JSON")
    return _normalize_summary(data)


def _openclaw_summary(text: str, title: Optional[str] = None, source: Optional[str] = None) -> Summary:
    if not shutil.which("openclaw"):
        raise FileNotFoundError("openclaw CLI not found")

    agent_id = os.getenv("RSSAGG_OPENCLAW_AGENT", "main")
    timeout_s = int(os.getenv("RSSAGG_OPENCLAW_TIMEOUT_S", "90"))
    prompt = _prompt_instructions() + "\n" + _prompt_content(text, title, source)

    cmd = [
        "openclaw",
        "agent",
        "--agent",
        agent_id,
        "--message",
        prompt,
        "--json",
        "--thinking",
        "off",
        "--timeout",
        str(timeout_s),
    ]
    proc = subprocess.run(
        cmd,
        check=True,
        capture_output=True,
        text=True,
        timeout=timeout_s + 15,
    )

    outer = json.loads(proc.stdout)
    payloads = (((outer.get("result") or {}).get("payloads")) or [])
    reply_text = ""
    for payload in payloads:
        if payload.get("text"):
            reply_text = str(payload["text"])
            break
    if not reply_text:
        raise ValueError("openclaw response missing text payload")

    data = _extract_json_object(reply_text)
    if not data:
        raise ValueError("openclaw response is not valid JSON")
    return _normalize_summary(data)


def summarize(text: str, title: Optional[str] = None, source: Optional[str] = None) -> Summary:
    text = text.strip() if text else ""
    if not text:
        return Summary([], [], [])

    if settings.openai_api_key:
        try:
            return _openai_summary(text, title=title, source=source)
        except Exception as e:
            log.warning("openai summarize failed, trying openclaw: %s", e)

    try:
        return _openclaw_summary(text, title=title, source=source)
    except Exception as e:
        log.warning("openclaw summarize failed, fallback: %s", e)
        return _fallback(text)
