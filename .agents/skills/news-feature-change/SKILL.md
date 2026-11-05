---
name: news-feature-change
description: Implement requested features or enhancements in the news service while preserving its filtering, API, summary, and UI contracts. Use for behavior changes, not review-only or orientation requests.
---

# News feature change

Read [AGENTS.md](../../../AGENTS.md), the full [roadmap](../../../docs/plan_mvp.md),
and relevant entries in [architecture.md](../../../docs/architecture.md).
Locate the source and existing tests for the requested behavior. Treat roadmap
scope as design context; it does not authorize building adjacent future phases.

For Supabase or shared PostgreSQL storage changes, use the
[Supabase routing rules](../../../AGENTS.md#supabase-skills-and-mcp) before SQL or
schema work. Load the applicable external skills; use MCP when current
documentation or project access is needed. Preserve this repo's schema/startup
migration workflow.

Translate the request into observable behavior and identify affected contracts:

- Feed inclusion: apply category, detailed-interest, publisher/date/search filters
  before ranking and limits. Check secondary category discovery and publisher
  options as well as the displayed list. Keep search semantics separate from
  source-only interest matching and tagging.
- API/storage: inspect response models and call sites before adding fields.
  Preserve list/detail privacy and old-client default sorting. A storage change
  needs compatible SQLite/PostgreSQL schema and startup/reset behavior, with
  migration coverage and the environment's applicable database guidance.
- Summary lifecycle: preserve idempotent requests, shared completed output,
  bounded attempts, usage accounting, immutable versions, and restart recovery.
  Metadata/progress must not leak source text or unvalidated output.
- UI: account for unrequested/pending/done/failed states, stale poll responses,
  navigation and scroll restoration, reduced motion, keyboard focus, and the
  independent source-open/summary-read/bookmark actions when affected.

Use only the relevant branches above. Resolve routine implementation choices from
existing conventions; ask only when a missing product decision materially changes
the requested outcome. Do not silently choose an account ownership or shared-summary
cache policy while adding a small preference or display feature.

Implement the smallest coherent change with regression coverage for its important
behavior and failure paths. Follow [news-verification](../news-verification/SKILL.md)
for permitted checks; do not run application suites locally by default.

Update AGENTS Current status in the same change and maintain lasting contracts in
README/architecture. Reconcile the roadmap if the requested feature changes its
baseline or approved scope. Report user-visible behavior, evidence, and outstanding
acceptance checks. Writing code does not establish acceptance or authorize a push,
merge, deployment, data reset, or paid provider call.
