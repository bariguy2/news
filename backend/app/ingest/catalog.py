"""Reviewed source configuration; startup preserves operator enable/disable choices."""

import json
from pathlib import Path


def load_catalog():
    entries = json.loads(Path(__file__).with_name('sources.json').read_text())
    for key in ('key', 'url'):
        if len({entry[key] for entry in entries}) != len(entries):
            raise ValueError(f'Duplicate catalog {key}')
    return entries


SOURCES = load_catalog()


def sync_catalog(conn):
    for source in SOURCES:
        # A stable key with a changed URL needs an explicit operator migration.
        existing = conn.execute('SELECT url FROM feeds WHERE catalog_key = ?', (source['key'],)).fetchone()
        if existing is not None and existing['url'] != source['url']:
            continue
        conn.execute('''INSERT INTO feeds (name, url, category, enabled)
            VALUES (?, ?, ?, ?) ON CONFLICT(url) DO NOTHING''',
                     (source['name'], source['url'], source['category'], int(source['enabled'])))
        conn.execute('''UPDATE feeds SET catalog_key = ?, publisher_key = ?, language = ?,
            regions = ?, poll_seconds = ? WHERE url = ?''',
                     (source['key'], source['publisher'], source['language'],
                      json.dumps(source['regions']), source['poll_seconds'], source['url']))
    conn.execute('''INSERT INTO feed_fetch_state (feed_id, next_fetch_at)
        SELECT id, '1970-01-01T00:00:00+00:00' FROM feeds WHERE 1 = 1
        ON CONFLICT(feed_id) DO NOTHING''')
