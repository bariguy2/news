"""Bounded RSS transport. Parsing never performs its own network requests."""

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import feedparser
import httpx

from app.ingest.identity import canonical_url


def origin(url):
    if canonical_url(url) is None:
        return 'invalid'
    parts = urlsplit(url)
    return f'{parts.scheme.lower()}://{parts.hostname}:{parts.port or (443 if parts.scheme == "https" else 80)}'


async def validate_destination(url, *, allow_private=False):
    if canonical_url(url) is None:
        raise ValueError('invalid_url')
    if allow_private:
        return
    parts = urlsplit(url)
    addresses = await asyncio.get_running_loop().getaddrinfo(
        parts.hostname, parts.port or (443 if parts.scheme == 'https' else 80),
        type=socket.SOCK_STREAM,
    )
    if not addresses or any(not ipaddress.ip_address(addr[4][0]).is_global for addr in addresses):
        raise ValueError('private_destination')


async def download_document(client, url, *, allow_private=False, deadline=20,
                            max_bytes=5 * 1024 * 1024):
    """Bounded article download for extraction, including redirect validation."""
    async with asyncio.timeout(deadline):
        for redirect in range(6):
            await validate_destination(url, allow_private=allow_private)
            async with client.stream('GET', url, follow_redirects=False) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    if redirect == 5 or not response.headers.get('location'):
                        raise ValueError('redirect_limit')
                    url = urljoin(url, response.headers['location'])
                    continue
                if response.status_code != 200:
                    raise ValueError(f'http_{response.status_code}')
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=16384):
                    if len(body) + len(chunk) > max_bytes:
                        raise ValueError('oversized')
                    body.extend(chunk)
                return bytes(body)


@dataclass
class FetchResult:
    started_at: datetime
    outcome: str
    status: int | None = None
    effective_url: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    retry_at: datetime | None = None
    bytes_received: int = 0
    entries: list = field(default_factory=list)
    parsed_count: int = 0


def retry_after(value, now):
    if not value:
        return None
    try:
        if value.strip().isdigit():
            return now + timedelta(seconds=min(int(value), 86400 * 30))
        parsed = parsedate_to_datetime(value).astimezone(UTC)
        return max(now, min(parsed, now + timedelta(days=30)))
    except (ValueError, TypeError, OverflowError):
        return None


def parse_body(body, url, max_entries=2000):
    parsed = feedparser.parse(body, response_headers={
        'content-location': url, 'content-type': 'application/xml',
    })
    if not parsed.get('version'):
        return 'invalid_feed', [], 0
    entries = parsed.get('entries', [])
    partial = bool(parsed.get('bozo')) or len(entries) > max_entries
    return 'partial' if partial else 'ok', entries[:max_entries], len(entries)


class FeedHTTP:
    def __init__(self, client, *, allow_private=False, deadline=20, max_bytes=5 * 1024 * 1024,
                 per_origin=2, parser=None):
        self.client = client
        self.allow_private = allow_private  # Explicit test harness only; no environment switch.
        self.deadline = deadline
        self.max_bytes = max_bytes
        self.origins = defaultdict(lambda: asyncio.Semaphore(per_origin))
        self.parser = parser

    async def fetch(self, feed):
        result = FetchResult(datetime.now(UTC), 'network_error', effective_url=feed['url'])
        try:
            async with asyncio.timeout(self.deadline):
                await self._download(feed, result)
        except TimeoutError:
            result.outcome = 'deadline'
        except httpx.TimeoutException:
            result.outcome = 'timeout'
        except (httpx.HTTPError, OSError):
            result.outcome = 'network_error'
        except ValueError as exc:
            result.outcome = str(exc) if str(exc) in ('invalid_url', 'private_destination', 'oversized') else 'invalid_response'
        return result

    async def _download(self, feed, result):
        url = feed['url']
        for redirect in range(6):
            await validate_destination(url, allow_private=self.allow_private)
            headers = {}
            if url == (feed.get('effective_url') or feed['url']):
                if feed.get('etag'):
                    headers['If-None-Match'] = feed['etag']
                if feed.get('last_modified'):
                    headers['If-Modified-Since'] = feed['last_modified']
            async with self.origins[origin(url)]:
                async with self.client.stream('GET', url, headers=headers, follow_redirects=False) as response:
                    result.status = response.status_code
                    result.effective_url = str(response.url)
                    if response.status_code in (301, 302, 303, 307, 308):
                        if redirect == 5 or not response.headers.get('location'):
                            result.outcome = 'redirect_limit'
                            return
                        url = urljoin(url, response.headers['location'])
                        continue
                    if response.status_code == 304:
                        result.outcome = 'not_modified' if headers else 'unexpected_304'
                        result.etag = response.headers.get('etag') or feed.get('etag')
                        result.last_modified = response.headers.get('last-modified') or feed.get('last_modified')
                        return
                    if response.status_code != 200:
                        result.outcome = f'http_{response.status_code}'
                        if response.status_code in (429, 503):
                            result.retry_at = retry_after(response.headers.get('retry-after'), datetime.now(UTC))
                        return
                    body = bytearray()
                    # Small decoded chunks bound memory even for compressed responses.
                    async for chunk in response.aiter_bytes(chunk_size=16384):
                        result.bytes_received += len(chunk)
                        if result.bytes_received > self.max_bytes:
                            raise ValueError('oversized')
                        body.extend(chunk)
                    result.etag = response.headers.get('etag')
                    result.last_modified = response.headers.get('last-modified')
            # Parsing is bounded by bytes/entries and runs off the API event loop.
            # A timeout cannot kill a parser thread; collector owns/drains its executor.
            if self.parser:
                parsed = await self.parser(bytes(body), result.effective_url)
            else:
                parsed = await asyncio.to_thread(parse_body, bytes(body), result.effective_url)
            result.outcome, result.entries, result.parsed_count = parsed
            return
