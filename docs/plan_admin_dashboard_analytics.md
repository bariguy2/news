# Admin dashboard and product analytics plan

Status: deferred planning; implementation has not started.
Created: 2026-11-06.
Revisit after the current backend debugging changes have been pushed. This plan
does not authorize implementation, deployment, live database changes or tracking
users now. A push does not by itself establish debugging-feature acceptance;
inspect the relevant CI results when resuming.

## Goal

Give the operator a clear view of service health and, once accounts exist, how
people use the service. Use the evidence to improve reliability, speed, coverage,
onboarding and summary quality. Both the operator and authorized AI agents can
use the underlying diagnostic reports; the dashboard makes them easier to read.
Automatic AI monitoring or remediation is not part of this plan.

The [product roadmap](plan_mvp.md) remains authoritative for accounts, hosting and
mobile delivery. Preserve its strict interest filtering and shared-summary
contracts. [Architecture](architecture.md) describes current implementation;
[backend debugging operations](../README.md#backend-logging-and-debugging)
describe the new logs and read-only reports. Their acceptance status remains in
[AGENTS](../AGENTS.md#current-status).

## Current baseline and gaps

- The app is local and single-user. Preferences and read state are shared;
  individual accounts and user-owned activity do not exist yet.
- Feed fetch history, article summary status, summary versions and AI attempt
  accounting already exist in the private PostgreSQL `news` schema, with SQLite
  compatibility. Reuse these records where appropriate.
- Structured logs are local rotating files. They are not automatically copied to
  Supabase. Summary progress is process-local, and request timestamps sufficient
  for durable queue-wait measurement are not currently stored.
- Logs explain backend operations. Product analytics needs separately defined
  events for user actions and exposure to content. Database connections, login
  counts and open tabs are not reliable measures of people actively reading.
- The successful single-article debugging smoke check does not validate this
  dashboard, user analytics, or production availability.

## Proposed views and their value

| View | What it shows | Decision it supports |
| --- | --- | --- |
| Service health | Backend/worker heartbeat age, selected source health, last successful collection | Investigate stale collection or unavailable workers |
| Summary activity | Requested, waiting, processing, saved and failed work | Locate bottlenecks and failure patterns |
| Speed and AI usage | Queue/generation/save durations, success rates, retries and estimated usage costs | Improve speed and manage resource use |
| Feed usefulness | Empty-feed frequency, filter changes, headlines shown and summary requests | Improve coverage, filtering explanations and onboarding |
| User activity | Connected sessions, recently active users and return visits | Understand adoption and continuing value |
| User difficulties | Failed requests and long waits associated with the affected user | Support users and prioritize reliability fixes |
| Summary feedback | Saves, source opens and explicit helpful/not-helpful feedback | Investigate usefulness and improve summary quality |

## Phase 1 — Service dashboard

Build a private operator page in the existing React app, backed by a dedicated
FastAPI admin API. Start with service health, summary activity, speed, usage and
recent failures. This phase can be useful before multi-user accounts exist.

1. Define an operator access boundary before exposing the API. A hidden route or
   CORS setting is not authorization. For local-only delivery, design explicit
   operator access; any remotely accessible version requires authenticated admin
   authorization on the server. Do not expose existing diagnostics publicly.
2. Reuse existing feed, summary and AI records through bounded backend queries.
   Add only the metadata needed for missing worker heartbeats, durable stage
   status and timing. Do not upload every log line to the database.
3. Show compact status cards, a summary-speed chart, source-health table and
   recent failures. Include the observation time and reporting window.
4. Initially refresh every 10–15 seconds while the page is visible. Pause polling
   in hidden tabs, bound report size and cache expensive aggregates briefly.
5. Define heartbeat expiry and show stale/unknown status when reports stop.
   A successful API request does not establish that the collector or summary
   worker is healthy. Missing measurements must not appear as zero.
6. Keep events correlated by article, operation, feed run and AI attempt IDs.
   Log saving as successful only after commit. Exclude credentials, source text,
   prompts, raw model output and unrestricted log dumps from the admin API.

Acceptance:

- The page agrees with controlled database fixtures and existing diagnostic
  reports for selected/disabled sources, pending work, failures and successful work.
- Stopped workers, failed database access and stale reports produce visible
  stale/unknown/error states rather than a misleading healthy indicator.
- Summary timing labels distinguish queue wait, generation and save time, and
  identify unavailable values. AI cost labels describe estimates, not invoices.
- Operator authorization rejects unauthenticated and non-admin access. Query
  limits, hidden-tab polling, keyboard access and reduced motion are verified.
- Telemetry/reporting failures do not prevent collection or summary publication.

## Phase 2 — Accounts and trustworthy activity tracking

Coordinate with the roadmap's account phase. Do not bolt per-user analytics onto
the current shared preferences/read-state model or treat an anonymous browser ID
as a verified person.

1. Evaluate Supabase Auth for account identity and sessions. FastAPI verifies
   identity and derives ownership from the authenticated session, not a supplied
   user ID. Account-owned preferences/read state and access isolation remain
   prerequisites for multi-user delivery.
2. Define user/session activity records with minimal metadata, server timestamps,
   and a deduplication identity. Choose exact tables and migrations during design.
3. Distinguish **connected**, **recently active** and **processing a request**.
   A proposed active-user window is five minutes after a meaningful action;
   finalize that definition before building charts. Polling and background
   heartbeats alone must not count as meaningful activity.
4. Deduplicate users across tabs/devices while retaining session counts separately.
   Do not infer reading completion from `read_at`, a visible tab or time alone.
5. Link user requests to shared summaries and AI attempts without double-counting
   generation. A cached-summary open is different from a new model call. Agree
   cost attribution when several users request the same article.
6. Consider Supabase Realtime Presence only if connection visibility adds value.
   Treat it as temporary connection state, not durable activity history or proof
   of attention. Use authorized private channels; ordinary users must not receive
   other users' activity. Polling remains sufficient for the initial dashboard.

Acceptance:

- Two users cannot read or overwrite each other's personal state; only authorized
  admins can view aggregate or permitted individual activity.
- Forged user IDs, duplicate event delivery, multiple tabs, disconnects and session
  expiry do not produce misleading ownership or activity counts.
- Returned users, connected sessions and active users have documented definitions
  and reproducible counts. Shared-summary reuse does not inflate AI-call totals.

## Phase 3 — Product analytics and improvement loop

Start with a small event set and explicit questions. Define each event's trigger,
allowed fields, denominator and deduplication behavior before instrumentation.
Keep user events separate from operational logs.

| Measurement | Question to answer | Interpretation limit |
| --- | --- | --- |
| Onboarding started/completed | Where do people abandon setup? | Report the funnel and time window, not just completion totals |
| Empty feed and filter changes | Do saved interests produce useful coverage? | Separate no matches from loading or source failures |
| Headlines shown → summaries requested | Which visible stories attract interest? | Define visible impressions; fetched articles are not necessarily seen |
| Summary wait time and leaving the view | Do delays discourage continued use? | Background work may finish after a user leaves |
| Summary failures and retries | Which problems affect users most? | Distinguish user retries from automatic provider retries |
| Saves and original-source opens | Which stories prompt revisiting or exploration? | A source open does not imply dissatisfaction or reading completion |
| Helpful/not-helpful feedback | Are summaries useful and clear? | Link feedback to summary version and consider response bias |
| Return visits | Does the service provide continuing value? | Agree cohort/time-window definitions; small samples remain uncertain |

Use aggregate trends to identify a problem, inspect relevant diagnostics or
explicit feedback, propose a change, and compare outcomes over a defined window.
Do not infer causation from a correlation or optimize clicks at the expense of
relevance and source quality. Behavioral signals must not silently broaden saved
interests or replace the agreed strict inclusion rules. Automated personalization
and an experimentation platform are outside the initial scope.

Acceptance:

- Controlled user journeys produce the expected events and funnel counts without
  duplication from polling, rerenders, retries or browser navigation.
- Events and reports distinguish exposure, requests, cached opens, AI generation,
  source opens and explicit feedback. Missing data is labeled.
- At least one representative report answers a documented product question;
  conclusions identify sample size, reporting window and measurement limitations.
- Analytics collection remains bounded and nonblocking, with acceptable overhead
  measured in an isolated environment before wider rollout.

## Supabase, privacy and data lifecycle

- Keep FastAPI between the admin page and private operational tables. Database
  passwords and privileged Supabase keys stay server-side. Backend authorization
  is required even when the database role can access all records.
- Use repository-managed `schema.sql`, `schema_postgres.sql` and idempotent startup
  migrations; preserve SQLite compatibility. Do not switch to live-first schema
  changes. Load the current Supabase/PostgreSQL guidance before implementation.
- If any table is intentionally exposed to browser clients, use explicit grants
  and tested row-level security. Realtime permissions require their own design;
  table access alone does not define channel access.
- Collect the minimum metadata needed, explain tracking to users, decide consent
  or opt-out behavior before rollout, and provide appropriate deletion controls.
  Avoid raw search text, full URLs, article content and sensitive profile details
  in analytics by default. Do not repurpose diagnostic logs as detailed user trails.
- Default to aggregate reporting. Restrict individual history to a justified
  support/analysis need and authorized administrators.
- Decide explicit retention periods for detailed events, session activity and
  aggregates, along with deletion behavior for account removal. Retention and
  access decisions are prerequisites, not defaults to leave indefinitely open.
- Supabase storage does not make the locally running backend continuously
  available. Remote operation and dependable monitoring require the separate
  hosting phase; a dashboard cannot report live local workers while the machine
  is asleep.

## Decisions to make when resuming

- Confirm the debugging change's committed revision and inspected CI outcomes.
- Choose the first dashboard's local-only versus hosted access scope and operator
  authentication approach.
- Select the initial cards/charts and agree stale thresholds, reporting windows
  and performance targets.
- Decide when to introduce accounts and whether Realtime Presence is justified.
- Agree event definitions, activity windows, retention, privacy controls and
  attribution of shared-summary usage.
- Identify any required new persistent metadata and design migrations, failure
  handling and SQLite/PostgreSQL parity before changing storage.

Current documentation references, to recheck before implementation:
[Supabase Auth](https://supabase.com/docs/guides/auth),
[Presence](https://supabase.com/docs/guides/realtime/presence), and
[Realtime authorization](https://supabase.com/docs/guides/realtime/authorization).

## Verification and completion

Follow the [repository verification policy](../AGENTS.md#verification-workflow):
application tests and builds run in GitHub CI unless local execution is explicitly
authorized again. Write meaningful regression coverage for authorization,
ownership, deduplication, stale/offline states, failure/restart behavior, reporting
correctness and database parity. Static checks alone do not close acceptance.
Live checks require a scoped environment and isolated data; record the actual
tested revision, job outcomes and process cleanup.

**Remove this plan Markdown file once its agreed scope is accomplished and the
required acceptance checks pass.** Before removal:

1. Move lasting behavior and ownership into `architecture.md`, and configuration,
   commands, metric definitions and operating limits into maintained documentation.
2. Record completion and actual verification evidence in AGENTS Current status.
3. Update the roadmap and every link or instruction referencing this plan.
4. Check documentation links and diffs, preserve useful uncommitted content, then
   delete this file. Git retains committed history; do not create an archive copy.

Keep the plan while accepted work or required verification remains unfinished.
If scope is explicitly reduced later, update the scope and acceptance criteria
before considering it complete.
