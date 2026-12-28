"""Calendar archive coverage and explicit, shared date fetches."""

from datetime import UTC, date, datetime, timedelta
from threading import BoundedSemaphore
from time import monotonic
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app import db
from app.accounts import AccountDependency, preference_row, require_account
from app.config import ARCHIVE_DAYS
from app.feed_cache import invalidate_feed
from app.ingest.archive import ARCHIVE_ENDPOINTS, ArchiveFetchError, fetch_archive
from app.ingest.schedule import parse_categories
from app.ingest.storage import store_entries
from app.telemetry import event


router = APIRouter(prefix='/api/archive', tags=['archive'], dependencies=[Depends(require_account)])
fetch_slot = BoundedSemaphore(1)
LEASE = timedelta(minutes=2)
RETRY_DELAY = timedelta(minutes=2)


class ArchiveStatus(BaseModel):
    state: Literal['outside_window', 'unavailable', 'ready', 'fetching', 'checked', 'limited']
    sources: list[str] = Field(default_factory=list)
    can_fetch: bool = False
    retry_after_seconds: int | None = None


def source_scope(conn, account, publisher):
    preferences = preference_row(conn, account)
    if preferences is None or not preferences['onboarded']:
        return []
    categories = set(parse_categories(preferences['selected_categories']))
    publisher_key = publisher.strip().casefold()
    rows = conn.execute('''SELECT id, name, category, catalog_key FROM feeds
        WHERE enabled = 1 AND catalog_key IN (?, ?) ORDER BY id''', tuple(ARCHIVE_ENDPOINTS)).fetchall()
    return [dict(row) for row in rows if row['category'] in categories
            and (not publisher_key or row['name'].casefold() == publisher_key)]


def read_scope(day, account, publisher):
    now = datetime.now(UTC)
    if not 1 <= (now.date() - day).days <= ARCHIVE_DAYS:
        return [], ArchiveStatus(state='outside_window')
    with db.get_conn() as conn:
        feeds = source_scope(conn, account, publisher)
        if not feeds:
            return [], ArchiveStatus(state='unavailable')
        rows = {row['feed_id']: row for row in conn.execute(
            'SELECT feed_id, state, retry_at FROM archive_fetches WHERE day = ?', (day.isoformat(),))}
        cooldowns = {row['feed_id']: row['retry_at'] for row in conn.execute('''
            SELECT feed_id, MAX(retry_at) AS retry_at FROM archive_fetches
            WHERE state = 'failed' AND retry_at > ? GROUP BY feed_id''', (now.isoformat(),))}
    eligible, states, waits = [], [], []
    for feed in feeds:
        row = rows.get(feed['id'])
        state = row['state'] if row else 'ready'
        retry_at = max(row['retry_at'] if row else '', cooldowns.get(feed['id'], ''))
        if state in ('complete', 'limited'):
            states.append(state)
        elif retry_at and retry_at > now.isoformat():
            states.append('running' if state == 'running' else 'failed')
            waits.append(max(1, int((datetime.fromisoformat(retry_at) - now).total_seconds()) + 1))
        else:
            states.append('ready')
            eligible.append(feed)
    if 'running' in states:
        status = 'fetching'
    elif all(state == 'complete' for state in states):
        status = 'checked'
    elif all(state == 'ready' for state in states) and not any(feed['id'] in rows for feed in feeds):
        status = 'ready'
    else:
        status = 'limited'
    return eligible, ArchiveStatus(state=status, sources=[feed['name'] for feed in feeds],
                                   can_fetch=bool(eligible), retry_after_seconds=min(waits, default=None))


def claim(feed, day, now):
    token = uuid4().hex
    def transaction(conn):
        return conn.execute('''INSERT INTO archive_fetches (day, feed_id, state, retry_at, claim_token)
            VALUES (?, ?, 'running', ?, ?)
            ON CONFLICT(day, feed_id) DO UPDATE SET state = excluded.state,
                retry_at = excluded.retry_at, claim_token = excluded.claim_token
            WHERE archive_fetches.state IN ('running', 'failed') AND archive_fetches.retry_at <= ?
            RETURNING claim_token''', (day.isoformat(), feed['id'], (now + LEASE).isoformat(),
                                       token, now.isoformat())).fetchone()
    return token if db.write_transaction(transaction) is not None else None


def finish(feed, day, token, entries, state, retry_at):
    now = datetime.now(UTC)
    def transaction(conn):
        owned = conn.execute('''UPDATE archive_fetches SET state = ?, retry_at = ?
            WHERE day = ? AND feed_id = ? AND claim_token = ? RETURNING feed_id''',
            (state, retry_at.isoformat(), day.isoformat(), feed['id'], token)).fetchone()
        if owned is None:
            return 0
        lock = ' FOR SHARE' if isinstance(conn, db.PostgresConnection) else ''
        enabled = conn.execute('SELECT enabled FROM feeds WHERE id = ?' + lock, (feed['id'],)).fetchone()
        if enabled is None or not enabled['enabled']:
            conn.execute('DELETE FROM archive_fetches WHERE day = ? AND feed_id = ?', (day.isoformat(), feed['id']))
            return 0
        _, counts = store_entries(conn, feed, entries, now, archive_day=day)
        if counts['rejected']:
            conn.execute('UPDATE archive_fetches SET state = ? WHERE day = ? AND feed_id = ?',
                         ('limited', day.isoformat(), feed['id']))
        return counts['inserted'] + counts['duplicate']
    if db.write_transaction(transaction):
        invalidate_feed()


@router.get('/{day}', response_model=ArchiveStatus)
def archive_status(day: date, publisher: str = Query('', max_length=200), account: AccountDependency = None):
    return read_scope(day, account, publisher)[1]


@router.post('/{day}', response_model=ArchiveStatus)
def request_archive(day: date, publisher: str = Query('', max_length=200), account: AccountDependency = None):
    feeds, status = read_scope(day, account, publisher)
    if not feeds:
        return status
    if not fetch_slot.acquire(blocking=False):
        raise HTTPException(status_code=429, detail='An archive fetch is already running. Please try again shortly.')
    try:
        feeds, _ = read_scope(day, account, publisher)
        for feed in feeds:
            token = claim(feed, day, datetime.now(UTC))
            if token is None:
                continue
            started = monotonic()
            try:
                entries, limited = fetch_archive(feed['catalog_key'], day)
            except ArchiveFetchError as exc:
                current = datetime.now(UTC)
                retry_at = max(current + RETRY_DELAY, exc.retry_at or current)
                finish(feed, day, token, [], 'failed', retry_at)
                event('archive_source_unavailable', source_key=feed['catalog_key'], day=day.isoformat())
            else:
                finish(feed, day, token, entries, 'limited' if limited else 'complete', datetime.now(UTC))
                event('archive_source_checked', source_key=feed['catalog_key'], day=day.isoformat(),
                      headlines=len(entries), limited=limited, elapsed_ms=round((monotonic() - started) * 1000))
        return read_scope(day, account, publisher)[1]
    finally:
        fetch_slot.release()
