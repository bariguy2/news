"""Short transactions for source state and idempotent article publication."""

from datetime import UTC, datetime, timedelta
from html import unescape
import json
import logging
import random
import re
import sqlite3
from uuid import uuid4

from app import db
from app.config import RECENCY_WINDOW_HOURS
from app.ingest.http import origin
from app.ingest.identity import canonical_url
from app.feed_cache import invalidate_feed

logger = logging.getLogger(__name__)


def selected_categories(conn, *, lock=False):
    suffix = ' FOR SHARE' if lock and not isinstance(conn, sqlite3.Connection) else ''
    row = conn.execute('SELECT selected_categories FROM preferences WHERE id = 1' + suffix).fetchone()
    try:
        values = json.loads(row['selected_categories']) if row else []
        return list(dict.fromkeys(v.strip() for v in values if isinstance(v, str) and v.strip())) if isinstance(values, list) else []
    except (ValueError, TypeError):
        return []


def due_sources(now=None):
    now = now or datetime.now(UTC)
    with db.get_conn() as conn:
        categories = selected_categories(conn)
        rows = [dict(r) for r in conn.execute('''SELECT f.*, s.next_fetch_at, s.etag,
            s.last_modified, s.effective_url, s.last_attempt_at, s.cooldown_until,
            s.failure_count FROM feeds f JOIN feed_fetch_state s ON f.id = s.feed_id
            ORDER BY s.next_fetch_at, f.id''').fetchall()]
    cooldowns = {}
    for row in rows:
        if row['cooldown_until']:
            for url in (row['url'], row['effective_url'] or row['url']):
                key = origin(url)
                cooldowns[key] = max(cooldowns.get(key, ''), row['cooldown_until'])
    return [row for row in rows if row['enabled'] and row['category'] in categories
            and row['next_fetch_at'] <= now.isoformat()
            and all(cooldowns.get(origin(url), '') <= now.isoformat()
                    for url in (row['url'], row['effective_url'] or row['url']))]


def request_refresh():
    """Coalesce triggers; retries and publisher cooldowns cannot be bypassed."""
    now = datetime.now(UTC)
    def update(conn):
        categories = selected_categories(conn)
        for row in conn.execute('''SELECT f.id, f.category, s.* FROM feeds f
            JOIN feed_fetch_state s ON s.feed_id = f.id WHERE f.enabled = 1''').fetchall():
            if row['category'] not in categories or row['failure_count']:
                continue
            earliest = now
            if row['last_attempt_at']:
                earliest = max(earliest, datetime.fromisoformat(row['last_attempt_at']) + timedelta(seconds=30))
            if row['cooldown_until']:
                earliest = max(earliest, datetime.fromisoformat(row['cooldown_until']))
            if row['next_fetch_at'] > earliest.isoformat():
                conn.execute('UPDATE feed_fetch_state SET next_fetch_at = ? WHERE feed_id = ?',
                             (earliest.isoformat(), row['id']))
    db.write_transaction(update)


def plain_text(value, limit):
    return unescape(re.sub(r'<[^>]*>', ' ', str(value or ''))).strip()[:limit]


def entry_values(entry, now):
    url = str(entry.get('link') or '').strip()
    title = plain_text(entry.get('title'), 2000)
    key = canonical_url(url) if len(url) <= 8192 else None
    if not key or not title:
        return None
    published = entry.get('published_parsed')
    stamp = None
    if published:
        try:
            stamp = datetime(*published[:6], tzinfo=UTC)
        except (ValueError, TypeError):
            pass
    if stamp and stamp < now - timedelta(hours=RECENCY_WINDOW_HOURS):
        return None
    # Suspect future timestamps become undated instead of pinning the feed.
    if stamp and stamp > now + timedelta(minutes=5):
        stamp = None
    return url, key, title, stamp.isoformat() if stamp else None, plain_text(entry.get('summary'), 12000)


def store_entries(conn, feed, entries, now):
    counts = {'inserted': 0, 'duplicate': 0, 'rejected': 0, 'changed': 0}
    inserted_ids = []
    for entry in entries:
        values = entry_values(entry, now)
        if values is None:
            counts['rejected'] += 1
            continue
        url, key, title, published, excerpt = values
        inserted = conn.execute('''INSERT INTO articles
            (feed_id, url, canonical_url, title, source, category, published_at,
             fetched_at, discovered_at, raw_excerpt, summary_status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unrequested')
            ON CONFLICT DO NOTHING RETURNING id''',
            (feed['id'], url, key, title, feed['name'], feed['category'], published,
             now.isoformat(), now.isoformat(), excerpt)).fetchone()
        if inserted:
            article_id = inserted['id']
            inserted_ids.append(article_id)
            counts['inserted'] += 1
        else:
            existing = conn.execute('''SELECT id, title, raw_excerpt FROM articles
                WHERE url = ? OR canonical_url = ? ORDER BY id LIMIT 1''', (url, key)).fetchone()
            if existing is None:
                raise RuntimeError('Article identity conflict without representative')
            article_id = existing['id']
            counts['duplicate'] += 1
            counts['changed'] += int(existing['title'] != title or (existing['raw_excerpt'] or '') != excerpt)
        conn.execute('''INSERT INTO article_discoveries
            (article_id, feed_id, observed_url, category, first_seen_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(article_id, feed_id, observed_url)
            DO UPDATE SET last_seen_at = excluded.last_seen_at''',
            (article_id, feed['id'], url, feed['category'], now.isoformat(), now.isoformat()))
    return inserted_ids, counts


def publish(feed, result, *, now=None, jitter=None):
    now = now or datetime.now(UTC)
    jitter = random.uniform(0, 15) if jitter is None else jitter
    run_id = str(uuid4())
    def transaction(conn):
        if feed['category'] not in selected_categories(conn, lock=True):
            return None
        suffix = ' FOR SHARE' if not isinstance(conn, sqlite3.Connection) else ''
        current = conn.execute('SELECT enabled, url, category FROM feeds WHERE id = ?' + suffix,
                               (feed['id'],)).fetchone()
        if not current or not current['enabled'] or current['url'] != feed['url'] or current['category'] != feed['category']:
            return None
        ids, counts = store_entries(conn, feed, result.entries, result.started_at)
        state = conn.execute('SELECT * FROM feed_fetch_state WHERE feed_id = ?', (feed['id'],)).fetchone()
        healthy = result.outcome in ('ok', 'not_modified')
        failures = 0 if healthy else state['failure_count'] + 1
        seconds = max(30, feed['poll_seconds']) if healthy else min(1800, 120 * 2 ** min(failures - 1, 4))
        if result.status in (401, 403, 404, 410):
            seconds = max(seconds, 1800)
        next_at = now + timedelta(seconds=seconds + jitter)
        if result.retry_at:
            next_at = max(next_at, result.retry_at)
        conn.execute('''UPDATE feed_fetch_state SET next_fetch_at = ?, etag = ?, last_modified = ?,
            effective_url = ?, last_attempt_at = ?, last_success_at = ?, failure_count = ?,
            error_code = ?, http_status = ?, cooldown_until = ? WHERE feed_id = ?''',
            (next_at.isoformat(), result.etag if healthy else state['etag'],
             result.last_modified if healthy else state['last_modified'],
             result.effective_url if healthy else state['effective_url'], result.started_at.isoformat(),
             now.isoformat() if healthy else state['last_success_at'], failures,
             None if healthy else result.outcome, result.status,
             result.retry_at.isoformat() if result.retry_at else None, feed['id']))
        if result.retry_at:
            # Persist origin throttling for other feeds, including redirect targets.
            blocked = {origin(feed['url']), origin(result.effective_url or feed['url'])}
            for other in conn.execute('''SELECT f.id, f.url, s.effective_url, s.cooldown_until
                FROM feeds f JOIN feed_fetch_state s ON f.id = s.feed_id''').fetchall():
                if {origin(other['url']), origin(other['effective_url'] or other['url'])} & blocked:
                    until = max(other['cooldown_until'] or '', result.retry_at.isoformat())
                    conn.execute('UPDATE feed_fetch_state SET cooldown_until = ? WHERE feed_id = ?', (until, other['id']))
        conn.execute('''INSERT INTO feed_fetch_runs (id, feed_id, started_at, finished_at, outcome,
            http_status, bytes_received, parsed_count, inserted_count, duplicate_count, rejected_count, changed_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (run_id, feed['id'], result.started_at.isoformat(), now.isoformat(), result.outcome,
             result.status, result.bytes_received, result.parsed_count, counts['inserted'],
             counts['duplicate'], counts['rejected'], counts['changed']))
        return ids
    ids = db.write_transaction(transaction)
    if ids is None:
        return []
    if result.entries:
        invalidate_feed()
    committed_at = datetime.now(UTC).isoformat()
    try:
        # Commit acknowledgement is only known after the publication transaction.
        # Missing telemetry stays unknown; it cannot undo or retry publication.
        db.write_transaction(lambda conn: conn.execute(
            'UPDATE feed_fetch_runs SET committed_at = ? WHERE id = ?', (committed_at, run_id)))
    except Exception as exc:
        logger.warning('Commit timing unavailable: feed_id=%s type=%s', feed['id'], type(exc).__name__)
    return ids


def retain_recent(now=None):
    now = now or datetime.now(UTC)
    def transaction(conn):
        count = conn.execute('''DELETE FROM articles WHERE summary_status != 'pending'
            AND COALESCE(published_at, fetched_at) < ?''',
            ((now - timedelta(hours=RECENCY_WINDOW_HOURS)).isoformat(),)).rowcount
        conn.execute('DELETE FROM feed_fetch_runs WHERE finished_at < ?', ((now - timedelta(days=7)).isoformat(),))
        return count
    count = db.write_transaction(transaction)
    if count:
        invalidate_feed()
    return count
