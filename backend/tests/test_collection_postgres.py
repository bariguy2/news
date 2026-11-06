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
from app.ingest.storage import due_sources, publish, retain_recent, store_entries
from app.ingest import schedule
from app.routes.admin import collection_status


@unittest.skipUnless(os.environ.get('NEWS_TEST_POSTGRES_URL'), 'no PostgreSQL test connection configured')
class CollectionPostgresTests(unittest.TestCase):
    def test_diagnostic_connection_is_read_only_and_time_bounded(self):
        from app.diagnostics import readonly_connection
        # Separate test-server session; no permanent tables or application startup.
        with readonly_connection() as conn:
            self.assertEqual('on', conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'])
            self.assertEqual('5s', conn.execute('SHOW statement_timeout').fetchone()['statement_timeout'])
            self.assertEqual('1s', conn.execute('SHOW lock_timeout').fetchone()['lock_timeout'])

    def test_operator_reports_use_postgres_without_writes_or_content_output(self):
        from app.diagnostics import health, explain
        article_id = publish(self.feed, self.result())[0]
        with db.get_conn() as conn:
            conn.execute('SET TRANSACTION READ ONLY')
            self.assertEqual('on', conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'])
            report = health(conn)
            self.assertEqual(1, report['article_status_counts']['unrequested'])
            self.assertTrue(explain(conn, article_id)['eligible'])
            self.assertEqual(['publisher_not_matched'], explain(conn, article_id, publisher='other')['reasons'])
            self.assertEqual(['search_not_matched'], explain(conn, article_id, q='%')['reasons'])
            self.assertNotIn('PostgreSQL fixture', str(report))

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

    def test_repeated_batch_entries_share_one_article_and_one_sighting_per_url(self):
        result = self.result()
        original = result.entries[0]
        variant = dict(original, link=original['link'] + '?utm_source=other', title='Changed title')
        result.entries = [original, original, variant, variant]
        result.parsed_count = len(result.entries)
        ids = publish(self.feed, result)
        self.assertEqual(1, len(ids))
        with db.get_conn() as conn:
            self.assertEqual(1, conn.execute('SELECT COUNT(*) AS n FROM articles').fetchone()['n'])
            discoveries = conn.execute('SELECT article_id, observed_url FROM article_discoveries').fetchall()
            self.assertCountEqual([(ids[0], original['link']), (ids[0], variant['link'])],
                                  [(row['article_id'], row['observed_url']) for row in discoveries])
            run = conn.execute('SELECT inserted_count, duplicate_count, changed_count FROM feed_fetch_runs').fetchone()
            self.assertEqual({'inserted_count': 1, 'duplicate_count': 3, 'changed_count': 2}, run)
            conn.execute("UPDATE feeds SET category = 'Tech', enabled = 1 WHERE id = 2")
            conn.execute("UPDATE preferences SET selected_categories = '[\"World\", \"Tech\"]' WHERE id = 1")
            second_feed = conn.execute('SELECT id, name, url, category, poll_seconds FROM feeds WHERE id = 2').fetchone()
        second_result = FetchResult(result.started_at + timedelta(seconds=1), 'ok', status=200,
                                    effective_url=second_feed['url'], entries=[variant], parsed_count=1)
        self.assertEqual([], publish(second_feed, second_result))
        with db.get_conn() as conn:
            saved = conn.execute('SELECT category, title FROM articles WHERE id = ?', (ids[0],)).fetchone()
            self.assertEqual({'category': 'World', 'title': original['title']}, saved)
            discovery = conn.execute('SELECT article_id, category FROM article_discoveries WHERE feed_id = 2').fetchone()
            self.assertEqual({'article_id': ids[0], 'category': 'Tech'}, discovery)

    def test_insert_conflict_after_batch_lookup_resolves_existing_id(self):
        result = self.result()
        url = result.entries[0]['link']
        with db.get_conn() as conn:
            execute = conn.execute
            winner_id = None

            def execute_with_late_insert(query, parameters=()):
                nonlocal winner_id
                if winner_id is None and query.startswith('INSERT INTO articles'):
                    # Place a row between the lookup and the real guarded INSERT.
                    winner_id = execute('''INSERT INTO articles
                        (feed_id, url, canonical_url, title, source, category, fetched_at)
                        VALUES (?, ?, ?, 'Already saved', ?, ?, ?) RETURNING id''',
                        (self.feed['id'], url, url, self.feed['name'], self.feed['category'],
                         result.started_at.isoformat())).fetchone()['id']
                return execute(query, parameters)

            with patch.object(conn, 'execute', side_effect=execute_with_late_insert):
                ids, counts = store_entries(conn, self.feed, result.entries, result.started_at)
            self.assertEqual([], ids)
            self.assertEqual({'inserted': 0, 'duplicate': 1, 'rejected': 0, 'changed': 1}, counts)
            self.assertEqual(winner_id, execute('SELECT article_id FROM article_discoveries').fetchone()['article_id'])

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
