"""Short transactions for source state and idempotent article publication."""

from datetime import UTC, datetime, timedelta
from html import unescape
from itertools import batched
import logging
import random
import re
import sqlite3
from uuid import uuid4

from app import config, db
from app.config import ARCHIVE_DAYS, RECENCY_WINDOW_HOURS
from app.ingest.http import origin
from app.ingest.identity import canonical_url
from app.feed_cache import invalidate_feed
from app.ingest.schedule import account_categories, get_schedule, invalidate_schedule, parse_categories, read_schedule
from app.telemetry import event, timed

logger = logging.getLogger(__name__)
ENTRY_BATCH_SIZE = 150  # Six binds per discovery row stay below SQLite's 999-bind limit.


def selected_categories(conn, *, lock=False):
    if config.AUTH_MODE == "supabase":
        return account_categories(conn, lock=lock)
    suffix = ' FOR SHARE' if lock and not isinstance(conn, sqlite3.Connection) else ''
    row = conn.execute('SELECT selected_categories FROM preferences WHERE id = 1' + suffix).fetchone()
    return parse_categories(row['selected_categories']) if row else []


def due_sources(now=None):
    return get_schedule().due_sources(now)


def schedule_refresh(conn, feed_id=None):
    """Database-only refresh shared by public refresh and operator transactions."""
    now = datetime.now(UTC)
    changed = 0
    for row in read_schedule(conn).selected_sources():
        if feed_id is not None and row['id'] != feed_id:
            continue
        if row['failure_count']:
            continue
        earliest = now
        if row['last_attempt_at']:
            earliest = max(earliest, datetime.fromisoformat(row['last_attempt_at']) + timedelta(seconds=30))
        if row['cooldown_until']:
            earliest = max(earliest, datetime.fromisoformat(row['cooldown_until']))
        if row['next_fetch_at'] > earliest.isoformat():
            conn.execute('UPDATE feed_fetch_state SET next_fetch_at = ? WHERE feed_id = ?',
                         (earliest.isoformat(), row['id']))
            changed += 1
    return changed


def request_refresh(feed_id=None):
    """Coalesce triggers; retries and publisher cooldowns cannot be bypassed."""
    db.write_transaction(lambda conn: schedule_refresh(conn, feed_id))
    invalidate_schedule()


def plain_text(value, limit):
    return unescape(re.sub(r'<[^>]*>', ' ', str(value or ''))).strip()[:limit]


def entry_values(entry, now, archive_day=None):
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
    if archive_day is not None:
        if stamp is None or stamp.date() != archive_day:
            return None
    elif stamp and stamp < now - timedelta(hours=RECENCY_WINDOW_HOURS):
        return None
    # Suspect future timestamps become undated instead of pinning the feed.
    if stamp and stamp > now + timedelta(minutes=5):
        stamp = None
    return url, key, title, stamp.isoformat() if stamp else None, plain_text(entry.get('summary'), 12000)


def _remember_article(matches, row):
    matches['url', row['url']] = row
    if row['canonical_url'] is not None:
        matches['canonical_url', row['canonical_url']] = row


def _load_article_matches(conn, identities, matches):
    urls, keys = zip(*identities)
    urls = tuple(dict.fromkeys(urls))
    keys = tuple(dict.fromkeys(keys))
    url_marks = ', '.join('?' for _ in urls)
    key_marks = ', '.join('?' for _ in keys)
    # Keep matched articles available through discovery writes, even during retention.
    lock = ' FOR KEY SHARE' if isinstance(conn, db.PostgresConnection) else ''
    rows = conn.execute(f'''SELECT id, url, canonical_url, title, raw_excerpt FROM articles
        WHERE url IN ({url_marks}) OR canonical_url IN ({key_marks})
        ORDER BY id{lock}''', (*urls, *keys)).fetchall()
    for row in rows:
        _remember_article(matches, row)


def _matched_article(matches, url, key):
    exact = matches.get(('url', url))
    canonical = matches.get(('canonical_url', key))
    if exact is None:
        return canonical
    # A legacy exact URL can point at a different row from its canonical key.
    return exact if canonical is None or exact['id'] < canonical['id'] else canonical


def _record_discoveries(conn, feed, discoveries, seen_at):
    values = ', '.join('(?, ?, ?, ?, ?, ?)' for _ in discoveries)
    parameters = []
    for article_id, url in discoveries:
        parameters.extend((article_id, feed['id'], url, feed['category'], seen_at, seen_at))
    conn.execute(f'''INSERT INTO article_discoveries
        (article_id, feed_id, observed_url, category, first_seen_at, last_seen_at)
        VALUES {values} ON CONFLICT(article_id, feed_id, observed_url)
        DO UPDATE SET last_seen_at = excluded.last_seen_at''', parameters)


def restore_local_opens(conn, ids):
    """Restore the two independent badges when a previously expired URL returns."""
    for batch in batched(ids, ENTRY_BATCH_SIZE):
        marks = ', '.join('?' for _ in batch)
        conn.execute(f"""UPDATE articles SET (read_at, original_opened_at) = (
            SELECT read_at, original_opened_at FROM local_article_state WHERE article_url = articles.url
        ) WHERE id IN ({marks}) AND EXISTS (
            SELECT 1 FROM local_article_state WHERE article_url = articles.url
        )""", batch)


def store_entries(conn, feed, entries, now, *, archive_day=None):
    counts = {'inserted': 0, 'duplicate': 0, 'rejected': 0, 'changed': 0}
    inserted_ids = []
    valid_entries = []
    for entry in entries:
        values = entry_values(entry, now, archive_day)
        if values is None:
            counts['rejected'] += 1
        else:
            valid_entries.append(values)

    seen_at = now.isoformat()
    archive_key = archive_day.isoformat() if archive_day is not None else None
    for batch in batched(valid_entries, ENTRY_BATCH_SIZE):
        matches = {}
        _load_article_matches(conn, (values[:2] for values in batch), matches)
        # Collapse identical sightings for the upsert while counting each RSS entry.
        discoveries = {}
        for url, key, title, published, excerpt in batch:
            existing = _matched_article(matches, url, key)
            if existing is None:
                inserted = conn.execute('''INSERT INTO articles
                    (feed_id, url, canonical_url, title, source, category, published_at,
                     fetched_at, discovered_at, raw_excerpt, archived_day, summary_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unrequested')
                    ON CONFLICT DO NOTHING RETURNING id''',
                    (feed['id'], url, key, title, feed['name'], feed['category'], published,
                     seen_at, seen_at, excerpt, archive_key)).fetchone()
                if inserted is not None:
                    article_id = inserted['id']
                    _remember_article(matches, dict(id=article_id, url=url, canonical_url=key,
                                                   title=title, raw_excerpt=excerpt))
                    inserted_ids.append(article_id)
                    counts['inserted'] += 1
                    discoveries[article_id, url] = None
                    continue
                # Another publisher transaction can win after the batch lookup.
                _load_article_matches(conn, ((url, key),), matches)
                existing = _matched_article(matches, url, key)
                if existing is None:
                    raise RuntimeError('Article identity conflict without representative')
            counts['duplicate'] += 1
            counts['changed'] += int(existing['title'] != title or (existing['raw_excerpt'] or '') != excerpt)
            discoveries[existing['id'], url] = None
        _record_discoveries(conn, feed, discoveries, seen_at)
        if archive_key is not None:
            article_ids = tuple(dict.fromkeys(article_id for article_id, _ in discoveries))
            marks = ', '.join('?' for _ in article_ids)
            conn.execute(f'''UPDATE articles SET archived_day = ?
                WHERE id IN ({marks}) AND archived_day IS NULL AND SUBSTR(published_at, 1, 10) = ?''',
                (archive_key, *article_ids, archive_key))
    restore_local_opens(conn, inserted_ids)
    return inserted_ids, counts


def publish(feed, result, *, now=None, jitter=None):
    now = now or datetime.now(UTC)
    jitter = random.uniform(0, 15) if jitter is None else jitter
    run_id = str(uuid4())
    def transaction(conn):
        account_mode = config.AUTH_MODE == 'supabase'
        if account_mode and feed['category'] not in account_categories(conn, lock=True):
            return None
        preference_column = '' if account_mode else ', p.selected_categories'
        preference_join = '' if account_mode else 'JOIN preferences p ON p.id = 1'
        lock = ''
        if not isinstance(conn, sqlite3.Connection):
            lock = ' FOR SHARE OF f' if account_mode else ' FOR SHARE OF f, p'
        current = conn.execute(f'''SELECT f.enabled, f.url, f.category, s.*{preference_column}
            FROM feeds f JOIN feed_fetch_state s ON s.feed_id = f.id
            {preference_join} WHERE f.id = ?{lock}''', (feed['id'],)).fetchone()
        if (not current or (not account_mode and feed['category'] not in parse_categories(current['selected_categories']))
                or not current['enabled'] or current['url'] != feed['url'] or current['category'] != feed['category']):
            return None
        ids, counts = store_entries(conn, feed, result.entries, result.started_at)
        state = current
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
        return ids, counts, max(0, int((next_at - now).total_seconds()))
    with timed('feed_commit', feed_id=feed['id'], run_id=run_id):
        published = db.write_transaction(transaction)
    invalidate_schedule()
    if published is None:
        event('feed_publication_skipped', feed_id=feed['id'], run_id=run_id)
        return []
    ids, counts, retry_seconds = published
    event('feed_published', feed_id=feed['id'], run_id=run_id,
          outcome=result.outcome, status=result.status, retry_seconds=retry_seconds, **counts)
    if result.entries:
        invalidate_feed()
    committed_at = datetime.now(UTC).isoformat()
    from app.dashboard_store import feed_result
    feed_result(run_id, feed['id'], result.outcome,
                max(0, int((datetime.now(UTC) - result.started_at).total_seconds() * 1000)))
    try:
        # Commit acknowledgement is only known after the publication transaction.
        # Missing telemetry stays unknown; it cannot undo or retry publication.
        db.write_transaction(lambda conn: conn.execute(
            'UPDATE feed_fetch_runs SET committed_at = ? WHERE id = ?', (committed_at, run_id)))
    except Exception as exc:
        logger.warning('Commit timing unavailable: feed_id=%s type=%s', feed['id'], type(exc).__name__)
    return ids


def purge_articles(conn, now, *, legacy=False):
    cutoff = (now - timedelta(hours=RECENCY_WINDOW_HOURS)).isoformat()
    earliest_day = (now.date() - timedelta(days=ARCHIVE_DAYS)).isoformat()
    conn.execute('DELETE FROM archive_fetches WHERE day < ?', (earliest_day,))
    # Retire dated RSS stories from the live feed without deleting their
    # article, summary or provenance. Undated items cannot populate a UTC day.
    moved = conn.execute('''UPDATE articles SET archived_day = SUBSTR(published_at, 1, 10)
        WHERE archived_day IS NULL AND published_at < ? AND published_at >= ?''',
        (cutoff, earliest_day)).rowcount
    if moved:
        invalidate_feed()
    return conn.execute('''DELETE FROM articles
        WHERE COALESCE(published_at, fetched_at) < ?
        AND (archived_day IS NULL OR archived_day < ?)
        AND (summary_status != 'pending' OR (? = 1 AND archived_day IS NULL))''',
        (cutoff, earliest_day, int(legacy))).rowcount


def retain_recent(now=None):
    now = now or datetime.now(UTC)
    def transaction(conn):
        count = purge_articles(conn, now)
        conn.execute('DELETE FROM feed_fetch_runs WHERE finished_at < ?', ((now - timedelta(days=7)).isoformat(),))
        return count
    count = db.write_transaction(transaction)
    if count:
        invalidate_feed()
    return count
