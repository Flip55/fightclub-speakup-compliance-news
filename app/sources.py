"""Fetch article listings from the approved sources.

Each fetcher returns a list of dicts:
  {source_id, source_name, source_tier, url, title, summary, published_at}
published_at is an ISO date string or None.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, urljoin, urlparse, parse_qs, unquote

from bs4 import BeautifulSoup

from . import http
from .config import Source

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "content": "http://purl.org/rss/1.0/modules/content/",
    "dc": "http://purl.org/dc/elements/1.1/",
}


def parse_date(value: str | None) -> str | None:
    """Return YYYY-MM-DD for RFC822 or ISO dates, else None."""
    if not value:
        return None
    value = value.strip()
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError):
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(value[:len(fmt) + 6], fmt).date().isoformat()
        except ValueError:
            continue
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", value)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def _text(el, path, ns=None) -> str:
    found = el.find(path, ns) if ns else el.find(path)
    return (found.text or "").strip() if found is not None else ""


def _strip_html(s: str) -> str:
    return BeautifulSoup(s or "", "html.parser").get_text(" ", strip=True)


def parse_feed(xml_text: str) -> list[dict]:
    """Parse RSS 2.0 or Atom into plain dicts (title, url, summary, published_at)."""
    try:
        root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    except ET.ParseError:
        return []
    out = []
    # RSS 2.0
    for item in root.iter("item"):
        link = _text(item, "link") or (item.find("guid").text if item.find("guid") is not None else "")
        out.append({
            "title": _strip_html(_text(item, "title")),
            "url": (link or "").strip(),
            "summary": _strip_html(_text(item, "description") or _text(item, "content:encoded", NS)),
            "published_at": parse_date(_text(item, "pubDate") or _text(item, "dc:date", NS)),
            "feed_source": _strip_html(_text(item, "source")),
        })
    # Atom
    for entry in root.iter(f"{{{NS['atom']}}}entry"):
        link_el = entry.find("atom:link[@rel='alternate']", NS) or entry.find("atom:link", NS)
        link = link_el.get("href", "") if link_el is not None else ""
        out.append({
            "title": _strip_html(_text(entry, "atom:title", NS)),
            "url": link.strip(),
            "summary": _strip_html(_text(entry, "atom:summary", NS) or _text(entry, "atom:content", NS)),
            "published_at": parse_date(_text(entry, "atom:published", NS) or _text(entry, "atom:updated", NS)),
            "feed_source": "",
        })
    return [a for a in out if a["url"] and a["title"]]


GOOGLE_NEWS_HOST = "news.google.com"
GOOGLE_NEWS_DECODE_URL = "https://news.google.com/_/DotsSplashUi/data/batchexecute"
_GN_ID = re.compile(r"/(?:rss/)?(?:articles|read)/([A-Za-z0-9_-]+)")
_GN_ATTR = re.compile(r'data-n-a-(sg|ts)="([^"]+)"')


def is_google_news_url(url: str) -> bool:
    return urlparse(url).netloc.lower().endswith(GOOGLE_NEWS_HOST)


def unwrap_google_news_url(url: str) -> str:
    """Cheap, offline unwrap: return the publisher URL when the Google News link
    carries it in a `url=` query parameter, otherwise the link unchanged.
    Use `resolve_google_news_url` for the network resolution."""
    if not is_google_news_url(url):
        return url
    q = parse_qs(urlparse(url).query)
    if "url" in q:
        return unquote(q["url"][0])
    return url


def resolve_google_news_url(url: str, request=http.request) -> str:
    """Resolve a news.google.com article link to the publisher's URL.

    1. Follow redirects; older links redirect straight to the publisher.
    2. If we are still on Google News, decode the article id: the article page
       carries a signature and timestamp (data-n-a-sg / data-n-a-ts) that the
       batchexecute endpoint exchanges for the original URL.

    Raises on failure so callers can decide (and log) what to do.
    """
    url = unwrap_google_news_url(url)
    if not is_google_news_url(url):
        return url
    m = _GN_ID.search(urlparse(url).path)
    if not m:
        raise ValueError(f"not a Google News article link: {url}")
    article_id = m.group(1)

    page = request("GET", url, timeout=20, retries=1)
    final = getattr(page, "url", None) or url
    if not is_google_news_url(final):
        return final
    attrs = dict(_GN_ATTR.findall(page.text))
    if "sg" not in attrs or "ts" not in attrs:
        raise ValueError("Google News page has no decoding parameters")

    inner = json.dumps([
        "garturlreq",
        [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
         "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
        article_id, int(attrs["ts"]), attrs["sg"],
    ])
    body = urlencode({"f.req": json.dumps([[["Fbv4je", inner, None, "generic"]]])}).encode()
    resp = request("POST", GOOGLE_NEWS_DECODE_URL, data=body, timeout=20, retries=1,
                   headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    try:
        envelope = json.loads(resp.text.split("\n\n", 1)[1])
        payload = next(row for row in envelope if row[:2] == ["wrb.fr", "Fbv4je"])
        decoded = json.loads(payload[2])[1]
    except (IndexError, StopIteration, TypeError, ValueError) as e:
        raise ValueError(f"unexpected Google News decode response: {resp.text[:200]}") from e
    if not isinstance(decoded, str) or not decoded.startswith("http"):
        raise ValueError(f"Google News decode returned no URL: {decoded!r}")
    return decoded


def fetch_listing_html(source: Source, html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    seen, out = set(), []
    for a in soup.find_all("a", href=True):
        href = urljoin(source.url, a["href"].strip())
        title = a.get_text(" ", strip=True)
        if not title or len(title) < 20:
            continue
        if source.link_pattern and source.link_pattern not in href:
            continue
        if href in seen or href.rstrip("/") == source.url.rstrip("/"):
            continue
        seen.add(href)
        out.append({"title": title, "url": href, "summary": "", "published_at": None, "feed_source": ""})
    return out


def fetch_source(source: Source) -> list[dict]:
    """Fetch one source. Raises on network failure so the caller can log it."""
    resp = http.get(source.fetch_url, timeout=25)
    if source.type in ("rss", "google_news"):
        entries = parse_feed(resp.text)
    elif source.type == "html":
        entries = fetch_listing_html(source, resp.text)
    else:
        raise ValueError(f"unknown source type {source.type}")

    out = []
    for e in entries:
        url = unwrap_google_news_url(e["url"])
        name = source.name
        if source.type == "google_news" and e.get("feed_source"):
            name = e["feed_source"]  # the actual outlet, as Google reports it
            title = re.sub(r"\s+-\s+[^-]+$", "", e["title"])  # Google appends " - Outlet"
        else:
            title = e["title"]
        out.append({
            "source_id": source.id,
            "source_name": name,
            "source_tier": source.tier,
            "url": url,
            "title": title,
            "summary": e.get("summary", "")[:1000],
            "published_at": e.get("published_at"),
        })
    return out


def within_lookback(published_at: str | None, lookback_days: int, today: datetime | None = None) -> bool:
    """Undated entries are kept (HTML listings often have no date); dated ones must be recent."""
    if not published_at:
        return True
    today = today or datetime.now(timezone.utc)
    try:
        d = datetime.fromisoformat(published_at).replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return d >= today - timedelta(days=lookback_days)


def keyword_matches(text: str, keywords: list[str]) -> list[str]:
    low = text.lower()
    return [k for k in keywords if k.lower() in low]
