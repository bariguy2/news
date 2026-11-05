# CLAUDE.md

Use plain, concise English. Explain user-visible behavior and the relevant
pipeline boundary; show code only when the user asks for it.

Read [AGENTS.md](AGENTS.md) for current rules, invariants, skill routing, and
verification policy. Read the complete [roadmap](docs/plan_mvp.md) before
implementing changes. [Architecture](docs/architecture.md) maps current code and
tests; [README](README.md) owns setup and operating commands.

Use the relevant repository skill linked from AGENTS. If this host does not
discover `.agents/skills/`, open its `SKILL.md` directly. These are shared task
instructions; no separate copy or agent-specific implementation is needed.

Detailed interests strictly filter candidates before ranking/limits; publisher
diversity ranks only eligible matches. Follow AGENTS for the remaining contracts.
Application test suites and production builds run in GitHub CI unless the user
explicitly requests local execution again. Historical local test commands and
results do not override that rule.

Update AGENTS Current status with implementation and verification changes.
Follow its process ownership and plan lifecycle rules. Historical session records
are available in [development history](docs/development-history.md) only when
needed; do not load them as current operating instructions.
