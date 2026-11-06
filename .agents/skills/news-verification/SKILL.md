---
name: news-verification
description: Choose and assess verification for news-service changes or CI failures, respecting this repository's CI-only application-test policy. Use for test planning, validation, and interpreting check results.
---

# News verification

Read [AGENTS verification policy](../../../AGENTS.md#verification-workflow) first.
Backend/frontend suites, Chrome E2E, and Vite builds run in GitHub CI unless the
user explicitly requests local execution again. An instruction to verify or a
README command alone does not lift that restriction. Skill/document validators
and suitable non-executing syntax/static checks remain available locally.
Use [README static-check commands](../../../README.md#local-static-and-documentation-checks)
for permitted local checks and its
[coverage limits](../../../README.md#ci-coverage-limits) before interpreting a green CI run.

For PostgreSQL/Supabase checks, use the
[Supabase routing rules](../../../AGENTS.md#supabase-skills-and-mcp): load the
applicable external guidance and use available MCP only for evidence the task
needs. Read-only MCP inspection does not prove migrations or write behavior;
missing tools leave live checks pending, not permission to change the test policy.

Map changed behavior to a small set of meaningful checks using
[architecture test entry points](../../../docs/architecture.md#code-and-regression-entry-points).
Read actual test fixtures and [.github/workflows/ci.yml](../../../.github/workflows/ci.yml)
before choosing commands or claiming coverage. Avoid importing the application
for a syntax check: imports/startup may load configuration or start work.

- Matching/API: check strict inclusion before limits in applicable sorts,
  secondary categories, publisher/date combinations, and exact public fields.
- Storage/pipeline: check fresh and repeated initialization, legacy migration,
  idempotency, per-article publication, pending retention, failures and restart.
- Summaries: check fallback, literal section validation, shared reuse, request
  coalescing, budget settlement, and version identity where affected.
- UI: check relevant async states, stale responses, independent actions,
  navigation/scroll, responsive layout, keyboard access and reduced motion.
- Documentation/skills: validate manifests, trigger boundaries, relative links
  and anchors, referenced paths, and any preserved content. Run realistic static
  walkthroughs; do not describe these as independent agent execution.

Run `git diff --check` and appropriate local static checks. Write/update regression
tests when needed, but do not run prohibited suites. Use existing CI evidence when
available; a commit/push/dispatch is a separate action requiring task authorization.
If no applicable CI run exists, record the pending check rather than creating one
outside the requested scope.
For pending work, record the affected revision, required check, evidence link,
and closure condition in the AGENTS status table. Mark unknown revisions or
uninspected runs explicitly; update the row when evidence becomes available.

For CI, record the tested SHA, event/base context, run URL, and relevant job results.
Do not transfer a previous commit's pass to a changed tree. Inspect the failing
assertion, trace, screenshot, or logs before prescribing a fix. A queued/cancelled
job is not a pass. Browser screenshots support visual assertions, not persistence
or API correctness by themselves.

When live checks or local execution are explicitly in scope, follow
[README](../../../README.md#verify), isolate data/services and accounting, and
preserve credentials and existing processes. Regular CI does not establish live
provider, feed, or PostgreSQL health. Never disrupt the user's Ollama/service to
simulate failure without authorization. Confirm task-owned processes are reaped.
Inspect the [command effects](../../../README.md#command-effects) first: reporting
commands can initialize storage, and shell lifecycle checks create processes.

Report checks run and results, checks not run and why, relevant cleanup, and
remaining acceptance criteria. Update AGENTS Current status for implementation
work. A documentation-only change needs documentation validation, not application
suites; an unverified feature must remain pending acceptance.
