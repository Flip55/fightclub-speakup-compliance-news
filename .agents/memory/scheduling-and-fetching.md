---
name: Scheduling and article fetching constraints
description: Why the weekly run can't be a second deployment here, and which publisher pages can't be fetched
---
- A Replit project has one deployment type. This project is Autoscale (the review site), so a Scheduled Deployment must live in a separate project, and that project does NOT get this app's production database automatically.
  **Why:** Replit docs (deployment types), checked 2026-12-16. Never switch this repl's deployConfig to "scheduled": it would unpublish the review site.
- Google News article links never redirect; they must be decoded via the batchexecute endpoint (resolver in app/sources.py).
- Some publishers can't be fetched by the server: Cloudflare 403 (investmentexecutive.com, advisor.ca, anwalt.de) and DPG Media consent walls (ad.nl, ed.nl, bd.nl, bndestem.nl). Don't try to bypass consent walls.
- Articles used before the resolver existed are stored with Google News URLs, so the same stories can reappear once (dedupe compares URLs).
