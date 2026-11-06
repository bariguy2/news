"""Schedule reuse and immediate write invalidation on isolated real data."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import BackgroundTasks

from app import db, reset_feed
from app.feed_cache import FeedCache
from app.ingest import schedule
from app.ingest.storage import due_sources, publish, request_refresh
from app.routes.admin import collection_status
from app.routes.preferences import PreferencesUpdate, update_preferences
from tests.test_collection import IsolatedDatabase


NOW = datetime(2026, 11, 5, 12, tzinfo=UTC)


class SourceScheduleTests(IsolatedDatabase, unittest.TestCase):
    def setUp(self):
        self.setup_database()
        self.queries = []
        real_connection = db.get_conn

        @contextmanager
        def connection():
            with real_connection() as conn:
                conn.set_trace_callback(self.queries.append)
                yield conn
        self.enterContext(patch.object(db, 'get_conn', connection))
        # Exercise hosted caching while keeping every query on isolated SQLite.
        self.enterContext(patch.object(schedule, 'db', SimpleNamespace(
            DATABASE_URL='hosted-schedule-fixture', get_conn=connection)))
        self.enterContext(patch.object(schedule, '_cache', FeedCache(ttl=30, max_entries=4)))
        self.clock = self.enterContext(patch('app.feed_cache.monotonic', return_value=0))

    def schedule_reads(self):
        return [query for query in self.queries if 'p.selected_categories' in query and 'ORDER BY s.next_fetch_at' in query]

    def request(self, inflight=()):
        collector = SimpleNamespace(task=SimpleNamespace(done=lambda: False), inflight=set(inflight))
        return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(collector=collector)))

    def test_collector_and_status_share_one_compact_query(self):
        self.assertEqual([1], [row['id'] for row in due_sources(NOW)])
        self.assertEqual([1], [row['id'] for row in due_sources(NOW)])
        self.assertEqual({'status': 'fetching'}, collection_status(self.request()))
        self.assertEqual(1, len(self.schedule_reads()))
        self.assertNotIn('f.*', self.schedule_reads()[0])
        self.assertFalse(any('SELECT selected_categories FROM preferences' in query for query in self.queries))

    def test_due_clock_advances_without_reloading_or_mutating_snapshot(self):
        with db.get_conn() as conn:
            conn.execute('UPDATE feed_fetch_state SET next_fetch_at = ? WHERE feed_id = 1',
                         ((NOW + timedelta(seconds=20)).isoformat(),))
        self.assertEqual([], due_sources(NOW))
        self.assertEqual({'status': 'fetching'}, collection_status(self.request([1])))
        due = due_sources(NOW + timedelta(seconds=20))
        self.assertEqual([1], [row['id'] for row in due])
        due[0]['enabled'] = 0
        due[0]['etag'] = 'caller-mutated'
        self.assertEqual([1], [row['id'] for row in due_sources(NOW + timedelta(seconds=21))])
        self.assertIsNone(due_sources(NOW + timedelta(seconds=21))[0]['etag'])
        self.assertEqual(1, len(self.schedule_reads()))

    def test_external_changes_expire_after_30_seconds_and_restart_clears_snapshot(self):
        self.assertEqual(1, len(due_sources(NOW)))
        with db.get_conn() as conn:
            conn.execute("UPDATE preferences SET selected_categories = '[]'")
        self.clock.return_value = 29
        self.assertEqual(1, len(due_sources(NOW)))
        self.clock.return_value = 30
        self.assertEqual([], due_sources(NOW))
        self.assertEqual(2, len(self.schedule_reads()))
        with db.get_conn() as conn:
            conn.execute("UPDATE preferences SET selected_categories = '[\"World\"]'")
        db.init_db()
        self.assertEqual(1, len(due_sources(NOW)))

    def test_manual_refresh_invalidates_immediately_and_keeps_minimum_gap(self):
        with db.get_conn() as conn:
            conn.execute('UPDATE feed_fetch_state SET next_fetch_at = ?, last_attempt_at = ? WHERE feed_id = 1',
                         ((NOW + timedelta(minutes=5)).isoformat(), (NOW - timedelta(seconds=10)).isoformat()))
        self.assertEqual([], due_sources(NOW))
        with patch('app.ingest.storage.datetime', wraps=datetime) as clock:
            clock.now.return_value = NOW
            request_refresh()
        self.assertEqual([], due_sources(NOW + timedelta(seconds=19)))
        self.assertEqual([1], [row['id'] for row in due_sources(NOW + timedelta(seconds=20))])
        # Warm read + fresh writer read + one new shared read.
        self.assertEqual(3, len(self.schedule_reads()))

    def test_publication_invalidates_validators_and_shared_origin_cooldown(self):
        with db.get_conn() as conn:
            conn.execute("UPDATE feeds SET enabled = 1, category = 'World', url = 'https://one.example/other' WHERE id = 2")
        self.assertEqual(2, len(due_sources(NOW)))
        retry_at = NOW + timedelta(seconds=120)
        publish(self.feed, self.result(outcome='rate_limited', status=429, retry_at=retry_at, entries=[]), now=NOW, jitter=0)
        self.assertEqual([], due_sources(NOW + timedelta(seconds=60)))
        # A manual refresh cannot bypass a stored retry or shared-host cooldown.
        with patch('app.ingest.storage.datetime', wraps=datetime) as clock:
            clock.now.return_value = NOW
            request_refresh()
        self.assertEqual([], due_sources(NOW + timedelta(seconds=119)))
        self.assertEqual(2, len(due_sources(NOW + timedelta(seconds=120))))
        publish(self.feed, self.result(etag='"new"'), now=retry_at, jitter=0)
        selected = schedule.get_schedule().selected_sources()
        self.assertEqual('"new"', next(row for row in selected if row['id'] == 1)['etag'])

    def test_preferences_and_feed_reset_invalidate_without_waiting_for_expiry(self):
        self.assertEqual(1, len(due_sources(NOW)))
        update_preferences(PreferencesUpdate(selected_categories=[]), BackgroundTasks())
        self.assertEqual([], due_sources(NOW))
        update_preferences(PreferencesUpdate(selected_categories=['World']), BackgroundTasks())
        self.assertEqual(1, len(due_sources(NOW)))
        reset_feed.reset_database()
        self.assertEqual([], due_sources(NOW))
        self.assertEqual({'status': 'idle'}, collection_status(self.request([1])))

    def test_cooldown_from_disabled_unselected_redirect_source_is_respected(self):
        with db.get_conn() as conn:
            conn.execute('UPDATE feed_fetch_state SET effective_url = ?, cooldown_until = ? WHERE feed_id = 2',
                         ('https://one.example/redirect', (NOW + timedelta(seconds=40)).isoformat()))
        self.assertEqual([], due_sources(NOW))
        self.assertEqual([1], [row['id'] for row in due_sources(NOW + timedelta(seconds=40))])
        self.assertEqual(1, len(self.schedule_reads()))

    def test_failed_load_is_retried_instead_of_caching_an_empty_schedule(self):
        real_read = schedule.read_schedule
        with patch.object(schedule, 'read_schedule', side_effect=RuntimeError('database unavailable')):
            with self.assertRaisesRegex(RuntimeError, 'database unavailable'):
                due_sources(NOW)
        with patch.object(schedule, 'read_schedule', wraps=real_read) as read:
            self.assertEqual(1, len(due_sources(NOW)))
            due_sources(NOW)
            read.assert_called_once()

    def test_malformed_or_missing_preferences_do_not_select_sources(self):
        for raw in ('bad JSON', 'null', '[]', '{}'):
            with db.get_conn() as conn:
                conn.execute('UPDATE preferences SET selected_categories = ?', (raw,))
            schedule.invalidate_schedule()
            self.assertEqual([], due_sources(NOW))
        with db.get_conn() as conn:
            conn.execute('DELETE FROM preferences')
        schedule.invalidate_schedule()
        self.assertEqual([], due_sources(NOW))
