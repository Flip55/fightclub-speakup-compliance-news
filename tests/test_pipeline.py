"""End-to-end test of the pipeline with fake sources, fake article fetch and a
fake Claude. Runs without network or API keys:  python -m unittest -v
"""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from app import db, pipeline
from app.checks import rule_check
from app.config import Source
from app.sources import keyword_matches, parse_feed, within_lookback
from app.webflow import WebflowClient

TODAY = date(2026, 11, 9)

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>UK experts divided over sudden rise in whistleblower reports</title>
<link>https://example.com/cw-tribunal</link><pubDate>Fri, 06 Nov 2026 10:00:00 GMT</pubDate>
<description><![CDATA[<p>Tribunal claims with a whistleblowing element rose from 547 to 6,842.</p>]]></description></item>
<item><title>Football club signs striker</title><link>https://example.com/sports</link>
<pubDate>Fri, 06 Nov 2026 10:00:00 GMT</pubDate><description>sports news</description></item>
<item><title>Old whistleblower story</title><link>https://example.com/old</link>
<pubDate>Fri, 06 Mar 2026 10:00:00 GMT</pubDate><description>whistleblowing</description></item>
</channel></rss>"""


def fake_fetch_source(source: Source):
    if source.type != "rss":
        return []
    out = []
    for e in parse_feed(RSS):
        out.append({"source_id": source.id, "source_name": source.name, "source_tier": source.tier,
                    "url": e["url"], "title": e["title"], "summary": e["summary"], "published_at": e["published_at"]})
    return out


def fake_fetch_article(url):
    return url, ("Guidance released in June 2026 found that tribunal claims with a whistleblowing element "
                 "increased from 547 in 2023/24 to 6,842 in 2025/26. Experts are divided on the cause. " * 8), "ok"


def fake_complete(prompt: str, max_tokens: int) -> str:
    if "Pick the" in prompt:  # select
        ids = [int(x) for x in __import__("re").findall(r"id=(\d+)", prompt)]
        return json.dumps({"candidates": [{
            "article_ids": [ids[0]], "headline": "UK tribunal whistleblowing claims up twelve-fold",
            "reason": "Signals internal channels are not catching concerns first.",
            "primary_source_hint": "Employment Tribunals presidential guidance",
            "suggested_category": "whistleblowing", "region": "UK", "age_flag": False}],
            "rejected_notable": []})
    if "quality reviewer" in prompt:  # check
        return json.dumps({"pass": True, "issues": [], "suggested_summary": None, "suggested_take": None})
    # draft
    return json.dumps({
        "summary": "UK employment tribunal claims with a whistleblowing element rose from 547 in 2023/24 to 6,842 in 2025/26, "
                   "according to guidance from the tribunal presidents published in June 2026.",
        "take": "A twelve-fold rise in external claims suggests internal channels are not catching concerns first. "
                "Check how long reports stay open and whether reporters get feedback. An unanswered report is tomorrow's tribunal claim. "
                "Review your closure times this quarter.",
        "source_date": "2026-11-06", "primary_source": {"name": "Employment Tribunals presidential guidance", "url": None},
        "confidence": "high", "flags": []})


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_filtering_helpers(self):
        self.assertTrue(within_lookback("2026-11-06", 7, __import__("datetime").datetime(2026, 11, 9, tzinfo=__import__("datetime").timezone.utc)))
        self.assertFalse(within_lookback("2026-03-06", 7, __import__("datetime").datetime(2026, 11, 9, tzinfo=__import__("datetime").timezone.utc)))
        self.assertTrue(within_lookback(None, 7))
        self.assertEqual(keyword_matches("Rise in Whistleblower reports", ["whistleblow", "speak-up"]), ["whistleblow"])

    def test_run_creates_digest_with_drafted_item(self):
        digest_id = pipeline.run_digest(self.conn, complete_fn=fake_complete, fetch_article=fake_fetch_article,
                                        fetch_source=fake_fetch_source, today=TODAY)
        d = db.row_to_dict(db.get_digest(self.conn, digest_id))
        self.assertEqual(d["week_label"], "2026-week-46")
        items = [db.row_to_dict(i) for i in db.items_for_digest(self.conn, digest_id)]
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual(it["status"], "candidate")
        self.assertEqual(it["category_slug"], "whistleblowing")
        self.assertEqual(it["source_date"], "2026-11-06")
        self.assertEqual(it["confidence"], "high")
        self.assertTrue(it["check_result"]["pass"])
        self.assertIn("Employment Tribunals", it["primary_source"])
        self.assertEqual(rule_check(it)["hard"], [])
        run = db.row_to_dict(db.list_runs(self.conn, 1)[0])
        self.assertEqual(run["status"], "ok")
        # sports and the 8-month-old story were filtered out
        self.assertEqual(run["stats"]["matched"], 1)

    def test_second_run_skips_used_articles(self):
        d1 = pipeline.run_digest(self.conn, complete_fn=fake_complete, fetch_article=fake_fetch_article,
                                 fetch_source=fake_fetch_source, today=TODAY)
        d2 = pipeline.run_digest(self.conn, complete_fn=fake_complete, fetch_article=fake_fetch_article,
                                 fetch_source=fake_fetch_source, today=TODAY)
        self.assertNotEqual(d1, d2)
        self.assertEqual(len(db.items_for_digest(self.conn, d2)), 0)

    def test_rule_checks_flag_problems(self):
        bad = {"headline": "x", "summary": "short", "take": "too short", "source_url": "not a url", "category_slug": "",
               "source_date": "2026-01-01"}
        r = rule_check(bad)
        codes = [c for c, _ in r["hard"]]
        self.assertEqual(set(codes), {"missing_source_url", "missing_summary", "missing_take", "missing_category"})
        self.assertIn("old", [c for c, _ in r["soft"]])
        good = {"headline": "x", "summary": "A" * 100, "take": "We should leverage this robust landscape. " * 5,
                "source_url": "https://e.com", "category_slug": "whistleblowing", "source_date": "2026-11-06"}
        soft = [c for c, _ in rule_check(good)["soft"]]
        self.assertIn("buzzword", soft)


class WebflowMappingTest(unittest.TestCase):
    def test_push_digest_creates_drafts(self):
        calls = []

        def fake_request(method, url, headers=None, json_body=None, timeout=30, **kw):
            calls.append((method, url, json_body))
            body = json.dumps({"id": f"wf-{len(calls)}"}).encode()
            from app.http import Response
            return Response(200, {"content-type": "application/json"}, body)

        from app.config import settings
        settings.webflow_collection_items = "col-items"
        settings.webflow_collection_digests = "col-digests"
        # Test the default regardless of the workspace's WEBFLOW_PUSH_AS_DRAFT value.
        original_draft = settings.webflow_push_as_draft
        settings.webflow_push_as_draft = True
        self.addCleanup(setattr, settings, "webflow_push_as_draft", original_draft)
        wf = WebflowClient(token="t", request=fake_request)
        item = {"id": 1, "headline": "UK tribunal claims up", "summary": "s", "take": "line one\nline two",
                "source_name": "Compliance Week", "source_url": "https://e.com", "source_date": "2026-11-06",
                "primary_source": "guidance", "related_page_url": "", "region": "UK", "category_slug": "whistleblowing"}
        res = wf.push_digest({"week_label": "2026-week-46", "title": "Compliance news, 2026 week 46"}, [item], intro="hi")
        self.assertEqual(res["item_ids"], {1: "wf-1"})
        self.assertEqual(res["digest_id"], "wf-2")
        m, url, body = calls[0]
        self.assertEqual((m, url), ("POST", "https://api.webflow.com/v2/collections/col-items/items"))
        self.assertTrue(body["isDraft"])  # default: draft, so a full site publish never takes it live
        self.assertEqual(body["fieldData"]["slug"], "2026-week-46-uk-tribunal-claims-up")
        self.assertEqual(body["fieldData"]["take"], "<p>line one</p><p>line two</p>")
        expected_category = WebflowClient.category_webflow_id("whistleblowing")
        if expected_category:  # sent only when config/categories.yaml has a webflow_id
            self.assertEqual(body["fieldData"]["category"], expected_category)
        else:
            self.assertNotIn("category", body["fieldData"])
        self.assertEqual(calls[1][2]["fieldData"]["items"], ["wf-1"])
        self.assertEqual(calls[1][2]["fieldData"]["slug"], "2026-week-46")
        self.assertEqual(calls[1][2]["fieldData"]["week-date"], "2026-11-09")
        # publish: un-draft each item and the digest, then publish items, then digest
        calls.clear()
        wf.publish_digest("wf-2", ["wf-1"])
        self.assertEqual([(m, u.split("/collections/")[1]) for m, u, _ in calls], [
            ("PATCH", "col-items/items/wf-1"), ("PATCH", "col-digests/items/wf-2"),
            ("POST", "col-items/items/publish"), ("POST", "col-digests/items/publish")])
        self.assertFalse(calls[0][2]["isDraft"])
        self.assertEqual(calls[3][2], {"itemIds": ["wf-2"]})

    def test_take_heading_stripped_and_slug_word_boundary(self):
        from app.webflow import clean_take, slugify, week_monday
        self.assertEqual(clean_take("What it means for your speak-up programme\nCheck X.\nDo Y."), "Check X.\nDo Y.")
        self.assertEqual(clean_take("Check X."), "Check X.")
        self.assertEqual(week_monday("2026-week-49"), "2026-11-30")
        long = slugify("2026-week-49-" + "word " * 30)
        self.assertLessEqual(len(long), 80)
        self.assertFalse(long.endswith("-"))
        self.assertTrue(long.endswith("word"))


if __name__ == "__main__":
    unittest.main()


class ScheduleGateTest(unittest.TestCase):
    def test_fortnight_gate(self):
        import importlib.util, sys as _sys
        spec = importlib.util.spec_from_file_location("run_weekly", "scripts/run_weekly.py")
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        from datetime import date as _d
        self.assertTrue(mod.is_run_day(_d(2027, 1, 5)))
        self.assertFalse(mod.is_run_day(_d(2027, 1, 12)))
        self.assertTrue(mod.is_run_day(_d(2027, 1, 19)))
        self.assertTrue(mod.is_run_day(_d(2026, 12, 22)))  # multiples work backwards too
