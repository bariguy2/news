---
name: news-debugging
description: Diagnose defects in this news service, including missing or irrelevant stories, stalled summaries, stale UI, and failing regressions. Fix the established cause when the user requests a fix.
---

# News debugging

Read [AGENTS.md](../../../AGENTS.md) and locate owners using
[architecture.md](../../../docs/architecture.md). Before editing, read the full
[roadmap](../../../docs/plan_mvp.md). Begin with the reported symptom, expected
behavior, current diff, and available logs or failing test artifacts.

If evidence points to Supabase or PostgreSQL, follow the
[Supabase routing rules](../../../AGENTS.md#supabase-skills-and-mcp) to select
external skills and relevant MCP diagnostics. Confirm the target before project
calls; a missing story alone is not evidence of a hosted-database failure.

Find the first boundary where observed state differs from the intended contract:

| Symptom | Useful distinctions and evidence |
| --- | --- |
| Empty or missing stories | Saved categories/topics/teams -> enabled source coverage -> eligibility/backoff/health -> stored recent candidates -> canonical/discovery identity -> strict matching -> search/publisher/date filters -> sort/limit -> rendered result. Healthy Sports collection does not imply Golf coverage. |
| Irrelevant stories | Inspect headline/RSS evidence and alias boundaries, selected-team narrowing, secondary category eligibility, and filtering before limit. Tags can name opponents and are not themselves proof of a preference match. |
| Missing publisher choice | Compare enabled sources and eligible stored candidates against saved interests before list limits. The dropdown is not the full source catalog or just the current result page. |
| Stuck or failed summary | Check persisted status and queue ownership before ephemeral progress; then extraction/fallback, provider errors, allowance reservations, parsing, and publication. Full output received does not imply a successful commit. |
| Stale card, read badge, or jump | Compare API state with response ordering, timer cleanup, progress completion, source/read writes, route-local view state, and scroll anchoring. Bookmarks use local storage separately. |
| CI-only failure | Identify tested commit, failing job/assertion, fixture, trace, and screenshot. Distinguish application behavior from selector, focus-order, clock, or environment failures. |

Prefer existing read-only evidence. [README diagnostics](../../../README.md#article-collection-and-diagnostics)
documents the difference between stored health, live verification, and isolated
observations. Check command effects and selected database before running it;
do not print private configuration. A refresh, startup, reset, regeneration, or
provider call is not a read-only probe. Do not loosen interests or mutate live
preferences to make an empty feed look fixed.

State the strongest supported cause and remaining uncertainty. For a fix request,
make the narrow correction and add a regression that would expose the failure;
do not merely increase timeouts, remove assertions, or bypass the relevant rule.
For diagnosis-only requests, report findings without editing.

Use [news-verification](../news-verification/SKILL.md). Track/clean task-owned
processes according to AGENTS; do not disturb an existing development session.
Report root cause, changed behavior if any, and exact evidence versus pending
checks. Update Current status and lasting docs when implementation changes.
