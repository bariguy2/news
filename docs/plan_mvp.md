# News Summary Service — Product Vision and Implementation Plan

Last reconciled with the repository: 2026-10-25.

This document separates the approved product destination from the implemented
local MVP and the future work connecting them. The product vision was expanded
on 2026-10-25; the application has not yet been changed to implement that expansion.
[AGENTS.md](../AGENTS.md) records implementation history and verification results;
[README.md](../README.md) provides setup and operating commands. The original
local-only, automatic-summary design was superseded by the hosted-AI extension
on 2026-10-21. Its technical baseline remains documented below for future work.

Follow the [plan document lifecycle](../AGENTS.md#plan-document-lifecycle): delete
a plan Markdown file once its full scope and acceptance checks are complete,
after consolidating lasting information and updating references. Git preserves
committed history. This product roadmap remains active because the expanded
vision below is not yet implemented; completed baseline milestones alone do not
make the whole plan complete.

## Product goal and scope

Build a website and a mobile app that people can access on their devices at any
time to read concise news summaries tailored to their onboarding preferences.
The core business value is helping users understand a wide variety of news
quickly, without needing to read every full article. Cover worldwide news in
English initially, prioritizing free sources. Google News is a reference for
breadth and timeliness, not a claim of equivalent coverage or infrastructure.

Preserve the existing two-part summary format:

- **FACTS:** neutral, evidence-focused reporting grounded in the source.
- **IMPACT:** an opinionated explanation of significance, distinguishing
  interpretation from established facts and preserving uncertainty.

Accounts must save onboarding preferences across devices. Broad categories
define the feed's inclusion boundary; detailed topics and teams prioritize
stories within those categories rather than excluding every nonmatching story.
Users should still see a substantial, varied selection after filtering. Preserve
the existing tone, length, and format choices while resolving how personal style
interacts with shared summaries before implementing account-based generation.

The intended reading flow is:

1. Sign in and complete onboarding; preferences are available on another device
   after signing in to the same account.
2. Browse fresh headlines, filtered by broad categories and ordered with detailed
   interests and source variety in mind.
3. See one story entry for an event, with different publishers' reports available
   in clearly labeled source tabs. Remove repeated copies of the same article
   without erasing distinct reports or their attribution.
4. Select a publisher and click **Summarize** to enter its article view. Show an
   existing summary when available, or processing progress followed by the
   generated summary. Handle failure with a usable retry/source-link state.
5. Switch source tabs to inspect other reports. Each summary belongs to that
   selected article; switching sources must not display another article's summary
   or automatically generate summaries for all sources in the group.

**Tentative product decision:** headlines first, followed by an explicit summary
request, is the current direction and may change after usage/latency evaluation.
Automatic summaries for every discovered article are not required by this vision.

Related articles can disagree, carry different attribution, or reflect different
updates. Event grouping must not imply that their facts are identical or verified
by consensus. Ground each summary only in its selected article, preserve its
uncertainty, and retain the original-source link. A combined multi-source summary
is outside this agreed flow.

## Service targets and scope boundaries

- **Timeliness:** target breaking-news headlines appearing in the applicable feed
  within five minutes of an accessible source making them available. This is a
  design target, not an achieved result or a guarantee of detecting all world
  news. Measure source availability separately from publication timestamps and
  internal discovery/visibility times; record unknown availability honestly.
- **Summary speed:** opening an existing summary should be fast; new requests
  should acknowledge promptly and show progress while processing. The five-minute
  ingestion target is not a summary-latency budget. Establish measurable request,
  queue, and generation latency goals using representative articles before launch;
  no numerical summary-speed commitment has been agreed yet.
- **Availability:** the deployed service must not depend on the user's device or
  a developer's computer staying awake. Website and mobile app use a shared REST
  service with continuously running news collection. Hosting and an availability
  objective remain to be designed; offline operation is not promised.
- **Breadth:** cover worldwide English-language reporting from varied publishers
  and topics, prioritizing free sources. Measure useful unique stories and source
  variety after filtering, not just raw article counts. Source count, country
  distribution, and minimum feed-size targets require validation; do not fill a
  sparse category with irrelevant or duplicate stories to reach a quota.
- **Robustness:** source, extraction, and AI failures must be isolated and visible;
  a failing source or slow generation must not prevent other headlines appearing.
  Preserve retry behavior, durable progress, bounded costs, and source grounding.
- **Later:** breaking-news notifications are desirable but not urgent. Feedback
  remains a follow-up idea. Non-English support, article images, custom model
  training, and combined multi-source summaries are not part of the initial target.

Accounts, deployment, mobile delivery, interest-based prioritization, and event
grouping are now in the product roadmap, superseding their earlier blanket MVP
exclusions. This update authorizes planning, not immediate implementation,
deployment, paid subscriptions, or a particular vendor/framework. The previously
set-aside pipeline revamp proposal is not adopted wholesale: acquisition providers,
polling strategy, and infrastructure still need implementation designs.

## Current repository baseline — implemented, not the complete product

The running app remains local and single-user, with eight curated RSS feeds and
shared preferences, read state, and published summaries across clients using
the same database. There are no accounts, deployed always-available service,
mobile app, event groups, or source tabs. Refreshes run every 30 minutes and do
not satisfy the new five-minute target. Exact URL uniqueness handles ingestion
duplicates; repeated copies at different URLs are not comprehensively detected.

Focused interests are saved but **do not yet filter, rank, fetch, or summarize
articles**. Broad categories drive ingestion and feed filtering. Summary style
already guides new generation; changing it does not rewrite published output.
Currently, **Summarize** queues work on a feed card, and completed cards open
the detail route. Moving into an article view immediately on request is future
UI/API work, not existing behavior. Keep the REST API client-agnostic and evolve
the working implementation rather than treating this plan as a replacement build.

The current data path is:

`Selected-category RSS -> stored headlines -> requested extraction/AI -> saved summary/version -> REST API -> React`

The target conceptual path is:

`Worldwide English sources -> article deduplication -> event groups -> account-filtered/prioritized headlines -> selected-article summary -> website/mobile`

## Current architecture decisions

| Area | Current decision | Reason |
|---|---|---|
| Backend | Python 3.12 via `uv`, FastAPI, Uvicorn | Isolated toolchain and reusable REST API |
| Frontend | React, Vite, React Router | Three screens with small component and fetch layers |
| Storage | SQLite by default; backend `DATABASE_URL` selects PostgreSQL through `psycopg` | Local operation with optional Supabase storage; no ORM |
| AI | Groq `openai/gpt-oss-120b` default; Gemini `gemini-3.5-flash-lite` alternative; optional Ollama `llama3.1:8b` | Configurable streaming HTTPX adapters; no automatic provider fallback |
| Summary format | Literal `===FACTS===` and `===IMPACT===` markers | Strict parsing shared by all providers |
| Source text | `trafilatura` extraction with RSS excerpt fallback | Ground summaries in available text without exposing extracted text through the API |
| Scheduling | APScheduler in FastAPI lifespan, immediate startup job and 30-minute interval | One local backend process; no external queue |
| Generation | On request by default, with bounded concurrent workers | Avoid spending AI allowance on unopened stories |

Provider/model names above are repository defaults, not a claim about current
provider availability or pricing. Settings and rate cards live in
`backend/app/summarize/settings.py` and must be reviewed when changed.

## Current implementation map and baseline acceptance criteria

Steps 0–11 and the approved hosted-AI extension are implemented. The criteria
below document existing behavior and regression checks, subject to the explicit
future changes later in this plan. They are not a claim that the expanded product
is implemented or that live checks were rerun during this documentation update.

### Step 0 — Toolchain and configuration

Use `backend/pyproject.toml` and `backend/uv.lock` with `uv sync --locked`;
use `frontend/package-lock.json` with `npm ci`. Do not scaffold over the existing
app or reinstall the removed Ollama SDK. Backend `.env` holds provider keys and
optional database configuration; keep credentials out of the frontend and Git.
Use the existing `.env.example` files without overwriting local configuration.

### Step 1 — Database schema and initialization

`backend/app/db.py` initializes and seeds the selected database idempotently.
The schema files are `backend/app/schema.sql` and
`backend/app/schema_postgres.sql`; PostgreSQL uses the private `news` schema
with RLS enabled. Connections return named rows and close on context exit.

The six tables are:

| Table | Purpose |
|---|---|
| `feeds` | Eight curated sources, categories, and enabled flags |
| `articles` | URL-unique headlines, source text, summary state, published sections, read timestamp, version pointer |
| `preferences` | Single row (`id=1`): onboarding, selected categories, focused interests, summary style |
| `summary_versions` | Immutable published output with provider/model/prompt attribution |
| `ai_budgets` | Independent monthly summary/evaluation usage totals |
| `ai_attempts` | Durable reservations, usage, outcomes, latency, and estimated charges |

Startup migrates `read_at`, `summary_version_id`, focused interests, and summary
style without clearing existing data. Legacy summaries receive archived versions
with unknown model attribution. Article purges and resets retain summary history
and usage; version `article_id` becomes null when its article is deleted.

### Step 2 — Curated feeds

`STARTER_FEEDS` in `backend/app/db.py` is the seed source of truth:

| Category | Sources |
|---|---|
| World | BBC World News, NPR News |
| Tech | TechCrunch, Ars Technica, The Verge |
| Sports | ESPN Top Headlines |
| Business | CNBC Business |
| Science | NASA Breaking News |

From `backend/`, `.venv/bin/python -m app.ingest.rss` checks the configured starter
URLs without writing articles. Live feed availability is a separate integration
check; it must not be inferred from a historical successful run.

### Step 3 — RSS ingestion

`fetch_all_feeds(conn, categories, parse=..., now=...)` in
`backend/app/ingest/rss.py` fetches enabled feeds in selected categories; an empty
selection fetches nothing. It normalizes publication timestamps to UTC and skips
entries older than 48 hours. Undated entries are accepted with a fetch timestamp.
Missing title/URL entries and failed HTTP responses are skipped; usable entries
from partially parsed feeds can still be ingested.

`ON CONFLICT(url) DO NOTHING RETURNING id` deduplicates by exact article URL.
New rows explicitly use `unrequested`; the schema's legacy `pending` default
remains for compatibility. The caller owns the ingestion transaction. New category
selections fetch what is still available in RSS; there is no historical backfill
or URL canonicalization. Undated stories use their original fetch time for retention.

### Step 4 — Article extraction

`backend/app/ingest/extract.py` downloads and extracts text when a summary is
processed. Missing or shorter-than-200-character output and extraction exceptions
return `(None, False)` so the pipeline uses the RSS excerpt. Persist extracted
text for pipeline use only; never include it in API responses or article search.

### Step 5 — Summary generation and accounting

`prompt.py`, `style.py`, `service.py`, and `providers.py` under
`backend/app/summarize/` implement bounded input, styled prompts, strict section
parsing, streaming, and retries. Input is capped at 6,000 characters. The prompt
asks for at most 300 words; parsing rejects missing, duplicate, empty, or
out-of-order sections and output exceeding 450 words.

Defaults are two attempts, a 60-second request timeout, and 2,048 hosted output
tokens including reasoning. Optional Ollama defaults to 512 tokens, further
capped by the selected style's visible token budget (256/512/768). Hosted style
choices do not raise or lower the configured output cap. Progress estimates
count visible text only. Quota and credential errors stop without retry or
provider fallback; transient and invalid-output retries are bounded.

`usage.py` reserves before every attempt, including retries, and settles known
usage afterward. Unknown/interrupted usage retains its reservation; explicit
rejections refund it. UTC-month allowances default to $5 for summaries and $1
for evaluation in list-price-equivalent usage, even for free-tier calls. These
are not subscriptions, invoice guarantees, or permission to enable paid billing.
Zero blocks hosted calls in that scope. Keys and reasoning text stay private.

### Step 6 — Pipeline and scheduling

`backend/app/scheduler.py` coordinates full refreshes and summary-only runs.
Full refreshes read preferences, skip all work for empty category selection,
purge articles older than 48 hours, ingest selected feeds, then process pending
work in selected categories. `AUTO_SUMMARY_LIMIT=0` disables automatic generation;
a positive value queues only that fetch's newest inserted stories, never an
existing untouched backlog. Ingestion is committed before workers start.

`run_requested_summaries()` drains pending work without fetching, purging, or
requiring selected categories. Workers run extraction and generation with an
immutable style snapshot; the coordinator publishes article/version changes and
commits per article. Workers use separate connections for AI usage accounting.
`PIPELINE_CONCURRENCY` defaults to three and is bounded to one through eight.
Overlapping triggers queue another cycle; a queued full refresh retains its
fetch requirement. Pending work persists across restarts, subject to full-refresh
category and retention rules. Coordination and progress require one backend
process. Pending work is dispatched by `COALESCE(published_at, fetched_at) DESC,
id DESC`; results are committed as workers finish, so completion order can differ.

### Step 7 — REST API

All endpoints are under `/api`. Pydantic response models constrain public fields.
CORS defaults to `http://localhost:5173`, configurable through `FRONTEND_ORIGIN`.

| Endpoint | Contract |
|---|---|
| `GET /articles?category=Tech,World&limit=50&q=keyword` | All four summary states; category and literal case-insensitive phrase search before limit; ordered by `published_at DESC, id DESC` |
| `GET /articles/{id}` | Completed summary only; 404 for missing or incomplete articles |
| `POST /articles/{id}/summarize` | Atomically queue untouched/failed work; reuse pending/completed work; 404 if missing; `regenerate=true` returns 403 |
| `POST /articles/{id}/read` | Idempotently persist and return first-open `read_at` |
| `GET /articles/{id}/progress` | `stage`, `percentage`, `elapsed_seconds`, `estimated`; no source text or partial output |
| `GET /categories` | Sorted distinct feed categories |
| `GET /preferences` | `onboarded`, `selected_categories`, `focused_interests`, `summary_style` |
| `POST /preferences` | Save validated preferences, set onboarding complete, queue full refresh |
| `POST /refresh` | Queue full refresh and return `{"status":"started"}` |

List fields are `id`, `title`, `source`, `category`, `published_at`, `url`,
`summary_status`, and `read_at`. Detail returns the same metadata except
`summary_status`, plus `summary_facts`, `summary_impact`, and `summary_version_id`.
Lists omit summaries and source text; details also omit source text. Search
covers title, source, category, RSS excerpt, and saved summary sections.

Focused interests map selected categories to `{topics, teams}`. Teams belong
only to selected Sports topics. Names are trimmed and bounded to 80 characters;
collections are bounded and deduplicated. Style validates tone
(neutral/conversational/analytical), length (brief/standard/detailed), and format
(bullets/paragraphs/mixed); defaults are neutral/standard/paragraphs. Omitted
optional fields retain compatibility with older clients.

### Step 8 — Three-step onboarding

`frontend/src/pages/Onboarding.jsx` collects categories, optional focused
interests, then summary style. Back navigation preserves choices; removing a
category or sport removes dependent choices. Only the final **Build my briefing**
saves. Failed saves preserve choices; unfinished drafts reset on reload.
Already-onboarded users are not sent through the flow again.

The local style preview types Facts then Impact and replays on choice changes.
It reserves layout space, exposes complete text to assistive technology, and
shows full content immediately with reduced motion. It makes no model calls.

### Step 9 — Headline feed

`frontend/src/pages/Feed.jsx` displays selected-category headlines in all four
states. Untouched stories offer **Summarize**, failures offer **Retry summary**,
and completed cards open details. Incomplete cards retain original-source links.
Search is debounced and limited to fetched stories; it does not fetch new news.

The feed polls every five seconds while empty or containing pending summaries,
and every fifteen seconds otherwise. Pending progress polls every second;
a terminal result enables opening/retrying immediately. Progress is estimated,
monotonic within an attempt sequence, and reaches 100% only after successful
publication. Read means opened, including source-link middle-clicks, rather
than proof of reading completion.

Background polls retain the search query and avoid the initial loading indicator.
Older in-flight list responses cannot overwrite newer terminal progress updates.
Timers and obsolete responses are cleaned up or ignored on unmount/query changes.

### Step 10 — Summary detail

`frontend/src/pages/Detail.jsx` displays Facts and visually distinct Impact,
records the first open, and links to the original source in a new tab. Simple
lists and paragraphs render as React text without interpreting model HTML.
Published output is shared and reused; there is no reader regeneration action.

From `backend/`, `.venv/bin/python -m app.summarize.manage regenerate ID` queues
an operator replacement for a later pipeline run. Success publishes a new
immutable version. Failure retains previous text, but pending/failed details
remain unavailable under the existing status contract.

### Step 11 — Local operation and verification

Hosted mode runs the API and Vite; local mode additionally requires Ollama.
Use [README setup](../README.md#quick-start) for macOS/POSIX and Windows commands. The POSIX
`scripts/start.sh` validates AI configuration before replacing
tracked services and loads backend dotenv configuration. `scripts/kill.sh` stops
tracked application services while preserving Ollama and data. The
`scripts/reset-feed.sh` clears articles/preferences transactionally
in the selected database and waits for onboarding before refilling the feed.

## Implemented extension — offline provider comparison

`backend/app/summarize/benchmark.py` exports frozen, category-balanced stored
inputs and compares Groq/Gemini with the same generation service. It can judge
with swapped candidate order (default Groq GPT-OSS 20B), recording validity,
latency, tokens, estimated cost, preferences, and review flags under ignored
`data/evaluations/`. It uses the separate evaluation allowance, resumes successful
calls, and pauses on quota, credential, or budget limits. Changed input, model,
prompt, pricing, or evaluator settings require a new output directory.

A live one-article smoke test is recorded in AGENTS.md. A representative 30–50
article comparison and human review remain follow-up work; the evaluator is
fallible and never automatically selects the production provider.

## Proposed delivery phases — not implemented

This sequence bridges the current code to the agreed product. It is a planning
sequence, not a commitment to specific vendors, source counts, or release dates.
Each phase needs a scoped technical design and verified acceptance criteria before
being marked complete. Keep local development and existing data usable through
explicit migrations; preserve the working API where possible and document changes.

### Phase 1 — Broader, prompt, resilient headline collection

Extend `backend/app/ingest/rss.py`, feed configuration, and scheduling to support
worldwide English coverage from a larger, maintainable selection of free sources.
Choose acquisition methods after evaluating actual coverage, freshness, and
reliability; no paid news provider or earlier proposed feed catalog is selected.
Plan bounded fetches, independent failure recovery, and incremental visibility
so headline delivery does not wait for a slow source or summary batch.

The present pipeline uses one coordinator for ingestion and summaries. Design
their scheduling boundaries so requested AI work and news collection cannot
starve each other. Retain durable summary requests and accounting. Reassess
the 48-hour deletion window for breaking-story updates, grouped reports, and
cross-device article links; do not silently change retention or drop history.

Acceptance: measure source-to-feed delay against the five-minute target, report
coverage gaps and unknown timing, and show that one slow/failing source or AI
request does not stall other headlines. Verify restart recovery, no duplicate
inserts, and varied usable results across representative selected categories.

### Phase 2 — Article identity and event groups

Add conservative repeated-article detection beyond exact URL matching, with
traceable source URLs. Separately group distinct reports on the same event into
a story. Preserve publisher-specific articles, timestamps, summary versions,
and attribution; a group is a navigation structure, not a shared factual record.
Keep distinct reports accessible through labeled source tabs. If duplicate
syndicated copies are collapsed, preserve their publisher/source provenance.
Uncertain matches should stay separate rather than hide unrelated reporting.

The database needs a distinction between article identity and event membership.
The API needs group metadata and a list of source articles while retaining an
article-level summary request/detail contract. Exact tables, grouping algorithm,
and endpoint shapes remain design work; no such tables/endpoints exist today.

Acceptance: repeated copies do not produce repeated feed entries; reports on
the same event appear together; unrelated stories are not incorrectly merged.
Selecting a source always uses that article's content and summary. Verify group
updates and corrections without losing article/version identity or attribution.

### Phase 3 — Accounts and useful onboarding preferences

Replace the single `preferences(id=1)` model with account-owned preferences.
Move personal read state out of shared article rows. Retain the current
onboarding choices, make broad categories the inclusion boundary, and use
detailed interests to prioritize relevant stories within that boundary.
Provide a way to revise saved preferences after onboarding and sync them across
devices. Avoid allowing high-volume publishers to crowd out source variety.

Collection should serve the supported account interests rather than depend on
one global user's selection. Define authenticated request ownership, authorization,
migration of existing local preferences, and shared-versus-personal data explicitly.
Shared article summaries and immutable versions remain useful, but account-specific
style versus summary reuse needs a decision before changing cache identity or
generation costs. Do not use one user's style as an unexplained global setting.

Acceptance: two accounts can save different selections without overwriting or
reading each other's preferences/read state; the same account sees saved choices
on another device. Category boundaries hold, detailed interests change ordering,
and other relevant category stories remain available. Shared article reuse must
not expose personal data or trigger duplicate generation under concurrent requests.

### Phase 4 — Hosted website and on-demand reading flow

Deploy the website/API and collection work so access and freshness are independent
of a developer machine. Select hosting and authentication services during design;
neither current Supabase storage nor use of hosted AI makes the app itself hosted.
Plan bounded request load, generation budgets, recovery, and persistent job
ownership appropriate to the chosen deployment. Current process-local locks and
progress cannot be assumed to work across multiple backend instances.

Adapt Feed/Detail and progress handling so **Summarize** enters a selected article
view immediately, displaying cached output or loading/progress/retry states. The
current completed-only detail endpoint can remain for finished output, but the
new view needs article metadata available during pending/failed work. Define this
contract before implementation; never expose extracted text or unvalidated partial
summaries just to make the interface appear faster.

Acceptance: the website works from another device while the developer computer
is off; preferences persist through service restarts; collection continues without
an open browser. Exercise source-tab identity, new/cached/failed summary paths,
concurrent requests, and provider limits. Measure headline, cached-detail, and new
summary latency separately and agree numerical launch objectives from those results.

### Phase 5 — Mobile app using the shared service

Deliver a mobile app alongside the website using the same accounts, preferences,
story/source identities, and article summaries through the REST API. Mobile
platform priorities and framework are undecided; a responsive website alone does
not complete this goal. Keep server-side collection independent of app activity.

Acceptance: account preferences sync between website and app, source tabs select
the correct article, and summary reuse/progress/retry work consistently. Test the
chosen mobile platforms and unreliable connections before calling mobile delivery
complete. Notifications are a later phase, not a prerequisite for this release.

## Open implementation decisions and follow-up work

- Source catalog/acquisition methods, publisher coverage targets, and operating
  budget. Free sources are preferred; hosting and AI costs are separate decisions.
- Account/authentication approach, deployment topology, migration ownership for
  local data, and article/group retention policy.
- Event matching approach and measured grouping accuracy; source-tab selection
  defaults when opening a grouped story.
- Personal summary style versus shared cached output, final concision targets,
  summary latency objectives, and whether headline-first generation remains the
  best interaction after testing. Preserve current defaults until explicitly changed.
- Mobile platforms/framework, service availability objective, and later notifications.
- Representative 30–50-article provider evaluation and human review; version-linked
  like/dislike feedback remains follow-up work rather than the mandated next task.

## Current baseline verification checklist

Use isolated data and test services for destructive or failure checks. Preserve
user-owned processes and credentials; terminate and verify every test process.
The historical physical interruption of the user's Ollama service was not
performed; automated failure tests cover unavailability without that disruption.

1. Initialize SQLite and verify six tables, eight seeds, constraints, migration,
   and repeat initialization. Use connection-local temporary tables for opt-in
   PostgreSQL reset/accounting/version checks.
2. Check live feeds separately; verify selected-category ingestion, recency,
   undated entries, and URL deduplication. Failures must not crash the service.
3. Verify no automatic summaries by default, optional positive caps only for new
   stories, persisted requests, concurrent request reuse, failure retry, queued
   reruns, category scope, and per-article commits.
4. Verify extraction fallback, strict sections, style provenance, bounded
   retries/caps, accounting reservations/settlement, and no credential leakage.
   Live AI checks use isolated accounting and inspect both saved sections.
5. Check exact API fields, search, read persistence, completed-only details,
   metadata-only progress, blocked public regeneration, and retained versions.
6. Exercise fresh-database onboarding through all three steps, saved choices,
   typed/reduced-motion preview, feed/search, request/progress/retry, detail,
   shared summary reuse, and the original-source link. Browser storage alone
   does not reset server-side onboarding.
7. Verify benchmark resume, changed-profile rejection, paused limits, swapped
   judging, and retained costs from previous attempts.
8. Run relevant backend tests, frontend tests/build, isolated Chrome E2E, and
   lifecycle shell suites. Commands are in README; GitHub CI runs backend,
   frontend, build, and Chrome jobs with locked dependencies. Live provider and
   PostgreSQL checks are separate from CI.
