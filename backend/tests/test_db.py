import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app import db
from app.main import app


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "nested" / "news.db"
        self.db_path_patch = patch.object(db, "DB_PATH", self.db_path)
        self.db_path_patch.start()
        self.database_url_patch = patch.object(db, "DATABASE_URL", None)
        self.database_url_patch.start()

    def tearDown(self) -> None:
        self.database_url_patch.stop()
        self.db_path_patch.stop()
        self.temp_dir.cleanup()

    def test_context_closes_connection_and_rolls_back_errors(self) -> None:
        db.init_db()
        with db.get_conn() as conn:
            conn.execute("UPDATE preferences SET onboarded = 1")
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")
        with self.assertRaisesRegex(ValueError, "abort"):
            with db.get_conn() as conn:
                conn.execute("UPDATE preferences SET onboarded = 0")
                raise ValueError("abort")
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")
        with db.get_conn() as conn:
            self.assertEqual(conn.execute("SELECT onboarded FROM preferences").fetchone()[0], 1)

    def test_init_db_creates_schema_indexes_and_seed_rows(self) -> None:
        db.init_db()

        with db.get_conn() as conn:
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            indexes = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                )
            }
            feeds = conn.execute(
                "SELECT name, url, category, enabled FROM feeds ORDER BY id"
            ).fetchall()
            preference = conn.execute(
                "SELECT id, selected_categories, onboarded FROM preferences"
            ).fetchone()

        self.assertTrue(self.db_path.is_file())
        self.assertEqual({"feeds", "articles", "preferences", "summary_versions", "ai_budgets", "ai_attempts",
                          "feed_fetch_state", "feed_fetch_runs", "article_discoveries", "dashboard_workers",
                          "dashboard_requests", "dashboard_events", "dashboard_totals", "dashboard_actions",
                          "activity_sessions", "activity_views", "activity_events", "accounts",
                          "account_preferences", "account_article_state", "bookmarks", "archive_fetches", "local_article_state"}, tables)
        self.assertIn("idx_articles_published", indexes)
        self.assertIn("idx_articles_category", indexes)
        self.assertEqual(len(db.STARTER_FEEDS), len(feeds))
        self.assertEqual(
            [tuple(feed) + (1,) for feed in db.STARTER_FEEDS],
            [tuple(feed) for feed in feeds],
        )
        self.assertEqual((1, "[]", 0), tuple(preference))

    def test_init_db_is_idempotent_and_preserves_preferences(self) -> None:
        db.init_db()
        with db.get_conn() as conn:
            conn.execute(
                """
                UPDATE preferences
                SET selected_categories = '["Tech"]', onboarded = 1
                WHERE id = 1
                """
            )

        db.init_db()

        with db.get_conn() as conn:
            feed_count = conn.execute("SELECT COUNT(*) FROM feeds").fetchone()[0]
            preference = conn.execute(
                "SELECT selected_categories, onboarded FROM preferences WHERE id = 1"
            ).fetchone()

        self.assertEqual(len(db.STARTER_FEEDS), feed_count)
        self.assertEqual(('["Tech"]', 1), tuple(preference))

    def test_existing_database_migrates_without_losing_articles_or_read_status(self) -> None:
        self.db_path.parent.mkdir(parents=True)
        with sqlite3.connect(self.db_path, factory=db.ClosingConnection) as conn:
            conn.executescript(db.SCHEMA_PATH.read_text(encoding="utf-8"))
            for column in ('read_at', 'original_opened_at', 'summary_requested_at',
                           'summary_request_id', 'requested_summary_style', 'archived_day'):
                conn.execute(f'ALTER TABLE articles DROP COLUMN {column}')
            conn.execute("INSERT INTO feeds (id, name, url, category) VALUES (99, 'Legacy', 'https://example.com/feed', 'Tech')")
            conn.execute("INSERT INTO articles (feed_id, url, title, source, category, fetched_at) VALUES (99, 'https://example.com/legacy', 'Legacy', 'Source', 'Tech', 'now')")
        db.init_db()
        with db.get_conn() as conn:
            migrated = conn.execute("""
                SELECT read_at, original_opened_at, summary_requested_at,
                       summary_request_id, requested_summary_style, archived_day
                FROM articles
            """).fetchone()
            self.assertEqual((None, None, None, None, None, None), tuple(migrated))
            conn.execute("UPDATE articles SET read_at = '2026-10-09T12:00:00+00:00'")
        db.init_db()
        with db.get_conn() as conn:
            self.assertEqual(('Legacy', '2026-10-09T12:00:00+00:00'), tuple(conn.execute("SELECT title, read_at FROM articles").fetchone()))

    def test_original_open_migration_preserves_existing_summary_reads_and_articles(self) -> None:
        self.db_path.parent.mkdir(parents=True)
        with sqlite3.connect(self.db_path, factory=db.ClosingConnection) as conn:
            conn.executescript(db.SCHEMA_PATH.read_text().replace('    original_opened_at TEXT,\n', ''))
            conn.execute("INSERT INTO feeds (id, name, url, category) VALUES (99, 'Legacy', 'https://example.com/feed', 'Tech')")
            conn.execute("""INSERT INTO articles (feed_id, url, title, source, category, fetched_at, read_at)
                VALUES (99, 'https://example.com/legacy', 'Legacy', 'Source', 'Tech', 'now', 'summary-time')""")
        db.init_db()
        with db.get_conn() as conn:
            self.assertEqual(('Legacy', 'summary-time', None), tuple(conn.execute(
                'SELECT title, read_at, original_opened_at FROM articles').fetchone()))
            self.assertEqual(('summary-time', None), tuple(conn.execute(
                'SELECT read_at, original_opened_at FROM local_article_state').fetchone()))
            conn.execute("UPDATE articles SET original_opened_at = 'original-time'")
        db.init_db()
        with db.get_conn() as conn:
            self.assertEqual(('Legacy', 'summary-time', 'original-time'), tuple(conn.execute(
                'SELECT title, read_at, original_opened_at FROM articles').fetchone()))

    def test_legacy_preferences_migrate_without_resetting_onboarding(self) -> None:
        self.db_path.parent.mkdir(parents=True)
        with sqlite3.connect(self.db_path, factory=db.ClosingConnection) as conn:
            conn.executescript("""
                CREATE TABLE preferences (id INTEGER PRIMARY KEY,
                    selected_categories TEXT NOT NULL, onboarded INTEGER NOT NULL DEFAULT 0);
                INSERT INTO preferences VALUES (1, '["Business"]', 1);
            """)
        db.init_db()
        with db.get_conn() as conn:
            self.assertEqual(('["Business"]', 1, '{}', '{}'), tuple(conn.execute(
                'SELECT selected_categories, onboarded, focused_interests, summary_style FROM preferences'
            ).fetchone()))
            conn.execute("UPDATE preferences SET focused_interests = ?", ('{"Business":{"topics":["Energy"],"teams":{}}}',))
            conn.execute("UPDATE preferences SET summary_style = ?", ('{"tone":"analytical","length":"brief","format":"bullets"}',))
        db.init_db()
        with db.get_conn() as conn:
            self.assertIn('Energy', conn.execute('SELECT focused_interests FROM preferences').fetchone()[0])
            self.assertIn('analytical', conn.execute('SELECT summary_style FROM preferences').fetchone()[0])

    def test_declared_uniqueness_single_row_and_foreign_key_constraints(self) -> None:
        db.init_db()

        with db.get_conn() as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO feeds (name, url, category) VALUES (?, ?, ?)",
                    ("Duplicate", db.STARTER_FEEDS[0][1], "World"),
                )

            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO articles (
                        feed_id, url, title, source, category, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (9999, "https://example.com/story", "Title", "Source", "World", "now"),
                )

            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO preferences (id, selected_categories, onboarded)
                    VALUES (2, '[]', 0)
                    """
                )

    def test_article_defaults_and_url_deduplication(self) -> None:
        db.init_db()

        with db.get_conn() as conn:
            feed_id = conn.execute("SELECT id FROM feeds LIMIT 1").fetchone()[0]
            conn.execute(
                """
                INSERT INTO articles (
                    feed_id, url, title, source, category, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (feed_id, "https://example.com/story", "Title", "Source", "World", "now"),
            )
            article = conn.execute(
                """
                SELECT extraction_ok, summary_status
                FROM articles
                WHERE url = 'https://example.com/story'
                """
            ).fetchone()

            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO articles (
                        feed_id, url, title, source, category, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (feed_id, "https://example.com/story", "Other", "Source", "World", "now"),
                )

        self.assertEqual((0, "pending"), tuple(article))


class PostgresDatabaseTests(unittest.TestCase):
    def test_api_pool_is_bounded_and_reused_until_shutdown(self) -> None:
        raw_connection = MagicMock()
        pool = MagicMock()
        lease = pool.connection.return_value
        lease.__enter__.return_value = raw_connection
        with (
            patch.object(db, "DATABASE_URL", "postgresql://localhost/postgres"),
            patch.object(db, "_pool", None),
            patch.object(db, "ConnectionPool", return_value=pool) as factory,
        ):
            db.open_pool()
            db.open_pool()
            for _ in range(2):
                with db.get_conn() as conn:
                    conn.execute("SELECT id FROM articles WHERE id = ?", (7,))
            factory.assert_called_once()
            self.assertEqual(1, factory.call_args.kwargs["min_size"])
            self.assertEqual(db.DB_POOL_MAX_SIZE, factory.call_args.kwargs["max_size"])
            self.assertEqual(10, factory.call_args.kwargs["timeout"])
            self.assertEqual("require", factory.call_args.kwargs["kwargs"]["sslmode"])
            self.assertIs(db.dict_row, factory.call_args.kwargs["kwargs"]["row_factory"])
            self.assertEqual(2, pool.connection.call_count)
            lease.__exit__.assert_called_with(None, None, None)
            raw_connection.__exit__.assert_not_called()
            raw_connection.close.assert_not_called()
            db.close_pool()
            db.close_pool()
            pool.close.assert_called_once()
            self.assertIsNone(db._pool)

    def test_pooled_errors_reach_the_transaction_context(self) -> None:
        pool = MagicMock()
        lease = pool.connection.return_value
        lease.__enter__.return_value = MagicMock()
        lease.__exit__.return_value = False
        failure = RuntimeError("transaction failed")
        with (
            patch.object(db, "DATABASE_URL", "postgresql://localhost/postgres"),
            patch.object(db, "_pool", pool),
        ):
            with self.assertRaisesRegex(RuntimeError, "transaction failed"):
                with db.get_conn():
                    raise failure
        args = lease.__exit__.call_args.args
        self.assertIs(RuntimeError, args[0])
        self.assertIs(failure, args[1])

    def test_pool_configuration_finishes_its_transaction(self) -> None:
        connection = MagicMock()
        db._configure_connection(connection)
        connection.execute.assert_called_once_with("SET search_path TO news, public")
        connection.commit.assert_called_once_with()

    def test_failed_pool_startup_closes_workers_without_publishing_pool(self) -> None:
        pool = MagicMock()
        pool.open.side_effect = RuntimeError("cannot connect")
        with (
            patch.object(db, "DATABASE_URL", "postgresql://localhost/postgres"),
            patch.object(db, "_pool", None),
            patch.object(db, "ConnectionPool", return_value=pool),
        ):
            with self.assertRaisesRegex(RuntimeError, "cannot connect"):
                db.open_pool()
            pool.close.assert_called_once_with()
            self.assertIsNone(db._pool)

    def test_sqlite_never_starts_a_postgres_pool(self) -> None:
        with patch.object(db, "DATABASE_URL", None), patch.object(db, "ConnectionPool") as factory:
            db.open_pool()
            factory.assert_not_called()

    def test_connection_uses_ssl_private_schema_and_named_rows(self) -> None:
        raw_connection = MagicMock()
        with (
            patch.object(
                db, "DATABASE_URL", "postgresql://user:password@localhost/postgres"
            ),
            patch.object(db.psycopg, "connect", return_value=raw_connection) as connect,
        ):
            connection = db.get_conn()
            cursor = connection.execute("SELECT id FROM articles WHERE id = ?", (7,))
            connection.commit()

        self.assertIs(cursor, raw_connection.execute.return_value)
        self.assertEqual("require", connect.call_args.kwargs["sslmode"])
        self.assertEqual("10", connect.call_args.kwargs["connect_timeout"])
        self.assertIs(db.dict_row, connect.call_args.kwargs["row_factory"])
        raw_connection.execute.assert_any_call("SET search_path TO news, public")
        raw_connection.execute.assert_any_call(
            "SELECT id FROM articles WHERE id = %s", (7,)
        )
        raw_connection.commit.assert_called_once_with()

    def test_failed_schema_selection_closes_connection(self) -> None:
        raw_connection = MagicMock()
        raw_connection.execute.side_effect = RuntimeError("schema unavailable")
        with (
            patch.object(
                db, "DATABASE_URL", "postgresql://user:password@localhost/postgres"
            ),
            patch.object(db.psycopg, "connect", return_value=raw_connection),
        ):
            with self.assertRaisesRegex(RuntimeError, "schema unavailable"):
                db.get_conn()
        raw_connection.close.assert_called_once_with()

    def test_postgres_initialization_uses_private_schema_and_seeds(self) -> None:
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.return_value = None
        with (
            patch.object(db, "DATABASE_URL", "postgresql://localhost/postgres"),
            patch.object(db, "get_conn", return_value=connection),
        ):
            db.init_db()

        queries = [call.args[0] for call in connection.execute.call_args_list]
        self.assertTrue(any("CREATE SCHEMA IF NOT EXISTS news" in query for query in queries))
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS news.articles" in query for query in queries))
        self.assertTrue(any("ADD COLUMN IF NOT EXISTS read_at" in query for query in queries))
        self.assertTrue(any("ADD COLUMN IF NOT EXISTS original_opened_at" in query for query in queries))
        self.assertEqual(23, sum("ENABLE ROW LEVEL SECURITY" in query for query in queries))
        self.assertTrue(any("ADD COLUMN IF NOT EXISTS focused_interests" in query for query in queries))
        self.assertTrue(any("ADD COLUMN IF NOT EXISTS summary_style" in query for query in queries))
        self.assertEqual(len(db.STARTER_FEEDS), sum("INSERT INTO feeds" in query for query in queries))
        self.assertTrue(any("ON CONFLICT(id) DO NOTHING" in query for query in queries))


class StartupTests(unittest.TestCase):
    def test_lifespan_initializes_database_and_owns_scheduler(self) -> None:
        async def run_lifespan() -> None:
            async with app.router.lifespan_context(app):
                pass

        scheduler = MagicMock()
        with (
            patch("app.main.open_pool") as open_pool,
            patch("app.main.close_pool") as close_pool,
            patch("app.main.init_db") as init_db_mock,
            patch("app.main.COLLECTION_MODE", "legacy"),
            patch("app.main.stop_summary_dispatch"),
            patch("app.main.create_scheduler", return_value=scheduler) as create_mock,
        ):
            asyncio.run(run_lifespan())

        init_db_mock.assert_called_once_with()
        create_mock.assert_called_once_with()
        scheduler.start.assert_called_once_with()
        scheduler.shutdown.assert_called_once_with()
        open_pool.assert_called_once_with()
        close_pool.assert_called_once_with()

    def test_initialization_failure_still_closes_pool(self) -> None:
        async def run_lifespan():
            async with app.router.lifespan_context(app):
                pass

        with (
            patch("app.main.open_pool"),
            patch("app.main.close_pool") as close_pool,
            patch("app.main.init_db", side_effect=RuntimeError("schema failed")),
        ):
            with self.assertRaisesRegex(RuntimeError, "schema failed"):
                asyncio.run(run_lifespan())
        close_pool.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
