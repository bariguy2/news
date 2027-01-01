from collections import deque
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import config, db
from app.main import app
from app.routes import chat
from app.summarize.providers import Completion, ProviderError
from app.summarize.usage import report


class ChatTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(config, 'AUTH_MODE', 'local'))
        self.enterContext(patch.object(db, 'DATABASE_URL', None))
        self.enterContext(patch.object(db, 'DB_PATH', Path(folder) / 'chat.db'))
        self.enterContext(patch.dict(os.environ, CHAT_ENABLED='true', GROQ_API_KEY='test',
                                     GROQ_MODEL='openai/gpt-oss-120b', CHAT_DAILY_BUDGET_USD='1'))
        self.enterContext(patch.object(chat, '_recent', deque()))
        self.generate = self.enterContext(patch.object(chat, 'generate', return_value=Completion(
            text='{"kind":"answer","text":"An answer"}', finish_reason='stop', input_tokens=100, output_tokens=10)))
        db.init_db()
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def send(self, **fields):
        return self.client.post('/api/chat', json={'message': 'My question', **fields})

    def test_search_uses_saved_interests_and_returns_only_public_cards(self):
        stamp = datetime.now(UTC) - timedelta(days=2)
        day = stamp.date().isoformat()
        with db.get_conn() as conn:
            conn.execute("""UPDATE preferences SET onboarded=1, selected_categories='["Tech"]',
                focused_interests='{"Tech":{"topics":["Quantum batteries"],"teams":{}}}' WHERE id=1""")
            for index, (title, source, category, days) in enumerate([
                ('Quantum batteries advance', 'Example', 'Tech', 0),
                ('Other batteries', 'Example', 'Tech', 0),
                ('Quantum batteries in sport', 'Example', 'Sports', 0),
                ('Quantum batteries elsewhere', 'Another', 'Tech', 0),
                ('Quantum batteries earlier', 'Example', 'Tech', 1),
            ]):
                conn.execute("""INSERT INTO articles(feed_id, url, title, source, category, published_at,
                    fetched_at, raw_excerpt, extracted_text, summary_status, summary_facts, summary_impact)
                    VALUES ((SELECT MIN(id) FROM feeds), ?, ?, ?, ?, ?, ?, 'private rss',
                    'private extraction', 'done', 'private facts', 'private impact')""",
                    (f'https://example.org/{index}', title, source, category,
                     (stamp - timedelta(days=days)).isoformat(), stamp.isoformat()))
        search = dict(kind='search', query='batteries', publisher='Example', day=day)
        self.generate.return_value.text = json.dumps(search)
        result = self.send(selected_day=day)
        self.assertEqual(result.status_code, 200)
        self.assertEqual([a['title'] for a in result.json()['articles']], ['Quantum batteries advance'])
        self.assertNotIn('private', result.text)
        self.assertTrue(self.generate.call_args.kwargs['json_mode'])
        self.assertIn(day, self.generate.call_args.args[1][0]['content'])
        self.generate.return_value.text = json.dumps(dict(search, category='Sports'))
        self.assertEqual(self.send().json()['articles'], [])
        self.generate.return_value.text = json.dumps(dict(search, reading='read'))
        self.assertEqual(self.send().json()['articles'], [])

    def test_reference_returns_only_a_position_and_rejects_unapproved_commands(self):
        self.generate.return_value.text = '{"kind":"reference","position":2}'
        self.assertEqual(self.send().json()['reference'], dict(kind='reference', position=2, target='results'))
        for bad in ['{"kind":"save","id":5}', '{"kind":"search","url":"https://example.org"}',
                    '{"kind":"reference","position":0}', '{"kind":"search","limit":500}', 'not JSON']:
            self.generate.return_value.text = bad
            self.assertEqual(self.send().status_code, 502)

    def test_article_actions_return_only_bounded_proposals(self):
        proposal = dict(kind='action', target='results', operation='save', positions=[2, 1])
        for operation in ('save', 'remove', 'summarize'):
            plan = dict(proposal, operation=operation)
            self.generate.return_value.text = json.dumps(plan)
            self.assertEqual(self.send().json(), {'reply': 'Review the selected articles.', 'proposal': plan})
        self.generate.return_value.text = '{"kind":"saved"}'
        self.assertEqual(self.send().json()['proposal'], {'kind': 'saved'})
        self.assertEqual(self.client.get('/api/bookmarks').json(), [])

    def test_rejects_invented_targets_and_unsafe_operations(self):
        for extra in [dict(id=1), dict(url='https://example.com'), dict(operation='change_password'),
                      dict(positions=[0]), dict(positions=[1, 1]), dict(positions=[1, 2, 3, 4, 5, 6]),
                      dict(target='last', positions=[2]), dict(confirmed=True)]:
            plan = dict(kind='action', operation='save', target='feed', positions=[1])
            self.generate.return_value.text = json.dumps({**plan, **extra})
            self.assertEqual(self.send().status_code, 502)

    def test_unsupported_dates_do_not_fall_back_to_recent_results(self):
        for plan in [dict(day='2000-01-01'), dict(start='2030-01-02', end='2030-01-01')]:
            self.generate.return_value.text = json.dumps(dict(kind='search', **plan))
            with patch('app.chat_search.list_articles') as lookup:
                self.assertEqual(self.send().json()['articles'], [])
                lookup.assert_not_called()

    def test_context_and_separate_usage(self):
        response = self.send(history=[{'question': 'First', 'answer': 'Earlier reply'}])
        self.assertEqual(response.json(), {'reply': 'An answer'})
        self.assertEqual(response.headers['cache-control'], 'no-store')
        model, messages = self.generate.call_args.args
        self.assertEqual(model.provider, 'groq')
        self.assertEqual([m['role'] for m in messages], ['system', 'user', 'assistant', 'user'])
        self.assertEqual(messages[-1]['content'], 'My question')
        self.assertEqual(report('chat'), [dict(period=datetime.now(UTC).date().isoformat(),
            scope='chat', used_nano=100 * model.input_rate + 10 * model.output_rate)])
        self.assertFalse(report('summary'))
        self.send()
        self.assertEqual(len(self.generate.call_args.args[1]), 2)

    def test_rejects_client_instructions_and_invalid_input(self):
        for payload in [{'role': 'system'}, {'tools': ['save']}, {'message': '  '},
                        {'message': 'x' * 2001}, {'history': [{'role': 'system', 'content': 'x'}]}]:
            self.assertEqual(self.send(**payload).status_code, 422)
        self.generate.assert_not_called()

    def test_context_trims_oldest_whole_turns(self):
        body = chat.ChatRequest(message='Continue', history=[
            {'question': 'Old question', 'answer': 'x' * 8000},
            {'question': 'Recent question', 'answer': 'y' * 5000},
        ])
        messages = chat.messages_for(body)
        self.assertEqual(len(messages), 4)
        self.assertEqual(messages[1]['content'], 'Recent question')
        self.assertEqual(messages[-1]['content'], 'Continue')

    def test_no_access_or_allowance(self):
        with patch.object(config, 'AUTH_MODE', 'supabase'):
            self.assertEqual(self.send().status_code, 401)
        with patch.dict(os.environ, CHAT_ENABLED='false'):
            self.assertEqual(self.send().status_code, 503)
        with patch.dict(os.environ, GROQ_API_KEY=''):
            self.assertEqual(self.send().status_code, 503)
        with patch.dict(os.environ, CHAT_DAILY_BUDGET_USD='0'):
            self.assertEqual(self.send().status_code, 429)
        self.generate.assert_not_called()

    def test_failed_and_truncated_messages_are_never_returned(self):
        self.generate.side_effect = [ProviderError('transport_error'),
                                     Completion(text='private fragment', finish_reason='length')]
        for _ in range(2):
            response = self.send()
            self.assertEqual(response.status_code, 502)
            self.assertNotIn('private fragment', response.text)
        self.assertGreater(report('chat')[0]['used_nano'], 0)

    def test_rate_limit_expires(self):
        with patch.object(chat, 'monotonic', return_value=100):
            for _ in range(10):
                chat.limit('local')
            chat.limit('another reader')
            self.assertEqual(self.send().status_code, 429)
        with patch.object(chat, 'monotonic', return_value=161):
            self.assertEqual(self.send().status_code, 200)
