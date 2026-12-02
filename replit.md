# Running this project

This is the imported Python 3.11 compliance news review app. Keep its existing
Starlette/Jinja structure. Replit deployments use PostgreSQL via `DATABASE_URL`;
local runs and isolated tests can use SQLite.

## Workspace

- Install dependencies: `python -m pip install -r requirements.txt`.
- Run: `python -m uvicorn app.web:app --host 0.0.0.0 --port 5000`.
- The **Start application** workflow serves the web preview.
- Check server readiness at `/health`. Open `/login` to sign in.
- Run offline tests: `python -m unittest -v`.

## Secrets and services

- `APP_PASSWORD`: the editor's private shared login password. No default password
  is accepted when this is unset.
- `APP_SECRET` or `SESSION_SECRET`: session signing secret. The workspace's
  existing `SESSION_SECRET` is used when `APP_SECRET` is absent.
- Replit-managed Claude credentials (`AI_INTEGRATIONS_ANTHROPIC_API_KEY` and
  `AI_INTEGRATIONS_ANTHROPIC_BASE_URL`) are preferred when the integration is
  enabled; Replit injects these automatically. Usage is billed to Replit credits.
- This project uses Replit-managed Claude only; do not add a personal
  `ANTHROPIC_API_KEY`. On Pro or Enterprise, an organization admin may need to
  enable Replit AI Integrations in organization settings. Without it, browsing
  the review app works, but generation does not.
- Website publishing is optional and remains unconfigured until the token,
  collection IDs, and field/category mappings described in README.md are set.
- Do not commit credentials or put provider names in new user-facing app copy.

## Storage and publishing limits

- In Replit, `DATABASE_URL` selects PostgreSQL. Replit supplies the production
  database URL to published web and scheduled deployments.
- When `DATABASE_URL` is absent, local development falls back to SQLite at
  `data/digest.db`; tests pass a temporary SQLite path explicitly.
- PostgreSQL tables are defined in `migrations/0001_initial.sql`. Do not add
  schema creation to application startup. Replit's Publish flow copies the
  development database schema to production; publish the app before running
  scheduled jobs against the production database.
