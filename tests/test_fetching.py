"""Google News link resolution and article-body extraction, offline."""
import json
import unittest

from app.extract import extract_text
from app.http import Response
from app.sources import resolve_google_news_url, unwrap_google_news_url

GN_URL = "https://news.google.com/rss/articles/CBMiAbc123_-x?oc=5"
PUBLISHER = "https://pub.example/news/bcsc-rewards-whistleblower/"


def _resp(text, url=None):
    return Response(200, {"content-type": "text/html; charset=utf-8"}, text.encode(), url)


class GoogleNewsResolverTest(unittest.TestCase):
    def test_decodes_article_id_when_page_stays_on_google(self):
        calls = []

        def fake_request(method, url, data=None, **kw):
            calls.append((method, url, data))
            if method == "GET":
                return _resp('<div jscontroller="x" data-n-a-sg="SIG123" data-n-a-ts="1765000000"></div>', url)
            inner = json.dumps(["garturlres", PUBLISHER, 1])
            return _resp(")]}'\n\n" + json.dumps([["wrb.fr", "Fbv4je", inner, None, None, None, "generic"],
                                                  ["di", 42], ["af.httprm", 41, "123", 1]]))

        self.assertEqual(resolve_google_news_url(GN_URL, request=fake_request), PUBLISHER)
        (m1, u1, _), (m2, u2, body) = calls
        self.assertEqual((m1, u1), ("GET", GN_URL))
        self.assertEqual(m2, "POST")
        self.assertIn("batchexecute", u2)
        sent = body.decode()
        for part in ("Fbv4je", "CBMiAbc123_-x", "SIG123", "1765000000"):
            self.assertIn(part, sent)

    def test_follows_redirect_to_publisher(self):
        calls = []

        def fake_request(method, url, **kw):
            calls.append(method)
            return _resp("<html>article</html>", PUBLISHER)

        self.assertEqual(resolve_google_news_url(GN_URL, request=fake_request), PUBLISHER)
        self.assertEqual(calls, ["GET"])  # no decode call needed

    def test_raises_on_unexpected_response(self):
        def fake_request(method, url, **kw):
            return _resp("<html>no params</html>", url)

        with self.assertRaises(ValueError):
            resolve_google_news_url(GN_URL, request=fake_request)

    def test_non_google_urls_untouched(self):
        self.assertEqual(resolve_google_news_url(PUBLISHER, request=None), PUBLISHER)
        self.assertEqual(unwrap_google_news_url("https://news.google.com/x?url=https%3A%2F%2Fa.example%2Fb"),
                         "https://a.example/b")


BODY = "The attorneys for three IRS whistleblowers report a record award of $310 million. " * 3


class ExtractTest(unittest.TestCase):
    def test_prefers_entry_content_over_sidebar_articles(self):
        html = f"""<html><body>
          <h1 class="jeg_post_title">IRS Whistleblowers Receive Record-Setting $310 Million Award</h1>
          <article class="jeg_post"><h3>Sidebar teaser headline that is long enough</h3></article>
          <div class="entry-content with-share">
            <div class="jeg_share_top_container"><p>Share this article on social media please</p></div>
            <p>{BODY}</p>
            <div class="jeg_post_tags"><p>Tags: IRS Whistleblower Program, tax whistleblowers</p></div>
          </div>
          <article class="jeg_post"><h3>Another sidebar teaser headline long enough</h3></article>
        </body></html>"""
        text = extract_text(html)
        self.assertTrue(text.startswith("IRS Whistleblowers Receive Record-Setting"))
        self.assertIn(BODY.strip(), text)
        self.assertNotIn("Sidebar teaser", text)
        self.assertNotIn("Share this article", text)
        self.assertNotIn("Tags:", text)

    def test_generic_article_fallback(self):
        html = f"<html><body><div>menu entry that is quite long here</div><article><p>{BODY}</p></article></body></html>"
        self.assertEqual(extract_text(html), BODY.strip())


class PipelineResolvesGoogleNewsTest(unittest.TestCase):
    def test_resolved_url_is_stored_and_dedupes_across_sources(self):
        import tempfile
        from pathlib import Path
        from app import db, pipeline
        from tests.test_pipeline import TODAY, fake_complete, fake_fetch_article

        def fetch_source(source):
            if source.type not in ("rss", "google_news"):
                return []
            url = GN_URL if source.type == "google_news" else PUBLISHER
            return [{"source_id": source.id, "source_name": source.name, "source_tier": source.tier, "url": url,
                     "title": "Regulator rewards whistleblower", "summary": "whistleblower award",
                     "published_at": "2026-11-06"}]

        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(Path(tmp) / "t.db")
            try:
                pipeline.run_digest(conn, complete_fn=fake_complete, fetch_article=fake_fetch_article,
                                    fetch_source=fetch_source, resolve_url=lambda u: PUBLISHER, today=TODAY)
                urls = [r["url"] for r in conn.execute("SELECT url FROM articles").fetchall()]
            finally:
                conn.close()
        self.assertEqual(urls, [PUBLISHER])


if __name__ == "__main__":
    unittest.main()
