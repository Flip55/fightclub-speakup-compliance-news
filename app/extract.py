"""Fetch an article page and extract readable text.

Deliberately simple: <article> or main content, paragraphs joined. Good enough
for news pages; the LLM step flags thin or paywalled text via `confidence`.
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from . import http

THIN_CHARS = 600
MAX_CHARS = 12000

PAYWALL_HINTS = ("subscriber only", "subscribe to continue", "sign in to read", "premium content", "cw subscriber")


def extract_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript", "iframe"]):
        tag.decompose()
    root = soup.find("article") or soup.find("main") or soup.body or soup
    parts = []
    for p in root.find_all(["h1", "h2", "h3", "p", "li"]):
        t = p.get_text(" ", strip=True)
        if len(t) >= 30:
            parts.append(t)
    text = "\n".join(parts)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:MAX_CHARS]


def text_status(text: str) -> str:
    if not text:
        return "failed"
    low = text.lower()
    if len(text) < THIN_CHARS or any(h in low for h in PAYWALL_HINTS):
        return "thin"
    return "ok"


def fetch_article(url: str) -> tuple[str, str, str]:
    """Return (final_url, text, status)."""
    try:
        resp = http.get(url, timeout=25, retries=1)
    except Exception:
        return url, "", "failed"
    text = extract_text(resp.text)
    return url, text, text_status(text)
