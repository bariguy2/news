"""Real sockets prove streaming deadlines, conditional retrieval, and visibility."""

import asyncio
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
import time
import unittest

import httpx

from app import db
from app.ingest.collector import Collector
from app.ingest.http import FeedHTTP, download_document
from tests.test_collection import IsolatedDatabase, rss


class RealHTTPTests(IsolatedDatabase, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.setup_database()
        self.release = Event()
        self.slow_started = Event()
        self.headers_seen = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                owner.headers_seen.append(dict(self.headers))
                if self.path == '/redirect':
                    self.send_response(302)
                    self.send_header('Location', '/feed')
                    self.end_headers()
                    return
                if self.path == '/slow':
                    owner.slow_started.set()
                    owner.release.wait(3)
                if self.path == '/dribble':
                    self.send_response(200)
                    self.send_header('Content-Length', '100')
                    self.end_headers()
                    try:
                        for _ in range(100):
                            self.wfile.write(b'x')
                            self.wfile.flush()
                            if owner.release.wait(.02):
                                break
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    return
                if self.headers.get('If-None-Match') == '"live"':
                    self.send_response(304)
                    self.end_headers()
                    return
                body = rss('Socket-tested fresh story', 'https://publisher.example' + self.path)
                self.send_response(200)
                self.send_header('Content-Type', 'application/rss+xml')
                self.send_header('ETag', '"live"')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, name='news-http-test')
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)
        self.assertFalse(self.thread.is_alive())

    async def test_socket_redirect_conditional_get_and_stream_deadline(self):
        async with httpx.AsyncClient(timeout=.3) as client:
            transport = FeedHTTP(client, allow_private=True, deadline=1)
            result = await transport.fetch({'url': self.base + '/redirect'})
            self.assertEqual('ok', result.outcome)
            cached = await transport.fetch({'url': self.base + '/redirect', 'effective_url': self.base + '/feed', 'etag': result.etag})
            self.assertEqual('not_modified', cached.outcome)
            self.assertIn(b'Socket-tested', await download_document(client, self.base + '/redirect', allow_private=True))
            with self.assertRaisesRegex(ValueError, 'private_destination'):
                await download_document(client, self.base + '/feed')
            transport.deadline = .12
            started = time.monotonic()
            result = await transport.fetch({'url': self.base + '/dribble'})
            self.assertEqual('deadline', result.outcome)
            self.assertLess(time.monotonic() - started, .6)

    async def test_fast_source_commits_and_api_exposes_it_before_slow_response(self):
        from app.main import app
        with db.get_conn() as conn:
            conn.execute('UPDATE feeds SET url = ? WHERE id = 1', (self.base + '/feed',))
            conn.execute('UPDATE feeds SET url = ?, enabled = 1 WHERE id = 2', (self.base + '/slow',))
        released_at = datetime.now(UTC)
        async with httpx.AsyncClient() as client:
            collector = Collector(client=client, allow_private=True, tick=10)
            try:
                await collector.start()
                self.assertTrue(await asyncio.to_thread(self.slow_started.wait, 2))
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as api:
                    async with asyncio.timeout(2):
                        while True:
                            response = await api.get('/api/articles?category=World&sort=recent')
                            if response.json():
                                break
                            await asyncio.sleep(.01)
                self.assertEqual(200, response.status_code)
                self.assertEqual('Socket-tested fresh story', response.json()[0]['title'])
                self.assertNotIn('raw_excerpt', response.json()[0])
                self.assertLess((datetime.now(UTC) - released_at).total_seconds(), 300)
                self.assertFalse(self.release.is_set())
            finally:
                self.release.set()
                await collector.stop()
