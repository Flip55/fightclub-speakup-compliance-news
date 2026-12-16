"""Fetch an article page and extract readable text.

Deliberately simple: the main article body if the page marks one (e.g. the
WordPress `entry-content` container), else <article> or <main>, paragraphs
joined. Good enough for news pages; the LLM step flags thin or paywalled text
via `confidence`.
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from . import http, sources

THIN_CHARS = 600
MAX_CHARS = 12000

PAYWALL_HINTS = ("subscriber only", "subscribe to continue", "sign in to read", "premium content", "cw subscriber")

# Containers that hold the article body on common CMSs, tried in order before
# the generic <article>/<main> fallback. Pages often have several small
# <article> teasers in sidebars, so <article> alone can pick the wrong one.
BODY_SELECTORS = (".entry-content", ".post-content", ".article-body", ".article-content", "[itemprop=articleBody]")
# Share widgets and tag lists inside the body container.
NOISE_SELECTORS = (".jeg_share_top_container", ".jeg_share_bottom_container", ".jeg_post_tags",
                   ".sharedaddy", ".share-buttons", ".social-share", ".tags")


def _body_root(soup):
    for sel in BODY_SELECTORS:
        found = [el for el in soup.select(sel) if el.get_text(strip=True)]
        if found:
            # the largest match is the article body; small ones are excerpts
            return max(found, key=lambda el: len(el.get_text(" ", strip=True)))
    return soup.find("article") or soup.find("main") or soup.body or soup


def extract_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript", "iframe"]):
        tag.decompose()
    for sel in NOISE_SELECTORS:
        for tag in soup.select(sel):
            tag.decompose()
    root = _body_root(soup)
    parts = []
    if root.name != "article" and root.find("h1") is None:
        h1 = soup.find("h1")
        if h1 and len(h1.get_text(strip=True)) >= 30:
            parts.append(h1.get_text(" ", strip=True))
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
    """Return (final_url, text, status). Google News links still left
    unresolved are resolved to the publisher first."""
    if sources.is_google_news_url(url):
        try:
            url = sources.resolve_google_news_url(url)
        except Exception:  # noqa: BLE001
            return url, "", "failed"
    try:
        resp = http.get(url, timeout=25, retries=1)
    except Exception:  # noqa: BLE001
        return url, "", "failed"
    text = extract_text(resp.text)
    return url, text, text_status(text)
