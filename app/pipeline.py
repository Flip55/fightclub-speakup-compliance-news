"""The weekly run: fetch sources -> filter -> select candidates -> draft each
-> run checks -> store as a draft digest for review.

Called by scripts/run_weekly.py (scheduled) and by the "Run now" button.
"""
from __future__ import annotations

import traceback
from datetime import date, datetime, timezone

from . import db, extract, llm, sources as src
from .checks import rule_check
from .config import load_categories, load_sources, settings


def week_label(d: date | None = None) -> str:
    d = d or date.today()
    iso = d.isocalendar()
    return f"{iso[0]}-week-{iso[1]:02d}"


def run_digest(conn, *, complete_fn=llm.complete, fetch_article=extract.fetch_article,
               fetch_source=src.fetch_source, resolve_url=src.resolve_google_news_url,
               today: date | None = None) -> int:
    """Run the full pipeline. Returns the digest id. Never raises on a single
    source or article failing; raises (after logging) if the whole run fails."""
    run_id = db.start_run(conn)
    log = lambda s: db.log_run(conn, run_id, s)  # noqa: E731
    stats = {"sources_ok": 0, "sources_failed": 0, "fetched": 0, "new": 0, "matched": 0, "candidates": 0}
    today = today or date.today()

    try:
        sources, keywords, exclude = load_sources()
        categories = load_categories()
        slugs = [c["slug"] for c in categories]
        used_before = db.previously_used_urls(conn)

        # 1. fetch listings
        pool: list[dict] = []
        seen_urls: set[str] = set()
        resolved: dict[str, str] = {}  # Google News link -> publisher URL, per run
        for s in sources:
            try:
                entries = fetch_source(s)
                stats["sources_ok"] += 1
                log(f"{s.id}: {len(entries)} entries")
            except Exception as e:  # noqa: BLE001
                stats["sources_failed"] += 1
                log(f"{s.id}: FAILED ({type(e).__name__}: {str(e)[:120]})")
                continue
            for a in entries:
                stats["fetched"] += 1
                if not src.within_lookback(a["published_at"], settings.lookback_days, datetime.combine(today, datetime.min.time(), timezone.utc)):
                    continue
                blob = f"{a['title']} {a['summary']}"
                if src.keyword_matches(blob, exclude):
                    continue
                matched = src.keyword_matches(blob, keywords)
                if s.tier != "primary" and not matched:
                    continue  # primary sources pass without keyword match; others must match
                a["matched_keywords"] = matched
                if src.is_google_news_url(a["url"]):
                    # store the publisher URL so the same story from another source dedupes
                    gn_url = a["url"]
                    if gn_url not in resolved:
                        try:
                            resolved[gn_url] = resolve_url(gn_url)
                        except Exception as e:  # noqa: BLE001
                            resolved[gn_url] = gn_url
                            log(f"could not resolve Google News link {gn_url[:90]}: {type(e).__name__}: {str(e)[:120]}")
                    a["url"] = resolved[gn_url]
                if a["url"] in used_before or a["url"] in seen_urls:
                    continue
                seen_urls.add(a["url"])
                stats["matched"] += 1
                aid, is_new = db.upsert_article(conn, run_id, a)
                if is_new:
                    stats["new"] += 1
                a["id"] = aid
                pool.append(a)
        conn.commit()
        unique = pool
        log(f"pool after filtering: {len(unique)} articles")

        digest_id = db.create_digest(conn, run_id, week_label(today), f"Compliance news, {week_label(today).replace('-week-', ' week ')}")

        if not unique:
            log("nothing to select; empty digest created")
            db.finish_run(conn, run_id, "ok", stats)
            return digest_id

        # 2. select candidates
        selection = llm.select_candidates(unique, slugs, settings.candidate_count, complete_fn=complete_fn)
        cands = selection.get("candidates", [])
        stats["candidates"] = len(cands)
        log(f"selected {len(cands)} candidates")
        for rej in selection.get("rejected_notable", []):
            log(f"rejected: {rej.get('article_ids')} - {rej.get('reason')}")

        by_id = {a["id"]: a for a in unique}

        # 3. draft + check each candidate
        for pos, c in enumerate(cands, start=1):
            ids = [i for i in c.get("article_ids", []) if i in by_id]
            if not ids:
                log(f"candidate {pos}: no valid article ids, skipped")
                continue
            # prefer the primary-tier article as the source, else the first
            arts = [by_id[i] for i in ids]
            main = next((a for a in arts if a["source_tier"] == "primary"), arts[0])

            texts, statuses = [], []
            for a in arts[:3]:
                _, text, status = fetch_article(a["url"])
                db.set_article_text(conn, a["id"], text, status)
                statuses.append(status)
                if text:
                    texts.append(f"### {a['source_name']} — {a['title']}\n{text}")
            conn.commit()
            article_text = "\n\n".join(texts) or f"(no article text could be fetched)\nTitle: {main['title']}\nFeed summary: {main.get('summary','')}"

            item = {
                "headline": c.get("headline") or main["title"],
                "reason": c.get("reason", ""),
                "source_name": main["source_name"],
                "source_url": main["url"],
                "source_date": main.get("published_at"),
                "category_slug": c.get("suggested_category") if c.get("suggested_category") in slugs else "",
                "region": (c.get("region") or "Global").strip() or "Global",
                "article_ids": ids,
                "flags": [],
            }
            if c.get("age_flag"):
                item["flags"].append(f"Event older than {settings.lookback_days} days")
            if all(s != "ok" for s in statuses):
                item["flags"].append("Article text thin or unavailable; summary based on feed text")

            try:
                d = llm.draft_item(item["headline"], item["source_name"], item["source_url"],
                                   item["category_slug"], article_text, complete_fn=complete_fn)
                item["summary"] = d.get("summary", "")
                item["take"] = d.get("take", "")
                sd = d.get("source_date")
                if isinstance(sd, str) and sd.strip().lower() in ("", "null", "none", "n/a", "unknown"):
                    sd = None
                item["source_date"] = sd or item["source_date"]
                ps = d.get("primary_source")
                if isinstance(ps, str) and ps.strip().lower() in ("", "null", "none", "n/a"):
                    ps = None
                item["primary_source"] = ps if isinstance(ps, str) else (ps.get("name") if isinstance(ps, dict) else None)
                if isinstance(ps, dict) and ps.get("url"):
                    item["primary_source"] = f"{ps.get('name','')} {ps['url']}".strip()
                item["confidence"] = d.get("confidence", "medium")
                item["flags"] += [f for f in d.get("flags", []) if f]
            except Exception as e:  # noqa: BLE001
                log(f"candidate {pos}: draft failed ({e})")
                item["summary"], item["take"] = "", ""
                item["flags"].append("Drafting failed; write manually")

            try:
                if item.get("summary"):
                    chk = llm.check_item(item["headline"], item["summary"], item["take"], article_text, complete_fn=complete_fn)
                else:
                    chk = {"pass": False, "issues": ["no draft"]}
            except Exception as e:  # noqa: BLE001
                chk = {"pass": False, "issues": [f"check failed: {e}"]}
            rules = rule_check(item)
            chk["rules"] = {"hard": [m for _, m in rules["hard"]], "soft": [m for _, m in rules["soft"]]}
            item["check_result"] = chk

            db.add_item(conn, digest_id, pos, item)
            log(f"candidate {pos}: '{item['headline'][:60]}' drafted (confidence {item.get('confidence')}, flags {len(item['flags'])})")

        db.finish_run(conn, run_id, "ok", stats)
        return digest_id

    except Exception:
        log("RUN FAILED\n" + traceback.format_exc())
        db.finish_run(conn, run_id, "error", stats)
        raise
