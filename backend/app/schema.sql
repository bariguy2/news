CREATE TABLE IF NOT EXISTS feeds (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    catalog_key TEXT,
    publisher_key TEXT,
    language TEXT NOT NULL DEFAULT 'en',
    regions TEXT NOT NULL DEFAULT '[]',
    poll_seconds INTEGER NOT NULL DEFAULT 120,
    enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY,
    feed_id INTEGER NOT NULL REFERENCES feeds(id),
    url TEXT NOT NULL UNIQUE,          -- dedup key
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    category TEXT NOT NULL,            -- denormalized from feed at ingest time
    published_at TEXT,
    archived_day TEXT,
    fetched_at TEXT NOT NULL,
    raw_excerpt TEXT,
    canonical_url TEXT,
    discovered_at TEXT,
    extracted_text TEXT,
    extraction_ok INTEGER NOT NULL DEFAULT 0,
    summary_facts TEXT,
    summary_impact TEXT,
    summary_status TEXT NOT NULL DEFAULT 'pending',  -- unrequested|pending|done|failed
    summary_requested_at TEXT,
    summary_request_id TEXT,
    original_opened_at TEXT,
    requested_summary_style TEXT,
    read_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_published_day ON articles(SUBSTR(published_at, 1, 10));
CREATE INDEX IF NOT EXISTS idx_articles_category ON articles(category);

CREATE TABLE IF NOT EXISTS local_article_state (
    article_url TEXT PRIMARY KEY,
    read_at TEXT,
    original_opened_at TEXT
);

CREATE TABLE IF NOT EXISTS archive_fetches (
    day TEXT NOT NULL,
    feed_id INTEGER NOT NULL REFERENCES feeds(id) ON DELETE CASCADE,
    state TEXT NOT NULL CHECK (state IN ('running', 'complete', 'limited', 'failed')),
    retry_at TEXT NOT NULL,
    claim_token TEXT NOT NULL,
    PRIMARY KEY (day, feed_id)
);

CREATE TABLE IF NOT EXISTS preferences (
    id INTEGER PRIMARY KEY CHECK (id = 1),   -- single-row table
    selected_categories TEXT NOT NULL,        -- JSON array string
    onboarded INTEGER NOT NULL DEFAULT 0,
    focused_interests TEXT NOT NULL DEFAULT '{}',
    summary_style TEXT NOT NULL DEFAULT '{}'
);

-- Retained across feed purges/resets for attribution and future feedback.
CREATE TABLE IF NOT EXISTS summary_versions (
    id TEXT PRIMARY KEY,
    article_id INTEGER REFERENCES articles(id) ON DELETE SET NULL,
    article_url TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    input_hash TEXT,
    facts TEXT NOT NULL,
    impact TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_summary_versions_article ON summary_versions(article_id);

-- Usage is independent of article retention. Amounts are integer nanodollars.
CREATE TABLE IF NOT EXISTS ai_budgets (
    period TEXT NOT NULL,
    scope TEXT NOT NULL,
    used_nano BIGINT NOT NULL DEFAULT 0 CHECK (used_nano >= 0),
    PRIMARY KEY (period, scope)
);
CREATE TABLE IF NOT EXISTS ai_attempts (
    id TEXT PRIMARY KEY,
    period TEXT NOT NULL,
    scope TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    reserved_nano BIGINT NOT NULL,
    charged_nano BIGINT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    reasoning_tokens INTEGER,
    estimated INTEGER NOT NULL DEFAULT 1,
    elapsed_ms INTEGER,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_attempts_period ON ai_attempts(period, scope);

CREATE TABLE IF NOT EXISTS feed_fetch_state (
    feed_id INTEGER PRIMARY KEY REFERENCES feeds(id),
    next_fetch_at TEXT NOT NULL,
    etag TEXT,
    last_modified TEXT,
    effective_url TEXT,
    last_attempt_at TEXT,
    last_success_at TEXT,
    failure_count INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    http_status INTEGER,
    cooldown_until TEXT
);
CREATE INDEX IF NOT EXISTS idx_feed_due ON feed_fetch_state(next_fetch_at);
CREATE TABLE IF NOT EXISTS feed_fetch_runs (
    id TEXT PRIMARY KEY,
    feed_id INTEGER NOT NULL REFERENCES feeds(id),
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    committed_at TEXT,
    outcome TEXT NOT NULL,
    http_status INTEGER,
    bytes_received INTEGER NOT NULL DEFAULT 0,
    parsed_count INTEGER NOT NULL DEFAULT 0,
    inserted_count INTEGER NOT NULL DEFAULT 0,
    duplicate_count INTEGER NOT NULL DEFAULT 0,
    rejected_count INTEGER NOT NULL DEFAULT 0,
    changed_count INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_feed_runs_time ON feed_fetch_runs(finished_at);
CREATE TABLE IF NOT EXISTS article_discoveries (
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    feed_id INTEGER NOT NULL REFERENCES feeds(id),
    observed_url TEXT NOT NULL,
    category TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    PRIMARY KEY (article_id, feed_id, observed_url)
);
CREATE INDEX IF NOT EXISTS idx_discovery_category ON article_discoveries(category, article_id);

-- Local operator reports. No content, credentials, or verified user identities.
CREATE TABLE IF NOT EXISTS dashboard_workers (
    name TEXT PRIMARY KEY, instance TEXT NOT NULL, state TEXT NOT NULL, observed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dashboard_requests (
    article_id INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
    cycle_id TEXT NOT NULL, requested_at TEXT, operation_id TEXT, instance TEXT NOT NULL,
    stage TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dashboard_events (
    id TEXT PRIMARY KEY, observed_at TEXT NOT NULL, metric TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '', value BIGINT NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_dashboard_events_time ON dashboard_events(observed_at);
CREATE TABLE IF NOT EXISTS dashboard_totals (
    day TEXT NOT NULL, metric TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '',
    samples BIGINT NOT NULL DEFAULT 0, total BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY(day, metric, subject)
);
CREATE TABLE IF NOT EXISTS dashboard_actions (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, target TEXT NOT NULL,
    outcome TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dashboard_actions_time ON dashboard_actions(created_at);
CREATE TABLE IF NOT EXISTS activity_sessions (
    id TEXT PRIMARY KEY, started_at TEXT NOT NULL, last_action_at TEXT NOT NULL,
    last_duration_at TEXT NOT NULL, has_activity INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_activity_sessions_time ON activity_sessions(last_action_at);
CREATE TABLE IF NOT EXISTS activity_views (
    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES activity_sessions(id) ON DELETE CASCADE,
    version_id TEXT NOT NULL, created_at TEXT NOT NULL, duration_ms BIGINT NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_activity_views_session ON activity_views(session_id);
CREATE INDEX IF NOT EXISTS idx_activity_views_time ON activity_views(created_at);
CREATE TABLE IF NOT EXISTS activity_events (
    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES activity_sessions(id) ON DELETE CASCADE,
    observed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_activity_events_session ON activity_events(session_id, observed_at);
CREATE INDEX IF NOT EXISTS idx_activity_events_time ON activity_events(observed_at);
CREATE INDEX IF NOT EXISTS idx_articles_summary_status ON articles(summary_status);
CREATE INDEX IF NOT EXISTS idx_ai_attempts_created ON ai_attempts(created_at);

-- Account IDs belong to this application and can survive an auth-provider move.
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (issuer, subject)
);
CREATE TABLE IF NOT EXISTS account_preferences (
    account_id TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    selected_categories TEXT NOT NULL DEFAULT '[]',
    onboarded INTEGER NOT NULL DEFAULT 0,
    focused_interests TEXT NOT NULL DEFAULT '{}',
    summary_style TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS account_article_state (
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    article_url TEXT NOT NULL,
    read_at TEXT,
    original_opened_at TEXT,
    PRIMARY KEY (account_id, article_url)
);
CREATE TABLE IF NOT EXISTS bookmarks (
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    article_url TEXT NOT NULL,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    saved_at TEXT NOT NULL,
    PRIMARY KEY (account_id, article_url)
);
CREATE INDEX IF NOT EXISTS idx_bookmarks_saved ON bookmarks(account_id, saved_at DESC);
