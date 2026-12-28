"""Bounded publication-date searches against reviewed publisher archives."""

from datetime import UTC, datetime, timedelta
import json
from time import monotonic
from urllib.parse import urlsplit

import httpx

from app.ingest.http import retry_after
from app.ingest.identity import canonical_url


ARCHIVE_ENDPOINTS = {
    'techcrunch': 'https://techcrunch.com/wp-json/wp/v2/posts',
    'nasa': 'https://www.nasa.gov/wp-json/wp/v2/posts',
}
PAGE_SIZE = 100
MAX_BYTES = 1_000_000
REQUEST_SECONDS = 8


class ArchiveFetchError(Exception):
    def __init__(self, retry_at=None):
        super().__init__('Publisher archive unavailable')
        self.retry_at = retry_at


def archive_entries(records, day, hostname):
    entries = []
    malformed = False
    for record in records:
        try:
            stamp = datetime.fromisoformat(record['date_gmt'])
            stamp = stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else stamp.astimezone(UTC)
            if stamp.date() != day:
                continue
            url = record['link']
            title = record['title']['rendered']
            if not canonical_url(url) or urlsplit(url).scheme != 'https' or urlsplit(url).netloc != hostname:
                raise ValueError('Unexpected publisher URL')
            if not isinstance(title, str) or not title.strip():
                raise ValueError('Missing title')
            excerpt = record.get('excerpt') or {}
            entries.append({'link': url, 'title': title, 'summary': excerpt.get('rendered', ''),
                            'published_parsed': stamp.utctimetuple()})
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            malformed = True
    return entries, malformed


def fetch_archive(catalog_key, day):
    endpoint = ARCHIVE_ENDPOINTS[catalog_key]
    # WordPress date filters use the site clock. Allow both neighboring
    # local dates, then require the publisher's actual UTC publication day.
    params = {
        'after': (day - timedelta(days=1)).isoformat() + 'T00:00:00',
        'before': (day + timedelta(days=1)).isoformat() + 'T23:59:59',
        'per_page': PAGE_SIZE,
        '_fields': 'date_gmt,link,title,excerpt',
    }
    deadline = monotonic() + REQUEST_SECONDS
    try:
        with httpx.stream('GET', endpoint, params=params, follow_redirects=False,
                          timeout=httpx.Timeout(REQUEST_SECONDS, connect=3.0)) as response:
            if response.status_code != 200:
                raise ArchiveFetchError(retry_after(response.headers.get('Retry-After'), datetime.now(UTC)))
            body = bytearray()
            for chunk in response.iter_bytes(16384):
                if monotonic() > deadline or len(body) + len(chunk) > MAX_BYTES:
                    raise ArchiveFetchError()
                body.extend(chunk)
            records = json.loads(body)
            if not isinstance(records, list):
                raise ArchiveFetchError()
            entries, malformed = archive_entries(records[:PAGE_SIZE], day, urlsplit(endpoint).hostname)
            total_pages = response.headers.get('X-WP-TotalPages')
            capped = int(total_pages) > 1 if total_pages is not None else len(records) >= PAGE_SIZE
            return entries, malformed or capped
    except (httpx.HTTPError, ValueError, RecursionError) as exc:
        raise ArchiveFetchError() from exc
