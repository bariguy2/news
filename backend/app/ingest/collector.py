"""Lifespan-owned collector, independent of summary workers and their gate."""

import asyncio
from collections import Counter
from contextvars import copy_context
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import logging

import httpx

from app import db
from app.config import AUTO_SUMMARY_LIMIT, COLLECTION_CONCURRENCY, COLLECTION_TICK_SECONDS
from app.ingest.http import FeedHTTP, FetchResult, origin, parse_body
from app.ingest.storage import due_sources, publish
from app.feed_cache import invalidate_feed
from app.telemetry import event, timed

logger = logging.getLogger(__name__)


def queue_automatic(ids):
    from datetime import UTC, datetime
    from uuid import uuid4
    if not ids or not AUTO_SUMMARY_LIMIT:
        return
    # Bound SQL bind counts even for large sweeps; only newest candidates survive.
    def transaction(conn):
        candidates = []
        for offset in range(0, len(ids), 400):
            batch = ids[offset:offset + 400]
            marks = ','.join('?' for _ in batch)
            candidates.extend(dict(row) for row in conn.execute(f'''SELECT id,
                COALESCE(published_at, fetched_at) AS stamp FROM articles
                WHERE id IN ({marks}) AND summary_status = 'unrequested'
                ORDER BY stamp DESC, id DESC LIMIT ?''', [*batch, AUTO_SUMMARY_LIMIT]).fetchall())
        candidates.sort(key=lambda a: (a['stamp'], a['id']), reverse=True)
        for article in candidates[:AUTO_SUMMARY_LIMIT]:
            conn.execute("""UPDATE articles SET summary_status = 'pending', summary_requested_at=?, summary_request_id=?
                WHERE id = ? AND summary_status = 'unrequested'""", (datetime.now(UTC).isoformat(), uuid4().hex, article['id']))
    db.write_transaction(transaction)
    invalidate_feed()


class Collector:
    def __init__(self, *, client=None, allow_private=False, concurrency=COLLECTION_CONCURRENCY,
                 tick=COLLECTION_TICK_SECONDS, deadline=20):
        self.client = client
        self.owns_client = client is None
        self.allow_private = allow_private
        self.concurrency = concurrency
        self.tick = tick
        self.deadline = deadline
        self.task = None
        self.executor = None
        self.inflight = set()

    async def start(self):
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='news-collector')
        if self.owns_client:
            self.client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=5, read=10, write=5, pool=5),
                limits=httpx.Limits(max_connections=self.concurrency, max_keepalive_connections=self.concurrency),
                headers={'User-Agent': 'NewsBriefing/1.0 RSS reader',
                         'Accept': 'application/atom+xml, application/rss+xml, application/xml, text/xml'},
            )
        self.http = FeedHTTP(self.client, allow_private=self.allow_private,
                             deadline=self.deadline, parser=self.parse)
        self.task = asyncio.create_task(self.run(), name='news-collector')
        event('collector_started')

    async def blocking(self, function, *args):
        return await asyncio.get_running_loop().run_in_executor(self.executor, copy_context().run, function, *args)

    async def parse(self, body, url):
        return await self.blocking(parse_body, body, url)

    async def stop(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.owns_client and self.client:
            await self.client.aclose()
        if self.executor:
            # Cancellation cannot kill synchronous parsing/transactions. Drain them
            # before lifespan exits, without blocking the API's event loop.
            await asyncio.to_thread(self.executor.shutdown, wait=True, cancel_futures=True)
        event('collector_stopped')

    async def collect_one(self, feed):
        try:
            try:
                with timed('feed_fetch', feed_id=feed['id']):
                    result = await self.http.fetch(feed)
            except asyncio.CancelledError:
                raise
            except Exception:
                result = FetchResult(datetime.now(UTC), 'processing_error', effective_url=feed['url'])
            return await self.blocking(publish, feed, result)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # No URLs, response bodies, DB credentials, or request headers in errors.
            logger.error('Collection failed: feed_id=%s type=%s', feed['id'], type(exc).__name__)
            event('collection_failed', level=logging.ERROR, feed_id=feed['id'], error_type=type(exc).__name__)
            return []

    async def sweep(self):
        pending = await self.blocking(due_sources)
        active = {}
        origins = Counter()
        inserted = []
        try:
            while pending or active:
                # Recheck persisted eligibility before launch: another response in
                # this sweep may have established an origin cooldown or deselection.
                eligible = {row['id']: row for row in await self.blocking(due_sources)}
                pending = [eligible[f['id']] for f in pending if f['id'] in eligible]
                for feed in list(pending):
                    host = origin(feed['url'])
                    if len(active) >= self.concurrency:
                        break
                    if origins[host] >= 2:
                        continue
                    pending.remove(feed)
                    self.inflight.add(feed['id'])
                    origins[host] += 1
                    active[asyncio.create_task(self.collect_one(feed))] = (feed['id'], host)
                if not active:
                    break
                completed, _ = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
                for task in completed:
                    feed_id, host = active.pop(task)
                    self.inflight.discard(feed_id)
                    origins[host] -= 1
                    inserted.extend(task.result())
            await self.blocking(queue_automatic, inserted)
        finally:
            for task in active:
                task.cancel()
            await asyncio.gather(*active, return_exceptions=True)
            self.inflight.clear()

    async def run(self):
        from app.dashboard_store import pulse
        while True:
            try:
                await self.blocking(pulse, 'collector', 'running')
                await self.sweep()
                await self.blocking(pulse, 'collector', 'idle')
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self.blocking(pulse, 'collector', 'error')
                logger.error('Collector cycle failed (%s)', type(exc).__name__)
                event('collector_cycle_failed', level=logging.ERROR, error_type=type(exc).__name__)
            await asyncio.sleep(self.tick)
