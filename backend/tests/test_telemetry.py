"""Operational logs must stay private, correlated, bounded and non-fatal."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import io
import json
import logging
import os
from pathlib import Path
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

from fastapi import BackgroundTasks, FastAPI
import httpx

from app import telemetry
from app.scheduler import _submit_article
from app.summarize.style import SummaryStyle


class TelemetryTests(unittest.TestCase):
    def test_factory_uses_configured_destination_and_level_and_tolerates_unavailable_storage(self):
        with tempfile.TemporaryDirectory() as directory, patch('dotenv.load_dotenv'):
            path = Path(directory) / 'events.log'
            with patch.dict(os.environ, {'NEWS_LOG_FILE': str(path), 'NEWS_LOG_LEVEL': 'DEBUG'}):
                handler = telemetry.make_handler()
                self.assertEqual(logging.DEBUG, handler.level)
                self.assertEqual(5 * 1024 * 1024, handler.maxBytes)
                self.assertEqual(5, handler.backupCount)
                handler.close()
                self.assertTrue(path.exists())
                with patch('app.telemetry.SafeRotatingHandler', side_effect=OSError('secret-path')), \
                     patch('sys.stderr', new_callable=io.StringIO) as output:
                    fallback = telemetry.make_handler()
                self.assertIsInstance(fallback, logging.NullHandler)
                self.assertNotIn('secret-path', output.getvalue())

    def test_formatter_excludes_messages_arguments_content_headers_and_exception_text(self):
        try:
            raise ValueError('secret-password article-content provider-response')
        except ValueError:
            import sys
            record = logging.LogRecord('httpx', logging.ERROR, '/private/path', 12,
                                       'secret-url %s', ('secret-header',), sys.exc_info())
        record.news_fields = {'url': 'secret-url', 'prompt': 'secret-prompt',
                              'article_id': 5, 'outcome': 'bad\nsecret', 'headers': 'secret-header'}
        encoded = telemetry.SafeFormatter().format(record)
        self.assertNotIn('secret', encoded)
        self.assertNotIn('provider-response', encoded)
        data = json.loads(encoded)
        self.assertEqual('ValueError', data['error_type'])
        self.assertEqual(5, data['article_id'])
        self.assertIn('frames', data)

    def test_file_rotation_is_bounded_and_reopening_preserves_previous_events(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'backend.log'
            def handler():
                result = telemetry.SafeRotatingHandler(path, maxBytes=500, backupCount=2)
                result.setFormatter(telemetry.SafeFormatter())
                return result
            first = handler()
            record = logging.LogRecord('app', logging.INFO, '', 1, '', (), None)
            record.news_event = 'before_restart'
            first.handle(record)
            first.close()
            second = handler()
            record.news_event = 'after_restart'
            second.handle(record)
            self.assertIn('before_restart', path.read_text())
            for _ in range(30):
                second.handle(record)
            second.close()
            self.assertEqual(3, len(list(Path(directory).iterdir())))
            self.assertTrue(all(p.stat().st_size <= 500 for p in Path(directory).iterdir()))

    def test_handler_and_logging_failures_do_not_escape_or_print_failed_records(self):
        with tempfile.TemporaryDirectory() as directory:
            handler = telemetry.SafeRotatingHandler(Path(directory) / 'backend.log')
            record = logging.LogRecord('app', logging.ERROR, '', 1, 'secret %s', ('secret',), None)
            with patch.object(handler, 'shouldRollover', side_effect=OSError('secret')), \
                 patch('sys.stderr', new_callable=io.StringIO) as output:
                handler.handle(record)
                handler.handle(record)
                self.assertNotIn('secret', output.getvalue())
                self.assertEqual(1, output.getvalue().count('Backend log write failed'))
            handler.close()
        with patch.object(telemetry._logger, 'log', side_effect=OSError('full disk')):
            telemetry.event('summary_finished', article_id=1)

    def test_executor_contexts_are_distinct_and_do_not_leak_between_articles(self):
        barrier = Barrier(2)
        def generate(*args, **kwargs):
            barrier.wait(timeout=5)
            telemetry.event('test_provider')
            return None
        with patch('app.scheduler.extract_full_text', return_value=('text', True)), \
             patch('app.scheduler.summarize_text', side_effect=generate), \
             self.assertLogs('app.events', level='INFO') as logs:
            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [_submit_article(executor, dict(id=i, url='secret', raw_excerpt='secret'), SummaryStyle())
                           for i in (1, 2)]
                for future in futures:
                    future.result(timeout=10)
            telemetry.event('outside_worker')
        records = [r for r in logs.records if r.news_event == 'test_provider']
        self.assertEqual({1, 2}, {r.news_fields['article_id'] for r in records})
        self.assertEqual(2, len({r.news_fields['operation_id'] for r in records}))
        self.assertNotIn('article_id', logs.records[-1].news_fields)

    def test_requests_are_correlated_without_logging_paths_queries_or_background_latency(self):
        app = FastAPI()
        app.add_middleware(telemetry.RequestLoggingMiddleware)

        @app.get('/items/{item_id}')
        async def item(item_id: str, background_tasks: BackgroundTasks):
            await asyncio.sleep(0)
            telemetry.event('inside_request')
            background_tasks.add_task(telemetry.event, 'background_work')
            return {'ok': True}

        async def exercise():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                return await asyncio.gather(*(client.get('/items/secret?q=secret',
                    headers={'x-request-id': 'secret', 'authorization': 'secret'}) for _ in range(2)))

        with self.assertLogs('app.events', level='DEBUG') as logs:
            responses = asyncio.run(exercise())
        ids = {r.headers['x-request-id'] for r in responses}
        self.assertEqual(2, len(ids))
        for request_id in ids:
            records = [r for r in logs.records if r.news_fields.get('request_id') == request_id]
            names = [r.news_event for r in records]
            self.assertLess(names.index('http_request'), names.index('background_work'))
            request = next(r for r in records if r.news_event == 'http_request')
            self.assertEqual('/items/{item_id}', request.news_fields['route'])
            self.assertEqual(200, request.news_fields['status'])
        encoded = '\n'.join(telemetry.SafeFormatter().format(r) for r in logs.records)
        self.assertNotIn('secret', encoded)

    def test_request_failure_is_recorded_without_exposing_exception_message(self):
        app = FastAPI()
        app.add_middleware(telemetry.RequestLoggingMiddleware)

        @app.get('/failure')
        async def failure():
            raise RuntimeError('secret-body-or-token')

        async def exercise():
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
                return await client.get('/failure')

        with self.assertLogs('app.events', level='ERROR') as logs:
            response = asyncio.run(exercise())
        self.assertEqual(500, response.status_code)
        data = json.loads(telemetry.SafeFormatter().format(logs.records[0]))
        self.assertEqual('failed', data['outcome'])
        self.assertEqual('RuntimeError', data['error_type'])
        self.assertEqual('/failure', data['route'])
        self.assertNotIn('secret', json.dumps(data))
