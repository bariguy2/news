"""Collection correctness on isolated SQLite and controlled HTTP boundaries."""

import asyncio
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app import db, reset_feed
from app.ingest.collector import Collector, queue_automatic
from app.ingest.http import FeedHTTP, FetchResult, parse_body, retry_after
from app.ingest.identity import canonical_url
from app.ingest.storage import due_sources, publish, request_refresh, retain_recent, store_entries


def rss(title='A fresh story', url='https://publisher.example/story'):
    return f'''<?xml version="1.0"?><rss version="2.0"><channel><title>Test</title>
        <link>https://publisher.example/</link><description>Test feed</description>
        <item><title>{title}</title><link>{url}</link><description>Useful excerpt.</description></item>
        </channel></rss>'''.encode()


class IsolatedDatabase:
    def setup_database(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, 'DATABASE_URL', None))
        self.enterContext(patch.object(db, 'DB_PATH', Path(directory) / 'news.db'))
        db.init_db()
        with db.get_conn() as conn:
            conn.execute('UPDATE feeds SET enabled = 0')
            conn.execute("UPDATE feeds SET enabled = 1, url = 'https://one.example/rss' WHERE id = 1")
            conn.execute("UPDATE preferences SET selected_categories = '[\"World\"]', onboarded = 1")
        self.feed = due_sources()[0]

    def result(self, **kwargs):
        fields = dict(started_at=datetime.now(UTC), outcome='ok', status=200,
                      effective_url=self.feed['url'], etag='"v1"',
                      entries=[{'link': 'https://publisher.example/story', 'title': 'Fresh story', 'summary': 'Excerpt'}],
                      parsed_count=1)
        fields.update(kwargs)
        return FetchResult(**fields)

    def state(self):
        with db.get_conn() as conn:
            return dict(conn.execute('SELECT * FROM feed_fetch_state WHERE feed_id = 1').fetchone())


class StorageTests(IsolatedDatabase, unittest.TestCase):
    def test_publication_logs_committed_counts_and_backoff_without_source_content(self):
        from app import telemetry
        with self.assertLogs('app.events', level='INFO') as logs:
            ids = publish(self.feed, self.result(outcome='partial', status=200), jitter=0)
        record = next(r for r in logs.records if r.news_event == 'feed_published')
        with db.get_conn() as conn:
            run = conn.execute('SELECT * FROM feed_fetch_runs WHERE id = ?',
                               (record.news_fields['run_id'],)).fetchone()
        self.assertEqual(1, record.news_fields['inserted'])
        self.assertEqual(120, record.news_fields['retry_seconds'])
        self.assertEqual('partial', run['outcome'])
        self.assertEqual(1, len(ids))
        self.assertNotIn('publisher.example', telemetry.SafeFormatter().format(record))
        with patch('app.ingest.storage.db.write_transaction', side_effect=RuntimeError('storage failed')), \
             self.assertLogs('app.events', level='INFO') as failed:
            with self.assertRaises(RuntimeError):
                publish(self.feed, self.result())
        self.assertFalse(any(r.news_event == 'feed_published' for r in failed.records))

    def setUp(self):
        self.setup_database()

    def test_commit_dedup_validators_provenance_and_restart(self):
        first = publish(self.feed, self.result())
        self.assertEqual(1, len(first))
        self.assertEqual([], due_sources())
        second = self.result(entries=[{'link': 'https://publisher.example/story?utm_source=rss', 'title': 'Changed headline'}])
        self.assertEqual([], publish(self.feed, second))
        with db.get_conn() as conn:
            self.assertEqual(1, conn.execute('SELECT COUNT(*) FROM articles').fetchone()[0])
            self.assertEqual(2, conn.execute('SELECT COUNT(*) FROM article_discoveries').fetchone()[0])
            self.assertEqual('Fresh story', conn.execute('SELECT title FROM articles').fetchone()[0])
        self.assertEqual('"v1"', self.state()['etag'])
        # State survives reopening, and catalog sync cannot re-enable sources.
        db.init_db()
        with db.get_conn() as conn:
            self.assertEqual(0, conn.execute('SELECT enabled FROM feeds WHERE id = 2').fetchone()[0])

    def test_duplicate_lookup_and_discovery_writes_scale_with_batches(self):
        now = datetime.now(UTC)
        entries = [{'link': f'https://pub.example/story/{index}', 'title': f'Headline {index}', 'summary': 'Excerpt'}
                   for index in range(151)]
        later = now + timedelta(minutes=2)
        statements = []
        with db.get_conn() as conn:
            original_ids, _ = store_entries(conn, self.feed, entries, now)
            conn.execute("UPDATE articles SET summary_status = 'done', summary_facts = 'Saved facts' WHERE id = ?",
                         (original_ids[0],))
            changed = dict(entries[0], title='Updated headline', summary='Updated excerpt')
            variant = dict(entries[-1], link=entries[-1]['link'] + '?utm_source=rss')
            new = {'link': 'https://pub.example/new', 'title': 'New headline'}
            # The repeated changed entry crosses a batch boundary.
            conn.set_trace_callback(statements.append)
            ids, counts = store_entries(conn, self.feed, [changed, *entries[1:], changed, variant, new, {}], later)
            conn.set_trace_callback(None)

            self.assertEqual(1, len(ids))
            self.assertEqual({'inserted': 1, 'duplicate': 153, 'rejected': 1, 'changed': 2}, counts)
            self.assertEqual(2, sum('canonical_url IN' in query for query in statements))
            self.assertEqual(1, sum(query.startswith('INSERT INTO articles') for query in statements))
            self.assertEqual(2, sum(query.startswith('INSERT INTO article_discoveries') for query in statements))
            self.assertEqual(152, conn.execute('SELECT COUNT(*) FROM articles').fetchone()[0])
            self.assertEqual(153, conn.execute('SELECT COUNT(*) FROM article_discoveries').fetchone()[0])
            saved = conn.execute('SELECT title, raw_excerpt, summary_status, summary_facts FROM articles WHERE id = ?',
                                 (original_ids[0],)).fetchone()
            self.assertEqual(('Headline 0', 'Excerpt', 'done', 'Saved facts'), tuple(saved))
            times = conn.execute('SELECT first_seen_at, last_seen_at FROM article_discoveries WHERE article_id = ?',
                                 (original_ids[0],)).fetchone()
            self.assertEqual((now.isoformat(), later.isoformat()), tuple(times))
            variant_id = conn.execute('SELECT article_id FROM article_discoveries WHERE observed_url = ?',
                                      (variant['link'],)).fetchone()[0]
            self.assertEqual(original_ids[-1], variant_id)

    def test_failed_transaction_rolls_back_articles_and_validators(self):
        with db.get_conn() as conn:
            conn.execute("CREATE TRIGGER fail_run BEFORE INSERT ON feed_fetch_runs BEGIN SELECT RAISE(ABORT, 'fixture'); END")
        with self.assertRaises(db.sqlite3.IntegrityError):
            publish(self.feed, self.result())
        self.assertIsNone(self.state()['etag'])
        self.assertEqual(1, len(due_sources()))
        with db.get_conn() as conn:
            self.assertEqual(0, conn.execute('SELECT COUNT(*) FROM articles').fetchone()[0])
            conn.execute('DROP TRIGGER fail_run')
        self.assertEqual(1, len(publish(self.feed, self.result())))

    def test_partial_feed_publishes_usable_items_without_adopting_validator(self):
        publish(self.feed, self.result(outcome='partial'))
        self.assertIsNone(self.state()['etag'])
        self.assertEqual(1, self.state()['failure_count'])
        with db.get_conn() as conn:
            self.assertEqual(1, conn.execute('SELECT COUNT(*) FROM articles').fetchone()[0])

    def test_deselected_or_disabled_feed_is_discarded(self):
        with db.get_conn() as conn:
            conn.execute("UPDATE preferences SET selected_categories = '[]'")
        self.assertEqual([], publish(self.feed, self.result()))
        self.assertIsNone(self.state()['last_attempt_at'])
        with db.get_conn() as conn:
            conn.execute("UPDATE preferences SET selected_categories = '[\"World\"]'")
            conn.execute('UPDATE feeds SET enabled = 0 WHERE id = 1')
        self.assertEqual([], publish(self.feed, self.result()))

    def test_backoff_and_origin_cooldown_survive_manual_refresh(self):
        with db.get_conn() as conn:
            conn.execute("UPDATE feeds SET enabled = 1, url = 'https://one.example/another' WHERE id = 2")
        until = datetime.now(UTC) + timedelta(hours=1)
        publish(self.feed, self.result(outcome='http_429', status=429, entries=[], retry_at=until))
        request_refresh()
        self.assertEqual([], due_sources())
        self.assertEqual(2, len(due_sources(until + timedelta(minutes=1))))
        self.assertEqual(until.isoformat(), self.state()['cooldown_until'])

    def test_reset_clears_cache_and_waits_for_categories(self):
        publish(self.feed, self.result())
        reset_feed.reset_database()
        self.assertIsNone(self.state()['etag'])
        self.assertEqual([], due_sources())
        with db.get_conn() as conn:
            self.assertEqual(0, conn.execute('SELECT COUNT(*) FROM article_discoveries').fetchone()[0])
            conn.execute("UPDATE preferences SET selected_categories = '[\"World\"]'")
        self.assertEqual(1, len(due_sources()))

    def test_retention_protects_pending_and_releases_after_terminal(self):
        article_id = publish(self.feed, self.result())[0]
        old = (datetime.now(UTC) - timedelta(days=3)).isoformat()
        with db.get_conn() as conn:
            conn.execute("UPDATE articles SET summary_status = 'pending', fetched_at = ?", (old,))
        self.assertEqual(0, retain_recent())
        with db.get_conn() as conn:
            conn.execute("UPDATE articles SET summary_status = 'failed' WHERE id = ?", (article_id,))
        self.assertEqual(1, retain_recent())

    def test_malformed_stale_and_future_entries_do_not_pin_feed(self):
        now = datetime.now(UTC)
        entries = [
            {'title': 'Missing link'},
            {'title': 'Bad scheme', 'link': 'file:///private/example'},
            {'title': 'Old', 'link': 'https://pub.example/old', 'published_parsed': (now - timedelta(days=3)).timetuple()},
            {'title': 'Future', 'link': 'https://pub.example/future', 'published_parsed': (now + timedelta(days=3)).timetuple()},
            {'title': 'Undated', 'link': 'https://pub.example/undated'},
        ]
        self.assertEqual(2, len(publish(self.feed, self.result(entries=entries))))
        with db.get_conn() as conn:
            self.assertTrue(all(r[0] is None for r in conn.execute('SELECT published_at FROM articles')))

    def test_auto_limit_applies_once_to_sweep_and_never_old_backlog(self):
        old_id = publish(self.feed, self.result())[0]
        ids = publish(self.feed, self.result(entries=[{'title': str(i), 'link': f'https://pub.example/{i}'} for i in range(5)]))
        with patch('app.ingest.collector.AUTO_SUMMARY_LIMIT', 2):
            queue_automatic(ids)
        with db.get_conn() as conn:
            self.assertEqual(2, conn.execute("SELECT COUNT(*) FROM articles WHERE summary_status = 'pending'").fetchone()[0])
            self.assertEqual('unrequested', conn.execute('SELECT summary_status FROM articles WHERE id = ?', (old_id,)).fetchone()[0])

    def test_legacy_canonical_collision_preserves_rows(self):
        with db.get_conn() as conn:
            for url in ('https://pub.example/a', 'https://pub.example/a?utm_source=x'):
                conn.execute('''INSERT INTO articles(feed_id,url,title,source,category,fetched_at)
                    VALUES(1,?, 'Legacy','Source','World','2026-10-26T00:00:00+00:00')''', (url,))
        db.init_db()
        db.init_db()
        with db.get_conn() as conn:
            self.assertEqual(2, conn.execute('SELECT COUNT(*) FROM articles').fetchone()[0])
            self.assertEqual(1, conn.execute('SELECT COUNT(canonical_url) FROM articles').fetchone()[0])
            oldest = conn.execute('SELECT MIN(id) FROM articles').fetchone()[0]
            url = 'https://pub.example/a?utm_source=x'
            now = datetime.now(UTC)
            ids, counts = store_entries(conn, self.feed, [{'link': url, 'title': 'Legacy'}], now)
            self.assertEqual([], ids)
            self.assertEqual(1, counts['duplicate'])
            sighting = conn.execute('SELECT article_id FROM article_discoveries WHERE observed_url = ? AND last_seen_at = ?',
                                    (url, now.isoformat())).fetchone()
            self.assertEqual(oldest, sighting['article_id'])

    def test_pre_collection_schema_migrates_without_resetting_saved_output(self):
        legacy_path = db.DB_PATH.with_name('legacy.db')
        schema = db.SCHEMA_PATH.read_text().split('CREATE TABLE IF NOT EXISTS feed_fetch_state')[0]
        for line in ('    catalog_key TEXT,\n', '    publisher_key TEXT,\n',
                     "    language TEXT NOT NULL DEFAULT 'en',\n", "    regions TEXT NOT NULL DEFAULT '[]',\n",
                     '    poll_seconds INTEGER NOT NULL DEFAULT 120,\n',
                     '    canonical_url TEXT,\n', '    discovered_at TEXT,\n'):
            schema = schema.replace(line, '')
        with db.sqlite3.connect(legacy_path) as conn:
            conn.executescript(schema)
            conn.execute("INSERT INTO feeds(id,name,url,category,enabled) VALUES(1,'BBC',?,'World',0)", (db.STARTER_FEEDS[0][1],))
            conn.execute('''INSERT INTO articles(id,feed_id,url,title,source,category,fetched_at,
                summary_status,summary_facts,summary_impact,read_at)
                VALUES(42,1,'https://pub.example/old?utm_source=x','Saved','BBC','World',
                '2026-10-26T00:00:00+00:00','done','Facts','Impact','2026-10-26T01:00:00+00:00')''')
            conn.execute("INSERT INTO preferences(id,selected_categories,onboarded) VALUES(1,'[\"World\"]',1)")
        with patch.object(db, 'DB_PATH', legacy_path):
            db.init_db()
            db.init_db()
            with db.get_conn() as conn:
                row = conn.execute('SELECT * FROM articles WHERE id = 42').fetchone()
                self.assertEqual('Facts', row['summary_facts'])
                self.assertEqual('https://pub.example/old', row['canonical_url'])
                self.assertIsNone(row['discovered_at'])
                self.assertEqual('2026-10-26T01:00:00+00:00', row['read_at'])
                self.assertEqual(0, conn.execute('SELECT enabled FROM feeds WHERE id = 1').fetchone()[0])
                self.assertEqual(1, conn.execute('SELECT COUNT(*) FROM summary_versions').fetchone()[0])
                self.assertEqual(1, conn.execute('SELECT COUNT(*) FROM article_discoveries').fetchone()[0])

    def test_publication_retry_does_not_repeat_ai_or_duplicate_versions(self):
        from app import scheduler
        from app.summarize.service import Generation
        article_id = publish(self.feed, self.result())[0]
        with db.get_conn() as conn:
            conn.execute("UPDATE articles SET summary_status = 'pending' WHERE id = ?", (article_id,))
        original_save = scheduler._save_article_result
        calls = 0
        def interrupted_save(conn, result):
            nonlocal calls
            calls += 1
            saved = original_save(conn, result)
            if calls == 1:
                raise db.sqlite3.OperationalError('database is locked')
            return saved
        with patch.object(scheduler, '_save_article_result', side_effect=interrupted_save), \
             patch.object(scheduler, 'extract_full_text', return_value=('Text', True)), \
             patch.object(scheduler, 'summarize_text', return_value=Generation('Facts','Impact','fixture','test','test','hash')) as model:
            scheduler.run_requested_summaries()
        model.assert_called_once()
        self.assertEqual(2, calls)
        with db.get_conn() as conn:
            self.assertEqual(1, conn.execute('SELECT COUNT(*) FROM summary_versions').fetchone()[0])
            self.assertEqual('done', conn.execute('SELECT summary_status FROM articles WHERE id = ?', (article_id,)).fetchone()[0])


class IdentityTests(unittest.TestCase):
    def test_normalization_is_conservative(self):
        self.assertEqual('https://example.com/Case?id=1&x=%2f', canonical_url('https://EXAMPLE.com:443/Case?utm_source=rss&id=1&x=%2f#part'))
        for a, b in [('http://pub.example/a', 'https://pub.example/a'),
                     ('https://pub.example/a', 'https://pub.example/a/'),
                     ('https://pub.example/a?id=1', 'https://pub.example/a?id=2')]:
            self.assertNotEqual(canonical_url(a), canonical_url(b))
        for url in ('javascript:alert(1)', 'https://user:secret@pub.example/a', 'https://pub.example:bad/a'):
            self.assertIsNone(canonical_url(url))


class HTTPTests(unittest.IsolatedAsyncioTestCase):
    async def fetch(self, handler, **kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await FeedHTTP(client, allow_private=True, **kwargs).fetch({'url': 'https://pub.example/rss'})

    async def test_valid_empty_and_html_feeds(self):
        result = await self.fetch(lambda request: httpx.Response(200, content=rss()))
        self.assertEqual('ok', result.outcome)
        self.assertEqual(1, len(result.entries))
        empty = rss().split(b'<item>')[0] + b'</channel></rss>'
        self.assertEqual('ok', (await self.fetch(lambda request: httpx.Response(200, content=empty))).outcome)
        self.assertEqual('invalid_feed', (await self.fetch(lambda request: httpx.Response(200, text='<html>Error</html>'))).outcome)

    async def test_cache_headers_and_304_without_body(self):
        def handler(request):
            self.assertEqual('"old"', request.headers['if-none-match'])
            return httpx.Response(304)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await FeedHTTP(client, allow_private=True).fetch({'url': 'https://pub.example/rss', 'etag': '"old"'})
        self.assertEqual('not_modified', result.outcome)
        self.assertEqual([], result.entries)
        self.assertEqual('"old"', result.etag)

    async def test_redirect_does_not_leak_validators_to_other_resource(self):
        def handler(request):
            if request.url.path == '/rss':
                return httpx.Response(302, headers={'location': 'https://other.example/new'})
            self.assertNotIn('if-none-match', request.headers)
            return httpx.Response(200, content=rss())
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await FeedHTTP(client, allow_private=True).fetch({'url': 'https://pub.example/rss', 'etag': '"old"'})
        self.assertEqual('ok', result.outcome)
        self.assertEqual('https://other.example/new', result.effective_url)

    async def test_deadline_size_limits_redirect_limit_and_private_destination(self):
        async def slow(request):
            await asyncio.sleep(10)
            return httpx.Response(200)
        self.assertEqual('deadline', (await self.fetch(slow, deadline=.02)).outcome)
        self.assertEqual('oversized', (await self.fetch(lambda request: httpx.Response(200, content=b'x' * 100), max_bytes=50)).outcome)
        self.assertEqual('redirect_limit', (await self.fetch(lambda request: httpx.Response(302, headers={'location': '/again'}))).outcome)
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: self.fail('Private network requested'))) as client:
            result = await FeedHTTP(client).fetch({'url': 'http://127.0.0.1/feed'})
        self.assertEqual('private_destination', result.outcome)

    def test_retry_after_dates_and_invalid_values(self):
        now = datetime(2026, 10, 26, tzinfo=UTC)
        self.assertEqual(now + timedelta(seconds=120), retry_after('120', now))
        self.assertEqual(now + timedelta(minutes=1), retry_after('Mon, 26 Oct 2026 00:01:00 GMT', now))
        self.assertIsNone(retry_after('nonsense', now))


class CollectorTests(IsolatedDatabase, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.setup_database()

    async def test_queued_dispatch_uses_updated_schedule_rows_and_validators(self):
        first = dict(id=1, url='https://one.example/rss', etag='"first"')
        old_second = dict(id=2, url='https://two.example/rss', etag='"old"')
        fresh_second = dict(id=2, url='https://two.example/new-rss', etag='"new"')
        collector = Collector(concurrency=1)

        async def blocking(function, *args):
            return function(*args)
        collector.blocking = blocking
        collector.collect_one = AsyncMock(return_value=[])
        with (
            patch('app.ingest.collector.due_sources', side_effect=[
                [first, old_second], [first, old_second], [fresh_second]]),
            patch('app.ingest.collector.queue_automatic'),
        ):
            await collector.sweep()
        dispatched = [call.args[0] for call in collector.collect_one.await_args_list]
        self.assertEqual([first, fresh_second], dispatched)
        self.assertFalse(collector.inflight)

    async def test_summary_shutdown_leaves_undispatched_requests_for_restart(self):
        from app import scheduler
        from app.summarize.service import Generation
        from threading import Event
        started, release = Event(), Event()
        publish(self.feed, self.result(entries=[{'title': str(i), 'link': f'https://pub.example/stop-{i}'} for i in range(3)]))
        with db.get_conn() as conn:
            conn.execute("UPDATE articles SET summary_status = 'pending'")
        def summarize(*args, **kwargs):
            started.set()
            release.wait(3)
            return Generation('Facts', 'Impact', 'fixture', 'test', 'test', 'hash')
        with patch.object(scheduler, 'PIPELINE_CONCURRENCY', 1), \
             patch.object(scheduler, 'extract_full_text', return_value=('Text', True)), \
             patch.object(scheduler, 'summarize_text', side_effect=summarize):
            task = asyncio.create_task(asyncio.to_thread(scheduler.run_requested_summaries))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                scheduler.run_requested_summaries()  # Queue a rerun before shutdown.
                scheduler.stop_summary_dispatch()
            finally:
                release.set()
                await task
                scheduler._summary_shutdown.clear()
            with db.get_conn() as conn:
                self.assertEqual(2, conn.execute("SELECT COUNT(*) FROM articles WHERE summary_status = 'pending'").fetchone()[0])
            await asyncio.to_thread(scheduler.run_requested_summaries)
        with db.get_conn() as conn:
            self.assertEqual(3, conn.execute("SELECT COUNT(*) FROM articles WHERE summary_status = 'done'").fetchone()[0])

    async def test_fast_feed_visible_while_other_feed_and_ai_are_blocked(self):
        from app import scheduler
        from app.summarize.service import Generation
        from threading import Event
        ai_started, ai_release = Event(), Event()
        with db.get_conn() as conn:
            conn.execute("UPDATE feeds SET enabled = 1, url = 'https://two.example/rss' WHERE id = 2")
        article_id = publish(self.feed, self.result())[0]
        with db.get_conn() as conn:
            conn.execute("UPDATE articles SET summary_status = 'pending' WHERE id = ?", (article_id,))
            conn.execute("UPDATE feed_fetch_state SET next_fetch_at = '1970-01-01T00:00:00+00:00'")
        slow_started, release_slow = asyncio.Event(), asyncio.Event()
        async def handler(request):
            if request.url.host == 'two.example':
                slow_started.set()
                await release_slow.wait()
            return httpx.Response(200, content=rss('New arrival', f'https://publisher.example/{request.url.host}'))
        def generate(*args, **kwargs):
            ai_started.set()
            ai_release.wait(5)
            return Generation('Facts', 'Impact', 'fixture', 'fixture', 'fixture', 'hash')
        with patch.object(scheduler, 'extract_full_text', return_value=('Text', True)), patch.object(scheduler, 'summarize_text', side_effect=generate):
            ai_task = asyncio.create_task(asyncio.to_thread(scheduler.run_requested_summaries))
            self.assertTrue(await asyncio.to_thread(ai_started.wait, 2))
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                collector = Collector(client=client, allow_private=True, tick=10)
                try:
                    await collector.start()
                    await asyncio.wait_for(slow_started.wait(), 2)
                    async with asyncio.timeout(2):
                        while True:
                            with db.get_conn() as conn:
                                row = conn.execute("SELECT id FROM articles WHERE title = 'New arrival'").fetchone()
                            if row:
                                break
                            await asyncio.sleep(.01)
                    self.assertFalse(release_slow.is_set())
                    self.assertFalse(ai_release.is_set())
                finally:
                    release_slow.set()
                    ai_release.set()
                    await collector.stop()
                    await ai_task
                self.assertFalse(collector.inflight)
                self.assertTrue(collector.task.done())

    async def test_cancelled_fetch_remains_due_after_restart(self):
        started = asyncio.Event()
        async def never_finishes(request):
            started.set()
            await asyncio.Event().wait()
        async with httpx.AsyncClient(transport=httpx.MockTransport(never_finishes)) as client:
            collector = Collector(client=client, allow_private=True)
            try:
                await collector.start()
                await asyncio.wait_for(started.wait(), 2)
            finally:
                await collector.stop()
        self.assertIsNone(self.state()['etag'])
        self.assertEqual(1, len(due_sources()))

    async def test_global_and_origin_limits_and_no_duplicate_dispatch(self):
        with db.get_conn() as conn:
            for i in range(1, 9):
                conn.execute('UPDATE feeds SET enabled = 1, category = ?, url = ? WHERE id = ?',
                             ('World', f'https://host{i % 2}.example/{i}', i))
        current = 0
        peak = 0
        per_host = {}
        seen = []
        async def handler(request):
            nonlocal current, peak
            current += 1
            peak = max(peak, current)
            host = request.url.host
            per_host[host] = per_host.get(host, 0) + 1
            self.assertLessEqual(per_host[host], 2)
            seen.append(str(request.url))
            await asyncio.sleep(.02)
            current -= 1
            per_host[host] -= 1
            return httpx.Response(200, content=rss())
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            collector = Collector(client=client, allow_private=True, concurrency=3, tick=.01)
            try:
                await collector.start()
                async with asyncio.timeout(3):
                    while len(seen) < 8 or collector.inflight:
                        await asyncio.sleep(.01)
            finally:
                await collector.stop()
        self.assertLessEqual(peak, 3)
        self.assertGreater(peak, 1)
        self.assertEqual(8, len(set(seen)))
        self.assertEqual(8, len(seen))
