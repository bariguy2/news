---
name: news-repo-orientation
description: Understand this news repository's architecture, locate code and tests for a task, and distinguish implemented behavior from roadmap scope. Use for onboarding or subsystem exploration.
---

# News repository orientation

Read [AGENTS.md](../../../AGENTS.md) and use [architecture.md](../../../docs/architecture.md)
to find the relevant subsystem. Paths there are repository-relative; resolve the
root from the skill location or Git, not the shell's current directory. Before
implementation, read the full [roadmap](../../../docs/plan_mvp.md).

For the user's question, trace only the relevant path through collection, stored
headlines, matching/ranking, API responses, and UI; or through summary requests,
extraction, generation, publication, and progress. Open the owning source files
and their regression entry points. Separate what the code does from behavior
only described in the roadmap or historical records.

Pay attention to ownership: preferences and read timestamps are currently shared
in the backend database; bookmarks are browser-local; progress is process-local;
published summaries and versions persist. Hosted AI or PostgreSQL does not mean
the app itself is hosted. These distinctions affect accounts, cache, and mobile work.

Use [README](../../../README.md) for commands only if operation is relevant.
Do not start services or contact live feeds/models just to learn the codebase.
Consult development history only for a specific decision that source/current docs
cannot explain. Flag stale guidance instead of treating it as current behavior.

Deliver a concise explanation with owning file links, relevant tests, observed
limitations, and any unanswered questions. For a proposed change, identify the
smallest affected boundary and the applicable roadmap scope without implementing
features when the user only requested understanding.
