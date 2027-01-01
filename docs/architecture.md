# Current architecture

Maintained map of the implemented local, single-user service. Read source and
tests for the task at hand; this document is not a claim of current live health
or successful verification of every feature. [AGENTS.md](../AGENTS.md) owns
working rules and verification status. [README](../README.md) owns operating
commands. [The roadmap](plan_mvp.md) owns future product scope.

Paths in code spans below are relative to the repository root.

## Architecture and stack

Backend diagnostics use `app/telemetry.py` and Uvicorn's `app/logging.json`:
bounded JSON event files, generated request IDs, per-summary operation IDs,
AI attempt/feed run identities, stage/query timing, and safe error locations.
Summary and feed success events follow commit acknowledgement. Context is copied
explicitly into executor workers. Ordinary polling/query events require DEBUG;
slow operations and failures remain visible at normal levels. Logs are best-effort
diagnostics and do not replace durable pending work or AI accounting.

`python -m app.diagnostics health` and `explain ARTICLE_ID` are operator-only,
bounded read-only reports against existing SQLite/PostgreSQL storage, without
startup migrations or live feed/provider calls. Explain reuses source interest
matching and database search/date semantics, including secondary discovery;
it reports eligibility before ordering/limits, not an exact browser page.
Health labels worker liveness, queue wait and source availability as unknown.
The logging-only addition introduced no public diagnostics endpoint or schema
change; the later operator dashboard below adds private reporting storage. See
[logging operations](../README.md#backend-logging-and-debugging) for configuration,
retention, correlation limits and regression coverage.

The system uses:

- Backend: Python 3.12 managed with `uv`, FastAPI, and Uvicorn.
- Frontend: React, Vite, and `react-router-dom`.
- Storage: SQLite remains the local default; setting backend-only
  `DATABASE_URL` selects Supabase PostgreSQL through `psycopg`. The hand-written
  `backend/app/schema.sql` and `backend/app/schema_postgres.sql` define matching
  tables without an ORM. `backend/app/db.py` opens named-row connections and
  initializes the selected schema and seed rows idempotently. The PostgreSQL
  tables live in the private `news` schema. PostgreSQL adds four private derived
  article columns; SQLite retains its existing schema.
- Sources: 18 reviewed RSS/Atom feeds from 12 publisher keys in
  `backend/app/ingest/sources.json`. `collector.py` owns bounded concurrent HTTPX
  retrieval independently of AI; `http.py` bounds downloads and parses bytes with
  feedparser. `storage.py` publishes per source, persists validators/schedules/
  health, protects pending work during retention, and records discovery provenance.
  Collection remains selected-category-only before accounts/hosting. The normal
  interval is 120 seconds plus jitter, checked every ten seconds, with per-source
  backoff and publisher cooldowns. `identity.py` conservatively normalizes URLs.
  `python -m app.ingest.manage verify`, `health`, and `observe` provide diagnostics.
  The legacy `python -m app.ingest.rss` verification entry point now uses the bounded
  transport. Live checks are separate from historical reports.
- Extraction: `backend/app/ingest/extract.py` uses bounded HTTPX downloads with
  destination/redirect checks and trafilatura extraction, returning an explicit
  success flag. The pipeline persists successful text and uses the RSS excerpt
  on failure. Full article text remains private pipeline input.
- Summarization: `backend/app/summarize/service.py`, `providers.py`, and
  `settings.py` implement configurable Groq GPT-OSS 120B (default), Gemini
  3.5 Flash-Lite and optional Ollama llama3.1:8b through HTTPX streaming.
  Literal FACTS/IMPACT sections are strictly validated. Input is capped at
  6,000 characters; hosted output defaults to 2,048 tokens including reasoning,
  Ollama to 512. `usage.py` reserves and settles durable per-attempt estimated
  charges against independent monthly summary/evaluation allowances. These
  count list prices even for free-tier calls and never opt into paid billing.
  `versions.py` archives published summaries; legacy output migrates idempotently.
- Scheduling: FastAPI lifespan owns collection separately from APScheduler's
  ten-second summary recovery and five-minute retention jobs. Preference/manual
  refreshes make eligible sources due; retries/cooldowns cannot be bypassed.
  `AUTO_SUMMARY_LIMIT=0` retains on-demand summaries. A positive limit applies once
  per completed source sweep to its newest inserted stories. Summary workers
  close read transactions before network work and publish via short retried
  transactions. Shutdown finishes in-flight work and leaves undispatched requests
  durable. `COLLECTION_MODE=legacy` retains the old 30-minute coordinator for
  rollback; do not run both modes on one database.
- REST API: FastAPI exposes unrequested/pending/completed/failed headline lists,
  completed details, per-article summary requests, feed categories,
  single-user preferences, and manual refresh under `/api`. Pydantic response
  models constrain public article fields, and CORS allows the Vite development
  origin at `http://localhost:5173`.
  Completed summaries are reused; public `regenerate=true` returns 403.
  Operator regeneration is queued through `python -m app.summarize.manage`.
  Detail responses include `summary_version_id` for future feedback attribution.
  List `sort=legacy` (default) retains completed-first order; `sort=recent` uses
  publication order; `sort=oldest` reverses dated publication order with undated
  articles last; the web uses `sort=briefing` for recency bands, interest
  matching and publisher diversification. Saved detailed interests restrict
  candidates in all modes before ranking/limits through `app/interests.py`.
  Selected teams narrow their sport; choices are alternatives and categories
  without details stay broad. Matching uses headline/visible RSS text only, with
  explicit aliases for catalog choices and full phrases for custom topics and teams.
  Onboarding saves custom tags as topics in the selected category's existing
  `focused_interests` payload. Custom tags filter the existing RSS coverage.
  Secondary discovery categories count for inclusion and matching; primary
  display metadata stays. List/detail `subcategory_tags` describe source mentions.
  Internal excerpts, membership and publisher keys are never returned.
- Frontend: React Router provides preference-gated onboarding, a
  category-filtered headline feed, summary detail, and saved-article Profile routes. Vite reads the API
  origin from `VITE_API_BASE`; while the tab is visible, the feed polls every
  five seconds when empty or a summary is pending, and every fifteen seconds
  otherwise. Feed/progress polling pauses in hidden tabs and refreshes on return;
  in-flight responses may finish, and background collection/generation continue.
  Existing cards retain their order during a feed visit; a new visit, reload or
  search adopts fresh briefing ranking. New arrivals append below.
  App-local view state preserves feed search and an article-relative scroll
  position across summary navigation; full reload clears that view state.
  Live card-height changes anchor the first visible headline while idle, with
  user scrolling and viewport changes taking priority.
  Cards offer Summarize for untouched stories and Retry summary for failures.
  Original-source links leave summary read status untouched; completed cards
  display Summary read after the summary detail is opened.
  Source links separately persist `original_opened_at` and display Original opened.
  `components/ArticleTags.jsx` renders passive topic/team chips on all card states
  and detail headers. The 25 suggested teams have local logos/published colors in
  `public/team-logos/` and `src/data/teamBadges.json`. Color-tinted backgrounds use
  readable ink text; fixed-size decorative logos fall back to initials/full labels.
  Vitest covers component behavior
  and Playwright exercises the complete flow in local Chrome against isolated
  real API data.
- CI: `.github/workflows/ci.yml` defines separate Backend tests, Frontend tests,
  Production build and Chrome E2E jobs on Ubuntu 24.04, triggered by every branch
  push, PR creation/update/reopening and manual workflow dispatch. Actions are
  pinned to verified official commit SHAs. It uses locked dependencies,
  Python 3.12, Node 22, uv 0.12.17 and the runner's Google Chrome installation.
  Tests need no Supabase credentials or running Ollama service. See
  Backend CI provisions disposable PostgreSQL 17 through `NEWS_TEST_POSTGRES_URL`.
  See [CI coverage limits](../README.md#ci-coverage-limits) for temporary-table
  coverage limits and lifecycle suites outside these jobs.

The implemented data flow is:

`Independent RSS collection -> stored headlines -> category/interest-ranked REST feed -> requested extraction/AI -> saved summary/version`


## PostgreSQL query and connection behavior

FastAPI opens a bounded Psycopg pool before initialization, keeps one ready
connection and grows to `DB_POOL_MAX_SIZE` (default four), with a ten-second
acquisition/startup wait. Connections commit/roll back before return; shutdown
drains jobs before closing the pool. CLI helpers retain direct connections and
SQLite its existing lifecycle.

`backend/app/feed_query.py` applies strict matching and ordinary feed ordering
before limits. Briefing transfers compact IDs/publisher metadata for diversity,
then only the selected page's content for tags. Publisher options use the same
matching. Four private PostgreSQL columns retain Python HTML/Unicode/timestamp
semantics, with versioned checksums and bounded first-read backfill of changed
inputs. These derived writes do not alter source text or published summaries;
public APIs do not expose the columns. SQLite retains Python matching/ranking.

`backend/app/feed_cache.py` caches PostgreSQL pages for up to 30 seconds and 32
query variants, including interests and all browsing controls. Concurrent loads
coalesce; after-commit writes invalidate, and generation tracking prevents stale
loads repopulating invalidated data. External writes reconcile on expiry. Public
field projection remains separate. The account implementation includes focused
preferences in query keys and overlays personal read markers after selecting
the page, so shared cache entries contain no personal read state.

`backend/app/ingest/schedule.py` uses a separate compact PostgreSQL schedule
snapshot shared by collection/status, with the same 30-second bound. Known due
and cooldown times use the current clock on every access. Publication revalidates
live locked source/selection rows; writers never decide updates from cached data.
SQLite uses fresh reads. In account mode, eligibility uses the union of
onboarded accounts' categories and status reports work for the current account.
Summary recovery joins pending requests/style once, uses per-request style
snapshots where present, and starts no workers when idle.

The collector batches original/canonical URL lookups and source sightings in
chunks of up to 150. It reuses IDs, resolves concurrent insert conflicts, and
preserves secondary provenance, per-entry diagnostics and saved article content.
See [README operations](../README.md#article-collection-and-diagnostics) for
invalidation and freshness details and [history](development-history.md#batch-rss-duplicate-lookups-2026-11-05)
for recorded implementation evidence, not current runtime health.

## Recent browsing contracts

- Publisher and publication-date filters combine with saved interests and search
  before ranking and limits. `publisher` matches the exact source name with case
  ignored. `published_on` selects a UTC day; `published_from` and `published_to`
  are inclusive bounds. Reversed bounds return 422; dated filters exclude undated
  articles. `/api/publishers` lists enabled sources with stored articles eligible
  for the saved categories/interests, including secondary category discoveries.
- Advanced feed filter drafts apply only on Apply. Clear restores publisher/date defaults
  and briefing order. Sort choices are newest and oldest; the initial Sort By
  placeholder represents briefing order. Search and applied filters survive
  summary navigation in app memory, not a full reload.
- `components/ArticleCalendar.jsx` applies a single UTC day immediately through
  the existing `published_on` filter, replacing any date bounds. **All dates**
  clears date filters only. The open panel and applied date survive summary
  navigation. Month navigation stays in the browser. Exact-date results use the
  ordinary article list and result limit. The briefing without date filters
  excludes archive rows past the normal 48-hour window. Dated RSS rows move
  into the archive at retention time and expire after the previous 30 UTC dates.
  Undated stories keep their 48-hour lifetime. Extraction storage is unchanged.
- GET /api/calendar aggregates stored matches for today and the previous 30
  UTC dates by publication day (total and read). Saved categories, detailed
  interests, publisher and q apply before counting. Missing days have no stored
  matches and do not imply complete publisher coverage. The browser reads counts
  only while a day is selected and refreshes them after source opens
  and archive retrieval. Missing counts remain unknown. The feed defers empty
  results until the post-archive article request settles. Counts appear only
  on the reading filters. GET /api/articles accepts reading=all|read|unread
  before ranking and limits. Either open counts once. Personal filtered pages
  bypass shared caching. Local opens mirror to local_article_state by exact URL
  at startup and on writes, restored during RSS and archive ingestion. Both this
  table and account_article_state survive article deletion and feed resets.
- GET and POST `/api/archive/{day}` report coverage and retrieve
  supported publisher headlines for one of the previous 30 UTC dates. Both
  use the caller's authorized preference categories and optional publisher.
  Selecting a past date automatically submits eligible lookups after 350 ms.
  Month navigation alone does not fetch publisher data.
  Search and focused-interest matching run in the ordinary article query.
- Private `archive_fetches` rows cache coverage per day and feed. A short
  lease coalesces duplicate requests and permits retry after an interruption.
  The backend handles one archive request at a time per process. Publisher
  calls run outside database transactions with bounded response sizes and a
  source cooldown on failures. Publication reuses canonical URL and discovery
  storage. Only exact UTC publication timestamps qualify. The private
  `archived_day` marker keeps archive confirmations through the 30-day window.
- Save is available on feed cards in every state and on summary details.
  `useSavedArticles.js` uses the bookmark API to store title, source, and URL in
  the database. The briefing's Profile dropdown links **Saved Articles** to
  the existing `/profile` route. That page lists originals, supports removal,
  and can import prior browser bookmarks. Account mode isolates bookmarks by account, while local
  mode shares one list. Saved links survive article retention;
  backend details still require an existing completed article.
- The Profile menu opens the onboarding controls in edit mode at
  `/profile/interests` and `/profile/settings`. Both submit the full preferences
  payload, retaining the other section. Settings displays the account email or
  local mode. Sign Out ends the current device session from the menu.
  Connected Services at `/profile/services` loads Google Identity Services only
  when configured. The OAuth token stays in the reader's in-memory provider.
  OpenID and email identify the calendar account. The calendar.app.created
  scope limits event management to app-created calendars. Browser storage
  maps OAuth client, reader and Google user IDs to a calendar ID for reuse.
  Follow-ups send only headline, publisher, original URL and event settings.
  Without a connection, readers can open a Google Calendar draft. Neither path
  changes bookmarks, source-open timestamps or article archive filters.
- The briefing's NewsAssistant popover sends `POST /api/chat` with a message
  (up to 2,000 characters) and up to six question/answer pairs. The existing
  reader authentication dependency applies. The server assigns roles, injects
  the UTC date and optional selected day, and trims whole older turns to 12,000
  characters. Chat uses a single non-streaming Groq JSON request without tools.
  The server validates answers, searches, references and article proposals.
  `app/chat_search.py` intersects the optional category with saved categories
  and reuses the article listing with the authenticated reader and a five-card
  limit. The response includes `reply` and optional `articles`, `search` or
  `reference` or `proposal`. The browser resolves positions from the last search or the feed
  snapshot at send time. It omits cards from chat history sent to the model.
  Only reader clicks open originals, completed summaries or the calendar.
  The chat route cannot mutate bookmarks or summaries. Model proposals include
  only an operation, list and up to five distinct positions. The browser binds
  them to displayed cards and requires review before dispatch. Exact single
  saves and summary commands bypass the model. Removals always require review.
  The feed shares bookmark state and summary requests with chat. Pending
  results outside the feed use ArticleProgress. The usual summary usage
  allowance applies independently of chat. See `frontend/e2e/assistant-actions.spec.js`.
  Article summary generation retains its streaming adapter. No chat retries.
  The existing usage tracker reserves before each call with scope `chat` and
  UTC date period. Attempt metadata uses a redacted input hash. Missing usage or
  interrupted requests retain the reservation. Transcript state lives only in
  the mounted feed. See `backend/tests/test_chat.py`, `frontend/e2e/assistant-search.spec.js`
  and `frontend/e2e/link-targets.spec.js`.
- Initial feed requests and calendar lookups share NewsLoading. The date panel
  stays through archive retrieval and the list refresh. Stored results replace
  placeholders as soon as available. An empty unsearched list checks
  collection status; fetching, idle with no interest matches, unavailable, and
  failed polls remain distinct. Existing cards stay visible during background
  polling. A successful collection does not guarantee a narrow-interest match.

## Storage contracts

`backend/app/db.py` initializes and seeds the selected database idempotently.
The schema files are `backend/app/schema.sql` and
`backend/app/schema_postgres.sql`; PostgreSQL uses the private `news` schema
with RLS enabled. Connections return named rows and close on context exit.

The original nine storage tables are:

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

## Source catalog

`backend/app/ingest/sources.json` is the reviewed catalog; `STARTER_FEEDS` remains
a compatibility view used by legacy code/tests:

| Category | Sources |
|---|---|
| World | BBC World News, NPR News, Guardian World, Al Jazeera English, DW World |
| Tech | TechCrunch, Ars Technica, The Verge |
| Sports | ESPN Top Headlines, BBC Sport, Guardian Sport |
| Business | CNBC Business, BBC Business, Guardian Business |
| Science | NASA Breaking News, BBC Science & Environment, Guardian Science, ScienceDaily |

Invalid or implausibly future publication dates become undated and use first
fetch time for retention. Conditional 304s update health without parsing a body;
partial feeds do not adopt new validators. The current collector owns this
behavior; `ingest/rss.py` retains the legacy coordinator and compatibility CLI.

## API contracts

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
`topic`, `team`, or `country`. Parent is the sport for a team and null otherwise.
The backend detects topics and teams with the existing alias catalog and uses a
curated country-name and alias catalog across all categories. Country tags are
derived for returned articles after filtering and ranking. A country badge takes
the place of an identically named custom topic badge.
The frontend maps canonical country labels to emoji and serves the flag font
locally. Keep `frontend/src/data/countryCodes.json` aligned with `COUNTRY_NAMES`.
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

## Generation and onboarding contracts

Extraction shorter than 200 characters, missing output, or extraction exceptions
return `(None, False)` and use the RSS excerpt. The prompt requests at most 300
words; parsing rejects missing, duplicate, empty, out-of-order sections and output
exceeding 450 words. Workers snapshot summary style for each pipeline cycle.
Progress counts visible text only and reaches 100% only after publication.
Each attempt reserves usage before calling the provider; explicit rejections
refund reservations, while unknown or interrupted usage retains them.

Onboarding saves only on the final step; back navigation preserves choices,
removing categories/sports removes dependent choices, failed saves keep the draft,
and reload discards it. Existing onboarded users skip the flow. Profile currently
lists bookmarks and does not edit preferences. Detail renders simple lists and
paragraphs as React text, never model HTML. See [README](../README.md#run-locally)
for the reading flow and [AI settings](../README.md#ai-configuration-and-usage-safeguards)
for limits, configuration, and accounting. Model names and rate cards are repository
defaults, not evidence of current provider availability or pricing.

The offline comparison in `backend/app/summarize/benchmark.py` uses the same
generation service and a separate evaluation allowance. It never selects the
production provider automatically. Operations and resume rules belong in
[README](../README.md#automated-groqgemini-comparison); the representative comparison
and human review remain [roadmap follow-up](plan_mvp.md#open-implementation-decisions-and-follow-up-work).

## Code and regression entry points

| Concern | Implementation | Relevant checks |
| --- | --- | --- |
| Startup and collection ownership | `backend/app/main.py`, `scheduler.py`, `ingest/collector.py` | `backend/tests/test_scheduler.py`, `test_collection.py` |
| Transport, identity, storage, catalog | `backend/app/ingest/http.py`, `identity.py`, `storage.py`, `catalog.py`, `sources.json` | `backend/tests/test_collection_http.py`, `test_collection.py`, `test_rss.py` |
| Extraction and summary output | `backend/app/ingest/extract.py`, `backend/app/summarize/` | `backend/tests/test_extract.py`, `test_prompt.py`, `test_hosted_ai.py` |
| Usage, versions, progress | `backend/app/summarize/usage.py`, `versions.py`, `backend/app/summary_progress.py` | `backend/tests/test_hosted_ai.py`, `test_summary_progress.py` |
| PostgreSQL pool, feed query/cache and schedule | `backend/app/db.py`, `feed_query.py`, `feed_cache.py`, `ingest/schedule.py` | `backend/tests/test_db.py`, `test_feed_query_postgres.py`, `test_feed_cache.py`, `test_collection_postgres.py` |
| Storage and migrations | `backend/app/db.py`, `schema.sql`, `schema_postgres.sql` | `backend/tests/test_db.py`, `test_hosted_postgres.py`, `test_collection_postgres.py` |
| API, matching, ranking | `backend/app/routes/`, `backend/app/interests.py`, `ranking.py` | `backend/tests/test_api.py`, `test_interests.py`, `test_ranking.py`, `test_admin.py` |
| Navigation, preferences, feed, details | `frontend/src/App.jsx`, `api.js`, `pages/` | Colocated `*.test.jsx`, `frontend/e2e/news-flow.spec.js`, `news-loading.spec.js` |
| Tags, source opens, progress, typing | `frontend/src/components/` | Colocated component tests, `frontend/e2e/article-tags.spec.js`, `link-targets.spec.js`, `mobile-reading.spec.js` |
| Scroll and saved articles | `frontend/src/useStableFeedScroll.js`, `useSavedArticles.js`, `pages/Profile.jsx` | `frontend/src/useStableFeedScroll.test.jsx`, Feed/Detail tests, `frontend/e2e/news-flow.spec.js` |
| Launch, stop, reset | `scripts/start.sh`, `kill.sh`, `reset-feed.sh`, `backend/app/reset_feed.py` | `tests/test_start.sh`, `test_kill.sh`, `test_reset_feed.sh`, backend reset tests |

Tests listed here are entry points, not a requirement to run all of them or a
claim that every path has complete coverage. Follow the current
[verification policy](../AGENTS.md#verification-workflow).

## Baseline regression criteria

Select criteria relevant to the changed behavior; this list does not authorize
execution or require every check for each task. Follow the verification policy.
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
   Commands, coverage limits, and separate lifecycle shell checks are in
   [README](../README.md#verify). Live provider and PostgreSQL checks are separate from CI.


## Local operator dashboard and activity

The local `/admin` React route bypasses preference-gated reader initialization.
`pages/Dashboard.jsx` presents service health and aggregate activity with visible-tab
polling, stale/error states, accessible chart data tables, and reviewed recovery
controls. `routes/operator.py` owns `/api/operator/*`; `operator_auth.py` provides
loopback-restricted password/session/CSRF authorization independently of
optional reader accounts. The public `/api/refresh` and reader article contracts remain.

`dashboard_reports.py` composes bounded read-only diagnostics, existing AI
accounting, new worker/request observations and daily aggregates. Reports never
return extracted content, RSS input, prompts, credentials or raw log dumps.
`dashboard_store.py` owns best-effort metadata writes and transactional event
rollups. The private article fields `summary_requested_at` and `summary_request_id` are
written atomically with each new pending transition. Stage snapshots supplement
durable article state; they are not a replacement queue. Instance/operation identities distinguish restarted workers,
request cycles and processing attempts. Success measurements follow publication
commit acknowledgement. Missing/failed telemetry remains explicit. Process-local
reporting health tracks recovery per reporting path only after commit; skipped
observations and writes started before a newer failure cannot clear it. Reports
overlay this live status outside the aggregate cache. Recovered failures remain
visible as historical measurement gaps until the backend restarts.

Eight additional private tables are maintained in both schema files:

| Table | Ownership |
| --- | --- |
| `dashboard_workers` | Latest actual worker checkpoint and backend-instance identity |
| `dashboard_requests` | Current article request/stage metadata; cascades on article removal |
| `dashboard_events` | Deduplicated operational measurements; seven-day details |
| `dashboard_totals` | Atomic daily aggregates without session identifiers; thirty-day history |
| `dashboard_actions` | Idempotent operator actions and their transaction results |
| `activity_sessions` | Random anonymous browser-session identity and action/time boundaries |
| `activity_views` | Session-owned summary-version viewing segments |
| `activity_events` | Event and daily-count deduplication; cascades on session removal |

PostgreSQL tables remain in the private `news` schema with RLS enabled; browser
clients access FastAPI rather than database tables. Reporting uses no reader
account IDs or hosted authentication. Idempotent startup creates these tables
without rewriting existing articles, summaries, preferences or AI accounting.

`activity.py` accepts a strictly bounded event vocabulary under `/api/activity`.
`activity.js`, `ActivityNotice`, Detail and source-link hooks record browser
activity separately from reader `read_at`/`original_opened_at`. Summary requests
are counted at the existing accepted server mutation, with an optional anonymous
session/event header. The reader response body is unchanged. Viewing time is
foreground exposure, not verified attention; timestamp caps, server-side session
serialization and event deduplication prevent common duplicate/sleep inflation.
Operator activity, polling and time uploads do not inflate recently-active counts.

The scheduler owns independent five-minute reporting retention. Source refresh
shares the existing database-only schedule helper; source toggles retain catalog
operator choices; failed-summary retries queue only failed rows in the same
transaction as their action result. No destructive repair, service restart,
automatic remediation, personalized ranking or account analytics is implemented.

[README dashboard operations](../README.md#local-operator-dashboard) owns setup,
metric definitions, retention, thresholds and limitations. New regression entry
points are `backend/tests/test_dashboard.py`, `frontend/src/activity.test.js`,
`frontend/src/pages/Dashboard.test.jsx`, and `frontend/e2e/dashboard.spec.js`.
Dashboard tables scroll within keyboard-focusable regions on narrow screens;
the reader privacy disclosure retains a minimum 44px target. The activity E2E
flow stubs only browser preference reads, leaving shared fixture onboarding state
unchanged while exercising real activity persistence.
PostgreSQL dashboard tests use a complete disposable test schema; existing other
PostgreSQL fixtures retain their documented narrower coverage. AGENTS records
dashboard acceptance on `9d709c7` and the corresponding push/PR CI run evidence;
these fixture checks do not establish live availability or deployed permissions.
