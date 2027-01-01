# Local News Aggregator

> ⚠️ **Work in progress.** This is an early, single-user prototype under active
> development. Features, schema, and APIs may change, and it is not intended for
> production use.

A single-user news briefing that runs locally on Windows or macOS. It collects a curated set of
RSS feeds, extracts article text, creates shared FACTS and IMPACT summaries with
configurable hosted AI, and serves a category-filtered React interface.

## Working on this repository

[AGENTS.md](AGENTS.md) contains current development rules and verification policy.
[Architecture](docs/architecture.md) maps implementation and tests; the
[product roadmap](docs/plan_mvp.md) describes unfinished scope.

Six repository skills live in [.agents/skills](.agents/skills):
`news-repo-orientation`, `news-feature-change`, `news-debugging`,
`news-verification`, `news-change-review`, and `news-docs-maintenance`.
Use the [skill index](AGENTS.md#repository-skills) to select one primary workflow
and only the supporting skills needed. Documentation and skill audits use
`news-docs-maintenance`, including reviews without a code diff; review alone
does not authorize edits. In Codex,
invoke one by name, for example `$news-debugging`, or let the task select it.
Other agent hosts can read the linked `SKILL.md` directly when automatic discovery
is unavailable. Skills travel with the repository and contain no credentials.

## Command effects

Check this table before choosing an operating or diagnostic command. It describes
the current implementation, not permission to execute it. Commands using the
configured database can reach PostgreSQL: inspect the backend selector without
printing its value. Startup and CLI dotenv loading preserve already-exported
variables. Python CLI examples below run from `backend/`; shell scripts run from
the repository root.

| Command or action | Data and configuration effects | Network and process effects |
| --- | --- | --- |
| `python -m app.operator_auth` | Prompts for an operator password and prints a salted hash; no configuration files are changed. | No services, database access, or network calls. |
| `git diff --check`, syntax checks, skill manifest validation | Read files; Python compilation writes bytecode caches. No app initialization. | No app services or provider calls. See [static checks](#local-static-and-documentation-checks). |
| `python -m app.ingest.manage health` | Loads backend dotenv; queries the configured database without `init_db()`. SQLite connection can create a missing directory/file before the query fails. Use an existing initialized database. `--output` writes a report. | Connects to PostgreSQL if selected; no feed/model calls or background service. |
| `python -m app.ingest.manage verify` (optional `--extract-sample`) | Uses the source catalog, no database initialization/article writes; `--output` writes a report. | Contacts feeds and optionally an article; no AI calls or continuing service. |
| `python -m app.ingest.manage observe --database PATH --seconds N` | Forces SQLite at the explicit isolated path, initializes it, saves all-category preferences by default, collects and retains data. `--resume` reuses that observation database. | Live feed requests for the bounded observation; no AI. Collector workers close on exit. |
| `python -m app.summarize.manage usage` | Loads backend dotenv and calls `init_db()` before reading usage: can create/migrate/seed the configured database and archive legacy summaries. | May connect to PostgreSQL; no model calls or worker started. It is not a strictly read-only diagnostic. |
| `python -m app.diagnostics health` / `explain ARTICLE_ID` | Loads backend dotenv; reads an existing database in a read-only transaction. Never initializes storage or creates a missing SQLite file. | May connect to configured PostgreSQL; no feeds, models, migrations, workers or API requests. |
| `python -m app.summarize.manage regenerate ID` | Same initialization, then queues a replacement in the configured database. | No worker launched by the CLI; the running backend later extracts/generates and records usage. |
| `python -m app.summarize.benchmark export` | Initializes the configured database, then exports private stored source text to the requested file. | May connect to PostgreSQL; no model calls. |
| `python -m app.summarize.benchmark run` | Initializes the configured database, reserves/settles evaluation usage there, and writes comparison artifacts and a lock in the output directory. | Calls configured providers/evaluator; bounded foreground work. Separate output files do not isolate database accounting. |
| `scripts/start.sh` / manual Uvicorn startup | Initializes/migrates the selected database; resumes collection and pending summaries. Launcher loads backend dotenv; manual commands need the documented `--env-file`. | Starts continuing services and feed/model work. Launcher replaces tracked API/Vite processes and may start local Ollama. |
| `scripts/kill.sh` | Clears tracked API/Vite PID files; preserves stored data. | Stops tracked API/Vite services; preserves Ollama and untracked processes. |
| `scripts/reset-feed.sh` | Loads the configured backend, deletes articles and resets preferences transactionally, clears fetch state; retains summary history and accounting. | Stops tracked services, then relaunches and requests refresh after a successful reset; collection waits for onboarding. See [reset details](#macos) for failure behavior. |
| PostgreSQL article/publisher GET | First relevant reads may backfill private derived matching/ranking columns for new or changed source inputs; public fields remain unchanged. | Uses the selected PostgreSQL connection; no feed/model request. |
| API refresh, preferences save, summary request, read/source-open POST | Writes schedules, preferences, summary state, or timestamps to the backend. | Refresh/preferences can trigger feeds; summary requests can trigger extraction/AI. Read/source opens do not request AI. |
| `tests/test_start.sh`, `test_reset_feed.sh`, `test_kill.sh` | Use temporary fixtures/data; exercise real lifecycle scripts. | Spawn and clean temporary processes. These are executable integration checks, not syntax checks. |
| `scripts/setup-supabase-codex.sh` | Changes developer MCP/plugin configuration; no app database migration. `--help` only prints usage. | Runs installers and may require network/sign-in; not a diagnostic probe. |

See [collection diagnostics](#article-collection-and-diagnostics),
[AI operations](#ai-configuration-and-usage-safeguards), and
[comparison operations](#automated-groqgemini-comparison) for complete commands.

## Prerequisites

- Windows (PowerShell), or macOS with Homebrew
- Python 3.12 managed by `uv`
- Node.js and npm
- A Groq API key (default), or Gemini API key; Ollama is optional for local mode

On macOS, install uv:

```sh
brew install uv
```

Install project dependencies:

```sh
cd backend
uv sync --locked

cd ../frontend
npm ci
cp .env.example .env
```

Create `backend/.env` from `backend/.env.example` **only if it does not already
exist**, then set `GROQ_API_KEY`. Keep all AI keys on the backend. To use Gemini
instead, set `SUMMARY_PROVIDER=gemini` and `GEMINI_API_KEY`. Both keys are needed
for the optional comparison tool. Restart the backend after configuration changes.

Start with free-tier accounts; no paid subscription is required by the app.
Free quotas are limited, and the app cannot determine billing status from an API
key. Keep paid billing disabled in the provider dashboards if zero charges are
required. The app never upgrades accounts or falls back to another provider.

## Quick start

### Windows (PowerShell)

Use Python 3.12 managed by uv and the locked backend/frontend dependencies.
Open a new terminal after installation to refresh PATH.
For future dependency installs, run `uv sync --locked` in `backend` and
`npm.cmd ci` in `frontend`. Copy `frontend/.env.example` to `frontend/.env`
if the latter does not exist.

Run these commands in two separate PowerShell terminals from the repository root:

```powershell
# Terminal 1
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --env-file .env --log-config app/logging.json --no-access-log

# Terminal 2
cd frontend
npm.cmd run dev
```

Open [http://localhost:5173](http://localhost:5173). Stop each terminal's server
with Ctrl+C when finished. The existing `scripts/start.sh` and
`scripts/reset-feed.sh` are macOS/POSIX launchers; use the commands above on
Windows. WSL, Docker, Homebrew, and a separate SQLite installation are not
needed for this workflow.

Windows checks (only when local execution is explicitly requested under the
[agent verification policy](AGENTS.md#verification-workflow)): run `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
from `backend`; run `npm.cmd test`, `npm.cmd run build`, and
`npm.cmd run test:e2e` from `frontend`. The browser test uses installed Chrome
on either platform; `PLAYWRIGHT_CHROME_PATH` can override its location.

### macOS

Launch the complete app in the background from the repository root:

```sh
./scripts/start.sh
```

The script validates AI configuration, then starts the backend and frontend.
Hosted mode does not require or start Ollama. With `SUMMARY_PROVIDER=ollama`,
it starts Ollama only when its local service is unavailable.
It prints [http://localhost:5173](http://localhost:5173)
after both servers are ready and returns control to the terminal. Running it
again stops and replaces only the backend and frontend previously started by
the script; it never stops Ollama. It refuses to replace an untracked process
already serving port 8000 or 5173. Runtime PID files are written under `.run/`,
with service output under `logs/`.

The launcher loads `backend/.env` when it exists. A nonempty `DATABASE_URL`
selects Supabase PostgreSQL; otherwise the backend uses `data/news.db`.
Variables already exported in your terminal take precedence over the file.
The file is parsed as dotenv configuration, never executed as shell code.

The launcher requires dependencies to be installed and does not open a browser.
It runs Uvicorn without reload and Vite directly so saved PIDs identify the
application processes. AI configuration is checked before replacing services.
Backend dotenv credentials are not exported to Vite or Ollama. In local mode,
the launcher probes/starts Ollama at `localhost:11434`, independent of a custom
`OLLAMA_HOST`, and defaults `OLLAMA_NUM_PARALLEL` to three when starting it.
Install Ollama and pull the configured model separately.

Readiness requires two consecutive successful HTTP checks: `/api/categories`
for the API and `/` for Vite/Ollama. The loop waits 0.5 seconds between attempts,
with a one-second curl timeout. `START_BACKEND_WAIT_ATTEMPTS` and
`START_OLLAMA_WAIT_ATTEMPTS` default to 60; `START_FRONTEND_WAIT_ATTEMPTS`
defaults to 30. These are attempt limits, not strict total timeouts.
Application checks also verify the tracked PID is alive. Startup failure prints
the last 20 service log lines and exits nonzero. Earlier services may remain
running if a later step fails; use a subsequent launch or `scripts/kill.sh` to
stop tracked application processes. Startup/migrations are not rolled back.

Stop the backend and frontend started by the launcher:

```sh
./scripts/kill.sh
```

This stops only the processes recorded in `.run/backend.pid` and
`.run/frontend.pid`, leaving Ollama and stored data untouched. It exits quietly
when the app is already stopped and clears stale PID files. It waits up to five
seconds for graceful shutdown, then uses SIGKILL if needed. Manually started,
untracked servers must be stopped in their own terminals.

Reset all stored articles and onboarding preferences, then relaunch and trigger
an immediate pipeline refresh:

```sh
./scripts/reset-feed.sh
```

With account authentication enabled, account preferences, reading history and
bookmarks are retained. Collection resumes for saved account categories after
restart. The onboarding reset applies to the legacy single-user preferences.

This is a destructive full-feed reset of the **configured database**, including
Supabase when `DATABASE_URL` is set. It uses the same `backend/.env` and exported
variable precedence as the launcher. Every article is deleted and current
category selections are cleared in one transaction before the app restarts at
onboarding; feeds, summary-version history, and AI usage records are preserved.
History retains summary text and source URLs after article deletion. Reset is
not a complete data-erasure command and cannot reset the usage allowance.
A failed reset rolls back and does not relaunch the app. A PostgreSQL failure
never falls back to SQLite. A missing local SQLite database exits successfully
without creating it, relaunching, or posting refresh (tracked services have
already been stopped). The queued refresh does no feed work until you select
categories again.

Reset stops tracked application services and refuses deletion while an untracked
HTTP service responds on either application port. It calls `app.reset_feed`
through the backend Python environment; SQLite uses `BEGIN IMMEDIATE`, and
PostgreSQL uses its connection transaction. The reset also clears focused
interests and summary style, including compatibility with legacy preference
tables missing those columns. Read state disappears with article rows; retained
versions lose their article references and are not automatically reattached to
re-ingested URLs. Discovery records cascade with deleted articles. Fetch validators
and due state are cleared so an unchanged publisher feed can refill after the
next category selection; source definitions and operator enable flags remain. Repeating a reset on an empty article table is supported.

The database transaction is atomic, but the stop/reset/relaunch sequence is not:
a failed restart does not undo a completed reset. After relaunch, a fresh page
load shows onboarding. Only its final save starts selected-category ingestion;
with default settings, new headlines still require a summary request.

Use the manual commands below when active development requires backend reloads.

## Run locally

Hosted mode uses two local processes. Keep each command running in its own
terminal. Start the REST API and background pipeline:

```sh
cd backend
.venv/bin/uvicorn app.main:app --port 8000 --env-file .env --log-config app/logging.json --no-access-log
```

Start the web interface:

```sh
cd frontend
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). The frontend reads
`VITE_API_BASE=http://localhost:8000` from `frontend/.env`.

Onboarding has three steps. Choose broad categories, then optionally choose more
focused topics: business industries, sports and teams, technology subjects,
world regions, or science topics. Finally, choose how AI summaries should read.
Use the **+** at the end of a category's topic chips to add your own topic,
such as `Semiconductors` under Business. Type in the input chip and press Enter
or move focus away to keep the tag. Use the pencil to edit it, the **×** to
remove it, or Escape to cancel an edit. Each category allows up to 20 selected
topics, including presets.
Team choices include a short starting list and an **Add team** field.
**Back to categories** and **Back to topics** preserve current choices;
removing a category clears its details, and removing a sport clears its teams.
Only **Build my briefing** on the final screen saves and completes onboarding. A failed save keeps
the choices available for retry.

Detailed interests now **restrict the feed** within each selected category.
Choose any matching topic/industry/region, or a sport; choosing teams narrows
that sport to those teams. Multiple choices are alternatives, and a category
without detailed choices stays broad. Existing saved choices take effect on
the next feed request, without repeating onboarding or resetting articles. Existing users
are not forced through onboarding again. Reloading an unfinished onboarding
starts a fresh selection; there is no saved draft.

Matching uses whole words/phrases and explicit aliases in headlines and RSS
descriptions, including common team nicknames. It is a conservative text matcher,
not semantic classification: stories can be missed when the source does not name
the selected interest or a known alias. Custom tags and teams match their full saved phrase;
reports mentioning a selected team and its opponent can appear. Selecting a
region matches the places named in the report, not the publisher's location.
The filter runs before ranking and the result limit in all four sort modes,
alongside keyword/category search. Secondary feed-category discoveries count
for matching too; the original display category and attribution stay unchanged.
It never uses AI-generated text or private extracted text as evidence of a match.
No extra AI calls, database migration, new feeds, or ingestion changes are needed;
the available RSS coverage can leave a narrow selection empty. The UI explains
this state instead of filling it with unrelated news.

Article cards and summary headers retain the main category badge and now show
detected subcategory tags, such as **Basketball**, **Toronto Raptors**, or
**Cybersecurity**. Country tags such as **Canada**, **Japan**, and **United States**
can appear in every category when a supported country name or alias is mentioned.
Country names are preceded by flag emoji rendered with a [local flag font](frontend/public/fonts/README.md).
These badges describe the headline and visible RSS description. A Raptors–Celtics
report can show both teams.
Catalog tags work in broad category feeds too. The same matcher limitations
apply, so unrecognized wording can leave an article with only its main category.

The 25 suggested teams have locally stored published logos and primary colors.
Tags use a color tint with dark readable text; logos have a reserved slot to
avoid layout movement. Missing/custom logos fall back to initials while keeping
the full team name. These are passive labels, and do not introduce nested links
or new filtering controls. No external image request is made while reading.
[Asset provenance](frontend/public/team-logos/README.md) and the
[badge catalog](frontend/src/data/teamBadges.json) record sources and hashes.
This is a narrow addition of team identification marks; article photos remain
outside the current implementation.

Article list/detail responses add `subcategory_tags`, an array such as
`[{ "kind": "team", "label": "Toronto Raptors", "parent": "Basketball" }]`.
Kind is `topic`, `team`, or `country`. The parent identifies a team's sport.
Topic and country tags have a null parent. Country tags use a curated set of
names and aliases as display labels. They do not affect filtering or ranking.
The API returns text labels, and the frontend supplies the local logos and colors.
Source descriptions, extracted text, and partial summaries remain private.
Tags are computed on request without a schema migration or AI call.

`GET` and `POST /api/preferences` now include optional `focused_interests`, a
map from selected category to `{ "topics": [...], "teams": { "Basketball":
["Toronto Raptors"] } }`. Team keys must match selected Sports topics. A
category can have up to 20 topics, each sport up to 20 teams, and names up to
80 characters. Requests omitting this field remain valid and save an empty
map. Preferences use one JSON-text column with an empty-object default;
startup migrates existing SQLite and PostgreSQL tables without resetting
articles or onboarding. Resetting the feed also clears these details.

The final screen offers **Neutral**, **Conversational**, or **Analytical** tone;
**Brief**, **Standard**, or **Detailed** length; and **Bullet points**,
**Paragraphs**, or **Mixed** format. Mixed uses bullets for Facts and a paragraph
for Impact. A local illustrative preview types out Facts followed by Impact
with a blinking caret when choices change, without calling the model. The
completed layout is reserved to avoid shifting controls while text appears.
Screen readers receive the complete text; reduced-motion preferences show it
immediately. Summary style is used by the
configured AI provider for newly generated summaries and operator replacements.
Published summaries are shared and reused; a new preference does not rewrite
them. There is no reader regeneration button. Facts remain grounded and neutral
in all tones.
The model's wording, exact length, and adherence to the requested style may vary.

Preferences GET/POST adds `summary_style` with `tone`, `length`, and `format`.
Defaults are `neutral`, `standard`, and `paragraphs`; omitted or empty objects
use defaults, and invalid/unknown options return 422 before saving or queuing
work. SQLite/PostgreSQL store a separate JSON-text field with an empty-object
default and an idempotent startup migration. Feed reset restores default style,
including on legacy databases before migration. Each pipeline cycle snapshots
the saved style for its workers. Malformed stored styles fall back to defaults.
Hosted generation retains the configured provider output cap, including room
for reasoning; choosing a style never increases that cap or bypasses usage
reservations. In optional Ollama mode, the visible 256/512/768-token style
budget is capped by `OLLAMA_MAX_OUTPUT_TOKENS`. Streaming progress uses the
chosen style's visible-text estimate. Version provenance records the prompt
version and tone/length/format; comparisons made with the prior prompt version
require a new result directory. Facts and Impact markers remain
unchanged, and article details safely render plain paragraphs and simple lists
without interpreting model-provided HTML.

Collection starts with the backend, checks for due feeds every ten seconds, and
normally rechecks each healthy source after two minutes plus a small stagger.
Before onboarding it has no selected categories and does no feed work. Saving
preferences makes selected sources due, subject to retry/cooldown limits. Stories
older than 48 hours are excluded from normal RSS intake and the recent briefing; pending summary requests are protected from
retention until they finish or fail. Up to three requested
articles are extracted and summarized concurrently. Automatic generation is
off by default (`AUTO_SUMMARY_LIMIT=0`). Choose **Summarize** on an
article to queue it, or follow its original-source link. Untouched stories
remain waiting across refreshes and restarts. Failed summaries show a
**Retry summary** button. Existing queued summaries resume after restart.
While the tab is visible, the feed polls every five seconds while empty or while
a summary is pending, and every fifteen seconds otherwise. Feed and article
progress polls pause in hidden tabs and refresh immediately when the tab becomes
visible. Requests already in flight can finish; timers and visibility listeners
are cleaned up on navigation. Backend collection and summary processing continue.
A manual refresh can also be queued with:

```sh
curl -X POST http://localhost:8000/api/refresh
```

To request one summary through the API, use
`POST /api/articles/{id}/summarize`. Repeated requests reuse queued or completed
work. This processes queued articles without refetching feeds.

All clients read the same saved summary for an article. Opening it does not call
AI again. The public Summarize again action is removed and
`POST /api/articles/{id}/summarize?regenerate=true` returns 403. An operator can
queue a replacement from `backend/`:

```sh
.venv/bin/python -m app.summarize.manage regenerate 123
```

This queues work for the independent summary recovery job, which checks every
ten seconds in the default collection mode; it does not launch another worker. Successful replacements publish a new
immutable version and preserve earlier versions and read state. Failures keep
the old stored sections but use the existing failed-card/retry flow; pending or
failed details remain unavailable. Detail responses include `summary_version_id`.
Startup archives existing summaries as `legacy` with unknown model attribution.

The web feed requests `sort=briefing`: newer recency bands (0–2, 2–6, 6–24,
24–48 hours) precede older ones, and interest matches rank higher within a band.
Full team matches precede topic matches. A soft publisher limit promotes variety
when alternatives exist; undated articles follow dated ones. Summary completion
does not promote a card. Categories/search filter before ranking and the existing
50-result limit. The feed is a selection, not every collected article.

Publisher/date controls combine with saved interests and search before ranking
and the result limit. Publisher choices come from enabled sources with eligible
stored articles, including secondary category matches. Apply commits filter drafts;
Clear restores the default briefing order and clears publisher/date selections.
Publication dates use UTC: choose one day, an inclusive range, or either inclusive
bound. The API accepts `publisher`, `published_on`, `published_from`, and
`published_to`; reversed ranges return 422 and dated filters exclude undated rows.

Open **Article calendar** in the briefing and select a day to show articles
published on that UTC date. Use the arrows to browse months, **Today** to select
the current UTC date, or **All dates** to clear the publication date filter.
Selecting a calendar day replaces any date range and keeps search, publisher,
and sort choices.

The calendar shows stored stories immediately and automatically checks missing
archive coverage for the selected day. No fetch button is needed. The pilot covers
TechCrunch in Tech and NASA in Science through their public
[WordPress Posts endpoints](https://developer.wordpress.org/rest-api/reference/posts/#list-posts).
Source eligibility respects enabled feeds and selected categories and publisher.
Selecting a date shows stored results. Fetching saves new headlines for reuse by
readers whose interests match. Summaries are generated when requested.
The calendar names the sources checked and distinguishes incomplete coverage
from no matching headlines. A source archive can differ from its recent RSS feed.

The calendar grid shows dates only. Select **All**, **Unread** or **Read**
below the calendar for the selected day. Counts include all
matching stories, even beyond the first 50. Use **Show more articles** for more.
Opening a summary or the original counts as read once. The badges remain separate.
Local and account history survive article expiry and feed resets by exact URL.
History restores badges when a URL returns, not deleted article content.

Dated RSS and archive results stay available for today and the previous 30 UTC
dates, subject to pending-summary protection. The usual briefing stays recent. Failed lookups
can be retried after a short wait or the publisher's requested cooldown.
Resetting the feed clears archived results and their lookup status.

The API also accepts `sort=recent` for newest publication order and `sort=oldest`
for oldest first; both keep undated articles last. Omitting `sort` retains
completed-first ordering for older clients. While browsing, cards keep their
relative order through polling; Open summary becomes available in place and new
arrivals append below. A new visit, reload, or search applies fresh ranking.

Opening a summary preserves your feed search and place for return through
**Your briefing** or browser Back. After fresh results load, the opened article
is restored to its previous screen offset even if its rank changed, with scroll
clamped to the available page. If it is no longer in the results, the old scroll
position is used instead. Summary pages open at the top. Clearing/changing the
search clears the old position. This view state stays in memory within the open
app; a full page reload resets it, and no article data is cached for restoration.

While reading the feed, background changes to card height also preserve the
first visible headline's screen position. This covers completion indicators,
progress/error panels and other card layout changes. Touch, wheel and keyboard
scrolling take priority, as does resizing the viewport. Corrections are instant
and stop at the available scroll bounds; if the anchored article disappears,
the feed picks a new visible anchor without jumping back to the old article.

On phone-sized screens, summary details use wider reading space, a smaller
headline, 17px body text with comfortable paragraph/list spacing, and a less
indented Analysis panel. Back navigation has a 44px minimum touch target, and
the original-source button wraps long provider names without horizontal scroll.
First-open typing and saved read status work as before.

Standalone feed/source/back links use at least 44×44 CSS-pixel targets following
[WCAG 2.2 Target Size (Enhanced), SC 2.5.5](https://www.w3.org/WAI/WCAG22/Understanding/target-size-enhanced).
Back and Read original links include clickable padding at every screen size;
neighboring actions wrap as needed and show visible keyboard focus.

Use **Search articles** at the top of the feed to find fetched stories in your
selected categories. Search ignores letter case and matches a literal phrase
in titles, sources, categories, RSS excerpts, and available FACTS/IMPACT summaries.
Results update after a short typing pause; **Clear search** restores the feed.
Search does not fetch new articles or request AI summaries. The API accepts
`GET /api/articles?category=Tech&q=quantum`; filtering happens before the
existing 50-result limit, so matches outside the latest 50 stories can appear.
Extracted full article text is not searched or returned.

### News assistant

Open **Assistant** beside Profile. Selecting a suggestion sends it immediately
and preserves any draft. For typed questions, press Enter or Send. Searches
return up to five stories within your saved interests.
Try **Show me yesterday's unread articles**, then **Only from TechCrunch** or
**Show the second one**. Say **the first story in my feed** to refer to the
briefing instead. Article cards link to originals and existing summaries.

Search uses the briefing's literal keyword matching and publication dates in
UTC. A date or range can cover today and the previous 30 days. Missing stored
results do not imply complete coverage. **View day in calendar** applies the
search, publisher, reading and sort filters to the briefing and starts its
usual eligible archive check. The calendar includes all saved categories.
Chat searches stored news and cannot change your preferences.

Use **Save** or **Summarize** on a result, or type **Save the second one**,
**Summarize it** or **Show my saved articles**. Clear single-story commands
use the existing reader controls directly. Bookmark removals, batches (up to
five stories) and model-suggested actions require a separate confirmation.
Review the titles before confirming. Each story is processed independently.
Completed summaries open through **Open summary**. Requesting one does not mark
it read. A saved link that no longer matches a feed card can still be opened
or removed. Find the headline in search to request a summary if available.

The browser keeps up to 30 exchanges in memory until you leave the briefing,
reload or sign out. Closing the panel preserves the conversation. Each model request
shares your question, the selected calendar date if any, and up to six prior
exchanges with Groq. Result cards and feed contents stay out of the prompt. Avoid entering
secrets or personal details. The application does not save transcripts.

The backend uses `GROQ_API_KEY` and `GROQ_MODEL` (default `openai/gpt-oss-120b`)
independently of the selected summary provider. Restart the backend after
configuration changes. Set `CHAT_ENABLED=false` to disable requests. The shared
`CHAT_DAILY_BUDGET_USD` defaults to 1 USD in estimated charges per UTC day,
separate from monthly summary and evaluation allowances. Per backend process
the limits are 10 attempts per reader and 60 total per rolling minute, with
four concurrent requests. Local mode counts as one reader.

### Briefing loading states

The briefing shows an animated loading screen while its first request is pending.
Selecting a date uses the same panel with **Fetching articles** and the UTC date.
Stored stories replace the placeholders while archive checks continue.
If the list is empty and selected sources are queued or fetching, **Gathering
your headlines** stays visible with placeholder cards until stories arrive.
The existing five-second empty-feed poll checks both articles and collection
status; it reveals the first available stories immediately on that poll rather
than waiting for every source. Once collection is idle, the usual empty-interest
message appears. Searches show their own no-match result, and visible articles
stay on screen during background polls. Failed empty-feed requests offer retry;
unknown collection status is explained without claiming a fetch is active.
Animations stop for reduced-motion preferences.

`GET /api/collection-status` returns only `status`: `fetching` when selected,
enabled sources are in flight or eligible for the next collector tick, `idle`
otherwise, or `unavailable` if the independent collector is not running (including
legacy mode). It respects retry schedules and publisher cooldowns, never starts
a fetch itself, and returns no source URLs, article contents, or credentials.

Completed article cards show a **Summary read** badge and a softer headline
color after you open their summary. Opening the original source (including
middle-click or Ctrl-click) leaves the summary unread and does not suppress its
first-open typing animation. Here, Summary read means the summary was opened;
the app does not measure reading completion. The first-open timestamp is stored
in the selected database and survives refreshes and restarts. If saving fails,
the summary remains usable and offers a retry message.
`POST /api/articles/{id}/read` records the first open idempotently; headline and
detail responses include nullable `read_at`. Startup adds this column to
existing SQLite and PostgreSQL tables without clearing articles or preferences.
This is still a single-user app: the read state is shared by clients using the
same database and is removed when its article is purged or the feed is reset.
Earlier timestamps are preserved: previous source opens and summary opens were
not recorded separately, so existing completed-article marks cannot be reliably
reclassified. Incomplete cards never display the Summary read badge.

Original-source links now record a separate **Original opened** badge, on both
feed cards and summary details. Normal, keyboard, Ctrl/Cmd-click and middle-click
opens save the first `original_opened_at` timestamp without changing `read_at`
or requesting a summary. The badge means the external source was opened, not
that its reading was completed. Saving happens without delaying the new tab;
if it fails, the source stays usable and a separate save retry is offered.
`POST /api/articles/{id}/original-opened` is idempotent and works for every
summary state. List/detail responses include nullable `original_opened_at`;
startup adds it to existing SQLite and PostgreSQL databases without resets.
This shares the same single-user persistence and retention as summary reads.
Earlier original opens were not captured separately and cannot be backfilled.

Use **Save** on any feed card or summary detail to retain its title, publisher,
and original URL. Open the **Profile** dropdown in the briefing and select
**Saved Articles** to see the list, follow original links, or remove bookmarks.
Use **Manage Interests** for categories, topics and teams. **Settings** shows
the active profile and edits summary style. **Connected Services** offers
Google Calendar setup. Signed-in readers can **Sign Out** on this device from the menu.
Bookmarks survive feed retention and keep the original link. Summary text and
read indicators are stored separately.

**Google Calendar follow-ups** are available from a summary or saved article.
Choose **Follow up**, set a future local time and open a 15-minute draft.
Select the calendar and reminder in Google and save there. The draft URL
includes the headline, publisher and original URL, which can appear in browser history.

For optional direct creation, enable the Google Calendar API in a Google Cloud
project, configure the OAuth consent audience and test users, and create a Web
application OAuth client with the exact frontend JavaScript origin (for example
`http://localhost:5173`). Set `VITE_GOOGLE_CLIENT_ID` in `frontend/.env` to the
public client ID only and restart Vite. Never put a client secret in Vite.
Use **Profile → Connected Services → Connect Google Calendar**. The first direct
save creates **News Follow-ups** with events requesting a 10-minute popup reminder.
End session, reload, sign out or token expiry clears the tab connection. This
leaves events and the Google grant intact. Revoke access in your Google Account.
Another browser or cleared site storage may result in a new follow-up calendar.

Opening an unread summary plays the onboarding-style typing effect in both
Facts and Analysis at the same time. Each section has its own duration.
The saved read timestamp prevents replay
on later visits or reloads. The first animation continues while read status
is saved; once finished, the full text stays visible. Reduced motion shows
everything immediately. The layout is reserved while typing, and screen
readers receive complete text. This is a display effect on the saved summary;
it does not request AI again.

Each requested article has its own progress bar. Queued articles start at 0%,
reading the article starts at 2%, and streamed model output advances an
**Estimated** percentage from 10% up to 95%. A valid two-section response moves
to Saving at 99%; **100% is reserved for a successful database commit**. Failed
attempts stop below 100% and retain the Retry summary action. Untouched articles
have no bar. Completed cards show Summary ready and 100%.

On narrow screens (up to 44rem), feed cards use smaller headings and tighter
spacing while retaining the full headline. Completed cards replace their
horizontal bar with a circular 100% indicator beside the Open summary action.
Active and failed summaries keep their horizontal progress bars. Summarize
and Read original share a row when space permits, with at least 44px-high
touch targets; the original-source name remains in the card's metadata.

Estimates update every second while pending, alongside the processing stage
and elapsed processing time.
When progress confirms completion, the card immediately enables **Open summary**
without waiting for the feed's separate five-second refresh. Confirmed failures
likewise enable retry immediately. Progress polling stops on either final state.

The bar's fill glides to each reported percentage with an 800 ms ease-out
transition. Reduced-motion preferences disable this animation. This visual
transition does not create additional model progress or advance past the latest
reported value.

The generation estimate uses emitted visible characters against a 2,048-character
target; hidden reasoning is excluded. This target is separate from token limits.
It cannot know the final output length or remaining time: the bar may pause or
jump as stages complete and is explicitly labeled estimated. Format retries
change the stage without decreasing the estimate. It does not advance from a
timer while the model is stalled. Progress-request failures offer Retry progress.

`GET /api/articles/{id}/progress` returns only stage, percentage, elapsed_seconds
and estimated. It does not expose article text or partially generated summaries.
Tracking lives in memory for the current single-process backend. After a
restart, persisted pending work resumes from a fresh estimate; completed and
failed states remain authoritative in the database.

## Backend logging and debugging

`scripts/start.sh` configures metadata-only JSON logs in `logs/backend.log`.
Each file is limited to 5 MiB, with five backups (`backend.log.1` through `.5`).
Existing entries survive restarts until rotation removes the oldest backup.
The supported file-logging setup has one backend process; do not combine it with
Uvicorn `--workers` or `--reload`. The direct-start commands below/above use the
same `app/logging.json` configuration.

Set `NEWS_LOG_LEVEL=DEBUG`, `INFO` (default), `WARNING`, or `ERROR` in
`backend/.env`, then restart the backend to apply it. `NEWS_LOG_FILE` optionally
selects another file; use an absolute path. Configuration does not require a
database migration or a new dependency.

Normal logs include startup/shutdown, pending work dispatch, summary requests,
extraction/fallback, AI attempts/retries, validation outcomes, and committed summary
and feed results. Successful publication is recorded only after its transaction
commits. Feed events include inserted/duplicate/rejected/changed counts and the
next polling/backoff delay. Request and database operations taking at least one
second produce warnings; ordinary request/query timings are DEBUG-only to reduce
polling noise. Query timing measures `execute`, not later cursor consumption;
stage timings cover the wider operation.

Use `article_id` to connect summary requests and processing across restarts.
Each processing attempt has a new `operation_id`, copied into worker threads;
`attempt_id` joins to existing AI accounting and `run_id` to feed fetch history.
Routed responses include a generated `X-Request-ID`; an unhandled failure before
response headers may leave that ID available only in the log. Response duration ends when
the body is sent, before background summaries run. The request ID connects API
events, while article identity connects later/recovered background work. A
pending-work dispatch after backend startup shows durable work being picked up;
it does not prove the worker is still running at a later time.

Logs omit article bodies, prompts, model output, raw URL/query/header values,
SQL text/parameters, and exception messages. Unstructured library logs keep only
their logger, line, severity and safe exception locations. This intentionally
limits third-party error detail. Logging write failures do not fail article work;
a fixed stderr notice identifies unavailable logging without printing the failed
record. Logging is diagnostic evidence, not a durable audit or job queue.

The launcher separately appends bootstrap stderr/stdout to
`logs/backend-startup.log`, retaining one backup when that file reaches 1 MiB at
the next launch. It is for pre-configuration startup errors, not the structured
event stream; inspect it locally before sharing. A custom `NEWS_LOG_FILE` changes
the event destination, but the launcher's failure tail still uses the default
path. No service restart is implied by changing logging files or configuration.

From the repository root:

```sh
tail -F logs/backend.log
rg '"article_id": 123' logs/backend.log*
rg '"level": "(WARNING|ERROR)"' logs/backend.log*
```

From `backend/`, use these read-only operator reports:

```sh
.venv/bin/python -m app.diagnostics health
.venv/bin/python -m app.diagnostics explain 123
.venv/bin/python -m app.diagnostics explain 123 --publisher "BBC News" --published-from 2026-11-01
```

`health` reports selected/enabled source state, pending/failed article counts,
20 pending article IDs, up to 20 recent feed failures and AI non-success attempts,
and fetch-to-commit timings from up to 200 runs in the last 24 hours. Reserved AI
attempts may be active or interrupted; they are not automatically failures. Source
rows are capped at 200 and truncation is reported. Stored state cannot establish
current worker liveness, queue wait time, or source-to-feed freshness; those remain
explicitly unknown. SQLite work has a five-second query progress deadline;
PostgreSQL uses a five-second statement and one-second lock timeout.

`explain` checks one stored article against saved categories and detailed interests,
including secondary discovery categories. Optional `--category` (repeatable),
`--publisher`, `--published-on`, `--published-from`, `--published-to`, and `--q`
represent the feed filters being investigated. Search retains the API's existing
search semantics; interest matching uses only source headline/RSS text. The report
returns reason codes without printing article text or saved detailed interests.
Passing these filters does not guarantee placement within the page limit or the
browser's existing card order. An empty saved category selection explains the
empty UI; direct API callers can choose different category parameters. Neither
command starts the app, requests a summary, contacts feeds, or changes data.

Regression coverage lives in `test_telemetry.py`, `test_diagnostics.py`, and the
existing scheduler/collection/PostgreSQL suites. Application execution belongs to
GitHub CI. Launcher history checks in `tests/test_start.sh` remain separate from
CI, as described in [coverage limits](#ci-coverage-limits).

## Article collection and diagnostics

The reviewed catalog is `backend/app/ingest/sources.json`: 18 feeds from 12
publishers across World, Tech, Sports, Business, and Science. Catalog metadata
records intended coverage and review notes; it is not a measurement of every
article's location. Existing feed IDs and operator-disabled flags survive startup.
The catalog includes additional BBC/Guardian sections, ScienceDaily, Al Jazeera,
and DW. Publisher-specific usage limitations need reassessment before public or
commercial deployment; the app remains a local single-user prototype.

The lifespan-owned collector fetches up to eight sources concurrently (two per
origin), with connection/read timeouts, a 20-second overall request deadline,
a 5 MiB decoded response cap, and at most five redirects. HTTP(S) destinations
and redirects are checked against private/local addresses. Article extraction
uses the same bounded download policy before trafilatura; failure still falls
back to the saved RSS excerpt. DNS checks do not constitute a hardened public
arbitrary-URL proxy; public feed submission is unsupported.

Each source publishes through a short transaction independently of AI workers.
ETag/Last-Modified conditional requests avoid downloading unchanged feeds.
Retries, publisher cooldowns, and the next check time persist across restarts.
For PostgreSQL, the collector and empty-feed collection status share a compact
30-second source-schedule snapshot. A single query includes category choices,
enabled feeds, validators, due times and shared-host cooldowns. Eligibility is
recomputed against the current clock on every access, so known due times are
not postponed until the snapshot expires. Concurrent readers share a load.
Preferences, manual refresh, publication (including 304/backoff responses),
feed reset and database initialization invalidate after their transactions.
Publication still checks selection/enabled/URL/category against live locked
rows, combining its preference, feed and state reads into one query. Writers
never use the cached snapshot to decide database updates. External SQL or
another process's changes are observed after expiry on the next access;
collection still dispatches on its normal ten-second tick. Failed snapshot
reads are retried, never cached as an empty/idle result. SQLite uses the same
combined query without caching, preserving immediate local edits.

Summary recovery keeps its ten-second interval and immediate request dispatch.
Its pending-work/style join needs one query when idle and starts no workers
when there is no work. It does not read category preferences for explicit
summary requests or cache the durable pending queue. Retention remains every
five minutes. These changes reduce redundant reads rather than slowing the jobs.

Manual refresh coalesces requests, respects a 30-second minimum gap, and cannot
bypass failure backoff or Retry-After. Partial feeds publish usable entries but
retain a degraded status and do not adopt new cache validators.

Headlines, provenance, validators, and source state commit together; a failed
transaction leaves the source eligible for retry without skipping unseen entries.
Fetch-to-commit telemetry is a separate nullable diagnostic write, so a reporting
failure cannot undo publication. Parsing runs off the event loop with bounded
input, but an already-running parser thread cannot be forcibly cancelled.

Canonical identity removes fragments, default ports, and an explicit list of
tracking parameters. It preserves unknown parameters, path spelling, and distinct
publisher reports. Original URLs and feed/category discovery records remain.
Category filtering includes secondary feed membership; the public `category`
field remains the primary display category. Legacy collisions preserve both
article rows; new matches use the oldest canonical representative. Existing
article text/summaries are not silently overwritten by publisher corrections.
The default collector looks up stored IDs and saves source sightings in batches
of up to 150 entries. It reuses those IDs for repeats and attempts article inserts
for unmatched links. Database uniqueness also handles links inserted by a
concurrent fetch. Repeated sightings update the last-seen time and continue to
count toward duplicate and changed-entry diagnostics.

Storage adds `feed_fetch_state`, `feed_fetch_runs`, and `article_discoveries`.
Run diagnostics retain seven days. Dated articles retain 30 UTC days after publication.
Undated stories expire after 48 hours. Existing extracted text remains attached
to retained articles. No extraction or AI request is needed to browse a day. Pending work
keeps its existing protection.
Summary versions and AI usage retain their existing history. Only one backend
process may own collection and summary work. Shutdown drains in-flight writes
and summaries and leaves undispatched requests pending for restart.

`COLLECTION_CONCURRENCY=8` controls fetch slots independently of AI workers.
`COLLECTION_MODE=resilient` is the default. For rollback, stop the backend, set
`COLLECTION_MODE=legacy`, and restart; this restores the earlier 30-minute
collection/summary coordination and its freshness limitations. Keep the additive
schema/data. Do not run both modes against the same database. Before applying
startup migrations to important data, take a database backup and verify that
it can be restored to separate storage.

Run these commands from `backend/`:

```sh
# Live source and representative extraction checks; no article/AI writes.
.venv/bin/python -m app.ingest.manage verify --extract-sample --output ../.run/feed-check.json

# Query health in an existing initialized database (loads backend/.env).
.venv/bin/python -m app.ingest.manage health

# A separate SQLite observation database, all categories, and no AI calls.
.venv/bin/python -m app.ingest.manage observe --database ../.run/observation.db --seconds 180 --output ../.run/observation.json

# Optionally resume that isolated observation for another bounded run.
.venv/bin/python -m app.ingest.manage observe --database ../.run/observation.db --resume --seconds 180 --output ../.run/observation.json
```

Observation refuses the default application database and existing files unless
`--resume` is supplied. Use only a separate observation database with `--resume`.
The process must stay running for the requested duration; it closes workers and
connections on exit. It does not host the website or make the service available
while the machine is asleep. Reports distinguish fetch-to-commit durations from
unknown publisher availability and unmeasured browser visibility. The
five-minute source-to-feed target remains unverified by a short successful
observation. The seven-day observation and formal geographic coverage review
were removed from this release's required scope at the user's request. Operating
diagnostics remain available; the broader [product roadmap](docs/plan_mvp.md)
still defines the worldwide coverage and freshness goals.

## AI configuration and usage safeguards

`SUMMARY_PROVIDER=groq` uses `openai/gpt-oss-120b`; `gemini` uses
`gemini-3.5-flash-lite`. Set `GROQ_MODEL` or `GEMINI_MODEL` to change models.
Custom models require explicit `*_INPUT_USD_PER_MILLION` and
`*_OUTPUT_USD_PER_MILLION` prices. Default rates are based on the
[Groq model list](https://console.groq.com/docs/models) and
[Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing).
These rate cards need updating when provider prices change.

`AI_MONTHLY_BUDGET_USD=5` and `AI_EVAL_MONTHLY_BUDGET_USD=1` are separate monthly
**list-price-equivalent usage allowances**, not subscriptions, actual invoice
amounts, or paid-tier opt-ins. Even free calls count against them. Set either to
zero to block hosted calls for that scope. Reservations are committed before
every attempt, including retries, so concurrent calls cannot reserve beyond
the allowance. Reported input/output usage settles reservations; output includes
reasoning tokens. Interrupted calls or missing usage retain the conservative
reservation. Accounting survives resets/restarts and uses UTC calendar months.
These estimates cannot guarantee an invoice amount, particularly if provider
prices change; provider billing settings remain authoritative.

Defaults: 6,000 source characters, 2,048 hosted output tokens including reasoning,
60-second request timeout, at most two attempts, and three concurrent calls per
process. Configuration is documented in `backend/.env.example`. Quota (429) and
credential errors stop an article attempt without retry or provider fallback.
Other transient/format failures have bounded retries; every attempt is recorded.
View persisted usage from `backend/`. This command initializes the configured
database before reporting; see [command effects](#command-effects):

```sh
.venv/bin/python -m app.summarize.manage usage
```

Amounts are integer nanodollars (`used_nano / 1e9` gives estimated USD). The
`ai_attempts` table records provider/model, prompt version/hash, tokens, latency,
outcome and estimated charge without storing credentials or reasoning text.
Summary history and usage currently have no automatic retention limit.

Run one backend process; pipeline coordination and progress are process-local.
This remains a single-user prototype, without authentication, per-user quotas,
distributed job claims, or public deployment controls.

For local generation, set `SUMMARY_PROVIDER=ollama`, install Ollama, pull
`llama3.1:8b`, and start `ollama serve` before manual API startup. The macOS
launcher handles starting its service. Local calls use the same interface and
record zero estimated cost; no automatic fallback to Ollama occurs.

## Automated Groq/Gemini comparison

One application is enough: the offline runner sends the same frozen source text
to both providers without changing published summaries. From `backend/`:

```sh
.venv/bin/python -m app.summarize.benchmark export --output ../data/evaluations/cases.json --limit 40
.venv/bin/python -m app.summarize.benchmark run --input ../data/evaluations/cases.json --output ../data/evaluations/run-1
```

Both benchmark subcommands initialize the configured database first. Export
therefore may migrate/seed storage before reading; run records evaluation usage
in that same selected database. An output directory alone does not isolate
accounting. See [command effects](#command-effects).

Export samples stored text across categories, falling back to RSS excerpts, and
refuses to overwrite the input. It may export fewer cases if insufficient usable
text exists. Aim for 30–50 representative articles before deciding on quality.
The default evaluator is Groq GPT-OSS 20B with candidate order swapped. It scores
source faithfulness, coverage, clarity, and grounded impact. It can be biased or
wrong and is not an external fact checker. Use `--judge none` to skip judging or
`--judge gemini` / `--judge ollama` for the selected provider's configured model.

The runner saves `manifest.json`, `results.json`, and `report.md`, including
valid-output rate, latency, token/cost totals including retries, order-consistent
preferences, flagged cases, and a small review sample. Check flagged cases and
the sample against their sources before selecting a provider; switching is
always explicit. Automated checks reduce review, but cannot prove factual truth.

Calls are paced 30 seconds apart (`--pause-seconds`), use the separate evaluation
allowance, and pause on budget/quota/credential limits (CLI exit 2). Resume the
same command after resolving the limit; successful calls are reused. Input,
model, price, prompt, or evaluator changes require a new output directory.
Other terminal failures remain saved; use a new run to retest them. After a
crash, remove `running.lock` only after verifying its process has exited.
Artifacts contain source text and stay under ignored `data/evaluations/`.

Likes/dislikes tied to summary versions, user accounts, and public hosting are
follow-up work; this change lays the foundation without adding those features.

By default, runtime data stays in the ignored `data/news.db`. To store it in
Supabase Postgres, create a Supabase project and copy its **Session pooler**
connection URI from the project's Connect panel into an ignored `backend/.env`
file as `DATABASE_URL=...`. Use the URI exactly as supplied by Supabase, with
your database password filled in; keep it out of `frontend/.env`, Git, and chat.
The backend uses TLS by default. The Session pooler is the suitable option for
this persistent FastAPI process when a direct IPv6 connection is unavailable.
The transaction pooler is not supported because the backend selects a private
schema for each connection.

The API reuses a small pool of PostgreSQL client connections. It keeps one
ready connection and grows to four by default. Set `DB_POOL_MAX_SIZE` in the
backend environment to adjust the maximum per API process. Requests wait up to
ten seconds for an available connection. The database context commits or rolls
back before returning it to the pool. FastAPI closes the pool after background
jobs drain on shutdown. CLI tools use direct connections and SQLite keeps its
existing connection lifecycle. After pulling this change, run
`uv sync --locked` in `backend/` to install the locked pool dependency, then
restart the API.

PostgreSQL applies detailed-interest matching and ordinary feed ordering before
the page limit. In briefing mode it computes recency bands and interest scores,
then returns only compact IDs/publisher metadata for the publisher-diversity
step. Only the selected page's headline fields and RSS excerpts are downloaded
for display tags. Discovery categories stay inside the query. Publisher choices
use the same matching rules and download only the distinct publisher names.
There is no arbitrary newest-N cutoff before matching or ranking.

Four private, rebuildable columns on `articles` preserve the existing Python
HTML/Unicode normalization and timestamp parsing. The additive startup migration
creates them without changing articles or summaries. The first relevant read
normalizes missing/edited source inputs in batches of 200 and bulk-saves the
results. Subsequent reads do not download those inputs again. A versioned
checksum detects title/excerpt/publication edits, including external SQL changes.
The initial backfill is a one-time transfer, not an immediate egress refund.
These derived columns are never returned by public list/detail APIs. SQLite
retains its existing schema and Python matching/ranking path.

For PostgreSQL-backed feeds, selected pages are cached in memory for up to
30 seconds, with up to 32 query variants. Keys include the saved detailed
interests, browsing filters, ordering and page limit. Tags are calculated from
the selected page on each request. Ranking ages with the cache's bounded
freshness. API writes, collection,
automatic summary queuing, summary completion/failure and retention invalidate
the snapshots after commit. Concurrent identical requests share one load.
The cache stores internal page inputs, and public lists retain their existing
field restrictions. SQLite reads keep their existing behavior.

Each backend process owns its cache. Writes from another running backend,
operator command or direct SQL become visible within the 30-second expiry.
When integrating the separate account feature, personal state must be applied
after the shared snapshot and account preferences must remain in its query key.
GitHub's backend job now starts a disposable PostgreSQL 17 service and sets
`NEWS_TEST_POSTGRES_URL` for the real-SQL parity and transfer checks (and existing
optional PostgreSQL checks). It uses connection-local temporary tables, never
Supabase credentials or production data. Normal local runs still skip these
checks unless that dedicated test URL is explicitly configured.

On Windows, copy `backend/.env.example` to `backend/.env`, replace the commented
placeholder with the real URI, and start the API from `backend/` with:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --env-file .env --log-config app/logging.json --no-access-log
```

On macOS, add `--env-file .env` to the manual Uvicorn command from `backend/`,
or use `./scripts/start.sh`, which loads the file automatically. Restart the API
after changing the file. The frontend and
Ollama commands do not change. FastAPI initializes the private `news` schema,
its tables, RLS, and starter feeds on first connection. A new Supabase database starts
with empty articles and onboarding preferences; existing SQLite articles are not
automatically copied. The local database remains available when `DATABASE_URL`
is absent. Keep the database URI on the backend only.

If a project with the Supabase Data API disabled repeatedly reports that
`pg_pgrst_no_exposed_schemas` is missing, apply the documented workaround on
that project. It points PostgREST at the empty `pgrst_no_exposed_schemas`
schema. Keep that schema empty and reset the role override before enabling
the Data API again. [Supabase workaround and rollback steps](https://supabase.com/kb/troubleshooting/schema-pg_pgrst_no_exposed_schemas-does-not-exist)

## Optional Codex Supabase tools and skills

For agents, the [Supabase decision table in AGENTS.md](AGENTS.md#supabase-skills-and-mcp)
explains when to load each external skill, when MCP is useful, and how to handle
unavailable integrations. The repository's feature-change, debugging, and
verification skills link to that shared guidance; installation is not required
for unrelated frontend or SQLite-only work.

With Codex CLI and Node.js/npm (`npx`) on your PATH, run from the repository
root in Bash (macOS/Linux, or Git Bash on Windows):

```sh
./scripts/setup-supabase-codex.sh
```

This repeats the two commands verified in the user's Codex setup: registering
`supabase` with the requested MCP feature list, then running
`npx plugins add supabase-community/supabase-plugin`. The plugin includes the
`supabase` and `supabase-postgres-best-practices` skills. Complete any browser
sign-in and installation prompts, selecting Codex if asked. Both prerequisites
are checked before setup, and a command failure stops the script.

Fully quit and reopen Codex afterward. Run `codex mcp list` to check registration,
then ask Codex to list Supabase projects using MCP to verify access. This is
developer-tool setup, separate from the app's `DATABASE_URL` configuration.
The script uses the installers' current versions and interactive behavior;
it does not pin plugin releases or automatically restart Codex.

References: [Codex MCP registration](https://developers.openai.com/learn/docs-mcp)
and [Supabase plugin and included skills](https://github.com/supabase-community/supabase-plugin).
The plugin's upstream instructions also describe bundled MCP registration;
this helper preserves the explicit registration that worked in this environment.

## Account sign-in and database bookmarks

For accounts, set these backend-only settings in `backend/.env`.

```dotenv
AUTH_MODE=supabase
SUPABASE_AUTH_URL=https://YOUR_PROJECT_REF.supabase.co
SUPABASE_PUBLISHABLE_KEY=YOUR_PUBLIC_PUBLISHABLE_KEY
```

Set matching public settings in `frontend/.env`, then restart both dev servers.

```dotenv
VITE_SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
VITE_SUPABASE_PUBLISHABLE_KEY=YOUR_PUBLIC_PUBLISHABLE_KEY
```

Supabase Authentication must allow email/password sign-in. Add
`http://localhost:5173` and `http://localhost:5173/reset-password` to
Authentication → URL Configuration → Redirect URLs. Email confirmation stays
enabled. Configure an SMTP provider in Supabase before opening registration to
consumers. The built-in email service has delivery restrictions and rate limits.

Supabase Auth owns credentials and sessions. FastAPI verifies bearer access
tokens through the Auth user endpoint and maps the provider identity to an
application-owned account UUID. Every account starts with fresh preferences and
read status. Existing single-user rows are retained separately.
The app uses the same REST API and private database schema for personal data.
Changing the article database can leave Auth running on the original project.
A future Auth migration can remap issuer/subject to the same account IDs.
Keep the original Auth project active until a separate authentication migration.

Accounts own `account_preferences`, `account_article_state` and `bookmarks`.
Bookmarks retain title, publisher, URL and save time independently of article
retention. Profile offers an explicit browser-bookmark import. Successful writes
are idempotent, and a failed import retains the browser copy for retry.
The feed reset command retains account preferences, personal state and bookmarks.
Collection uses the union of account category choices. New summaries use the
first requesting account's style snapshot and completed summaries remain shared.

With authentication settings omitted, `AUTH_MODE=local` retains the original
single-user development API and a shared database bookmark list.
Use `AUTH_MODE=supabase` for account access. Missing provider settings in that
mode prevent startup. The frontend requires both public Auth settings to show
sign-in. Never use a secret or service-role key in frontend settings.
Unit tests and Chrome fixtures use isolated local configuration or mocked Auth,
with dedicated regressions for two-account isolation and rejected credentials.

## Verify

For AI-agent work, the [current verification policy](AGENTS.md#verification-workflow)
delegates backend/frontend suites, Chrome E2E, and production builds to GitHub CI.
Do not run those locally unless the user explicitly requests it again. The
commands below are operating reference for authorized local execution; static
review and `git diff --check` remain the default local checks.

### Local static and documentation checks

For documentation-only work, inspect the changed Markdown and run the whitespace
check from the repository root:

```sh
git diff --check
git diff --name-only
git diff -- '*.md'
```

Confirm every changed path is Markdown when the request is Markdown-only. Inspect
untracked files separately with `git status --short`; `git diff` omits them.
Read the working-tree files for untracked/new documents. For staged changes,
also inspect `git diff --cached --check` and `git diff --cached -- '*.md'`.

Validate edited skills with the existing skill-creator validator when available.
Resolve `NEWS_SKILL_CREATOR_DIR` to its directory from the host's current skill
catalog; it is not a repository path. For example, after setting that variable:

```sh
python3 "${NEWS_SKILL_CREATOR_DIR:?Set this to the installed skill-creator directory}/scripts/quick_validate.py" .agents/skills/news-docs-maintenance
```

Repeat for each edited skill. The validator requires Python with PyYAML; use an
already available interpreter/dependency, without installing tools implicitly.
If unavailable, report that limitation and inspect YAML name/description, directory
name, supported fields, and unfinished placeholders manually. Manifest validation
does not check links or establish correct workflow decisions.

For links and scope, use this review procedure:

1. Enumerate relative Markdown links in changed files, including hidden `.agents`
   skills. Resolve each target relative to the containing file; check the target
   exists and each fragment matches its rendered heading or explicit anchor.
2. When moving or renaming a heading, search Markdown for its old path/fragment
   with `rg -n -F --hidden --glob '*.md' --glob '!node_modules/**' --glob '!.git/**'`
   followed by the literal reference and the relevant documentation directories.
   Update inbound references, including skill links. Inspect preserved historical
   references before deciding whether they need a navigation correction.
3. Check referenced source/test paths and compare command claims with source and
   `.github/workflows/ci.yml`. Resolve abbreviated architecture paths within their
   named subsystem. Confirm lasting decisions and acceptance criteria survived moves.
4. Walk through a review-only request, a Markdown-only edit, a CI-evidence request,
   and an application fix. Confirm the primary skill, edit boundary, and allowed
   checks are clear. These are static walkthroughs, not independent agent tests.

There is no repository-wide documentation/link validator or CI documentation job
at present. State which links and files were checked rather than claiming an
unavailable automated check ran. External URLs require separate verification
when their current contents are relevant.

For source changes in other sessions, existing non-executing syntax commands
include `python -m compileall -q app tests` from `backend/` (using its installed
interpreter), `bash -n scripts/start.sh` from the root, and
`node --check frontend/src/api.js`. Choose only affected files; invoke `bash -n`
separately for each shell file. Python compilation writes caches but does not
import/start the app. Node's check does not parse JSX; do not substitute a Vite
build or start a server to perform a local JSX check under the current policy.
These checks cannot establish behavior, database correctness, or integration.

### Application and integration execution reference

The following commands are for authorized execution, not part of a documentation
review. Shell lifecycle checks start temporary processes; live feed/provider and
PostgreSQL checks need their own scoped environment and data. The backend/frontend,
Chrome and build restriction above remains in force.

Backend tests:

```sh
cd backend
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m compileall -q app tests
```

On macOS, check the launcher, reset, and stop scripts from the repository root:

```sh
/bin/bash tests/test_start.sh
/bin/bash tests/test_reset_feed.sh
/bin/bash tests/test_kill.sh
```

These use temporary services and data. The backend suite also includes opt-in
PostgreSQL reset and hosted-AI storage tests: with `NEWS_TEST_POSTGRES_URL` set privately in your
environment, run `.venv/bin/python -m unittest discover -s tests -p
'test_reset_feed_postgres.py'` from `backend/`. They use connection-local temporary
tables, leaving the application's `news` tables untouched. Use the pattern
`test_hosted_postgres.py` for budget settlement, version migration and retention.

Frontend component and production-build checks:

```sh
cd frontend
npm test
npm run build
```

The Playwright test starts an isolated real API and Vite server, uses the local
Google Chrome installation, and does not touch `data/news.db`:

```sh
cd frontend
npm run test:e2e
```

If Chrome is installed elsewhere, set `PLAYWRIGHT_CHROME_PATH` to its executable
before running the browser test. When ports 8000 or 5173 are already occupied,
set `NEWS_E2E_BACKEND_PORT` and `NEWS_E2E_FRONTEND_PORT` to unused ports.

## Automated checks on GitHub

`.github/workflows/ci.yml` runs on every branch push, on pull request creation,
updates and reopening, and through the Actions tab's **Run workflow** button.
Local commits trigger it after they are pushed. It reports four separate checks:

- **Backend tests**: locked Python 3.12 dependencies, unit/API/pipeline tests,
  real PostgreSQL parity/storage checks, and Python compilation.
- **Frontend tests**: locked npm dependencies and Vitest.
- **Production build**: the Vite production build.
- **Chrome E2E**: isolated FastAPI/Vite servers and the real Google Chrome flow.

Open a commit's checks, a PR's **Checks** tab, or the repository's **Actions** tab
to see the tested commit and each job's logs. The browser job uploads
`chrome-e2e-results` for seven days, including its HTML report, screenshots and
failure traces when available. Pushes to an open PR can produce both a push run
and a PR run; the PR run checks the proposed merge with the base branch.
Backend and frontend jobs also retain `backend-test-output` and
`frontend-test-output` artifacts for seven days, including output from failed
tests. Capturing output preserves the test command's failure exit status.

CI uses temporary SQLite data, disposable PostgreSQL 17 for backend integration
checks, and controlled external-service responses. It
needs no `.env` files, Supabase credentials or local Ollama service. Live model
and hosted-database checks remain separate integration checks. A concise PR
test plan can reference the CI results and describe any manual checks.

To prevent merges when CI fails, a repository administrator can configure
protection for `main` to require these four checks. The workflow itself reports
results; it does not configure branch protection.

### CI coverage limits

These limits come from `.github/workflows/ci.yml` and the test fixtures, not a
claim about the latest run. A green result covers only the jobs and tests that
actually executed for that SHA.

| Check | Current execution | Evidence still needed |
| --- | --- | --- |
| SQLite backend, frontend, build, Chrome | Four configured CI jobs; controlled external-service responses and isolated SQLite. | Inspect the tested SHA, push/PR merge context, run URL and relevant job outcomes. |
| PostgreSQL integration | Backend CI provisions PostgreSQL 17 and sets `NEWS_TEST_POSTGRES_URL`, enabling dashboard, feed-query and existing hosted/collection/reset checks. Local runs without that variable still skip them. | Inspect actual job outcomes for the tested SHA. Dashboard tests exercise complete initialization and RLS in a disposable schema; other fixtures use temporary tables and omit schema creation/RLS statements. CI does not prove deployed permissions. |
| Launcher/reset/stop shell suites | `tests/test_start.sh`, `test_reset_feed.sh`, and `test_kill.sh` are not invoked by current CI. | Separate authorized lifecycle execution and verified process cleanup on the intended platform. |
| Documentation and skills | No CI job for manifests, links, anchors, or workflow routing. | [Local documentation checks](#local-static-and-documentation-checks), reporting their actual scope. |
| Live feeds, models, Supabase, setup helper | Ordinary CI does not establish current external availability, provider quality, freshness, or fresh-machine setup. | Explicitly scoped live checks with isolated data/accounting and recorded environment. |

For unresolved work, update the [acceptance status table](AGENTS.md#outstanding-application-verification-carried-forward)
with affected revision, needed check, evidence link, and closure condition. An
uninspected run stays uninspected; a skipped, queued, or cancelled check is not a
pass. Documenting a coverage gap does not close it or change the pipeline.


## Local operator dashboard

Open `/admin` in the existing local React app. This route is independent of reader
onboarding and preferences. It provides Service health and Activity views plus
explicit, reviewed recovery actions. It is not an external uptime monitor and
cannot monitor a sleeping computer. An already-open page marks a failed/timed-out
report as unavailable, retaining previous observations as stale. No paid monitoring
service, reader accounts, Supabase Auth, or Realtime subscription is required.

Operator access is disabled until a password hash is configured. From `backend`,
run the interactive helper (it prompts without echoing the password):

```sh
.venv/bin/python -m app.operator_auth
```

Copy its `NEWS_ADMIN_PASSWORD_HASH=...` output into private `backend/.env` and
restart the backend through the normal launcher when ready. The helper only
produces a salted scrypt hash; it does not edit configuration, start services or
contact a database. Use at least 12 characters. Never put the password/hash in
frontend environment variables. This implementation has not configured a private
password on your behalf.

The server checks operator authentication on every `/api/operator/*` report or
action. Sessions use HttpOnly, SameSite=Strict cookies, expire after eight hours,
and are invalidated by backend restart or password-hash changes. Mutation requests
also require the configured local Origin and a session CSRF token. Login attempts
are limited to five per minute. Loopback client/Host checks reject remote use;
the Vite proxy forwards the actual peer for this check. Do not expose this service
through a remote proxy. Remote deployment and account-based admin authorization
require a separate design.

Vite proxies `/api/operator` and `/api/activity` to `VITE_API_BASE` (default
`http://localhost:8000`), keeping these cookie-bearing requests same-origin. Use
consistent `localhost` or `127.0.0.1` hosts for frontend and backend and set
`FRONTEND_ORIGIN` for a non-default frontend address. Production/preview hosting
of this dashboard is not configured by this change.

### Dashboard measurements and actions

Reports refresh every 15 seconds while visible, pause in hidden tabs and use a
five-second server report cache. Client requests time out after ten seconds.
Windows are **today UTC**, the last seven UTC calendar days, or the last thirty
UTC calendar days, including today. Today is partial. These are not rolling
24/168/720-hour windows. Recent failure samples are separately labeled as the
last 24 hours. Tables and failure samples are bounded; raw logs and article
content are not exposed.

- Database status means the bounded report queries succeeded. It does not prove
  worker health or external provider availability.
- Worker observations record real loop/dispatch/publication checkpoints, tied to
  the current backend instance. Old-instance or missing measurements are unknown.
  Idle checkpoints expire after 60 seconds, running collector checkpoints after
  90 seconds, and running summary checkpoints after 20 minutes. These are
  diagnostic thresholds, not generation deadlines or automatic cancellation.
  A stopped collector task/scheduler is reported unavailable. There is no
  independent process monitor or promise of recovery from arbitrary deadlocks.
- Source rows distinguish selected, inactive, disabled, unknown, cooldown,
  degraded and overdue sources. A selected source more than 60 seconds past its scheduled
  attempt is overdue. Existing backoff and publisher cooldowns remain enforced.
- Pending and failed counts describe currently retained articles. Processing
  counts require recent current-instance stage evidence. The oldest pending
  request uses durable timestamps recorded with each new queue transition.
  Legacy pending rows retain unknown request times. Recovery does not invent
  their original request time; initial queue timing is counted once per request.
- Timing cards show average measured queue wait, extraction, generation and
  committed result-save duration (including unsuccessful outcomes), with sample counts. The generation chart uses
  daily averages, leaving unmeasured days blank. AI attempt outcomes/spending use
  existing accounting; automatic retry counters start with this instrumentation.
  Current-month budgets include reservations and list-price estimates even for
  free-tier calls. These are not provider invoices.
- Refresh requests respect selection, retries and cooldowns. Source enable/disable
  changes persist across initialization and never delete stored articles.
  Failed-summary retries accept at most 20 explicit article IDs, coalesce pending
  work, preserve completed summaries and respect existing generation budgets.
  An action is accepted/scheduled, not guaranteed to have repaired the problem.
  Action IDs and results are retained for seven days to deduplicate retries.
  A confirmation step previews the affected source or article IDs before sending.

New operational measurements use bounded best-effort writes: pool acquisition
waits at most 100 ms, lock waits 100 ms, SQLite write work has a 500 ms progress
limit, and PostgreSQL statements have a 500 ms timeout. A
standalone PostgreSQL connection outside the pooled server uses libpq's minimum
two-second connection timeout. The main article/AI transaction remains authoritative;
measurement failures cannot roll it back or request regeneration. Missing samples
and the last in-process telemetry write failure are exposed. An unresolved warning
remains until each affected reporting path commits a subsequent measurement;
unrelated successful writes and skipped observations cannot establish recovery.
After recovery, the warning becomes an expandable history notice retaining the
failure time. Refresh report is read-only: it neither acknowledges failures nor
restores missing samples. Recovery status bypasses the five-second aggregate cache.
This status history is process-local and starts afresh after a backend restart.
Historical counts
are recorded aggregates, not an inferred uptime percentage. Coverage before this
instrumentation or during collection failure is unavailable. Existing diagnostics
continue to work without starting this dashboard.

### Anonymous activity and summary viewing time

`NEWS_ACTIVITY_ENABLED=1` enables anonymous activity recording by default; set it
to `0` to reject activity collection server-side. The reader footer explains the
measurement and provides a browser-local opt-out. Opt-out clears queued events and
requests deletion of that session's detailed data; already aggregated totals
remain. Failed deletion is retried on the next reader visit while opted out;
otherwise detail expires under normal retention.
No activity is recorded merely by visiting `/admin`.

| Measurement | Definition and limits |
| --- | --- |
| Session | Random server-issued browser cookie, shared across tabs; expires after 30 minutes without a meaningful action. Separate browsers/devices are separate sessions, not verified people. |
| Recently active | A deliberate reader navigation, accepted summary request, completed-summary open or source open within five minutes. Polling, session establishment and duration uploads do not extend activity. |
| Daily active sessions | Distinct active session IDs within each UTC day. Daily counts must not be added and labeled distinct monthly users. |
| Summary requests | Accepted reader API requests, classified as newly queued, already pending or already completed. Operator recovery and automatic provider retries are separate. |
| Summary opens | Successful entries into completed-summary views, attributed to immutable summary versions. Repeated deliberate visits count; duplicate delivery/rerenders do not. |
| Source opens | Deliberate source-link activations from feed, summary or saved Profile links, including repeated opens. These do not imply reading, dissatisfaction, AI requests or summary-read state. |
| Summary viewing time | Foreground, focused time after completed output is displayed, including its presentation animation. Hidden/unfocused pages, loading and generation waits are excluded. |

Viewing time is sent in ten-second increments, with a final best-effort flush on
leaving. Delayed ticks over 15 seconds are dropped to avoid counting sleep. The
server caps increments and serializes elapsed-time accounting per session to
avoid overlapping tabs multiplying time. A view crossing UTC midnight is counted
as two daily measured segments; averages are per measured segment. Source-site
reading time cannot be measured. An unattended foreground page can overestimate
attention; a crash or failed delivery can lose time. This is **not reading
completion**. Passive viewing does not keep a session active indefinitely.

The transport is bounded to 20 events per batch, with a bounded in-memory retry
backlog (entries expire after 60 seconds) and a 120-event/minute session limit.
Action times are server receipt times, so small delivery delays remain possible. Background activity requests do not
block the reader API or source links. The Web Locks API serializes initial
session establishment across supporting browser tabs; without it, simultaneous
first visits can briefly create separate sessions. Client reports are
observations, not trustworthy evidence for billing or identity.

Detailed operational/activity events and action records are eligible for deletion
after seven days; aggregate totals after thirty UTC calendar days. A five-minute
scheduler job performs bounded cleanup independently of dashboard visits, selecting
at most 1,000 expired records per table per pass (session deletion also cascades to
its remaining details). A backlog can take multiple passes; failed cleanup is
reported through the telemetry warning and retried. Article purges
remove current request snapshots but retain aggregate counts; summary versions
identify expired articles without copying their text into activity tables.
Existing summary-version and AI-accounting retention is unchanged. Anonymous
aggregates contain no session identifiers. Activity records contain no names,
emails, IP addresses, search queries, full URLs, or article text.

This does not implement behavioral analytics, impressions, feedback, user
profiles, personalized ranking or training-data collection. Account integration
must replace anonymous identity deliberately; historical sessions must not be
silently represented as verified account history.

### Dashboard verification

`backend/tests/test_dashboard.py` covers authorization, action deduplication,
source backoff, reporting failures/staleness, queue/restart identity, session
activity, overlapping views, opt-out and retention. The PostgreSQL variant creates
and removes a uniquely named schema in the configured **test** database, exercises
complete schema initialization and RLS enablement, and checks default PUBLIC
grants. It does not inspect live Supabase roles or deployed permissions.

Frontend regression tests cover route independence, action review, stale reports,
hidden polling, foreground timing, sleep and opt-out. `frontend/e2e/dashboard.spec.js`
uses the existing isolated fixture server and its public test-only password.
It checks both dashboard views at 320/390/430/1280px, expanded chart tables and
keyboard scrolling. Its activity flow stubs reader-bootstrap preferences within
that browser, exercises real activity APIs and verifies the shared server's
preferences remain unchanged for subsequent onboarding tests. Reader target-size
coverage includes the activity-privacy disclosure.
Activity viewing uses its own article fixture and checks that the reading-flow
article's read/source-open timestamps stay unchanged. Keyboard focus-ring checks
enter scroll regions with Tab rather than assuming programmatic focus implies
keyboard input.
Application suites/builds remain CI-only. Record actual tested SHA and job results;
static checks do not establish performance, browser behavior or live availability.
The existing four CI jobs automatically discover the dashboard backend tests
(including their PostgreSQL variant), dashboard/activity frontend tests and
dashboard Chrome flows, and build the frontend. No separate paid service or live
credentials are needed. Backend API coverage includes an unresolved reporting
failure, repeated read-only refreshes, an unrelated successful write and recovery
after a committed write, while retaining the earlier failure time.

As agreed on 2026-11-08, separate worker stop/restart, overhead measurement and live
reporting-recovery checks are not prerequisites for closing the dashboard plan.
They remain unverified limits, rather than successful checks. Closure requires
the four CI jobs to pass on the relevant revision; live permissions and external
service availability are outside this automated acceptance.
