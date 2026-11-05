# News Summary Service — Product Vision and Implementation Plan

Last documentation reconciliation: 2026-11-05 (no new runtime verification).

This document separates the approved product destination from the implemented
local MVP and the future work connecting them. The product vision was expanded
on 2026-10-25. Independent collection and single-user preference ranking are now
implemented. Their scoped revamp is complete after the user removed the seven-day
observation and formal geographic review requirements; the remaining product
phases and broader service targets are still open.
[AGENTS.md](../AGENTS.md) records current rules and verification status;
[architecture.md](architecture.md) maps current implementation, and
[development-history.md](development-history.md) preserves earlier evidence.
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
define the feed's outer inclusion boundary; detailed topics and teams further
restrict stories within those categories. On 2026-10-27, the user explicitly chose
strict subcategory filtering over prioritizing matches while keeping unrelated
category news. Match any selected topic; teams narrow their parent sport. Categories
without detailed choices stay broad. Never fill an empty selection with unrelated
stories. Preserve
the existing tone, length, and format choices while resolving how personal style
interacts with shared summaries before implementing account-based generation.

The intended reading flow is:

1. Sign in and complete onboarding; preferences are available on another device
   after signing in to the same account.
2. Browse fresh headlines filtered by broad categories and saved detailed interests,
   retaining source variety among matching stories.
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

On 2026-10-27 the user approved small team logos and colored subcategory badges
as article-identification metadata. This does not introduce article photography
or thumbnails. The local implementation uses published catalog marks, with
source provenance recorded alongside the assets and text fallbacks for custom teams.

Accounts, deployment, mobile delivery, account-owned interests, and event
grouping are now in the product roadmap, superseding their earlier blanket MVP
exclusions. This update authorizes planning, not immediate implementation,
deployment, paid subscriptions, or a particular vendor/framework. The previously
set-aside pipeline revamp proposal is not adopted wholesale: acquisition providers,
polling strategy, and infrastructure still need implementation designs.

## Current repository baseline — implemented, not the complete product

The running app remains local and single-user, with 18 reviewed RSS feeds and
shared preferences, read state, and published summaries across clients using the
same database. There are no accounts, hosted always-available service, mobile app,
event groups, or source tabs. An independent collector checks due feeds every ten
seconds and normally polls healthy sources every two minutes plus jitter. This
supports the five-minute target but does not establish it in live operation.

Broad categories drive collection and initial inclusion. Saved detailed interests
further restrict lists using headline/visible RSS text and explicit aliases;
selected teams narrow their sport, alternatives are OR choices, and empty
category details stay broad. This preserves the user's newer strict-filter
choice over the earlier ranking-only baseline. Eligible matches then use the
selected ordering, including recency/interest/publisher diversification in the
web's briefing mode. Secondary discovery categories also count for matching.
The matcher is limited, not semantic classification, and can miss shorthand.
New tracking URL variants can share canonical identity; legacy collisions and
different publisher reports remain separate. Summary style guides new output
without rewriting published summaries. Summarize still queues on a feed card;
completed cards open details. Immediate pending-detail navigation remains future.

The current data path is:

`Selected-category concurrent RSS -> stored headlines -> category/interest-ranked REST feed -> requested extraction/AI -> saved summary/version`

The target conceptual path is:

`Worldwide English sources -> article deduplication -> event groups -> account-filtered headlines -> selected-article summary -> website/mobile`

## Current architecture decisions

| Area | Current decision | Reason |
|---|---|---|
| Backend | Python 3.12 via `uv`, FastAPI, Uvicorn | Isolated toolchain and reusable REST API |
| Frontend | React, Vite, React Router | Onboarding, feed, summary detail, and browser-local saved articles |
| Storage | SQLite by default; backend `DATABASE_URL` selects PostgreSQL through `psycopg` | Local operation with optional Supabase storage; no ORM |
| AI | Groq `openai/gpt-oss-120b` default; Gemini `gemini-3.5-flash-lite` alternative; optional Ollama `llama3.1:8b` | Configurable streaming HTTPX adapters; no automatic provider fallback |
| Summary format | Literal `===FACTS===` and `===IMPACT===` markers | Strict parsing shared by all providers |
| Source text | `trafilatura` extraction with RSS excerpt fallback | Ground summaries in available text without exposing extracted text through the API |
| Scheduling | Lifespan-owned collector; separate APScheduler summary recovery and retention | Independent workloads within one local backend process |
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

The nine tables are:

| Table | Purpose |
|---|---|
| `feeds` | Reviewed catalog, publisher/category/region metadata, enabled flags |
| `articles` | URL-unique headlines, source text, summary state, published sections, read timestamp, version pointer |
| `preferences` | Single row (`id=1`): onboarding, selected categories, focused interests, summary style |
| `summary_versions` | Immutable published output with provider/model/prompt attribution |
| `ai_budgets` | Independent monthly summary/evaluation usage totals |
| `ai_attempts` | Durable reservations, usage, outcomes, latency, and estimated charges |
| `feed_fetch_state` | Source schedules, HTTP validators, retry and cooldown state |
| `feed_fetch_runs` | Seven-day source outcomes and timing diagnostics |
| `article_discoveries` | Original feed/URL/category provenance for deduplicated articles |

Startup migrates `read_at`, `original_opened_at`, `summary_version_id`, focused interests, and summary
style without clearing existing data. Legacy summaries receive archived versions
with unknown model attribution. Article purges and resets retain summary history
and usage; version `article_id` becomes null when its article is deleted.

### Step 2 — Curated feeds

`backend/app/ingest/sources.json` is the reviewed catalog; `STARTER_FEEDS` remains
a compatibility view used by legacy code/tests:

| Category | Sources |
|---|---|
| World | BBC World News, NPR News, Guardian World, Al Jazeera English, DW World |
| Tech | TechCrunch, Ars Technica, The Verge |
| Sports | ESPN Top Headlines, BBC Sport, Guardian Sport |
| Business | CNBC Business, BBC Business, Guardian Business |
| Science | NASA Breaking News, BBC Science & Environment, Guardian Science, ScienceDaily |

From `backend/`, `.venv/bin/python -m app.ingest.rss` checks the configured starter
URLs without writing articles. Live feed availability is a separate integration
check; it must not be inferred from a historical successful run.

### Step 3 — RSS ingestion

The default collector in `backend/app/ingest/collector.py` performs bounded
concurrent HTTPX requests, parses response bytes with feedparser, and publishes
each source through a short transaction in `storage.py`. Empty category selection
fetches nothing. UTC publication times older than 48 hours are skipped; invalid
or implausibly future dates become undated and use first fetch time for retention.
Partial feeds can publish usable entries but remain degraded and do not adopt
new validators. Network failures use persisted backoff and origin cooldowns.

New rows remain `unrequested`. Conservative canonical URL keys collapse tracking
variants while retaining original URLs and feed/category discovery records.
Legacy collisions preserve historical rows; article content remains insert-only.
The default collector batches original and canonical URL lookups and sighting
writes. It reuses existing IDs, resolves concurrent insert conflicts against the
unique keys, and preserves per-entry counts for duplicates and changed content.
There is no historical backfill or event grouping. Conditional 304s update source
health without parsing a body. Reset clears validators before later refill.
The old sequential `fetch_all_feeds` remains only in the explicit legacy mode.

### Step 4 — Article extraction

`backend/app/ingest/extract.py` bounds and validates HTTPX downloads, then uses
trafilatura to extract text when a summary is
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

FastAPI lifespan owns the independent collector. APScheduler runs requested
summary recovery every ten seconds and retention every five minutes. Preference
updates and manual refreshes make healthy selected sources due, respecting
minimum request gaps, retries, and publisher cooldowns. Summary requests never
wait for collection. Pending work survives restart and is protected from the
48-hour purge until it reaches a terminal state.

For PostgreSQL, collection and its read-only status endpoint share a compact
30-second schedule snapshot from one combined feed/state/preference query.
Known due/cooldown times are evaluated against the current clock on every read.
In-process preference/refresh/publication/reset/startup writes invalidate after
commit; external changes reconcile after expiry. Publication retains a live
locked selection/source check, with its three state reads combined into one.
SQLite uses fresh combined reads. Summary-only recovery joins pending work and
style in one query and returns without worker setup when idle. Job intervals,
immediate summary requests and retention behavior are unchanged.

`AUTO_SUMMARY_LIMIT=0` disables automatic generation. A positive limit applies
once to a bounded due-source sweep's newest inserted stories, never once per
source or to the old untouched backlog. Each source commits before the sweep
finishes. Workers use immutable style snapshots and independent usage connections;
the summary coordinator closes read transactions before AI work and publishes
through short retried database-only transactions. Default AI concurrency remains
three. Shutdown drains in-flight work and leaves undispatched requests durable.

`COLLECTION_MODE=legacy` restores the older 30-minute shared coordinator for
rollback, retaining the additive schema. Only one mode/process may own a database.
Operating contracts and diagnostics are in
[README](../README.md#article-collection-and-diagnostics); actual verification
results and limitations are recorded in [AGENTS.md](../AGENTS.md).

### Step 7 — REST API

All endpoints are under `/api`. Pydantic response models constrain public fields.
CORS defaults to `http://localhost:5173`, configurable through `FRONTEND_ORIGIN`.

| Endpoint | Contract |
|---|---|
| `GET /articles?category=Tech,World&limit=50&q=keyword&sort=briefing` | Category/search and saved detailed-interest matching before ranking/limit; `legacy` (default) completed-first, `recent` newest-first, `oldest` oldest-first, `briefing` recency/interest/diversity order; publisher and UTC day/range filters before limits; source-based subcategory tags included |
| `GET /articles/{id}` | Completed summary only; 404 for missing or incomplete articles |
| `POST /articles/{id}/summarize` | Atomically queue untouched/failed work; reuse pending/completed work; 404 if missing; `regenerate=true` returns 403 |
| `POST /articles/{id}/read` | Idempotently persist and return first-open `read_at` |
| `POST /articles/{id}/original-opened` | Idempotently persist first source-link open as `original_opened_at`, independent of summary read/generation |
| `GET /articles/{id}/progress` | `stage`, `percentage`, `elapsed_seconds`, `estimated`; no source text or partial output |
| `GET /categories` | Sorted distinct feed categories |
| `GET /publishers` | Enabled sources with stored articles matching saved categories/interests, before list limits |
| `GET /preferences` | `onboarded`, `selected_categories`, `focused_interests`, `summary_style` |
| `POST /preferences` | Save validated preferences, set onboarding complete, queue full refresh |
| `POST /refresh` | Queue full refresh and return `{"status":"started"}` |
| `GET /collection-status` | Selected-source `status`: `fetching`, `idle`, or `unavailable`; read-only metadata, respecting eligibility/cooldowns |

List fields are `id`, `title`, `source`, `category`, `published_at`, `url`,
`summary_status`, `read_at`, `original_opened_at`, and `subcategory_tags`. Detail returns the same metadata except
`summary_status`, plus `summary_facts`, `summary_impact`, and `summary_version_id`.
Lists omit summaries and source text; details also omit source text. Search
covers title, source, category, RSS excerpt, and saved summary sections.

`subcategory_tags` is an array of `{kind, label, parent}` objects. Kind is
`topic` or `team`; parent is the sport for a team and null for a topic. The
backend detects source-text mentions from the same alias catalog used for
filtering, including catalog teams in broad feeds and full-name custom choices.
Tags are not inferred from preferences alone, source publisher, or generated text.
List/detail responses retain their source-text privacy boundaries.

Focused interests map selected categories to `{topics, teams}`. Teams belong
only to selected Sports topics. Names are trimmed and bounded to 80 characters;
collections are bounded and deduplicated. Existing saved detailed choices apply
on every article-list request without a reset. Style validates tone
(neutral/conversational/analytical), length (brief/standard/detailed), and format
(bullets/paragraphs/mixed); defaults are neutral/standard/paragraphs. Omitted
optional fields remain accepted and use their model defaults; they do not preserve
previously saved optional values.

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

PostgreSQL performs strict detailed-interest/category matching, recency bands
and interest scoring before transferring page contents. Briefing diversification
uses compact IDs/publisher metadata, bounded per publisher per recency band,
and only the selected page's article contents are downloaded. Distinct publisher
choices use the same database-side matching. Four private derived columns keep
Python's exact HTML/Unicode/timestamp semantics. Missing or changed inputs are
normalized once in bounded batches and bulk-saved on the first relevant read.
PostgreSQL pages are cached for up to 30 seconds within each API process, keyed
by preferences and all query controls. Ranking follows that bounded freshness.
In-process feed writes invalidate after commit; writes from another process
are observed after expiry. Cached data retains the same public-field restrictions.
SQLite keeps its existing uncached Python matching/ranking path. CI's disposable
PostgreSQL service exercises real-SQL parity, privacy and transfer bounds without
live Supabase data or credentials.

`frontend/src/pages/Feed.jsx` displays selected-category headlines in all four
states. Untouched stories offer **Summarize**, failures offer **Retry summary**,
and completed cards open details. Incomplete cards retain original-source links.
Search is debounced and limited to fetched stories matching saved interests; it
does not fetch new news or bypass detailed filtering. An empty focused feed explains
the lack of matching stories and keeps polling instead of showing unrelated stories.
The feed also offers a dropdown of enabled providers with stored articles matching
saved interests from `/api/publishers`, an exact UTC publication day, inclusive
range or either date bound, and newest/oldest-first sorting. Undated articles stay
last in either chronological sort and are excluded by date filters. The API applies
publisher and date filters before ranking and limiting results. Apply commits
filter drafts; Clear restores the default briefing order and empty filters.
These browsing controls combine with saved interests.
Cards show passive subcategory tags while retaining their broad category badge.
The 25 suggested teams use local published logos and color-tinted tags; custom or
failed logos retain the full label with initials. Tags wrap on narrow viewports,
reserve logo dimensions, and do not introduce nested interactive elements.

The visible feed polls every five seconds while empty or containing pending
summaries, and every fifteen seconds otherwise. Pending progress polls every second;
both pause in hidden tabs and refresh on return. In-flight responses can finish,
and tab switching coalesces refreshes with any active request. Collection and
summary workers continue independently of browser visibility.
a terminal result enables opening/retrying immediately. Progress is estimated,
monotonic within an attempt sequence, and reaches 100% only after successful
publication. Summary read means the summary was opened, not proof of reading
completion. Original-source opens do not change summary read status.
They persist an independent Original opened badge; historical source opens cannot
be backfilled. Failed saves offer a retry without blocking external navigation.

An animated, reduced-motion-aware loading screen covers initial requests and
empty-feed collection while selected sources are due or in flight. Articles
appear on the next list poll without waiting for a complete source sweep.
Idle collection returns the ordinary empty-interest state, search misses remain
distinct, and failed empty-feed requests offer retry. Existing cards remain
visible during background polls. Collection status is checked only for empty,
unsearched lists; no ongoing status poll is added to populated feeds.

Background polls retain the search query and avoid the initial loading indicator.
Older in-flight list responses cannot overwrite newer terminal progress updates.
Timers and obsolete responses are cleaned up or ignored on unmount/query changes.

Feed cards in all states and summary details offer Save. Profile lists browser-local
bookmarks with original links and removal; saved title/source/URL survive backend
retention but summaries are not saved offline. Accounts and bookmark sync remain
unimplemented. Profile does not yet provide preference editing.

### Step 10 — Summary detail

`frontend/src/pages/Detail.jsx` displays Facts and visually distinct Impact,
records the first open, and links to the original source in a new tab. Simple
lists and paragraphs render as React text without interpreting model HTML.
Its header reuses the feed's subcategory/team tags and local team branding.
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

## Product delivery phases — partial implementation

This sequence bridges the current code to the agreed product. It is a planning
sequence, not a commitment to specific vendors, source counts, or release dates.
Each phase needs a scoped technical design and verified acceptance criteria before
being marked complete. Keep local development and existing data usable through
explicit migrations; preserve the working API where possible and document changes.

### Phase 1 — Broader, prompt, resilient headline collection

The scoped RSS collection and single-user preference-ranking revamp is delivered;
verification and limitations are recorded in [AGENTS.md](../AGENTS.md). Its
focused plan was deleted after the user removed the seven-day observation and
formal geographic coverage review from required scope. Neither check was
completed. The broader worldwide coverage and five-minute freshness targets
remain product goals, not verified guarantees. Accounts, event grouping, and
hosting retain their separate roadmap scope.

Extend `backend/app/ingest/rss.py`, feed configuration, and scheduling to support
worldwide English coverage from a larger, maintainable selection of free sources.
Choose acquisition methods after evaluating actual coverage, freshness, and
reliability; no paid news provider or earlier proposed feed catalog is selected.
Plan bounded fetches, independent failure recovery, and incremental visibility
so headline delivery does not wait for a slow source or summary batch.

The implemented collector and summary coordinator now run independently;
continue validating their isolation and resource bounds under representative load. Retain durable summary requests and accounting. Reassess
the 48-hour deletion window for breaking-story updates, grouped reports, and
cross-device article links; do not silently change retention or drop history.

Acceptance: measure source-to-feed delay against the five-minute target, report
coverage gaps and unknown timing, and show that one slow/failing source or AI
request does not stall other headlines. Verify restart recovery, no duplicate
inserts, and varied usable results across representative selected categories.

Future acquisition choices are conditional, not prerequisites for closing the
delivered local revamp. Consider WebSub only for useful sources advertising a hub
and after a public callback is available; design subscription verification,
renewal, authenticated delivery, duplicate handling, and polling recovery.
Consider a news API only for a demonstrated coverage or freshness gap, comparing
unique coverage, attribution, timestamps, quotas, cost, permitted use, and article
access. Keep adapters behind the existing ingestion contract; no vendor is chosen.

### Phase 2 — Article identity and event groups

Add conservative repeated-article detection beyond exact URL matching, with
traceable source URLs. Separately group distinct reports on the same event into
a story. Preserve publisher-specific articles, timestamps, summary versions,
and attribution; a group is a navigation structure, not a shared factual record.
Keep distinct reports accessible through labeled source tabs. If duplicate
syndicated copies are collapsed, preserve their publisher/source provenance.
Uncertain matches should stay separate rather than hide unrelated reporting.
Validate false merges against a representative labeled set of same-event and
different-event articles before exposing source tabs.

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
onboarding choices and the existing strict topic/team filters within broad
categories, moving their ownership to accounts.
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
on another device. Category boundaries and detailed filters hold, excluding unrelated
category stories. Shared article reuse must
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

1. Initialize SQLite and verify nine tables, 18 seeds, constraints, migration,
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
8. Use GitHub CI for backend tests, frontend tests/build, and isolated Chrome E2E,
   following the [current verification policy](../AGENTS.md#verification-workflow).
   Do not run those suites locally unless the user explicitly requests it again.
   Commands for authorized execution and separate lifecycle shell checks are in
   README. Live provider and PostgreSQL checks are separate from CI.
