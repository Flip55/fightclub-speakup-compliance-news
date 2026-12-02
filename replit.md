# Running this project

This is the imported Python 3.11 compliance news review app. Keep its existing
Starlette/Jinja structure and SQLite storage; no migration is part of setup.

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
- `ANTHROPIC_API_KEY` is an optional personal-key fallback. Without either AI
  configuration, browsing the review app works, but generation does not.
- Website publishing is optional and remains unconfigured until the token,
  collection IDs, and field/category mappings described in README.md are set.
- Do not commit credentials or put provider names in new user-facing app copy.

## Storage and publishing limits

`DATABASE_PATH` defaults to the workspace-local SQLite file `data/digest.db`.
Published and scheduled app filesystems are not durable or shared. Do not
publish this as a production workflow until durable storage has been arranged.
The current database layer does not support PostgreSQL connection URLs.
