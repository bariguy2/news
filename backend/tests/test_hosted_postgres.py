"""Opt-in new schema/usage/version checks; only connection-local temp tables."""

from contextlib import contextmanager
import os
import unittest
from unittest.mock import patch

from app import db
from app.summarize import usage
from app.summarize.providers import Completion
from app.summarize.settings import Settings
from app.summarize.versions import preserve_legacy, save_version
from app.summarize.manage import queue_regeneration


@unittest.skipUnless(os.environ.get('NEWS_TEST_POSTGRES_URL'), 'no PostgreSQL test connection configured')
class HostedPostgresTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(db, 'DATABASE_URL', os.environ['NEWS_TEST_POSTGRES_URL']))
        self.raw = db.get_conn().connection
        self.addCleanup(self.raw.close)
        self.raw.execute('SET search_path TO pg_temp')
        for statement in db.POSTGRES_SCHEMA_PATH.read_text().split(';'):
            if not statement.strip() or 'CREATE SCHEMA' in statement or 'ROW LEVEL SECURITY' in statement:
                continue
            statement = statement.replace('news.', '').replace('CREATE TABLE IF NOT EXISTS', 'CREATE TEMP TABLE IF NOT EXISTS')
            self.raw.execute(statement)
        self.raw.execute("INSERT INTO feeds (id, name, url, category) VALUES (1, 'Fixture', 'https://example.com/feed', 'Tech')")
        self.raw.execute("""INSERT INTO articles (id, feed_id, url, title, source, category, fetched_at,
            summary_status, summary_facts, summary_impact) VALUES
            (1, 1, 'https://example.com/article', 'Fixture', 'Fixture', 'Tech', 'now', 'done', 'Old facts', 'Old impact')""")
        self.raw.commit()
        @contextmanager
        def connection():
            with self.raw.transaction():
                yield db.PostgresConnection(self.raw)
        self.enterContext(patch.object(db, 'get_conn', connection))
        self.enterContext(patch.object(usage, 'get_conn', connection))
        self.enterContext(patch.dict(os.environ, {'AI_MONTHLY_BUDGET_USD': '1'}))

    def test_calendar_counts_use_saved_interests_and_local_opens(self):
        from datetime import UTC, datetime
        from app.routes import articles

        now = datetime.now(UTC)
        with db.get_conn() as conn:
            conn.execute("""INSERT INTO preferences (id, selected_categories, onboarded, focused_interests)
                VALUES (1, '["Tech"]', 1, '{"Tech":{"topics":["Fixture"],"teams":{}}}')""")
            conn.execute('UPDATE articles SET published_at = ?', (now.isoformat(),))
        with patch.object(articles, 'get_conn', db.get_conn):
            articles.mark_original_opened(1, None)
            result = articles.calendar_progress(None, None, None)
            self.assertEqual((1, 1), (result[str(now.date())].total, result[str(now.date())].read))

    def test_reservation_settlement_and_rollback(self):
        config = Settings('groq', 'fixture', 'unused', 150, 600)
        attempt = usage.reserve(config, 'text', 'summary', 'test', 'hash')
        usage.settle(attempt, config, status='success', elapsed_ms=10, completion=Completion('text', 20, 30, 10, 'stop'))
        self.assertEqual(21000, usage.report()[0]['used_nano'])
        with patch('app.summarize.usage.allowance', return_value=0):
            with self.assertRaises(usage.BudgetExceeded):
                usage.reserve(config, 'text', 'summary', 'test', 'hash')
        self.assertEqual(21000, usage.report()[0]['used_nano'])

    def test_archive_claim_is_shared_and_publication_survives_recent_retention(self):
        from datetime import UTC, datetime, timedelta
        from app.ingest.storage import retain_recent
        from app.routes.archive import claim, finish

        now = datetime.now(UTC)
        day = now.date() - timedelta(days=15)
        feed = {'id': 1, 'category': 'Tech', 'name': 'Fixture'}
        with db.get_conn() as conn:
            conn.execute('DELETE FROM articles WHERE id = 1')
        first = claim(feed, day, now)
        self.assertIsNotNone(first)
        self.assertIsNone(claim(feed, day, now))
        entries = [{'link': 'https://example.com/archive', 'title': 'Archived article',
                    'published_parsed': datetime.combine(day, datetime.min.time(), UTC).utctimetuple()}]
        finish(feed, day, first, entries, 'complete', now)
        self.assertIsNone(claim(feed, day, now + timedelta(minutes=3)))
        retain_recent(now)
        with db.get_conn() as conn:
            row = conn.execute("SELECT archived_day, summary_status FROM articles WHERE url = ?",
                               ('https://example.com/archive',)).fetchone()
            self.assertEqual((str(day), 'unrequested'), (row['archived_day'], row['summary_status']))

    def test_original_and_summary_opens_are_independent_on_postgres(self):
        from app.routes import articles
        with patch.object(articles, 'get_conn', db.get_conn):
            original = articles.mark_original_opened(1)
            self.assertTrue(original['original_opened_at'])
            self.assertEqual(original, articles.mark_original_opened(1))
            with db.get_conn() as conn:
                self.assertIsNone(conn.execute('SELECT read_at FROM articles WHERE id = 1').fetchone()['read_at'])
            summary = articles.mark_article_read(1)
            self.assertTrue(summary['read_at'])
            detail = articles.get_article(1)
            self.assertEqual(original['original_opened_at'], detail['original_opened_at'])
            self.assertEqual(summary['read_at'], detail['read_at'])

    def test_versions_migration_operator_and_purge_retention(self):
        for _ in range(2):
            with db.get_conn() as conn:
                preserve_legacy(conn)
        self.assertEqual('queued', queue_regeneration(1))
        self.assertEqual('already_pending', queue_regeneration(1))
        with db.get_conn() as conn:
            save_version(conn, 1, 'https://example.com/article', 'New facts', 'New impact',
                         provider='groq', model='fixture', prompt_version='v2', input_hash='hash')
            conn.execute('DELETE FROM articles WHERE id = 1')
            rows = conn.execute('SELECT article_id, facts FROM summary_versions').fetchall()
            self.assertEqual(2, len(rows))
            self.assertTrue(all(row['article_id'] is None for row in rows))
            self.assertEqual({'Old facts', 'New facts'}, {row['facts'] for row in rows})

    def test_empty_summary_recovery_join_runs_on_postgres_without_starting_workers(self):
        from threading import Event
        from app import scheduler
        with (
            patch.object(scheduler, 'get_conn', db.get_conn),
            patch.object(scheduler, '_summary_shutdown', Event()),
            patch.object(scheduler, 'ThreadPoolExecutor') as workers,
            patch.object(scheduler, 'fetch_all_feeds') as fetch,
        ):
            scheduler._run_pipeline_cycle(fetch_feeds=False)
        workers.assert_not_called()
        fetch.assert_not_called()
