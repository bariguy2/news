# Local admin dashboard and activity implementation

Status: implementation committed as `803e15d`; Chrome CI corrections in the
working tree; acceptance pending.
Original proposal: 2026-11-06. Scope agreed and implementation started: 2026-11-08.

## Agreed outcome

Provide a local operator dashboard to quickly identify service problems and view
aggregate browser activity. Reuse React, FastAPI and the configured SQLite or
PostgreSQL database without introducing a paid monitoring service. Detailed
behavioral analytics, accounts and personalized ranking are separate future tasks.
The original proposal's account/analytics phases are not acceptance requirements
for this reduced scope. [The product roadmap](plan_mvp.md) retains account/hosting
work; future analytics needs its own scoped proposal.

The user approved anonymous sessions initially, aggregate reporting, foreground
summary-viewing time, and bounded recovery controls. The dashboard remains local;
it is not an external monitor for a sleeping or stopped computer. Private
operator authentication is separate from reader accounts.

## Implementation increments

1. **Private access and health:** independent `/admin` route, operator password and
   expiring cookie sessions, server-side authorization/CSRF/local-origin checks,
   bounded health reports, worker/request observations, source status, timing,
   AI usage estimates, daily charts and explicit missing/stale/error states.
2. **Recovery:** reviewed source refresh and enable/disable controls, plus explicit
   batches of at most 20 failed-summary retries. Preserve cooldowns, budgets,
   completed-summary reuse and source/article retention. Record action IDs/results
   transactionally so retries do not repeat the same action.
3. **Activity:** anonymous sessions, meaningful actions, accepted summary requests,
   repeated completed-summary/source opens, and approximate foreground viewing
   time. Deduplicate delivery and overlapping tabs; exclude polling, hidden time,
   sleep gaps and generation waits. Include browser opt-out and bounded retention.

Implementation uses repository-managed schemas and startup migrations. Two private
article fields record request ID/time in the same transaction as the transition
to pending, including reader, operator, automatic and CLI queue paths. Supplemental
stage snapshots cannot replace article state or drive regeneration. Existing
legacy pending rows keep unknown request times.

Eight private reporting/activity tables hold worker snapshots, request snapshots,
operational measurements, daily totals, actions, sessions, views and event
identities. PostgreSQL RLS is enabled; browser clients use FastAPI. Optional
measurement failure cannot undo publication. Daily totals are updated in the same
transaction as their deduplicated measurement and survive article retention.

## Definitions and deliberate limits

[README](../README.md#local-operator-dashboard) owns setup, thresholds, precise
metric definitions, operations and retention. [Architecture](architecture.md#local-operator-dashboard-and-activity)
owns code/storage boundaries.

- Refresh every 15 seconds while visible; report cache five seconds. Windows are
  today/seven/thirty UTC calendar days, including a partial current day, rather
  than rolling 24-hour windows. Failure samples retain their explicit 24-hour label.
- Reporting-write recovery is tracked per reporting path after commit, outside the
  aggregate cache. Refreshing cannot clear a failure; confirmed recovery preserves
  the earlier measurement gap as process-local history.
- Worker status uses real checkpoints plus task/scheduler state; missing or prior
  instance evidence is unknown. Checkpoints are not independent uptime monitoring.
- Anonymous sessions expire after 30 minutes without a meaningful action. Recently
  active means an action in five minutes. Daily unique sessions are not unique
  people and must not be summed into a monthly distinct-user count.
- Viewing time is foreground exposure, not reading completion. Ten-second updates,
  capped deltas and server-side session serialization limit inflation. A view
  crossing midnight has separate daily measured segments. Delivery loss and an
  unattended foreground screen remain limitations.
- Seven-day detailed observations/actions and thirty-day anonymous aggregates;
  existing summary-version and AI-budget retention remains unchanged. No raw URLs,
  article text, IP addresses, credentials, names or emails in activity records.
- No accounts, remote hosting, alerts, feedback, impression funnels, behavioral
  analysis, automatic repair, training-data collection or ranking changes.
  Future account integration must not silently reidentify anonymous history.

## Required acceptance

Scope adjustment approved 2026-11-08: separate live worker stop/restart checks,
representative overhead measurements and live confirmation of reporting recovery
are no longer prerequisites for closing this dashboard plan. These checks were
not completed. Automated failure/recovery regression coverage remains required;
CI does not establish live provider/database availability or deployed permissions.

| Check | Closure condition | Current evidence |
| --- | --- | --- |
| Backend contracts | SQLite and full disposable PostgreSQL schema tests pass for authorization, CSRF, migrations/RLS setup, deduplication, source controls, queue identity/recovery, retention and report correctness; reporting recovery covers commit failures and overlapping writes. | Regression tests added; CI not run/inspected for this working tree. |
| Browser behavior | Frontend and Chrome jobs verify independent admin access, reviewed actions, missing/stale states, hidden polling, viewing-time lifecycle and opt-out; production build passes. | User-provided push/PR Chrome logs each show three failures (overflow, target size, shared preferences) and eleven passes. Corrections and expanded regression coverage added; rerun pending. Local application tests/builds not run by policy. |
| CI evidence | Record the actual tested revision, run URL and all four job results. Separate disposable CI databases and controlled provider responses from live availability and permissions. | Corrections based on `803e15d`; pasted run URLs/SHAs unknown. Other job outcomes uninspected; corrected-revision results pending. |

Follow [repository verification policy](../AGENTS.md#verification-workflow):
application suites/builds belong to GitHub CI unless local execution is explicitly
requested. Implementation and static checks are not acceptance. Keep this plan
until the agreed scope and required checks pass; then retain lasting contracts in
README/architecture, record actual verification in AGENTS, update references and
delete this plan under the repository lifecycle rules. Do not create an archive.
