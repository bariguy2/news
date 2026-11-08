"""Anonymous, local browser activity. All timestamps and identities are server-owned."""

from datetime import timedelta, datetime
import hashlib
import os
import secrets
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.dashboard_store import connection, now, add_total, best_effort
from app.operator_auth import same_origin

router = APIRouter(prefix='/api/activity', dependencies=[Depends(same_origin)])
COOKIE = 'news_activity'


def enabled():
    return os.getenv('NEWS_ACTIVITY_ENABLED', '1') == '1'


def session_id(request):
    token = request.cookies.get(COOKIE, '')
    return hashlib.sha256(token.encode()).hexdigest() if token else None


def current_session(conn, request, stamp):
    row = conn.execute('SELECT * FROM activity_sessions WHERE id=?', (session_id(request),)).fetchone()
    return row if row and row['last_action_at'] >= (stamp - timedelta(minutes=30)).isoformat() else None


@router.post('/session')
def session(request: Request, response: Response):
    if not enabled():
        raise HTTPException(503, 'Activity recording disabled')
    stamp = now()
    with connection() as conn:
        row = current_session(conn, request, stamp)
        if row:
            token = request.cookies[COOKIE]
        else:
            token = secrets.token_urlsafe(32)
            conn.execute('''INSERT INTO activity_sessions(id, started_at, last_action_at, last_duration_at)
                VALUES (?, ?, ?, ?)''', (hashlib.sha256(token.encode()).hexdigest(),
                                         stamp.isoformat(), stamp.isoformat(), stamp.isoformat()))
    response.set_cookie(COOKIE, token, httponly=True, samesite='strict',
                        secure=request.url.scheme == 'https', max_age=1800, path='/api')
    response.headers['Cache-Control'] = 'no-store'
    return {'enabled': True}


@router.post('/forget')
def forget(request: Request, response: Response):
    with connection() as conn:
        conn.execute('DELETE FROM activity_sessions WHERE id=?', (session_id(request),))
    response.delete_cookie(COOKIE, path='/api')
    return {'status': 'forgotten'}


class ActivityEvent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    kind: Literal['navigation', 'summary_open', 'source_open', 'view_time']
    article_id: int | None = Field(default=None, gt=0)
    version_id: str | None = Field(default=None, max_length=64)
    view_id: UUID | None = None
    milliseconds: int = Field(default=0, ge=0, le=15000)


class Batch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    events: list[ActivityEvent] = Field(max_length=20)


def accept_event(conn, row, event, stamp):
    identity, sid, at = str(event.id), row['id'], stamp.isoformat()
    if conn.execute('SELECT id FROM activity_events WHERE id=?', (identity,)).fetchone():
        return
    version = None
    if event.kind == 'summary_open':
        article = conn.execute('SELECT summary_status, summary_version_id FROM articles WHERE id=?',
                               (event.article_id,)).fetchone()
        if article is None:
            return
        if (article['summary_status'] != 'done' or not event.view_id
                or not event.version_id or article['summary_version_id'] != event.version_id):
            return
        version = event.version_id
    if event.kind == 'view_time':
        view = conn.execute('SELECT * FROM activity_views WHERE id=? AND session_id=?',
                            (str(event.view_id), sid)).fetchone()
        if view is None:
            return
        # Serialize sessions so concurrent tabs cannot add overlapping elapsed time.
        elapsed = max(0, int((stamp - datetime.fromisoformat(row['last_duration_at'])).total_seconds() * 1000))
        duration = min(event.milliseconds, elapsed)
        if duration:
            add_total(conn, at, 'view_ms', view['version_id'], duration, 0)
            daily_view = conn.execute('''INSERT INTO activity_events(id, session_id, observed_at)
                VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING RETURNING id''',
                ('viewday:' + view['id'] + at[:10], sid, at)).fetchone()
            if daily_view:
                add_total(conn, at, 'measured_views', view['version_id'])
            conn.execute('UPDATE activity_views SET duration_ms=duration_ms+? WHERE id=?', (duration, view['id']))
            conn.execute('UPDATE activity_sessions SET last_duration_at=? WHERE id=?', (at, sid))
            row = {**dict(row), 'last_duration_at': at}
    elif event.kind == 'summary_open':
        inserted = conn.execute('''INSERT INTO activity_views(id, session_id, version_id, created_at)
            VALUES (?, ?, ?, ?) ON CONFLICT(id) DO NOTHING RETURNING id''',
            (str(event.view_id), sid, version, at)).fetchone()
        if inserted:
            add_total(conn, at, 'summary_open', version)
    else:
        add_total(conn, at, event.kind)
    conn.execute('INSERT INTO activity_events(id, session_id, observed_at) VALUES (?, ?, ?)', (identity, sid, at))
    if event.kind != 'view_time':
        mark_active(conn, sid, at)
    return row


def mark_active(conn, sid, at):
    conn.execute('UPDATE activity_sessions SET last_action_at=?, has_activity=1 WHERE id=?', (at, sid))
    inserted = conn.execute('''INSERT INTO activity_events(id, session_id, observed_at)
        VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING RETURNING id''', ('day:' + sid + at[:10], sid, at)).fetchone()
    if inserted:
        add_total(conn, at, 'active_sessions_daily')


@router.post('/events')
def events(batch: Batch, request: Request):
    if not enabled():
        raise HTTPException(503, 'Activity recording disabled')
    stamp = now()
    with connection() as conn:
        # A write lock is acquired by connection() on SQLite. Lock only this
        # session on PostgreSQL; no database-wide or cross-tab client lock.
        if not hasattr(conn, 'row_factory'):
            conn.execute('SELECT id FROM activity_sessions WHERE id=? FOR UPDATE', (session_id(request),))
        row = current_session(conn, request, stamp)
        if row is None:
            raise HTTPException(401, 'Activity session expired')
        recent = conn.execute('SELECT COUNT(*) AS total FROM activity_events WHERE session_id=? AND observed_at >= ?',
                              (row['id'], (stamp-timedelta(minutes=1)).isoformat())).fetchone()['total']
        if recent + len(batch.events) > 120:
            raise HTTPException(429, 'Activity rate limit')
        for item in batch.events:
            row = accept_event(conn, row, item, stamp) or row
    return {'status': 'accepted'}


def record_request(request, article_id, outcome):
    """Only an accepted API summary request creates this metric; polling cannot."""
    if not enabled() or request is None:
        return
    try:
        identity = str(UUID(request.headers.get('x-activity-event', '')))
    except ValueError:
        return
    stamp = now()
    def write(conn):
        row = current_session(conn, request, stamp)
        if row is None:
            return False
        inserted = conn.execute('''INSERT INTO activity_events(id, session_id, observed_at)
            VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING RETURNING id''',
            (identity, row['id'], stamp.isoformat())).fetchone()
        if inserted:
            add_total(conn, stamp.isoformat(), 'request_' + outcome)
            mark_active(conn, row['id'], stamp.isoformat())
        return bool(inserted)
    best_effort(write, component='reader_requests')
