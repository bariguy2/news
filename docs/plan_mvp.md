# News Summary Service — Product Vision and Implementation Plan

Last documentation reconciliation: 2026-11-06 (no new runtime verification).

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
on 2026-10-21. Its technical contracts are maintained in architecture for future work.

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

The November 4 account extension adds optional Supabase Auth and database-owned
bookmarks, preferences and read status under application-owned user IDs.
The original shared rows remain for local development mode. Phase 3 now has
implementation in progress with account-isolation regressions awaiting CI and
user verification of the email sign-in flows. Collection uses the union of
account categories. New summaries use the requesting account's style snapshot
and published summaries stay shared. The later deployment, event-group and
native-mobile phases remain open. Current operating instructions are in README.

The original local mode remains single-user, with 18 reviewed RSS feeds and
shared preferences, read state, and published summaries across clients using the
same database. Hosting, native mobile, event groups, and source tabs remain open.
An independent collector checks due feeds every ten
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

PostgreSQL now performs feed matching/scoring in the database, uses bounded
page/schedule caches and a connection pool; browser polling pauses in hidden
tabs. See the [current architecture](architecture.md#postgresql-query-and-connection-behavior)
for these implemented changes and their verification limits.

Backend debugging now has rotating structured logs and bounded, read-only health
and article-filter explanations. See [diagnostic operations](../README.md#backend-logging-and-debugging).
These expose operation outcomes and known timings; they do not establish live
availability, queue latency or the five-minute source-to-feed target. Acceptance
for this addition remains tracked in AGENTS Current status.

The calendar keeps dated stories for today and the previous 30 UTC dates.
Selecting a past date automatically checks eligible TechCrunch and NASA archives.
Reading filters and daily counts treat either open as read. Independent timestamps
survive expiration by URL. The recent briefing remains 48 hours. The retained
rows still include extracted text when available for development comparisons.
CI verification is pending. Expanded publisher coverage remains future work.

Separate from archive browsing, readers can schedule Google Calendar follow-ups
from summaries and saved articles. Google handles reminders. Background sync
and in-app notifications remain outside this feature.

The Phase 3 news assistant supports conversation, filtered retrieval of stored
headlines and numbered references to search results or feed cards. Actions
such as bookmarks, summary requests, preferences and calendar writes remain future phases.
The assistant has no identity or credential management capability.

The current data path is:

`Selected-category concurrent RSS -> stored headlines -> category/interest-ranked REST feed -> requested extraction/AI -> saved summary/version`

The target conceptual path is:

`Worldwide English sources -> article deduplication -> event groups -> account-filtered headlines -> selected-article summary -> website/mobile`

## Implemented baseline references

The original local steps 0–11 and hosted-AI extension are implemented. Their
maintained contracts now live in [architecture](architecture.md), including
[storage](architecture.md#storage-contracts), [API](architecture.md#api-contracts),
and [baseline regression criteria](architecture.md#baseline-regression-criteria).
[README](../README.md) owns setup, commands, configuration, and user operation.
Use locked dependencies and the existing app; do not scaffold over it or restore
the removed Ollama SDK. Preserve private configuration.

Implementation does not close pending acceptance work. See the
[current status table](../AGENTS.md#outstanding-application-verification-carried-forward)
for affected revisions and required evidence. The one-article provider smoke test
is [historical evidence](development-history.md#hosted-ai-and-automated-comparison-steps-13-2026-10-21),
not the representative 30–50-article comparison or human review still required
for a provider-quality decision.

## Product delivery phases — partial implementation

This sequence bridges the current code to the agreed product. It is a planning
sequence, not a commitment to specific vendors, source counts, or release dates.
Each phase needs a scoped technical design and verified acceptance criteria before
being marked complete. Keep local development and existing data usable through
explicit migrations; preserve the working API where possible and document changes.

### Phase 1 — Broader, prompt, resilient headline collection

The scoped RSS collection and single-user preference-ranking revamp is delivered;
historical verification and scope decisions are recorded in
[development history](development-history.md#article-collection-plan-closed-after-scope-reduction-2026-10-27). Its
focused plan was deleted after the user removed the seven-day observation and
formal geographic coverage review from required scope. Neither check was
completed. The broader worldwide coverage and five-minute freshness targets
remain product goals, not verified guarantees. Accounts, event grouping, and
hosting retain their separate roadmap scope.

Extend `backend/app/ingest/collector.py`, `http.py`, `storage.py`, the source
catalog, and scheduling to support
worldwide English coverage from a larger, maintainable selection of free sources.
Choose acquisition methods after evaluating actual coverage, freshness, and
reliability; no paid news provider or earlier proposed feed catalog is selected.
Plan bounded fetches, independent failure recovery, and incremental visibility
so headline delivery does not wait for a slow source or summary batch.

The implemented collector and summary coordinator now run independently;
continue validating their isolation and resource bounds under representative load. Retain durable summary requests and accounting. Reassess
the 30-day calendar window for breaking-story updates, grouped reports, and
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

The [local admin dashboard and activity implementation](architecture.md#local-operator-dashboard-and-activity)
provides private local service-health reporting, bounded recovery controls and
anonymous aggregate activity, including foreground summary-viewing time.
Its scoped plan was closed after all four CI jobs passed on `9d709c7` in both
push and PR runs. The user removed separate live restart/recovery and overhead
checks from acceptance; those checks were not completed. AGENTS records run
evidence. Accounts, behavioral analytics and personalized ranking remain separate
future tasks. [Dashboard operations](../README.md#local-operator-dashboard) defines
measurements, privacy controls and limits.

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
