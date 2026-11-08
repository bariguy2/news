"""Operator authorization, recovery and measurements against isolated storage."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import activity, dashboard_reports, dashboard_store, db, diagnostics, operator_auth
from app.routes import articles, operator


class ReportingRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(dashboard_store, '_write_states', {}))
        self.enterContext(patch.object(dashboard_store, '_failed_at', None))
        self.enterContext(patch.object(dashboard_store, '_last_logged', 0))
        self.clock = datetime(2026, 11, 8, 10, 54, 4, tzinfo=UTC)
        self.enterContext(patch.object(dashboard_store, 'now', lambda: self.clock))
        self.enterContext(patch('app.telemetry.event'))
        self.commit_fails = False

        @contextmanager
        def connection():
            yield object()
            if self.commit_fails:
                raise RuntimeError('commit failed')

        self.enterContext(patch.object(dashboard_store, 'connection', connection))
        self.enterContext(patch.object(dashboard_reports, 'cache',
                                       dashboard_reports.FeedCache(ttl=60, max_entries=3)))

    def fail(self, component='requests'):
        def operation(conn):
            raise TimeoutError('reporting write timed out')
        dashboard_store.best_effort(operation, component=component)

    def succeed(self, component='requests'):
        dashboard_store.best_effort(lambda conn: True, component=component)

    def test_same_path_commit_recovers_without_erasing_failure_history(self):
        self.assertEqual('unknown', dashboard_store.reporting_status()['state'])
        self.fail()
        failure = dashboard_store.last_failure()
        self.clock += timedelta(seconds=1)
        self.succeed()
        status = dashboard_store.reporting_status()
        self.assertEqual('recovered', status['state'])
        self.assertEqual(failure, status['last_failure_at'])
        self.assertEqual(self.clock.isoformat(), status['recovered_at'])
        self.assertEqual([], status['unresolved_components'])
        self.fail()
        self.assertEqual('degraded', dashboard_store.reporting_status()['state'])

    def test_unrelated_success_and_skipped_write_do_not_establish_recovery(self):
        self.fail()
        self.succeed('worker:collector')
        dashboard_store.best_effort(lambda conn: False, component='requests')
        status = dashboard_store.reporting_status()
        self.assertEqual('degraded', status['state'])
        self.assertEqual(['requests'], status['unresolved_components'])

    def test_commit_failure_does_not_publish_success(self):
        self.commit_fails = True
        self.succeed()
        status = dashboard_store.reporting_status()
        self.assertEqual('degraded', status['state'])
        self.assertIsNone(status['last_success_at'])
        self.assertIsNone(status['recovered_at'])

    def test_older_inflight_success_cannot_clear_newer_failure(self):
        self.fail()

        def overlapping_write(conn):
            self.fail()
            return True

        dashboard_store.best_effort(overlapping_write, component='requests')
        self.assertEqual('degraded', dashboard_store.reporting_status()['state'])
        self.succeed()
        self.assertEqual('recovered', dashboard_store.reporting_status()['state'])

    def test_report_reads_cannot_clear_failure_and_cache_does_not_hide_recovery(self):
        self.fail()
        with patch.object(dashboard_reports, 'build', return_value={'database': 'healthy'}) as build:
            before = dashboard_reports.report(1)
            self.assertEqual('degraded', before['telemetry']['state'])
            self.assertEqual(before, dashboard_reports.report(1))
            self.succeed()
            after = dashboard_reports.report(1)
            build.assert_called_once_with(1)
        self.assertEqual('recovered', after['telemetry']['state'])
        self.assertEqual(before['telemetry_last_failure'], after['telemetry_last_failure'])
        self.assertEqual('degraded', before['telemetry']['state'])


class DashboardTests(unittest.TestCase):
    def database(self):
        self.enterContext(patch.object(db, 'DATABASE_URL', None))
        self.enterContext(patch.object(db, 'DB_PATH', self.directory / 'news.db'))
        db.init_db()

    def setUp(self):
        self.enterContext(patch.object(dashboard_store, '_write_states', {}))
        self.enterContext(patch.object(dashboard_store, '_failed_at', None))
        self.enterContext(patch.object(dashboard_store, '_last_logged', 0))
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database()
        self.enterContext(patch.object(articles, 'get_conn', db.get_conn))
        self.clock = datetime.now(UTC)
        self.enterContext(patch.object(activity, 'now', lambda: self.clock))
        self.enterContext(patch.object(dashboard_store, 'now', lambda: self.clock))
        self.enterContext(patch.object(dashboard_reports, 'now', lambda: self.clock))
        self.enterContext(patch.dict(os.environ, {
            'NEWS_ADMIN_PASSWORD_HASH': operator_auth.password_hash('a sufficiently long password'),
            'NEWS_ACTIVITY_ENABLED': '1',
        }))
        operator_auth._sessions.clear()
        operator_auth._attempts.clear()
        dashboard_reports.cache.invalidate()
        self.app = FastAPI()
        self.app.include_router(operator.router)
        self.app.include_router(activity.router)
        self.app.include_router(articles.router)
        self.client = self.enterContext(TestClient(self.app, base_url='http://localhost', client=('127.0.0.1', 50000)))
        self.client.headers['Origin'] = operator_auth.FRONTEND_ORIGIN
        self.worker = self.enterContext(patch.object(operator, 'run_requested_summaries'))
        self.enterContext(patch.object(articles, 'run_requested_summaries'))
        with db.get_conn() as conn:
            self.feed = conn.execute("SELECT id FROM feeds WHERE category='World' ORDER BY id LIMIT 1").fetchone()['id']
            conn.execute("UPDATE preferences SET selected_categories='[\"World\"]' WHERE id=1")
            for article_id, status in ((1, 'done'), (2, 'failed'), (3, 'pending')):
                conn.execute('''INSERT INTO articles(id, feed_id, url, title, source, category,
                    fetched_at, summary_status, summary_version_id)
                    VALUES (?, ?, ?, 'Private headline', 'Fixture', 'World', ?, ?, ?)''',
                    (article_id, self.feed, f'https://private.example/{article_id}', self.clock.isoformat(), status,
                     'version-1' if article_id == 1 else None))
            conn.execute('''INSERT INTO summary_versions(id, article_id, article_url, provider, model,
                prompt_version, facts, impact, created_at)
                VALUES ('version-1', 1, 'https://private.example/1', 'fixture', 'fixture', 'v1',
                        'Private facts', 'Private impact', ?)''', (self.clock.isoformat(),))

    def login(self):
        response = self.client.post('/api/operator/login', json={'password': 'a sufficiently long password'})
        self.assertEqual(200, response.status_code, response.text)
        self.client.headers['X-CSRF-Token'] = response.json()['csrf']
        return response

    def start_session(self):
        response = self.client.post('/api/activity/session')
        self.assertEqual(200, response.status_code, response.text)

    def events(self, *events):
        response = self.client.post('/api/activity/events', json={'events': events})
        self.assertEqual(200, response.status_code, response.text)

    def metric(self, name):
        with db.get_conn() as conn:
            return dict(conn.execute('''SELECT COALESCE(SUM(samples),0) AS samples, COALESCE(SUM(total),0) AS total
                FROM dashboard_totals WHERE metric=?''', (name,)).fetchone())

    def test_authentication_csrf_remote_origin_expiry_and_logout(self):
        self.assertEqual(401, self.client.get('/api/operator/report').status_code)
        self.assertEqual(403, self.client.post('/api/operator/login', headers={'Origin': 'https://evil.example'},
                                              json={'password': 'a sufficiently long password'}).status_code)
        response = self.login()
        self.assertIn('HttpOnly', response.headers['set-cookie'])
        self.assertIn('SameSite=strict', response.headers['set-cookie'])
        self.assertEqual(403, self.client.post('/api/operator/logout', headers={'X-CSRF-Token': 'wrong'}).status_code)
        self.assertEqual(403, self.client.get('/api/operator/report', headers={'Host': 'evil.example'}).status_code)
        self.assertEqual(403, self.client.get('/api/operator/report', headers={'X-News-Proxy-Peer': '192.0.2.1'}).status_code)
        self.assertEqual(200, self.client.post('/api/operator/logout').status_code)
        self.assertEqual(401, self.client.get('/api/operator/session').status_code)
        self.login()
        with patch.object(operator_auth, 'monotonic', return_value=10**12):
            self.assertEqual(401, self.client.get('/api/operator/session').status_code)

    def test_login_throttling_and_disabled_configuration(self):
        for _ in range(5):
            self.assertEqual(401, self.client.post('/api/operator/login', json={'password': 'incorrect'}).status_code)
        self.assertEqual(429, self.client.post('/api/operator/login', json={'password': 'incorrect'}).status_code)
        with patch.dict(os.environ, {'NEWS_ADMIN_PASSWORD_HASH': ''}):
            self.assertEqual(503, self.client.post('/api/operator/login', json={'password': 'incorrect'}).status_code)

    def test_retry_is_atomic_idempotent_and_never_regenerates_done_work(self):
        self.login()
        body = {'id': str(uuid4()), 'kind': 'retry_failed', 'article_ids': [1, 2, 3]}
        for _ in range(2):
            response = self.client.post('/api/operator/actions', json=body)
            self.assertEqual({'outcome': 'queued:1'}, response.json())
        self.worker.assert_called_once()
        with db.get_conn() as conn:
            states = {r['id']: r['summary_status'] for r in conn.execute('SELECT id, summary_status FROM articles').fetchall()}
            self.assertEqual({1: 'done', 2: 'pending', 3: 'pending'}, states)
            self.assertEqual(1, conn.execute('SELECT COUNT(*) AS n FROM dashboard_actions').fetchone()['n'])
        self.assertEqual(409, self.client.post('/api/operator/actions', json={**body, 'article_ids': [2]}).status_code)
        self.assertEqual(422, self.client.post('/api/operator/actions', json={**body, 'article_ids': list(range(1, 22))}).status_code)

    def test_source_control_preserves_backoff_and_survives_reinitialization(self):
        self.login()
        future = (self.clock + timedelta(hours=1)).isoformat()
        with db.get_conn() as conn:
            conn.execute('UPDATE feed_fetch_state SET failure_count=2, next_fetch_at=? WHERE feed_id=?', (future, self.feed))
        response = self.client.post('/api/operator/actions', json={'id': str(uuid4()), 'kind': 'refresh_source', 'source_id': self.feed})
        self.assertTrue(response.json()['outcome'].startswith('unchanged'))
        self.client.post('/api/operator/actions', json={'id': str(uuid4()), 'kind': 'set_source_enabled', 'source_id': self.feed, 'enabled': False})
        db.init_db()
        with db.get_conn() as conn:
            self.assertEqual(0, conn.execute('SELECT enabled FROM feeds WHERE id=?', (self.feed,)).fetchone()['enabled'])
            self.assertEqual(future, conn.execute('SELECT next_fetch_at FROM feed_fetch_state WHERE feed_id=?', (self.feed,)).fetchone()['next_fetch_at'])

    def test_health_unknown_stale_and_database_error_are_not_healthy(self):
        self.login()
        dashboard_store.pulse('collector', 'idle')
        self.clock += timedelta(minutes=2)
        report = self.client.get('/api/operator/report?days=7').json()
        self.assertEqual('stale', report['workers']['collector']['state'])
        self.assertEqual('unknown', report['workers']['summaries']['state'])
        self.assertIsNone(report['metrics']['queue_ms']['average_ms'])
        self.assertEqual(1, report['queue']['unknown_request_times'])
        for private in ('Private headline', 'Private facts', 'private.example'):
            self.assertNotIn(private, json.dumps(report))
        dashboard_reports.cache.invalidate()
        with patch.object(diagnostics, 'readonly_connection', side_effect=RuntimeError('private connection')):
            failed = self.client.get('/api/operator/report')
        self.assertEqual(503, failed.status_code)
        self.assertNotIn('private connection', failed.text)
        self.assertEqual(422, self.client.get('/api/operator/report?days=999').status_code)

    def test_report_refresh_exposes_committed_recovery_and_preserves_gap_history(self):
        self.login()
        with patch.object(dashboard_store, 'connection', side_effect=TimeoutError('private connection detail')):
            dashboard_store.pulse('collector', 'idle')
        failed = self.client.get('/api/operator/report').json()
        self.assertEqual('degraded', failed['telemetry']['state'])
        self.assertEqual(['worker:collector'], failed['telemetry']['unresolved_components'])
        self.assertNotIn('private connection detail', json.dumps(failed))
        self.assertEqual(failed['telemetry'], self.client.get('/api/operator/report').json()['telemetry'])

        # Another writer cannot conceal the failure, even when reports refresh.
        dashboard_store.pulse('summaries', 'idle')
        self.assertEqual('degraded', self.client.get('/api/operator/report').json()['telemetry']['state'])
        self.clock += timedelta(seconds=1)
        dashboard_store.pulse('collector', 'idle')
        recovered = self.client.get('/api/operator/report').json()
        self.assertEqual('recovered', recovered['telemetry']['state'])
        self.assertEqual(failed['telemetry_last_failure'], recovered['telemetry_last_failure'])
        self.assertEqual(self.clock.isoformat(), recovered['telemetry']['recovered_at'])
        self.assertEqual([], recovered['telemetry']['unresolved_components'])

    def test_queue_timing_restart_identity_and_rollup_deduplication(self):
        with db.get_conn() as conn:
            conn.execute('UPDATE articles SET summary_requested_at=?, summary_request_id=? WHERE id=3',
                         (self.clock.isoformat(), uuid4().hex))
        dashboard_store.requested(3)
        self.clock += timedelta(seconds=5)
        dashboard_store.stage(3, 'operation-1', 'extracting')
        dashboard_store.stage(3, 'operation-1', 'extracting')
        self.assertEqual({'samples': 1, 'total': 5000}, self.metric('queue_ms'))
        dashboard_store.pulse('summaries', 'running')
        with patch.object(dashboard_reports, 'INSTANCE', 'new-process'):
            report = dashboard_reports.build(1)
            self.assertEqual('unknown', report['workers']['summaries']['state'])
            self.assertEqual(0, report['queue']['processing'])
        dashboard_store.stage(3, 'recovery-operation', 'extracting')
        self.assertEqual(1, self.metric('queue_ms')['samples'])
        with patch.object(db, 'get_conn', side_effect=sqlite3.OperationalError('unavailable')):
            dashboard_store.finished(3, 'operation-1', True)  # reporting must not raise

    def test_queue_identity_is_atomic_and_late_observation_does_not_erase_processing(self):
        self.client.post('/api/articles/2/summarize')
        with db.get_conn() as conn:
            first = dict(conn.execute('SELECT summary_request_id, summary_requested_at FROM articles WHERE id=2').fetchone())
        self.assertTrue(first['summary_request_id'])
        self.assertTrue(first['summary_requested_at'])
        dashboard_store.stage(2, 'worker-operation', 'extracting')
        dashboard_store.requested(2)
        self.client.post('/api/articles/2/summarize')
        with db.get_conn() as conn:
            second = dict(conn.execute('SELECT summary_request_id, summary_requested_at FROM articles WHERE id=2').fetchone())
            state = conn.execute('SELECT operation_id, stage FROM dashboard_requests WHERE article_id=2').fetchone()
        self.assertEqual(first, second)
        self.assertEqual('worker-operation', state['operation_id'])
        self.assertEqual('extracting', state['stage'])

    def test_stopped_workers_override_recent_healthy_checkpoints(self):
        self.login()
        dashboard_store.pulse('collector', 'idle')
        dashboard_store.pulse('summaries', 'idle')
        self.app.state.collector = MagicMock()
        self.app.state.collector.task.done.return_value = True
        self.app.state.scheduler = MagicMock(running=False)
        report = self.client.get('/api/operator/report').json()
        self.assertEqual('unavailable', report['workers']['collector']['state'])
        self.assertEqual('unavailable', report['workers']['summaries']['state'])

    def test_session_actions_views_and_cross_tab_duration_are_deduplicated(self):
        self.start_session()
        self.assertEqual(0, dashboard_reports.build(1)['active_sessions'])
        view1, view2 = str(uuid4()), str(uuid4())
        opening = {'id': view1, 'view_id': view1, 'kind': 'summary_open', 'article_id': 1, 'version_id': 'version-1'}
        self.events(opening, opening)
        self.events({**opening, 'id': view2, 'view_id': view2})
        self.clock += timedelta(seconds=10)
        timing = {'id': str(uuid4()), 'view_id': view1, 'kind': 'view_time', 'milliseconds': 10000}
        self.events(timing, timing)
        self.events({**timing, 'id': str(uuid4()), 'view_id': view2})
        self.assertEqual({'samples': 0, 'total': 10000}, self.metric('view_ms'))
        self.assertEqual(2, self.metric('summary_open')['samples'])
        self.assertEqual(1, self.metric('active_sessions_daily')['samples'])
        self.clock += timedelta(minutes=6)
        self.events({**timing, 'id': str(uuid4())})
        self.assertEqual(0, dashboard_reports.build(1)['active_sessions'])
        self.clock += timedelta(minutes=25)
        self.assertEqual(401, self.client.post('/api/activity/events', json={'events': [timing]}).status_code)

    def test_source_opens_repeat_without_marking_read_and_requests_have_real_outcomes(self):
        self.start_session()
        for _ in range(2):
            self.events({'id': str(uuid4()), 'kind': 'source_open', 'article_id': 1})
        self.assertEqual(2, self.metric('source_open')['samples'])
        with db.get_conn() as conn:
            self.assertIsNone(conn.execute('SELECT read_at FROM articles WHERE id=1').fetchone()['read_at'])
        for article_id, metric in ((2, 'request_queued'), (2, 'request_pending'), (1, 'request_done')):
            response = self.client.post(f'/api/articles/{article_id}/summarize', headers={'X-Activity-Event': str(uuid4())})
            self.assertEqual(200, response.status_code)
            self.assertEqual(1, self.metric(metric)['samples'])

    def test_retention_opt_out_and_article_deletion_keep_anonymous_totals(self):
        self.start_session()
        view = str(uuid4())
        self.events({'id': view, 'view_id': view, 'kind': 'summary_open', 'article_id': 1, 'version_id': 'version-1'})
        self.clock += timedelta(seconds=5)
        self.events({'id': str(uuid4()), 'view_id': view, 'kind': 'view_time', 'milliseconds': 5000})
        with db.get_conn() as conn:
            conn.execute('DELETE FROM articles WHERE id=1')
        self.assertIsNone(dashboard_reports.build(1)['viewing'][0]['article_id'])
        self.assertEqual(200, self.client.post('/api/activity/forget').status_code)
        with db.get_conn() as conn:
            self.assertEqual(0, conn.execute('SELECT COUNT(*) AS n FROM activity_events').fetchone()['n'])
        self.assertEqual(5000, self.metric('view_ms')['total'])
        self.clock += timedelta(days=8)
        dashboard_store.cleanup()
        self.assertEqual(1, self.metric('summary_open')['samples'])
        self.clock += timedelta(days=23)
        dashboard_store.cleanup()
        self.assertEqual(0, self.metric('summary_open')['samples'])

    def test_payload_validation_and_unknown_views_do_not_create_duration(self):
        self.start_session()
        event = {'id': str(uuid4()), 'view_id': str(uuid4()), 'kind': 'view_time', 'milliseconds': 1000}
        self.events(event)
        self.assertEqual(0, self.metric('view_ms')['total'])
        for changes in ({'milliseconds': 999999}, {'user_id': 'forged'}, {'kind': 'request_queued'}):
            self.assertEqual(422, self.client.post('/api/activity/events', json={'events': [{**event, **changes}]}).status_code)


@unittest.skipUnless(os.environ.get('NEWS_TEST_POSTGRES_URL'), 'no isolated PostgreSQL CI connection configured')
class DashboardPostgresTests(DashboardTests):
    """Run the same contracts against a full disposable schema, including RLS DDL."""
    def database(self):
        self.enterContext(patch.object(db, 'DATABASE_URL', os.environ['NEWS_TEST_POSTGRES_URL']))
        self.enterContext(patch.object(db, '_pool', None))
        self.raw = db.get_conn().connection
        schema = 'dashboard_test_' + uuid4().hex
        self.raw.execute(f'SET search_path TO {schema}, public')
        self.raw.commit()
        def cleanup():
            self.raw.rollback()
            self.raw.execute(f'DROP SCHEMA IF EXISTS {schema} CASCADE')
            self.raw.commit()
            self.raw.close()
        self.addCleanup(cleanup)
        schema_file = self.directory / 'schema_postgres.sql'
        schema_file.write_text(db.POSTGRES_SCHEMA_PATH.read_text().replace('news.', schema + '.').replace('EXISTS news;', 'EXISTS ' + schema + ';'))
        self.enterContext(patch.object(db, 'POSTGRES_SCHEMA_PATH', schema_file))
        @contextmanager
        def connection(**_options):
            with self.raw.transaction():
                yield db.PostgresConnection(self.raw)
        self.enterContext(patch.object(db, 'get_conn', connection))
        # Use the same isolated connection for read-only report comparisons.
        @contextmanager
        def readonly():
            with self.raw.transaction():
                self.raw.execute('SET TRANSACTION READ ONLY')
                yield db.PostgresConnection(self.raw)
        self.enterContext(patch.object(diagnostics, 'readonly_connection', readonly))
        db.init_db()
        rows = self.raw.execute('''SELECT relrowsecurity, relacl FROM pg_class c
            JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s
            AND c.relkind='r' AND (c.relname LIKE 'dashboard_%%' OR c.relname LIKE 'activity_%%')''', (schema,)).fetchall()
        self.assertEqual(8, len(rows))
        self.assertTrue(all(row['relrowsecurity'] for row in rows))
        # No default PUBLIC table grants. Live Supabase role configuration still
        # needs separate environment verification; CI does not have those roles.
        grants = self.raw.execute('''SELECT COUNT(*) AS n FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,
            LATERAL aclexplode(COALESCE(c.relacl, acldefault('r', c.relowner))) a
            WHERE n.nspname=%s AND c.relkind='r' AND a.grantee=0''', (schema,)).fetchone()['n']
        self.assertEqual(0, grants)
        self.raw.commit()
