---
name: PostgreSQL connection lifetime in the web app
description: Why the review app's long-lived DB connection must be checked before each request
---
The web app keeps one psycopg connection for the process. Reads leave it "idle in transaction", and the
server drops such connections after idle time; afterwards every request returned 500 until restart.
**Why:** this caused the recurring production Internal Server Errors on / and /runs (Dec 2026).
**How to apply:** keep the per-request ready-check/reconnect; reproduce by pg_terminate_backend on the dev DB.
