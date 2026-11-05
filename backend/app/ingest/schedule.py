"""Shared source schedule reads, with live clock eligibility and bounded staleness."""

from datetime import UTC, datetime
import json

from app import db
from app.feed_cache import FeedCache
from app.ingest.http import origin


_cache = FeedCache(ttl=30, max_entries=4)


def parse_categories(raw):
    try:
        values = json.loads(raw)
        return list(dict.fromkeys(v.strip() for v in values if isinstance(v, str) and v.strip())) if isinstance(values, list) else []
    except (ValueError, TypeError):
        return []


class SourceSchedule:
    def __init__(self, rows):
        self.categories = frozenset(parse_categories(rows[0]['selected_categories'])) if rows else frozenset()
        self._rows = tuple({key: value for key, value in row.items() if key != 'selected_categories'} for row in rows)

    def selected_ids(self):
        return {row['id'] for row in self._rows if row['enabled'] and row['category'] in self.categories}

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
    """One compact query includes preferences and all origin cooldown sources."""
    rows = conn.execute('''SELECT f.id, f.name, f.url, f.category, f.enabled, f.poll_seconds,
        s.next_fetch_at, s.etag, s.last_modified, s.effective_url,
        s.last_attempt_at, s.cooldown_until, s.failure_count,
        p.selected_categories
        FROM feeds f JOIN feed_fetch_state s ON f.id = s.feed_id
        LEFT JOIN preferences p ON p.id = 1
        ORDER BY s.next_fetch_at, f.id''').fetchall()
    return SourceSchedule([dict(row) for row in rows])


def get_schedule():
    def load():
        with db.get_conn() as conn:
            return read_schedule(conn)
    # Preserve SQLite's immediate local/operator reads. Hosted reads share one
    # load per key, expire after 30 seconds and do not cache failed loads.
    return _cache.load(db.DATABASE_URL, load) if db.DATABASE_URL else load()


def invalidate_schedule():
    # Generation tracking also prevents stale in-flight reads being recached.
    _cache.invalidate()
