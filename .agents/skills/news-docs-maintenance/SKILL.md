---
name: news-docs-maintenance
description: Audit or update this news repository's documentation and agent skills, including reviews without a code diff. Edit only when requested; consolidate completed plans only after acceptance is verified.
---

# News documentation maintenance

Use this as the primary workflow for documentation or skill audits, even when
there is no diff. For review-only requests, report concrete improvements with
references and leave files unchanged. When edits are requested, apply them within
the authorized scope; Markdown-only work does not authorize source, script, CI,
configuration, or live-data changes. Use news-verification for supporting checks;
load skill-creator guidance when editing skill instructions if it is available.

Read [AGENTS.md](../../../AGENTS.md), the full [roadmap](../../../docs/plan_mvp.md),
and the actual code/diff relevant to the requested cleanup. Compare claims with
source, tests, and recorded verification; separate implemented behavior, verified
behavior, and future scope.

Use these document owners:

| Information | Maintained location |
| --- | --- |
| Essential rules, invariants, workflow routing, current acceptance status | [AGENTS.md](../../../AGENTS.md) |
| Subsystem ownership and current cross-layer contracts | [architecture.md](../../../docs/architecture.md) |
| Setup, operation, configuration, diagnostics, commands | [README.md](../../../README.md) |
| Approved unfinished product scope and acceptance criteria | [plan_mvp.md](../../../docs/plan_mvp.md) |
| Repeatable task procedures | Relevant `.agents/skills/*/SKILL.md` |
| Other-agent entry point | [CLAUDE.md](../../../CLAUDE.md), linking shared guidance |
| Pre-housekeeping historical evidence | [development-history.md](../../../docs/development-history.md), read selectively |

Keep one authoritative home for detailed instructions and link from other files.
Preserve material rationale and uncommitted content before removing duplication.
Keep recent status concise; routine session output and stale PIDs do not belong
in mandatory agent context. Historical results must not become current health
claims. Do not copy architecture into every skill or append new routine logs to
the historical file.

Follow [plan lifecycle](../../../AGENTS.md#plan-document-lifecycle): only delete
a plan after its full required scope and acceptance checks are complete. First
consolidate lasting contracts, record actual verification, and update all inbound
references. The active product roadmap still has unfinished accounts, hosting,
event grouping, and mobile scope; completed local milestones are insufficient.
Do not create duplicate plan archives solely to retain history.

Check changed relative links/anchors, code paths, command claims, and consistency
between AGENTS, CLAUDE, README, and roadmap. If a document moves, update its links
and inbound references. Validate affected skill manifests when changing skills;
follow [news-verification](../news-verification/SKILL.md) without running application
suites for prose-only work.

Use the [documented static checks](../../../README.md#local-static-and-documentation-checks)
and keep unresolved acceptance work in the
[status table](../../../AGENTS.md#outstanding-application-verification-carried-forward).
Preserve the tested revision and evidence when moving status; do not turn an
unreviewed historical result into a current pass.

Report the concrete cleanup, preserved decisions, validation results, and any
unresolved contradictions. Do not delete runtime artifacts, user data, branches,
or active plans as an inferred part of documentation housekeeping.
