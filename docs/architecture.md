# Current architecture

Maintained map of the implemented local, single-user service. Read source and
tests for the task at hand; this document is not a claim of current live health
or successful verification of every feature. [AGENTS.md](../AGENTS.md) owns
working rules and verification status. [README](../README.md) owns operating
commands. [The roadmap](plan_mvp.md) owns future product scope.

Paths in code spans below are relative to the repository root.

## Architecture and stack

The system uses:

- Backend: Python 3.12 managed with `uv`, FastAPI, and Uvicorn.
- Frontend: React, Vite, and `react-router-dom`.
- Storage: SQLite remains the local default; setting backend-only
  `DATABASE_URL` selects Supabase PostgreSQL through `psycopg`. The hand-written
  `backend/app/schema.sql` and `backend/app/schema_postgres.sql` define matching
  tables without an ORM. `backend/app/db.py` opens named-row connections and
  initializes the selected schema and seed rows idempotently. The PostgreSQL
  tables live in the private `news` schema.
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
  explicit aliases (custom teams use full names), not semantic classification.
  Secondary discovery categories count for inclusion and matching; primary
  display metadata stays. List/detail `subcategory_tags` describe source mentions.
  Internal excerpts, membership and publisher keys are never returned.
- Frontend: React Router provides preference-gated onboarding, a
  category-filtered headline feed, summary detail, and saved-article Profile routes. Vite reads the API
  origin from `VITE_API_BASE`; the feed polls every five seconds while empty or
  while any visible summary is pending, and every fifteen seconds otherwise.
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
  Tests need no Supabase credentials or running Ollama service.

The implemented data flow is:

`Independent RSS collection -> stored headlines -> category/interest-ranked REST feed -> requested extraction/AI -> saved summary/version`


## Recent browsing contracts

- Publisher and publication-date filters combine with saved interests and search
  before ranking and limits. `publisher` matches the exact source name with case
  ignored. `published_on` selects a UTC day; `published_from` and `published_to`
  are inclusive bounds. Reversed bounds return 422; dated filters exclude undated
  articles. `/api/publishers` lists enabled sources with stored articles eligible
  for the saved categories/interests, including secondary category discoveries.
- Feed filter drafts apply only on Apply. Clear restores publisher/date defaults
  and briefing order. Sort choices are newest and oldest; the initial Sort By
  placeholder represents briefing order. Search and applied filters survive
  summary navigation in app memory, not a full reload.
- Save is available on feed cards in every state and on summary details.
  `useSavedArticles.js` stores public title/source/URL in browser local storage.
  Profile lists originals and supports removal. It does not store summary text,
  provide accounts, or sync devices. Saved links survive article retention;
  backend details still require an existing completed article.
- Initial feed requests show NewsLoading. An empty unsearched list checks
  collection status; fetching, idle with no interest matches, unavailable, and
  failed polls remain distinct. Existing cards stay visible during background
  polling. A successful collection does not guarantee a narrow-interest match.

## Code and regression entry points

| Concern | Implementation | Relevant checks |
| --- | --- | --- |
| Startup and collection ownership | `backend/app/main.py`, `scheduler.py`, `ingest/collector.py` | `backend/tests/test_scheduler.py`, `test_collection.py` |
| Transport, identity, storage, catalog | `backend/app/ingest/http.py`, `identity.py`, `storage.py`, `catalog.py`, `sources.json` | `backend/tests/test_collection_http.py`, `test_collection.py`, `test_rss.py` |
| Extraction and summary output | `backend/app/ingest/extract.py`, `backend/app/summarize/` | `backend/tests/test_extract.py`, `test_prompt.py`, `test_hosted_ai.py` |
| Usage, versions, progress | `backend/app/summarize/usage.py`, `versions.py`, `backend/app/summary_progress.py` | `backend/tests/test_hosted_ai.py`, `test_summary_progress.py` |
| Storage and migrations | `backend/app/db.py`, `schema.sql`, `schema_postgres.sql` | `backend/tests/test_db.py`, `test_hosted_postgres.py`, `test_collection_postgres.py` |
| API, matching, ranking | `backend/app/routes/`, `backend/app/interests.py`, `ranking.py` | `backend/tests/test_api.py`, `test_interests.py`, `test_ranking.py`, `test_admin.py` |
| Navigation, preferences, feed, details | `frontend/src/App.jsx`, `api.js`, `pages/` | Colocated `*.test.jsx`, `frontend/e2e/news-flow.spec.js`, `news-loading.spec.js` |
| Tags, source opens, progress, typing | `frontend/src/components/` | Colocated component tests, `frontend/e2e/article-tags.spec.js`, `link-targets.spec.js`, `mobile-reading.spec.js` |
| Scroll and saved articles | `frontend/src/useStableFeedScroll.js`, `useSavedArticles.js`, `pages/Profile.jsx` | `frontend/src/useStableFeedScroll.test.jsx`, Feed/Detail tests, `frontend/e2e/news-flow.spec.js` |
| Launch, stop, reset | `scripts/start.sh`, `kill.sh`, `reset-feed.sh`, `backend/app/reset_feed.py` | `tests/test_start.sh`, `test_kill.sh`, `test_reset_feed.sh`, backend reset tests |

Tests listed here are entry points, not a requirement to run all of them or a
claim that every path has complete coverage. Follow the current
[verification policy](../AGENTS.md#verification-workflow).
