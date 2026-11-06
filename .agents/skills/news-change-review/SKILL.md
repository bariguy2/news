---
name: news-change-review
description: Review a news-repository code diff or pull request for concrete defects, contract regressions, and missing verification. Use news-docs-maintenance for documentation or skill audits. Review alone does not authorize edits.
---

# News change review

For documentation or skill audits, including requests without a diff, use
[news-docs-maintenance](../news-docs-maintenance/SKILL.md) as the primary workflow.
Use this workflow for code review; verification supplies supporting evidence.

Read [AGENTS.md](../../../AGENTS.md), relevant
[architecture contracts](../../../docs/architecture.md), and the requested diff
against its actual base. Read the roadmap if assessing scope or design changes.
Trace changed code through callers and existing tests before reporting a finding.

Prioritize observable regressions relevant to the diff:

- Interest matching after limit, team choices widening their sport, unrelated
  secondary-category matches, or publisher choices bypassing saved interests.
- Public source-text/partial-output leaks, accidental client contract changes,
  or exposure of backend configuration.
- Duplicate AI work, lost pending requests, long transactions across network
  calls, broken usage settlement, premature completion, or lost version history.
- One database path changed without compatible initialization/migration/reset
  handling for the other supported backend.
- Stale polling responses overriding confirmed state, leaked timers, incorrect
  effect identity, reordered cards, broken scroll restoration, inaccessible or
  nested controls, and conflated source-open/summary-read/bookmark behavior.
- Tests that skip the reported failure, depend on racing clocks/selectors, or
  claim persistence while only inspecting mocks. Prior CI success is evidence
  only for the tested revision and environment.

Skip unrelated checklist items. Do not manufacture findings from speculative
future accounts, hosting, or scale, and do not frame established intentional
behavior as a defect. Identify a concrete trigger, consequence, and affected
line for each finding; distinguish uncertainty from demonstrated failure.

Follow [news-verification](../news-verification/SKILL.md) for allowed inspection
and checks. Review-only work leaves application files and live data unchanged.
If the user also requests fixes, handle those within that authorization and update
the implementation status/docs as required.

Return findings ordered by severity with file/line references and concise impact.
Mention material verification gaps separately. If no actionable defect is found,
say so and state the review's limits; do not claim proof of correctness.
