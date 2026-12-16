"""Tiny HTTP helper on top of urllib so the app has no HTTP dependency.

All outbound requests go through here: timeouts, a browser-like user agent,
and a single place to add retries or a proxy later.
"""
from __future__ import annotations

import gzip
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

USER_AGENT = (
    "Mozilla/5.0 (compatible; SpeakUpComplianceNews/0.1; +https://www.speakup.com)"
)


@dataclass
class Response:
    status: int
    headers: dict
    body: bytes
    url: str | None = None  # final URL after redirects

    @property
    def text(self) -> str:
        charset = "utf-8"
        ct = self.headers.get("content-type", "")
        if "charset=" in ct:
            charset = ct.split("charset=")[-1].split(";")[0].strip() or "utf-8"
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.text)


class HttpError(Exception):
    def __init__(self, status: int, body: str, url: str):
        super().__init__(f"HTTP {status} for {url}: {body[:300]}")
        self.status = status
        self.body = body
        self.url = url


def request(
    method: str,
    url: str,
    *,
    headers: dict | None = None,
    data: bytes | None = None,
    json_body: dict | list | None = None,
    timeout: float = 20.0,
    retries: int = 2,
    retry_on: tuple[int, ...] = (429, 500, 502, 503, 504),
) -> Response:
    hdrs = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    if headers:
        hdrs.update(headers)
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")

    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                return Response(resp.status, {k.lower(): v for k, v in resp.headers.items()}, body, resp.geturl())
        except urllib.error.HTTPError as e:
            body = e.read()
            if e.headers.get("Content-Encoding") == "gzip":
                try:
                    body = gzip.decompress(body)
                except Exception:
                    pass
            text = body.decode("utf-8", errors="replace")
            if e.code in retry_on and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                last_exc = HttpError(e.code, text, url)
                continue
            raise HttpError(e.code, text, url) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last_exc = e
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
    assert last_exc is not None
    raise last_exc


def get(url: str, **kw) -> Response:
    return request("GET", url, **kw)


def post(url: str, **kw) -> Response:
    return request("POST", url, **kw)
