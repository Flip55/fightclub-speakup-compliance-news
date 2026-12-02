"""Claude calls. One function per step (select, draft, check) plus a thin
Messages API client. Tests inject a fake `complete` function.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from . import http
from .config import load_prompt, settings

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"

CompleteFn = Callable[[str, int], str]


def complete(prompt: str, max_tokens: int = 4000) -> str:
    """Send one user message to Claude and return the text reply."""
    if not settings.anthropic_api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    resp = http.post(
        API_URL,
        headers={
            "x-api-key": settings.anthropic_api_key,
            "anthropic-version": API_VERSION,
        },
        json_body={
            "model": settings.anthropic_model,
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=120,
    )
    data = resp.json()
    return "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")


def parse_json(text: str) -> dict:
    """Extract the first JSON object from a reply, tolerating code fences."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"no JSON object in reply: {text[:200]}")
    return json.loads(text[start:end + 1])


def fill(template: str, **values) -> str:
    """Replace {name} placeholders for the given names only, leaving the JSON
    braces in the prompt files untouched."""
    for k, v in values.items():
        template = template.replace("{" + k + "}", str(v))
    return template


def _tone() -> str:
    return load_prompt("tone")


def select_candidates(articles: list[dict], category_slugs: list[str], candidate_count: int,
                      complete_fn: CompleteFn = complete) -> dict:
    lines = []
    for a in articles:
        lines.append(
            f"- id={a['id']} | {a.get('published_at') or 'undated'} | {a['source_name']} ({a.get('source_tier','')}) | "
            f"{a['title']}\n  {a.get('summary','')[:300]}\n  {a['url']}"
        )
    prompt = fill(load_prompt("select"),
        candidate_count=candidate_count,
        category_slugs=", ".join(category_slugs),
        articles="\n".join(lines),
    )
    return parse_json(complete_fn(prompt, 4000))


def draft_item(headline: str, source_name: str, source_url: str, category: str, article_text: str,
               complete_fn: CompleteFn = complete) -> dict:
    prompt = fill(load_prompt("draft"),
        tone=_tone(),
        headline=headline,
        source_name=source_name,
        source_url=source_url,
        category=category,
        article_text=article_text[:12000],
    )
    data = parse_json(complete_fn(prompt, 1500))
    data.setdefault("flags", [])
    data.setdefault("confidence", "medium")
    return data


def check_item(headline: str, summary: str, take: str, article_text: str,
               complete_fn: CompleteFn = complete) -> dict:
    prompt = fill(load_prompt("checks"),
        tone=_tone(),
        headline=headline,
        summary=summary,
        take=take,
        article_text=article_text[:12000],
    )
    data = parse_json(complete_fn(prompt, 1500))
    data.setdefault("pass", False)
    data.setdefault("issues", [])
    return data
