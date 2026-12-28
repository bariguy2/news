"""Local SQLite or hosted PostgreSQL connection and initialization helpers."""

import sqlite3
from threading import Lock
from time import sleep
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import DATABASE_URL, DB_PATH, DB_POOL_MAX_SIZE
from app.telemetry import timed, event


SCHEMA_PATH = Path(__file__).with_name("schema.sql")
POSTGRES_SCHEMA_PATH = Path(__file__).with_name("schema_postgres.sql")

from app.ingest.catalog import SOURCES, sync_catalog

STARTER_FEEDS = tuple((s['name'], s['url'], s['category']) for s in SOURCES)
_pool: ConnectionPool | None = None
_pool_lock = Lock()


def _connection_options():
    options = conninfo_to_dict(DATABASE_URL)
    options.setdefault("sslmode", "require")
    options.setdefault("connect_timeout", "10")
    return {**options, "row_factory": dict_row}


def _configure_connection(connection):
    connection.execute("SET search_path TO news, public")
    connection.commit()


def open_pool() -> None:
    """Start one bounded pool per API process, leaving CLI connections short-lived."""
    global _pool
    if not DATABASE_URL:
        return
    with _pool_lock:
        if _pool is not None:
            return
        pool = ConnectionPool(
            kwargs=_connection_options(),
            min_size=1,
            max_size=DB_POOL_MAX_SIZE,
            timeout=10,
            open=False,
            configure=_configure_connection,
            name="news-db",
        )
        try:
            pool.open(wait=True, timeout=10)
        except BaseException:
            pool.close()
            raise
        _pool = pool


def close_pool() -> None:
    """Release pool workers and sockets after API requests and jobs have drained."""
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


class ClosingConnection(sqlite3.Connection):
    """Finish the transaction and release the file on context exit."""

    def execute(self, query, parameters=()):
        with timed('database_query', quiet=True):
            return super().execute(query, parameters)

    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


class PostgresConnection:
    """Keep the existing positional-query interface across both databases."""

    def __init__(self, connection: psycopg.Connection, lease=None):
        self.connection = connection
        self._lease = lease

    def __enter__(self):
        if self._lease is None:
            self.connection.__enter__()
        return self

    def __exit__(self, *args):
        if self._lease is not None:
            return self._lease.__exit__(*args)
        return self.connection.__exit__(*args)

    def execute(self, query: str, parameters=()):
        # Application queries use ? bind markers; psycopg expects %s.
        with timed('database_query', quiet=True):
            return self.connection.execute(query.replace("?", "%s"), parameters)

    def commit(self):
        self.connection.commit()


DatabaseConnection = sqlite3.Connection | PostgresConnection


def write_transaction(operation):
    """Retry only short, database-only transactions; never replay network/AI work."""
    for attempt in range(3):
        try:
            with get_conn() as conn:
                if isinstance(conn, sqlite3.Connection):
                    conn.execute('BEGIN IMMEDIATE')
                else:
                    conn.execute("SET LOCAL lock_timeout = '2s'")
                    conn.execute("SET LOCAL statement_timeout = '15s'")
                return operation(conn)
        except (sqlite3.OperationalError, psycopg.errors.DeadlockDetected,
                psycopg.errors.SerializationFailure, psycopg.errors.LockNotAvailable) as exc:
            if isinstance(exc, sqlite3.OperationalError) and not any(
                word in str(exc).lower() for word in ('locked', 'busy')
            ):
                raise
            if attempt == 2:
                raise
            event('database_retry', attempt=attempt + 1, error_type=type(exc).__name__)
            sleep(0.05 * 2 ** attempt)


def get_conn(*, acquisition_timeout=None) -> DatabaseConnection:
    """Open the selected database with rows addressable by column name."""
    if DATABASE_URL:
        if _pool is not None:
            lease = _pool.connection(timeout=acquisition_timeout)
            with timed('database_acquire', quiet=True):
                return PostgresConnection(lease.__enter__(), lease=lease)
        with timed('database_acquire', quiet=True):
            options = _connection_options()
            if acquisition_timeout is not None:
                # libpq rounds connection timeouts below two seconds upward.
                options['connect_timeout'] = 2
            connection = psycopg.connect(**options)
        try:
            # The private schema is not exposed by Supabase's Data API.
            connection.execute("SET search_path TO news, public")
        except BaseException:
            connection.close()
            raise
        return PostgresConnection(connection)

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with timed('database_acquire', quiet=True):
        conn = sqlite3.connect(DB_PATH, factory=ClosingConnection,
                               timeout=5 if acquisition_timeout is None else acquisition_timeout)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Create the schema and insert required single-user defaults."""
    with get_conn() as conn:
        if DATABASE_URL:
            schema = POSTGRES_SCHEMA_PATH.read_text(encoding="utf-8")
            for statement in schema.split(";"):
                if statement.strip():
                    conn.execute(statement)
        else:
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(articles)")}
            if "read_at" not in columns:
                conn.execute("ALTER TABLE articles ADD COLUMN read_at TEXT")
            if "original_opened_at" not in columns:
                conn.execute("ALTER TABLE articles ADD COLUMN original_opened_at TEXT")
            if "requested_summary_style" not in columns:
                conn.execute("ALTER TABLE articles ADD COLUMN requested_summary_style TEXT")
            if "summary_version_id" not in columns:
                conn.execute("ALTER TABLE articles ADD COLUMN summary_version_id TEXT")
            for name in ('summary_requested_at', 'summary_request_id'):
                if name not in columns:
                    conn.execute(f'ALTER TABLE articles ADD COLUMN {name} TEXT')
            preference_columns = {row["name"] for row in conn.execute("PRAGMA table_info(preferences)")}
            if "focused_interests" not in preference_columns:
                conn.execute("ALTER TABLE preferences ADD COLUMN focused_interests TEXT NOT NULL DEFAULT '{}'")
            if "summary_style" not in preference_columns:
                conn.execute("ALTER TABLE preferences ADD COLUMN summary_style TEXT NOT NULL DEFAULT '{}'")

        # Preserve existing output with both sets of schema migrations in place.
        from app.summarize.versions import preserve_legacy
        preserve_legacy(conn)
        # Local opens predate the independent URL history. Never infer an
        # account owner or overwrite an earlier saved timestamp.
        conn.execute("""INSERT INTO local_article_state(article_url, read_at, original_opened_at)
            SELECT url, read_at, original_opened_at FROM articles
            WHERE read_at IS NOT NULL OR original_opened_at IS NOT NULL
            ON CONFLICT(article_url) DO UPDATE SET
                read_at = COALESCE(local_article_state.read_at, excluded.read_at),
                original_opened_at = COALESCE(local_article_state.original_opened_at, excluded.original_opened_at)
            WHERE (local_article_state.read_at IS NULL AND excluded.read_at IS NOT NULL)
               OR (local_article_state.original_opened_at IS NULL AND excluded.original_opened_at IS NOT NULL)""")

        if not DATABASE_URL:
            additions = {
                'feeds': {'catalog_key': 'TEXT', 'publisher_key': 'TEXT',
                          'language': "TEXT NOT NULL DEFAULT 'en'",
                          'regions': "TEXT NOT NULL DEFAULT '[]'",
                          'poll_seconds': 'INTEGER NOT NULL DEFAULT 120'},
                'articles': {'canonical_url': 'TEXT', 'discovered_at': 'TEXT', 'archived_day': 'TEXT'},
                'feed_fetch_runs': {'committed_at': 'TEXT'},
            }
            for table, fields in additions.items():
                existing = {row['name'] for row in conn.execute(f'PRAGMA table_info({table})')}
                for name, definition in fields.items():
                    if name not in existing:
                        conn.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
        conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_feed_catalog ON feeds(catalog_key)')
        conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_article_canonical ON articles(canonical_url)')
        sync_catalog(conn)
        from app.ingest.identity import canonical_url
        # Preserve colliding legacy rows. The oldest representative owns the key.
        for article in conn.execute('SELECT id, url FROM articles WHERE canonical_url IS NULL ORDER BY id').fetchall():
            key = canonical_url(article['url'])
            if key:
                conn.execute('''UPDATE articles SET canonical_url = ? WHERE id = ?
                    AND NOT EXISTS (SELECT 1 FROM articles WHERE canonical_url = ?)''',
                             (key, article['id'], key))
        conn.execute('''INSERT INTO article_discoveries
            (article_id, feed_id, observed_url, category, first_seen_at, last_seen_at)
            SELECT id, feed_id, url, category, fetched_at, fetched_at FROM articles WHERE 1 = 1
            ON CONFLICT(article_id, feed_id, observed_url) DO NOTHING''')
        conn.execute(
            """
            INSERT INTO preferences (
                id, selected_categories, onboarded
            ) VALUES (1, '[]', 0)
            ON CONFLICT(id) DO NOTHING
            """
        )
    from app.ingest.schedule import invalidate_schedule
    invalidate_schedule()
