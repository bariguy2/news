"""Shared source schedule reads, with live clock eligibility and bounded staleness."""

from datetime import UTC, datetime
import json
import sqlite3

from app import config, db
from app.feed_cache import FeedCache
from app.ingest.http import origin


_cache = FeedCache(ttl=30, max_entries=4)


def parse_categories(raw):
    try:
        values = json.loads(raw)
        return list(dict.fromkeys(v.strip() for v in values if isinstance(v, str) and v.strip())) if isinstance(values, list) else []
    except (ValueError, TypeError):
        return []


def account_categories(conn, *, lock=False):
    suffix = ' FOR SHARE' if lock and not isinstance(conn, sqlite3.Connection) else ''
    rows = conn.execute('SELECT selected_categories FROM account_preferences WHERE onboarded = 1' + suffix).fetchall()
    return list(dict.fromkeys(category for row in rows for category in parse_categories(row['selected_categories'])))


class SourceSchedule:
    def __init__(self, rows, categories=None):
        if categories is None:
            categories = parse_categories(rows[0]['selected_categories']) if rows else []
        self.categories = frozenset(categories)
        self._rows = tuple({key: value for key, value in row.items() if key != 'selected_categories'} for row in rows)

    def selected_ids(self, categories=None):
        categories = self.categories if categories is None else self.categories.intersection(categories)
        return {row['id'] for row in self._rows if row['enabled'] and row['category'] in categories}

    def selected_sources(self):
        return [dict(row) for row in self._rows if row['enabled'] and row['category'] in self.categories]

    def due_sources(self, now=None):
        now = (now or datetime.now(UTC)).isoformat()
        cooldowns = {}
        # Cooldowns from unselected/disabled feeds can still block a shared host.
        for row in self._rows:
            if row['cooldown_until']:
                for url in (row['url'], row['effective_url'] or row['url']):
                    host = origin(url)
                    cooldowns[host] = max(cooldowns.get(host, ''), row['cooldown_until'])
        return [row for row in self.selected_sources() if row['next_fetch_at'] <= now
                and all(cooldowns.get(origin(url), '') <= now
                        for url in (row['url'], row['effective_url'] or row['url']))]


def read_schedule(conn):
    """Read all origin cooldowns and the categories this collector serves."""
    account_mode = config.AUTH_MODE == 'supabase'
    categories = account_categories(conn) if account_mode else None
    preference_column = '' if account_mode else ', p.selected_categories'
    preference_join = '' if account_mode else 'LEFT JOIN preferences p ON p.id = 1'
    rows = conn.execute(f'''SELECT f.id, f.name, f.url, f.category, f.enabled, f.poll_seconds,
        s.next_fetch_at, s.etag, s.last_modified, s.effective_url,
        s.last_attempt_at, s.cooldown_until, s.failure_count{preference_column}
        FROM feeds f JOIN feed_fetch_state s ON f.id = s.feed_id
        {preference_join}
        ORDER BY s.next_fetch_at, f.id''').fetchall()
    return SourceSchedule([dict(row) for row in rows], categories)


def get_schedule():
    def load():
        with db.get_conn() as conn:
            return read_schedule(conn)
    # Preserve SQLite's immediate local/operator reads. Hosted reads share one
    # load per key, expire after 30 seconds and do not cache failed loads.
    return _cache.load((db.DATABASE_URL, config.AUTH_MODE), load) if db.DATABASE_URL else load()


def invalidate_schedule():
    # Generation tracking also prevents stale in-flight reads being recached.
    _cache.invalidate()
