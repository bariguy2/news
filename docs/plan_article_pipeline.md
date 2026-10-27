# Article collection revamp — implementation plan

Date: 2026-10-26

Status: implementation authorized on 2026-10-26. Releases A/B code is implemented
and has passed short-run checks; the required seven-day observation and reviewed
geographic coverage assessment remain unfinished. No deployment or paid service
is included. The design below records the original staged implementation baseline.

### Implementation progress

| Step | Current evidence | Status |
|---|---|---|
| 0. Baseline | Original backend suite passed; all eight prior feeds and extraction samples checked | Verified |
| 1. Durable state | SQLite migrations and PostgreSQL temporary-table migrations, rollback, reset, retention | Verified |
| 2. Fetch boundary | Controlled real HTTP tests plus 18 live feeds and extraction samples | Verified |
| 3. Independent collection | Fast-source publication with stalled source and occupied AI worker; cancellation/restart and shutdown checks | Verified |
| 4. Identity and delivery | Conservative URL/provenance tests, API privacy/filtering, all four Chrome E2E flows | Verified |
| 5. Broader coverage | 18 feeds, 12 publisher keys; three publishers per category in short observation | Long-run/geographic review pending |
| 6. Preferences | Topic/team/recency/diversity checks, 10,000-candidate ranking check, web briefing sort | Implemented and tested |
| 7. Release evaluation | Three source sweeps in isolated SQLite, 337 unique articles, no AI calls | Seven-day observation pending |

Actual verification commands and process cleanup are recorded in AGENTS.md.
Run diagnostics are under ignored `.run/`; no real application reset or live AI
call was used. Source availability is unknown in these snapshots; measured
fetch-to-commit times do not establish the five-minute source-to-feed target.

Implementation details refined during verification: actual commit acknowledgement
is recorded in a nullable follow-up diagnostic write, so telemetry failure cannot
undo publication; legacy canonical collisions retain rows while the oldest
representative owns the key; bounded article downloads also validate redirects.
The legacy collection switch remains available while long-run acceptance is open.

Parent roadmap: [Product vision and MVP plan](plan_mvp.md). Repository rules and
completion history: [AGENTS.md](../AGENTS.md). Operating instructions:
[README](../README.md).

## 1. Recommendation

Build a continuously scheduled, RSS-first collector that is independent of AI
work. Fetch a bounded number of sources concurrently, commit each source's
headlines promptly, and persist when each source should be checked again.
Broaden the source catalog based on measured coverage. Then improve article
identity and preference ranking without tying collection to individual readers.

Use the existing FastAPI, HTTPX, feedparser, APScheduler, SQLite/PostgreSQL, and
React stack. Concurrency here means overlapping network requests; it does not
require multiple application processes, microservices, Redis, or Celery.

The first release is **reliable, broader collection**. Preference ranking is a
separate second release in this plan. WebSub, news APIs, event grouping, accounts,
and hosting have explicit follow-up gates; they are not prerequisites for proving
the collector works locally.

## 2. What is actually wrong today

| Current behavior | Consequence | Planned response |
|---|---|---|
| Eight sources, with some categories supplied by one publisher | Limited geographic and subject coverage | Reviewed catalog and coverage measurements |
| Fixed 30-minute refresh | Cannot meet the five-minute freshness target | Persisted per-source schedules |
| `feedparser.parse(url)` fetches feeds sequentially | A slow source delays later sources; application-level network bounds are absent | HTTPX transport with bounded concurrent requests |
| All feeds commit together | Fast sources wait for slow sources before becoming visible | One short transaction per completed source |
| Collection and summaries share one pipeline gate | Either workload can delay the other | Separate collection and summary coordination |
| Only exact URL identity | Tracking links and overlapping feeds can repeat articles | Conservative URL identity and provenance |
| Detailed interests are stored but unused | Onboarding promises more relevance than the feed delivers | Explicit, testable ranking after collection is stable |
| Completed summaries rank first; UI requests only 50 articles | Fresh unsummarized stories can be hidden despite successful collection | Explicit recent ordering, then measured briefing ranking |
| Failures are logged but source schedules/health are not durable | Difficult recovery and freshness diagnosis | Stored schedules, validators, outcomes, and bounded history |

Existing strengths to retain: durable summary requests, on-demand generation,
strict FACTS/IMPACT parsing, immutable summary versions, usage accounting,
per-article publication, extraction fallback, a client-neutral REST API, and
stable card positions during a feed visit.

The product plan contains older baseline descriptions of list ordering and
source-link read status. Current code and the newer AGENTS.md entries establish
completed-first ordering and summary-only read marks; do not copy those older
descriptions into new behavior.

## 3. Scope and boundaries

### Release A: collection foundation

- Concurrent, conditional RSS/Atom retrieval with bounded resource use.
- Independent collection, summary dispatch, and retention jobs.
- Durable source schedules and health; incremental publication and recovery.
- Expanded, verified free-source catalog across the existing five categories.
- Conservative duplicate handling and preservation of discovery provenance.
- Recent-headline ordering that can expose newly collected stories.
- Freshness, useful coverage, and failure-isolation measurements.

### Release B: useful preferences

- Category membership remains a strict feed inclusion boundary.
- Existing detailed interests influence order, not whether every article exists.
- Deterministic relevance scoring and publisher diversification.
- Ranking applies to the current single-user preferences; no account schema yet.

### Deferred work with defined entry criteria

Event grouping/source tabs belong to roadmap phase 2. Accounts, public hosting,
and mobile delivery remain their own roadmap phases. WebSub and news APIs are
optional acquisition extensions, selected only after measuring RSS gaps.

Do not introduce automatic summaries for all new headlines, LLM-based article
classification, full-site crawling, a search cluster, or a distributed queue.
Do not change summary format, AI budgets, or summary reuse as part of collection.

## 4. Target architecture

```text
Reviewed source catalog + persisted per-source schedule
                         |
                 Due-source dispatcher
                         |
          Bounded concurrent HTTPX requests
                         |
             feedparser parses response bytes
                         |
          Validation + conservative article identity
                         |
       Short per-source transaction: articles + source state
                         |
              REST list -> React feed polling
                         |
                 Reader requests summary
                         |
       Independent summary coordinator -> extraction -> AI
                         |
                Saved summary + version

Retention runs separately, with protection for pending/active work.
Source health and timing observations span collection and publication.
```

**Execution model:** one application process remains supported. Own an async
collector task and a pooled `httpx.AsyncClient` through FastAPI lifespan. Keep
blocking parsing and synchronous database operations off the API event loop,
using small, bounded executor queues. Retain separate summary workers and their
independent AI concurrency limit. APScheduler may wake jobs, but must not run
collection behind a long summary job or the existing shared pipeline lock.

**Database ownership:** never share a connection across threads. Fetch and parse
before opening the write transaction. Each result write opens, commits, and
closes its own connection. Summary dispatch must also close its read transaction
before waiting for extraction/AI; PostgreSQL reads can start transactions too.
Use bounded lock-contention retries for short writes, without replaying AI calls.

An in-memory in-flight set prevents duplicate source dispatch in this one process.
Persisted due times provide crash recovery; they are not distributed leases.
Multiple collector instances require database claims/leases and fencing in the
hosting phase, before enabling more than one owner.

## 5. Source catalog and collection scope

Move source definitions out of `STARTER_FEEDS` into a version-controlled catalog,
for example `backend/app/ingest/sources.json`. Retain existing feed IDs and URLs
during migration. Give each catalog entry a stable key, publisher key, name, URL,
category, language, geographic coverage, desired interval, enabled default, and
review notes/date. Geography describes coverage, not merely publisher location.

Catalog synchronization must be idempotent. Preserve operator-disabled sources;
do not re-enable them on every startup. Retire sources by disabling them, not by
deleting historical references. URL changes need an explicit migration mapping
or operator review rather than silently creating a second identity.

Add sources in batches of roughly 5–10. A working URL alone is insufficient:
check English content, category fit, geographic breadth, recent unique output,
attribution, publisher access guidance, and representative article extraction.
Distinguish independent publishers from multiple feeds belonging to one publisher.
Record paywall/excerpt-only limitations; accessible RSS does not imply accessible
full text or unrestricted redistribution.

Start with an evaluation target of three useful publishers per category and
World coverage across North America, Latin America, Europe, Africa, Asia,
the Middle East, and Oceania. These are proposed review targets, not claims of
available coverage or a reason to admit low-quality sources. Record unmet cells.
Science needs breadth beyond space; Sports needs coverage beyond one US feed.

**Local collection policy:** retain selected-category collection initially,
including no collection before onboarding or after reset. Collect each selected
feed once into shared storage; never fetch separately for each detailed interest.
Changing categories makes newly selected sources due without deleting unrelated
stored stories. Discard in-flight results for feeds deselected before commit;
leave them eligible for fetching if selected again.

**Hosted direction:** once accounts and hosting exist, collect the supported
catalog independently of any one user's selection. Reader preferences then only
control retrieval/ranking. Do not silently adopt all-category collection now and
break the current reset/onboarding behavior.

## 6. Fetching, scheduling, and backpressure

Proposed initial settings below are engineering starting points to validate,
not measured production capacity or service guarantees.

| Setting | Starting value | Purpose |
|---|---|---|
| Due-source tick | 10 seconds | Prompt scheduling without busy polling |
| Normal healthy feed interval | 120 seconds, plus 0–15 seconds jitter | Leave room within the five-minute target |
| Global HTTP concurrency | 8 | Bound sockets, bandwidth, and queued parsing |
| Per-origin concurrency | 2 | Avoid hammering one publisher with several feeds |
| Connect/read/write/pool timeouts | 5/10/5/5 seconds | Bound individual network waits |
| Overall network request deadline | 20 seconds | Stop slow streams that keep producing tiny chunks |
| Decoded body limit | 5 MiB | Bound decompression, memory, and parsing input |
| Redirect limit | 5 | Bound redirect chains and revalidate destinations |
| Transient failure backoff | 2, 4, 8, 16, then 30 minutes, with jitter | Isolate persistent failures without busy retries |

HTTPX distinguishes connect/read/write/pool timeouts; a read timeout measures
waiting for data, not total download duration. Enforce a separate overall
deadline and streaming byte limit. See [HTTPX timeouts](https://www.python-httpx.org/advanced/timeouts/)
and [connection limits](https://www.python-httpx.org/advanced/resource-limits/).

Bound the dispatcher queue as well as active requests. Select the oldest overdue
eligible feeds fairly, then replenish slots as results finish. Do not await a
whole batch before committing or dispatching more work. Publisher cooldowns
must not consume slots or block other origins.

Scheduling rules:

1. A valid 200 response or 304 schedules the next normal check and clears the
   consecutive-failure count. A valid empty feed is healthy but may have poor
   coverage; an HTML error page with status 200 is not a healthy feed.
2. Retry transient network/5xx failures on a later persisted schedule. Honor
   valid `Retry-After` on throttling/unavailability, including across restarts;
   manual refresh must not bypass it. Apply shared origin cooldowns where needed.
3. Repeated 401/403/404/410 responses become operator-visible degraded states
   with infrequent probes, not an immediate permanent deletion.
4. Unchanged feeds still need timely checks. Conditional requests reduce bytes,
   not request count. Any slower interval must explicitly exclude that source
   from the five-minute service tier and appear in reporting.
5. Coalesce manual refresh storms. Mark eligible selected feeds due and wake
   collection once; respect in-flight work, cooldowns, and a minimum request gap.
6. Shutdown stops new dispatch, cancels network tasks, and closes resources.
   Incomplete source work remains due on restart. No unbounded executor backlog.

Parse bytes with `feedparser` instead of letting it perform network requests.
Validate entries independently so one malformed item does not reject a usable
feed. Bound entries and field sizes; if a configured limit truncates a feed,
report it as partial coverage rather than silently claiming complete ingestion.
Thread cancellation does not kill a stuck parser: bound input, test hostile
fixtures, and record this residual risk. Add a killable parser subprocess only
if profiling or fault testing shows it is necessary.

Accept only HTTP(S) article/feed URLs. Review configured destinations, validate
redirects, and block loopback/private/link-local destinations in production
fetching. Test servers use an explicit test-only override. Public arbitrary-feed
submission is outside this design; do not accidentally introduce it.

### Conditional request correctness

Store `ETag` and `Last-Modified` per source and send the corresponding conditional
headers. Handle 304 without parsing a nonexistent body. Commit new validators
only with successful ingestion; otherwise a crash could make the next request
skip articles that were never stored. Scope validators to the effective feed
resource and clear them when its URL changes. These semantics follow
[HTTP conditional requests](https://www.rfc-editor.org/rfc/rfc9110.html#section-13).

Resetting articles must clear validators and make feeds due for the next category
selection. Otherwise an unchanged remote feed could keep returning 304 while
the local article table is empty. Retention alone need not clear validators:
unchanged content that has aged out should stay aged out.

## 7. Storage changes and recovery

Make additive, idempotent migrations in both database implementations. Keep
PostgreSQL tables private with the existing RLS pattern. Backfill legacy rows
without inventing precise discovery timestamps or changing existing IDs.

| Data | Proposed representation |
|---|---|
| Catalog metadata | Add stable catalog/publisher keys, language, region metadata, and configured interval to `feeds` |
| Durable retrieval state | `feed_fetch_state`, one row per feed: validators, effective URL, next due time, last attempt/success, failure count, error code, HTTP status, cooldown |
| Recent measurements | `feed_fetch_runs`: start/end times, outcome, bytes, parsed/accepted/inserted/duplicate/rejected counts, commit time; retain 7 days initially |
| Conservative URL identity | Nullable unique `articles.canonical_url`; retain original `articles.url` for attribution/navigation |
| Discovery provenance | `article_discoveries`: article ID, feed ID, observed URL, category at discovery, first/last seen; unique article/feed/URL combination |
| Timestamp quality | Nullable `articles.discovered_at` for new ingestion; preserve existing `fetched_at` and published time semantics |

Index due-source selection, canonical identity, category membership, and run time.
Give discovery rows cascading article foreign keys so retention/reset cannot be
blocked by orphaned provenance. Fetch state and run rows reference feeds; source
retirement disables feeds instead of deleting them. Test these constraints on
both databases, including the legacy migration path.
Avoid per-entry network logs or indefinitely retained response bodies. Persist
only sanitized error codes/messages; never credentials or raw article text in
health reports. Roll up measurements before deleting old runs if longer trends
are needed; do not add a metrics platform in the first release.

A source transaction includes its article inserts/discoveries, validators,
outcome, and next due time. On database failure, roll back and retry the bounded
transaction or leave the source due with an in-memory delay. Do not advance the
validator or schedule as though publication succeeded.

Partial parsing or truncation may publish usable entries but must remain a
degraded result. Do not adopt new validators that would prevent retrying omitted
content; retry on a bounded schedule and surface the reason for operator review.

Delivery is **at least once**, with idempotent writes. A crash before commit causes
a refetch; a crash after commit leaves the new due time intact. Exactly-once
network delivery is neither required nor claimed. Process-local in-flight state
does not survive restart and does not need to.

### Article identity and corrections

Normalize scheme/host case, default ports, and fragments; remove only explicitly
allowlisted tracking parameters. Preserve unknown query parameters, path case,
trailing-slash distinctions, and HTTP versus HTTPS unless a verified
publisher-specific rule proves equivalence. Do not download every article just
to discover an HTML canonical link. Never merge based only on a similar title.

Preserve discovery records when the same article appears in multiple feeds.
Category filtering must consider this membership rather than letting the first
feed permanently determine its only category. Keep the existing public `category`
as the primary display value for compatibility; document the broader filtering
semantics and prevent duplicate rows with an existence filter.

Before creating the unique canonical index, audit backfill collisions. Leave
ambiguous legacy collisions unresolved/null and report them; never delete read
state, summaries, or versions to force a migration through. Establish a
deterministic existing representative for new matches without rewriting history.

Initially retain insert-only article content for existing identities, updating
only discovery/health metadata. Record changed-content counts for review.
Publisher corrections and automatic summary invalidation need a separate policy:
do not silently replace source input under an already published summary.

## 8. Decoupling summaries and retention safely

`POST /api/articles/{id}/summarize` keeps its current response and durable pending
transition. Wake an independent summary coordinator after commit. It drains
pending work without fetching feeds or waiting for collection. A periodic recovery
tick also finds pending work if a wakeup was missed; startup resumes it even when
current categories are empty. Retain provider limits, style snapshots, and
per-article version publication.

Keep `AUTO_SUMMARY_LIMIT=0`. For nonzero compatibility, define one collection
sweep as a snapshot of due feeds: publish each result immediately, then queue up
to the configured number of newest newly inserted eligible articles after that
bounded sweep finishes. Never apply the limit separately to each source, which
would multiply AI usage. A crash may leave that sweep's untouched articles
unrequested, matching the existing safe bias; never regenerate an old backlog.

Retain the 48-hour article window for this release, with an explicit exception:
pending/active summary work survives until terminal publication or failure, then
becomes eligible on a subsequent purge. This is a deliberate retention change
needed to avoid deleting work while the independent summary worker uses it.
Surface abnormally old pending rows; do not quietly delete them to hide a stuck
worker. Longer article/group retention remains a roadmap decision.

Make the pending transition and purge mutually safe through short database
transactions and conditional writes. Test both possible orderings of a request
and deletion. Prevent saving a version for a deleted article. Preserve retained
summary history and usage, including the existing `ON DELETE SET NULL` behavior.

Feed reset still stops services first. Extend its transaction to clear article
discoveries and fetch validators/due state as appropriate, retain usage/version
history, and leave collection stopped until onboarding selects categories.
Verify SQLite article-ID reuse cannot attach stale in-memory progress to a new
article; process restart clears that state before refill.

## 9. API visibility and preference ranking

### Release A: show fresh arrivals

Add an opt-in `sort=recent` list parameter. Keep the existing default ordering
for older API clients. Update the web feed to request recent order explicitly
on new visits/searches; preserve stable in-visit ordering, appended arrivals,
summary availability, read marks, and scroll restoration.

Recent order uses publication time, undated stories last, and ID as a stable
tiebreaker. Validate implausible future timestamps at ingestion and retain the
original value in diagnostic metadata if needed; they must not pin the feed.
This intentionally changes the web's completed-first initial ordering. Explain
and verify that change when implementing it; merely increasing `limit` would
only postpone the underlying problem.

Keep the existing 5/15-second UI polling initially. Do not add WebSockets just
to save a few seconds. Distinguish collection commit, API eligibility, inclusion
in the limited result set, and actual browser display: they are different events.
A story outside the first 50 cannot be claimed visible merely because it is stored.

### Release B: rank using existing preferences

Add opt-in `sort=briefing` and switch the web only after comparison checks pass.
Apply category and literal search constraints first, rank eligible candidates,
then apply the requested limit. Never rank only the current top 50.

Start with deterministic title/excerpt matching using curated topic aliases and
full team names. No AI calls or embeddings. Normalize text and use phrase/token
boundaries; generic substrings and ambiguous abbreviations must not boost
unrelated stories. Custom interests without known aliases use the user's exact
phrase and may have lower recall; document that limitation.

Proposed first ranking rule:

1. Group dated articles into recency bands: 0–2, 2–6, 6–24, and 24–48 hours;
   undated items follow. Newer bands always precede older ones.
2. Within a band, boost a full team match above a topic match above no match.
   Use publication time and ID as deterministic ties; summary completion is
   not a ranking boost.
3. Apply a soft publisher limit of two entries per ten output positions, deferring
   excess items when alternatives exist. Relax it to fill the page when needed.
   Publisher identity, not feed URL, determines diversity.

These are proposed tunable rules, not a claim of optimal relevance. Evaluate
the same frozen article set for several preference profiles before rollout.
Ensure relevant unmatched category stories remain reachable. Measure query cost
over the full 48-hour pool before choosing bounded candidate sampling; sampling
must not silently exclude less frequent interests. Pagination belongs in a
follow-up if the first-page coverage audit demonstrates users need it; avoid
claiming every collected article is currently browsable in the default feed.

The current single-user preference row supplies the ranking profile. Accounts
will later provide an explicit authenticated reader context. Do not add a public
endpoint accepting another user's ID or mix private preferences into shared
article records.

## 10. Measurement and acceptance targets

Five minutes remains the agreed target from **accessible source availability**
to the applicable feed. Publisher article publication time is not proof of when
its RSS feed exposed it. A later feed update is a source delay we cannot repair
by polling faster.

Store and report publication time, first discovery, successful commit, and
observed API/UI arrival separately. For controlled test feeds, the publisher
release time is known. For live feeds, bracket availability between the last
successful observation without the item and the first observation with it when
possible; otherwise mark it unknown. Do not substitute first discovery for
availability and report artificially perfect latency.

Proposed acceptance checks:

| Area | Gate |
|---|---|
| Controlled freshness | Every eligible scheduled item in the deterministic healthy-source scenario appears in recent API results and the active UI within 300 seconds of fixture release |
| Incremental visibility | A fast feed's result commits and is queryable while another feed is stalled |
| AI isolation | The same collection check passes with all summary workers occupied or failing |
| Resource bounds | Active requests, per-origin requests, parser backlog, body size, and DB retries remain within configured bounds |
| Recovery | Crash before/after source commit, restart, and missed wakeup recover without duplicate article identities or lost pending summary requests |
| Coverage | Report unique useful stories, independent publishers, category/region gaps, duplicate rate, and excerpt-only limitations over a 7-day observation window |
| Ranking | Reviewed profile fixtures show intended interests move up; categories/search remain strict and other stories remain eligible |
| Compatibility | Both database backends pass migrations, reset, contention, retention, API privacy, and summary reuse checks |

For live observations report median/p95/max measured delays, sample counts,
unknown availability, outages, cooldowns, and first-page omissions separately.
The five-minute target is not guaranteed for failed, throttled, or late-publishing
sources. Include those failures in the overall report rather than filtering them
out of the headline success rate.

Budget request volume before expanding: 40 feeds checked every two minutes
produce about 28,800 requests/day before retries. Conditional requests reduce
transfer volume but not that count. Measure bytes/day, DB growth, useful unique
articles/request, and provider guidance before increasing the catalog or cadence.

Local sleep/offline time prevents continuous collection. A local soak test proves
behavior only while the machine runs; always-available service requires the
separate hosting phase.

## 11. Implementation sequence and verification

Each step is a reviewable change with its own focused checks and AGENTS.md entry.
Do not bundle the source expansion, scheduler rewrite, ranking, and new vendors
into one untestable change.

| Step | Work and likely files | Exit criteria |
|---|---|---|
| 0. Baseline | Existing RSS/scheduler/API tests; isolated observations of the eight feeds | Record current counts, timings, failure behavior, and fixture baseline without touching real data |
| 1. Durable state | `db.py`, both schemas, `config.py`, catalog loader, reset support | Fresh/legacy initialization twice; state persistence; rollback on partial failure; disabled feeds and existing IDs preserved in SQLite/PostgreSQL |
| 2. Fetch boundary | New `ingest/http.py`; split network parsing/storage responsibilities in `ingest/rss.py` | 200/304, redirect, timeout, slow stream, oversized body, malformed/empty/partial feed, cooldown, and validator reset checks pass |
| 3. Independent collection | New `ingest/collector.py`; `scheduler.py`, `main.py`, trigger routes | Incremental commits; occupied AI workers cannot block collection; no duplicate in-flight source; graceful stop/restart and retained requests verified |
| 4. Identity and delivery | URL normalization/provenance, category membership, articles route, `frontend/src/api.js` and feed tests | Tracking duplicates collapse conservatively; distinct URLs stay distinct; recent ordering exposes arrivals; read/scroll/search/summary behavior preserved |
| 5. Broader coverage | Catalog additions, operator health report, observation tooling | Each added feed checked live; representative extraction inspected; coverage gaps recorded; Release A checks pass |
| 6. Preferences | Small deterministic ranking module, articles route, interest aliases, feed integration | Profile comparisons, category/search boundaries, diversity, response latency, stable feed behavior; Release B checks pass |
| 7. Release evaluation | Isolated mixed-load run and 7-day live collection observation | Publish honest freshness/coverage/resource results; resolve required failures or mark work incomplete |

Steps 1–4 should keep the original eight sources until the concurrency and
recovery behavior is verified. Run live source research when expanding the
catalog; no unverified publisher list is selected by this document.

Use a controllable local HTTP fixture server with real HTTPX requests for timeout,
redirect, throttling, and conditional-cache tests. Unit mocks alone cannot prove
network cancellation or incremental visibility. Use events/barriers for
concurrency assertions instead of fragile sleep-based timings.

Test important cross-boundary scenarios explicitly:

- Several slow feeds, one fast feed, and a full AI worker pool at the same time.
- DB contention between collection, usage reservation, summary publication, and
  retention; rollback/retry without a duplicate paid model call.
- Crash after receiving a new validator but before committing its articles.
- Reset followed by an unchanged remote feed and category reselection.
- Preference changes during fetch, manual refresh storms, and graceful shutdown.
- Same article in two category feeds; canonical collisions in legacy data.
- More than 50 completed summaries plus new headlines; new ordering and ranking
  must still expose the expected fresh items.
- Requesting a summary at the retention boundary; subsequent restart and purge.
- Future/invalid/undated publication timestamps and feeds with only stale entries.

Run focused backend suites during development, then the full backend suite for
the integrated release. Exercise PostgreSQL with isolated test tables/schema;
SQLite passing does not prove PostgreSQL transaction correctness. For changed
frontend behavior run focused component checks and real-API Chrome E2E; visually
inspect feed stability and return position. Keep existing CI jobs and locked
dependencies unless a demonstrated requirement warrants changing them.

Known existing commands are in README. New collector/report commands must be
documented only after implementation and successful verification. Live collection
uses isolated storage; AI work is deterministic in fault/load tests. Track and
terminate every test-owned server/worker and verify its processes and ports are
gone. Do not reset application data or disturb existing development services.

## 12. Rollout and rollback

1. Add schema and transport under an opt-in collection mode, defaulting to the
   existing collector during development. Only one collection mode may own a
   database at a time; never run old/new collectors together for comparison.
2. Compare using separate databases and the same fixture/live observation inputs.
   Keep automatic generation at zero.
3. Enable the new collector with eight sources, verify recovery and visibility,
   then admit reviewed catalog batches. Keep ranking independently switchable.
4. Turn it on by default only after Release A gates pass. Enable briefing ranking
   only after Release B comparison and performance checks pass.
5. Roll back by stopping the process, selecting the prior compatible collector
   mode, and restarting. Retain additive schema and stored data; no destructive
   down-migration. Rollback restores old freshness limitations and must say so.

Back up selected storage before migrations using the existing environment's
appropriate backup mechanism. Test restoration on isolated storage. Prefer a
forward fix for canonical-identity issues; never bulk-merge historical rows as
an emergency rollback. Remove temporary mode switches after the rollout is
verified and no longer needs them.

## 13. Critical tradeoffs and later gates

| Choice | Why now | Limitation or trigger for revisiting |
|---|---|---|
| RSS first | Fits existing stack and publisher-provided metadata | Limited feed depth, delayed updates, and coverage gaps need measurement |
| Bounded async I/O | Efficient concurrent waiting and cancellable network work | Does not fix slow parsing, DB contention, or publisher delays |
| One process with persisted schedules | Small operational footprint and straightforward recovery | Hosting with multiple instances needs leases, fencing, and shared progress |
| Existing databases | Avoid a storage migration solely for concurrency | SQLite serializes writers; measure contention before deciding it is inadequate |
| Deterministic interest matching | Explainable, cheap, and testable | Limited recall and ambiguous names; improve only using reviewed failures |
| Conservative deduplication | Avoid hiding distinct reports or losing attribution | Syndicated content and same-event articles remain separate |
| 48-hour retention with pending-work protection | Preserve local scope while avoiding deletion races | Grouping, durable links, and accounts need a broader retention decision |

**WebSub gate:** first identify useful sources that actually advertise a hub.
After a public callback is available, implement subscription verification,
renewal, authenticated delivery validation, duplicate handling, and polling
recovery. Push improves supported sources, not global coverage. See the
[W3C WebSub specification](https://www.w3.org/TR/websub/). A local-only callback
is not an always-available subscription service.

**News API gate:** demonstrate a specific category/region/freshness gap in the
observation report, then compare candidate services for unique coverage,
publisher attribution, timestamp quality, quota, cost, permitted use, and full
article access. Test an adapter against the same ingestion contract; do not
subscribe or couple core storage to a vendor before that evaluation.

**Event-grouping gate:** collect a representative labeled set of same-event and
different-event articles. Design group membership separately from article
identity and validate false merges before exposing source tabs. Keep each
article's summary/version intact. No combined multi-source summary is implied.

**Hosting/account gate:** choose ownership, authentication, shared collection
scope, deployment recovery, and retention before public rollout. Prove continued
collection with the developer machine off. This plan's one-process local checks
do not complete those roadmap phases.

## 14. Completion and document lifecycle

This plan's required implementation scope is Releases A and B, steps 0–7. The
conditional extensions above are follow-up decision gates, not an obligation to
implement every optional channel before closing this plan. The parent product
roadmap remains active for event grouping, accounts, hosting, and mobile delivery.

Completion requires implemented behavior, passed mandatory checks, and recorded
live observation results with limitations. If PostgreSQL, recovery, coverage,
or another required check is unfinished, leave the relevant step incomplete.

When the full required scope is verified, move lasting configuration, schema/API
contracts, operating instructions, measurement definitions, and unresolved
roadmap items into maintained docs. Record completion and actual results in
AGENTS.md, update links, and delete this file according to the repository's
[plan lifecycle rule](../AGENTS.md#plan-document-lifecycle). Do not create a
duplicate archive solely to preserve this plan.
