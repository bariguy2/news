from collections import deque
from datetime import UTC, datetime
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
            text='An answer', finish_reason='stop', input_tokens=100, output_tokens=10)))
        db.init_db()
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def send(self, **fields):
        return self.client.post('/api/chat', json={'message': 'My question', **fields})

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
