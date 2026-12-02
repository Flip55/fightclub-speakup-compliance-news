"""Claude calls. One function per step (select, draft, check) plus a thin
Messages API client. Tests inject a fake `complete` function.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from anthropic import Anthropic

from .config import load_prompt, settings

CompleteFn = Callable[[str, int], str]


def _client() -> Anthropic:
    """Use Replit-managed credentials only."""
    managed_key = settings.anthropic_managed_api_key
    managed_base_url = settings.anthropic_managed_base_url
    if managed_key or managed_base_url:
        if not managed_key or not managed_base_url:
            raise RuntimeError("Managed AI access is incomplete. Check the organization’s AI integration settings.")
        return Anthropic(api_key=managed_key, base_url=managed_base_url, timeout=120)
    raise RuntimeError(
        "Managed AI access is unavailable. Ask an organization admin to enable AI integrations."
    )


def complete(prompt: str, max_tokens: int = 4000) -> str:
    """Send one user message to Claude and return the text reply."""
    response = _client().messages.create(
        model=settings.anthropic_model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
        # Installed SDK no longer exposes `temperature`; send it in the request body.
        extra_body={"temperature": 0.2},
    )
    return "".join(block.text for block in response.content if block.type == "text")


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
