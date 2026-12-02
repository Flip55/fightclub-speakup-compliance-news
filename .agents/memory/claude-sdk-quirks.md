---
name: Claude SDK and model quirks
description: Managed Claude setup, unpinned anthropic SDK changes, and retired model IDs
---
- Managed Claude is provisioned with the setupReplitAIIntegrations callback, providerSlug "anthropic"; it sets AI_INTEGRATIONS_ANTHROPIC_* secrets. No org setting needed.
- anthropic SDK 2.x removed the `temperature` kwarg from messages.create; pass it via extra_body. The proxy still accepts it.
- claude-sonnet-4-5 returns 404 through the proxy (Dec 2026); claude-sonnet-4-6, claude-opus-4-6, claude-haiku-4-5 work.
**Why:** each caused a failed digest run.
**How to apply:** check these first when generation fails after a dependency or model change.
