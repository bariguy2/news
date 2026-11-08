"""Bounded, best-effort operational measurements and transactional rollups.

This is observability, not a queue. Article state and AI accounting remain the
source of truth. Missing telemetry never authorizes replaying completed work.
"""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import sqlite3
import logging
from threading import Lock
from time import monotonic
from uuid import uuid4

from app import db

INSTANCE = uuid4().hex
_lock = Lock()
_failed_at = None
_last_logged = 0
_write_states = {}


def now():
    return datetime.now(UTC)


@contextmanager
def connection():
    with db.get_conn(acquisition_timeout=0.1) as conn:
        if isinstance(conn, sqlite3.Connection):
            conn.execute('PRAGMA busy_timeout = 100')
            conn.execute('BEGIN IMMEDIATE')
            deadline = monotonic() + 0.5
            conn.set_progress_handler(lambda: int(monotonic() > deadline), 1000)
        else:
            conn.execute("SET LOCAL lock_timeout = '100ms'")
            conn.execute("SET LOCAL statement_timeout = '500ms'")
        try:
            yield conn
        finally:
            if isinstance(conn, sqlite3.Connection):
                conn.set_progress_handler(None, 0)


def best_effort(operation, *, component='general'):
    """Track committed writes by fixed reporting path, never by article/session ID.

    A skipped operation can return False. Only a later successful write in the
    failed path establishes recovery; an older in-flight write cannot do so.
    """
    global _failed_at, _last_logged
    with _lock:
        state = _write_states.setdefault(component, {
            'generation': 0, 'unresolved': False, 'last_success_at': None,
            'recovered_at': None,
        })
        generation = state['generation']
    try:
        with connection() as conn:
            result = operation(conn)
        # Exiting connection() acknowledges the commit, which can itself fail.
        if result is not False:
            with _lock:
                state['last_success_at'] = now().isoformat()
                if state['unresolved'] and state['generation'] == generation:
                    state['unresolved'] = False
                    state['recovered_at'] = state['last_success_at']
        return result
    except Exception as exc:
        with _lock:
            _failed_at = now().isoformat()
            state['generation'] += 1
            state['unresolved'] = True
            emit = monotonic() - _last_logged >= 60
            if emit:
                _last_logged = monotonic()
        if emit:
            from app.telemetry import event
            event('dashboard_write_failed', level=logging.WARNING,
                  stage=component, error_type=type(exc).__name__)
        return None


def last_failure():
    with _lock:
        return _failed_at


def reporting_status():
    """Process-local evidence, independent of the cached aggregate report."""
    with _lock:
        unresolved = sorted(name for name, state in _write_states.items() if state['unresolved'])
        success = max((s['last_success_at'] for s in _write_states.values()
                       if s['last_success_at']), default=None)
        recovered = max((s['recovered_at'] for s in _write_states.values()
                         if s['recovered_at']), default=None)
        status = 'degraded' if unresolved else 'recovered' if _failed_at else 'ok' if success else 'unknown'
        return {'state': status, 'last_failure_at': _failed_at,
                'last_success_at': success, 'recovered_at': recovered if status == 'recovered' else None,
                'unresolved_components': unresolved}


def add_total(conn, stamp, metric, subject='', value=0, count=1):
    conn.execute('''INSERT INTO dashboard_totals(day, metric, subject, samples, total)
        VALUES (?, ?, ?, ?, ?) ON CONFLICT(day, metric, subject) DO UPDATE SET
        samples = dashboard_totals.samples + excluded.samples,
        total = dashboard_totals.total + excluded.total''',
        (stamp[:10], metric, subject, count, value))


def record(conn, identity, metric, *, subject='', value=0, stamp=None):
    stamp = stamp or now().isoformat()
    inserted = conn.execute('''INSERT INTO dashboard_events(id, observed_at, metric, subject, value)
        VALUES (?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING RETURNING id''',
        (identity, stamp, metric, subject, value)).fetchone()
    if inserted:
        add_total(conn, stamp, metric, subject, value)
    return bool(inserted)


def pulse(worker, state):
    stamp = now().isoformat()
    best_effort(lambda conn: conn.execute('''INSERT INTO dashboard_workers(name, instance, state, observed_at)
        VALUES (?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET instance=excluded.instance,
        state=excluded.state, observed_at=excluded.observed_at''', (worker, INSTANCE, state, stamp)),
        component='worker:' + worker)


def requested(article_id):
    stage(article_id, None, 'queued')


def stage(article_id, operation_id, name):
    stamp = now().isoformat()
    def write(conn):
        article = conn.execute('''SELECT summary_status, summary_requested_at, summary_request_id
            FROM articles WHERE id=?''', (article_id,)).fetchone()
        if article is None:
            return False
        if name in ('done', 'failed'):
            if article['summary_status'] != name:
                return False  # A new request may already have superseded this result.
        elif article['summary_status'] != 'pending':
            return False
        row = conn.execute('SELECT * FROM dashboard_requests WHERE article_id=?', (article_id,)).fetchone()
        cycle = article['summary_request_id'] or (row['cycle_id'] if row else uuid4().hex)
        if name == 'queued' and row and row['cycle_id'] == cycle:
            return False  # Do not overwrite a worker that beat this observation write.
        if name in ('done', 'failed') and row and row['operation_id'] != operation_id:
            return False
        conn.execute('''INSERT INTO dashboard_requests
            (article_id, cycle_id, requested_at, operation_id, instance, stage, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(article_id) DO UPDATE SET
            cycle_id=excluded.cycle_id, requested_at=excluded.requested_at,
            operation_id=excluded.operation_id, instance=excluded.instance,
            stage=excluded.stage, updated_at=excluded.updated_at''',
            (article_id, cycle, article['summary_requested_at'], operation_id, INSTANCE, name, stamp))
        first_dispatch = row is None or row['cycle_id'] != cycle or row['operation_id'] is None
        if name == 'extracting' and article['summary_requested_at'] and first_dispatch:
            elapsed = int((datetime.fromisoformat(stamp) - datetime.fromisoformat(article['summary_requested_at'])).total_seconds() * 1000)
            if elapsed >= 0:
                record(conn, cycle + ':queue', 'queue_ms', value=elapsed, stamp=stamp)
    best_effort(write, component='requests')


def timing(operation_id, name, elapsed_ms):
    best_effort(lambda conn: record(conn, operation_id + ':' + name, name + '_ms', value=elapsed_ms),
                component='timing:' + name)


def finished(article_id, operation_id, success):
    stage(article_id, operation_id, 'done' if success else 'failed')
    best_effort(lambda conn: record(conn, operation_id + ':result',
                                  'summary_saved' if success else 'summary_failed', subject=str(article_id)),
                component='summary_results')


def feed_result(run_id, feed_id, outcome, elapsed_ms):
    def write(conn):
        result_added = record(conn, run_id + ':result', 'fetch_ok' if outcome in ('ok', 'not_modified') else 'fetch_failed',
                              subject=str(feed_id))
        timing_added = record(conn, run_id + ':time', 'fetch_ms', value=elapsed_ms)
        return result_added or timing_added
    best_effort(write, component='feed_results')


def cleanup():
    stamp = now()
    def write(conn):
        cutoff = (stamp - timedelta(days=7)).isoformat()
        for table, field in (('dashboard_events', 'observed_at'), ('dashboard_actions', 'created_at'),
                             ('activity_events', 'observed_at'), ('activity_views', 'created_at'),
                             ('activity_sessions', 'last_action_at')):
            conn.execute(f'''DELETE FROM {table} WHERE id IN
                (SELECT id FROM {table} WHERE {field} < ? ORDER BY {field} LIMIT 1000)''', (cutoff,))
        conn.execute('''DELETE FROM dashboard_totals WHERE (day, metric, subject) IN
            (SELECT day, metric, subject FROM dashboard_totals WHERE day < ?
             ORDER BY day, metric, subject LIMIT 1000)''', ((stamp - timedelta(days=29)).date().isoformat(),))
    best_effort(write, component='retention')
