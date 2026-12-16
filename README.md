# SpeakUp compliance news digest

Weekly compliance news digest for speakup.com/compliance-news, semi-automated:

1. **Fetch** approved sources (regulators, trade press, Google News by keyword) — `config/sources.yaml`
2. **Select** 6–8 candidates with Claude, **draft** a summary and a "what it means for your speak-up programme" take for each, **check** them (LLM check + rule checks)
3. **Review** in a small web app: keep 3–5, edit, fix category and source
4. **Push** to Webflow as draft CMS items, then **publish** with a separate click

```
app/
  config.py     env + YAML config          sources.py  RSS / Google News / HTML listing fetchers
  db.py         SQLite (runs, articles,    extract.py  article text extraction
                digests, items)            llm.py      Claude calls (select / draft / check)
  checks.py     rule checks                pipeline.py the weekly run
  webflow.py    Webflow Data API v2        web.py      review app (Starlette) + templates/
config/   sources.yaml · categories.yaml · webflow_fields.yaml
prompts/  tone.md · select.md · draft.md · checks.md      <- editable without code
scripts/  run_weekly.py · check_sources.py · webflow_fields.py
tests/    runs offline with a fake Claude and fake sources
```

## Run locally

```bash
pip install -r requirements.txt
cp .env.example .env            # fill in keys
python -m unittest -v           # offline tests
python scripts/check_sources.py # verify the source URLs actually return articles
uvicorn app.web:app --reload    # http://127.0.0.1:8000, password = APP_PASSWORD
```

## Run on Replit

1. Import this repo (Create Repl → Import from GitHub).
2. Add `APP_PASSWORD` and either `APP_SECRET` or `SESSION_SECRET` as **Secrets**.
   Enable Replit AI Integrations for the organization when required; Replit
   supplies Claude credentials automatically and bills usage to Replit credits.
   Do not add `ANTHROPIC_API_KEY`; this app uses Replit-managed Claude only.
   The review pages work without AI access, but generation requires the managed
   integration to be enabled.
3. Press Run → the review app starts on port 5000. Log in, click **Run now**.
4. Replit supplies `DATABASE_URL` for PostgreSQL. The web app and scheduled
   deployment use the same production database; the published filesystem is
   not used for persistent data.
5. Local runs without `DATABASE_URL` and tests use SQLite at `data/digest.db`.
   The PostgreSQL schema is tracked in `migrations/0001_initial.sql`.
6. Replit applies the development schema to production during the Publish flow.
   Publish the app before relying on the scheduled job's production database.

## Connect Webflow

1. Build the CMS collections (see "Webflow model" below). Get the collection IDs
   from the collection settings URL or `GET https://api.webflow.com/v2/sites/{site}/collections`.
2. Site settings → Apps & integrations → generate an API token with **CMS read/write**.
3. Set `WEBFLOW_API_TOKEN`, `WEBFLOW_SITE_ID`, `WEBFLOW_COLLECTION_ITEMS`,
   `WEBFLOW_COLLECTION_DIGESTS`, `WEBFLOW_COLLECTION_CATEGORIES`, `WEBFLOW_AUTHOR_ITEM_ID`.
4. `python scripts/webflow_fields.py` prints the field slugs and the category item IDs.
   Put the slugs in `config/webflow_fields.yaml` and the category IDs in `config/categories.yaml`.
5. Push a test digest; it arrives as **drafts**. Publish is a separate button and only
   publishes the pushed items (Webflow "publish items", not a full site publish).

### Webflow model

| Collection | Fields |
|---|---|
| News items (template page off) | name, slug, summary, take (rich text), source-name, source-url, source-date, primary-source, related-speakup-page, region, category (ref → Blog categories) |
| Digests | name, slug (`2026-week-46`), intro, week-date, items (multi-ref → News items, max 5), editor (ref → Authors) |
| Blog categories (existing) | optionally add a rich-text "status" field: the human-written "where this topic stands today" |
| Authors | name, role, bio, photo |

Pages: `/compliance-news` hub (static, with collection lists + RSS), digest template,
category template with a "latest news" list filtered on category, author template.

## Editing behaviour without code

- **Sources and keywords**: `config/sources.yaml`. Set `verified: true` once `check_sources.py` shows good output.
- **Tone, selection rules, drafting rules, checks**: the four files in `prompts/`.
- **Candidates per week / lookback window**: `CANDIDATE_COUNT`, `LOOKBACK_DAYS`.

## How a week goes

- Every second Monday 06:00: scheduled run fetches the last 14 days, selects, drafts, checks. Nothing is published.
- Monday morning: editor opens the app, sees 6–8 candidates with flags
  (old event, paywalled text, buzzwords, unsupported claim…), keeps 3–5, edits.
- "Push to Webflow (draft)" → preview in Webflow → "Publish".
- Items already used are never re-drafted in later weeks (tracked by URL).

## Not in v1

Login beyond one shared password · newsletter export · translations ·
automatic editing of existing SpeakUp pages (by design: the "latest news" block on
blog and category pages is a Webflow collection list, so nothing rewrites page text).
