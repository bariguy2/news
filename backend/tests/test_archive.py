from datetime import UTC, datetime, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import config, db, feed_cache
from app.ingest.archive import ArchiveFetchError, archive_entries
from app.ingest.storage import retain_recent
from app.main import app


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(config, 'AUTH_MODE', 'local'))
        self.enterContext(patch.object(db, 'DATABASE_URL', None))
        self.enterContext(patch.object(db, 'DB_PATH', Path(folder) / 'archive.db'))
        db.init_db()
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.addCleanup(feed_cache.invalidate_feed)
        self.now = datetime.now(UTC)
        self.day = self.now.date() - timedelta(days=29)
        self.url = f'/api/archive/{self.day}'
        with db.get_conn() as conn:
            conn.execute('''UPDATE preferences SET onboarded = 1,
                selected_categories = '["Tech","Science"]',
                focused_interests = '{"Tech":{"topics":["quantum"],"teams":{}}}' WHERE id = 1''')

    def test_explicit_fetch_reuses_cached_results_and_respects_briefing_filters(self):
        stamp = datetime.combine(self.day, datetime.min.time(), UTC).utctimetuple()
        article = {'link': 'https://techcrunch.com/quantum', 'title': 'Quantum news',
                   'summary': 'Private fixture excerpt', 'published_parsed': stamp}
        duplicate = {**article, 'link': article['link'] + '?utm_source=archive'}
        unmatched = {**article, 'link': 'https://techcrunch.com/gaming', 'title': 'Gaming news'}
        with patch('app.routes.archive.fetch_archive', return_value=([article, duplicate, unmatched], False)) as fetch:
            scope = {'publisher': 'TechCrunch'}
            self.assertEqual('ready', self.client.get(self.url, params=scope).json()['state'])
            fetch.assert_not_called()
            self.assertEqual('checked', self.client.post(self.url, params=scope).json()['state'])
            self.assertEqual('checked', self.client.post(self.url, params=scope).json()['state'])
            fetch.assert_called_once_with('techcrunch', self.day)
        self.assertEqual([], self.client.get('/api/articles', params={'category': 'Tech'}).json())
        params = {'category': 'Tech', 'published_on': str(self.day)}
        result = self.client.get('/api/articles', params=params).json()
        self.assertEqual(['Quantum news'], [row['title'] for row in result])
        self.assertEqual('unrequested', result[0]['summary_status'])
        self.assertNotIn('raw_excerpt', result[0])
        self.assertNotIn('archived_day', result[0])
        self.assertEqual(0, retain_recent(self.now))
        self.assertEqual(2, retain_recent(self.now + timedelta(days=2)))

    def test_distinguishes_scope_window_and_provider_failure(self):
        retry_at = self.now + timedelta(minutes=10)
        with patch('app.routes.archive.fetch_archive', side_effect=[([], False), ArchiveFetchError(retry_at)]) as fetch:
            self.assertEqual('outside_window', self.client.post(
                f'/api/archive/{self.now.date() - timedelta(days=31)}').json()['state'])
            self.assertEqual('unavailable', self.client.post(self.url, params={'publisher': 'BBC News'}).json()['state'])
            result = self.client.post(self.url).json()
            self.assertEqual('limited', result['state'])
            self.assertFalse(result['can_fetch'])
            self.assertGreater(result['retry_after_seconds'], 2)
            self.assertEqual('limited', self.client.post(self.url).json()['state'])
            self.assertEqual(2, fetch.call_count)

    def test_publisher_rows_require_an_exact_utc_date_and_publisher_link(self):
        target = self.day.isoformat()
        other = (self.day - timedelta(days=1)).isoformat()
        valid = {'date_gmt': target + 'T00:00:00', 'link': 'https://techcrunch.com/news',
                 'title': {'rendered': 'Midnight news'}}
        entries, limited = archive_entries([
            valid, {**valid, 'date_gmt': other + 'T23:59:59'},
            {**valid, 'link': 'https://example.com/unrelated'},
        ], self.day, 'techcrunch.com')
        self.assertEqual([valid['link']], [entry['link'] for entry in entries])
        self.assertTrue(limited)
