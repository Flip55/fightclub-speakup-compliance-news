"""Deterministic rule checks that run without the LLM. They never block; they
produce flags the reviewer sees next to each item, and the push step refuses
items that fail the `hard` ones.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from .config import settings

BUZZWORDS = ["leverage", "seamless", "game-changer", "game changer", "navigate the", "landscape", "robust", "unlock",
             "empower", "foster", "crucial", "pivotal", "holistic", "cutting-edge", "delve", "underscor", "testament",
             "it's important to note", "in today's", "marks a turning point", "plays a vital role", "best practices"]
# SpeakUp writes American English; flag British spellings.
BRITISH = {"programme": "program", "organisation": "organization", "behaviour": "behavior", "centre": "center",
           "analyse": "analyze", "licence": "license", "defence": "defense"}

HARD = {"missing_source_url", "missing_summary", "missing_take", "missing_category"}


def rule_check(item: dict) -> dict:
    """Return {'hard': [...], 'soft': [...]} issue codes with messages."""
    hard, soft = [], []
    url = (item.get("source_url") or "").strip()
    if not url.startswith(("http://", "https://")):
        hard.append(("missing_source_url", "No source link"))
    if len((item.get("summary") or "").strip()) < 80:
        hard.append(("missing_summary", "Summary is empty or too short"))
    if len((item.get("take") or "").strip()) < 120:
        hard.append(("missing_take", "Take is empty or too short"))
    if not item.get("category_slug"):
        hard.append(("missing_category", "No category selected"))

    text = f"{item.get('summary','')} {item.get('take','')}"
    low = text.lower()
    for b in BUZZWORDS:
        if b in low:
            soft.append(("buzzword", f"Buzzword: '{b}'"))
    for uk, us in BRITISH.items():
        if uk in low:
            soft.append(("spelling", f"British spelling: '{uk}' -> '{us}'"))
    if "\u2014" in text or "\u2013" in text:
        soft.append(("dash", "Em/en dash: use a colon, comma or parentheses"))
    headline = item.get("headline") or item.get("title") or ""
    words = headline.split()
    if len(words) > 3 and sum(w[:1].isupper() for w in words[1:]) > len(words) * 0.6:
        soft.append(("title_case", "Headline looks like Title Case; use sentence case"))
    quotes = re.findall(r"[\"“]([^\"”]{1,400})[\"”]", text)
    if len(quotes) > 1:
        soft.append(("quotes", f"{len(quotes)} quotes; keep at most one"))
    for q in quotes:
        if len(q.split()) > 12:
            soft.append(("long_quote", "Quote longer than 12 words"))
    if len(item.get("summary", "")) > 700:
        soft.append(("summary_long", "Summary over ~3 sentences; shorten"))
    if not item.get("source_date"):
        soft.append(("no_date", "No source date"))
    else:
        try:
            d = datetime.strptime(item["source_date"], "%Y-%m-%d").date()
            if (date.today() - d).days > settings.lookback_days:
                soft.append(("old", f"Source dated {item['source_date']} (older than {settings.lookback_days} days)"))
        except ValueError:
            soft.append(("bad_date", f"Date not YYYY-MM-DD: {item['source_date']}"))
    if "!" in text:
        soft.append(("exclamation", "Exclamation mark"))
    if re.search(r"\bspeakup\b.*\b(platform|software|tool)\b", low):
        soft.append(("pitch", "Mentions SpeakUp product; keep the take about the program"))
    return {"hard": hard, "soft": soft}


def hard_failures(item: dict) -> list[str]:
    return [msg for _, msg in rule_check(item)["hard"]]
