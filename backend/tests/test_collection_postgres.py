"""Opt-in PostgreSQL checks: connection-local temporary tables, never news tables."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from app import db, reset_feed
from app.ingest.http import FetchResult
from app.ingest.storage import due_sources, publish, retain_recent
from app.ingest import schedule
from app.routes.admin import collection_status


@unittest.skipUnless(os.environ.get('NEWS_TEST_POSTGRES_URL'), 'no PostgreSQL test connection configured')
class CollectionPostgresTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(db, 'DATABASE_URL', os.environ['NEWS_TEST_POSTGRES_URL']))
        self.raw = db.get_conn().connection
        self.addCleanup(self.raw.close)
        self.raw.execute('SET search_path TO pg_temp')
        self.raw.commit()
        # Use the actual schema/migration SQL, rewriting only its destination.
        statements = []
        for statement in db.POSTGRES_SCHEMA_PATH.read_text().split(';'):
            if not statement.strip() or 'CREATE SCHEMA' in statement or 'ROW LEVEL SECURITY' in statement:
                continue
            statements.append(statement.replace('news.', '').replace('CREATE TABLE IF NOT EXISTS', 'CREATE TEMP TABLE IF NOT EXISTS'))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        schema = Path(directory) / 'schema.sql'
        schema.write_text(';'.join(statements) + ';')
        self.enterContext(patch.object(db, 'POSTGRES_SCHEMA_PATH', schema))
        @contextmanager
        def connection():
            with self.raw.transaction():
                yield db.PostgresConnection(self.raw)
        self.enterContext(patch.object(db, 'get_conn', connection))
        db.init_db()
        db.init_db()
        with db.get_conn() as conn:
            conn.execute('UPDATE feeds SET enabled = 0')
            conn.execute('UPDATE feeds SET enabled = 1 WHERE id = 1')
            conn.execute("UPDATE preferences SET selected_categories = '[\"World\"]', onboarded = 1")
        self.feed = due_sources()[0]

    def result(self):
        return FetchResult(datetime.now(UTC), 'ok', status=200, etag='"pg"',
                           effective_url=self.feed['url'], entries=[
                               {'title': 'PostgreSQL fixture', 'link': 'https://pub.example/pg'}], parsed_count=1)

    def test_migrations_publish_deduplication_reset_and_refill(self):
        first = publish(self.feed, self.result())
        self.assertEqual(1, len(first))
        self.assertEqual([], publish(self.feed, self.result()))
        with db.get_conn() as conn:
            self.assertEqual('"pg"', conn.execute('SELECT etag FROM feed_fetch_state WHERE feed_id = 1').fetchone()['etag'])
            self.assertEqual(1, conn.execute('SELECT COUNT(*) AS n FROM article_discoveries').fetchone()['n'])
        self.assertEqual(1, reset_feed.reset_database())
        self.assertEqual([], due_sources())
        with db.get_conn() as conn:
            self.assertIsNone(conn.execute('SELECT etag FROM feed_fetch_state WHERE feed_id = 1').fetchone()['etag'])
            conn.execute("UPDATE preferences SET selected_categories = '[\"World\"]'")
        # A direct SQL fixture edit is external to API write invalidation.
        schedule.invalidate_schedule()
        self.assertEqual(1, len(due_sources()))

    def test_schedule_and_status_reuse_one_real_query_and_publish_invalidates(self):
        schedule.invalidate_schedule()
        collector = SimpleNamespace(task=SimpleNamespace(done=lambda: False), inflight=set())
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(collector=collector)))
        with patch.object(schedule, 'read_schedule', wraps=schedule.read_schedule) as reads:
            self.assertEqual([self.feed['id']], [row['id'] for row in due_sources()])
            self.assertEqual({'status': 'fetching'}, collection_status(request))
            due_sources()
            self.assertEqual(1, reads.call_count)
            publish(self.feed, self.result())
            self.assertEqual([], due_sources())
            self.assertEqual({'status': 'idle'}, collection_status(request))
            self.assertEqual(2, reads.call_count)

    def test_transaction_failure_preserves_due_state_and_no_articles(self):
        with db.get_conn() as conn:
            conn.execute('ALTER TABLE feed_fetch_runs ADD CONSTRAINT reject_fixture CHECK (inserted_count = 0)')
        with self.assertRaises(db.psycopg.errors.CheckViolation):
            publish(self.feed, self.result())
        with db.get_conn() as conn:
            self.assertEqual(0, conn.execute('SELECT COUNT(*) AS n FROM articles').fetchone()['n'])
            self.assertIsNone(conn.execute('SELECT etag FROM feed_fetch_state WHERE feed_id = 1').fetchone()['etag'])
        self.assertEqual(1, len(due_sources()))

    def test_retention_protects_pending_work_and_cascades_provenance(self):
        publish(self.feed, self.result())
        with db.get_conn() as conn:
            conn.execute("UPDATE articles SET summary_status = 'pending', fetched_at = ?", ((datetime.now(UTC)-timedelta(days=3)).isoformat(),))
        self.assertEqual(0, retain_recent())
        with db.get_conn() as conn:
            conn.execute("UPDATE articles SET summary_status = 'failed'")
        self.assertEqual(1, retain_recent())
        with db.get_conn() as conn:
            self.assertEqual(0, conn.execute('SELECT COUNT(*) AS n FROM article_discoveries').fetchone()['n'])
