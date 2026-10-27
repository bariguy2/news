# CLAUDE.md

## Communication

Use plain, concise English. Explain user-visible behavior and where it occurs
in the pipeline; show code only when the user asks for it.

## Repository guidance

Read [AGENTS.md](AGENTS.md) and the complete [product roadmap](docs/plan_mvp.md)
before implementing changes. The active [article collection plan](docs/plan_article_pipeline.md)
contains the current implementation scope and remaining acceptance work.
[README](README.md) owns setup, diagnostics, configuration, and test commands.

The app remains local and single-user: FastAPI, React/Vite, SQLite or backend-only
Supabase PostgreSQL, and configurable hosted AI with optional Ollama. The source
catalog feeds an independent bounded RSS collector. Persisted schedules and
conditional requests support recovery and efficient checks. Summaries remain
on demand, with durable requests, usage limits, and immutable published versions.
Categories filter; detailed interests and publisher variety rank the web feed.
Older API clients retain the default completed-first ordering; the web requests
`sort=briefing`. Extracted full text and internal ranking inputs are never public.

Use isolated data for tests and live collection observations. Preserve user-owned
processes and credentials. Stop, reap, and verify every test process you start.
Run focused tests and real integration checks appropriate to the changed behavior;
do not claim acceptance from mocks or a successful build alone. Update AGENTS.md
with actual verification and any unfinished work in the same implementation change.

Follow the [plan lifecycle rule](AGENTS.md#plan-document-lifecycle): consolidate
lasting behavior into maintained docs and delete a plan only after its entire
required scope and acceptance checks are complete. The collection plan remains
active while its seven-day observation is unfinished. Accounts, hosting, mobile
delivery, event groups/source tabs, push acquisition, and news APIs are later
roadmap work; do not introduce them speculatively.
