from datetime import UTC, datetime, timedelta
import json
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.ranking import rank_articles
from app.ingest.storage import publish
from tests.test_collection import IsolatedDatabase

NOW = datetime(2026, 10, 26, 12, tzinfo=UTC)


def row(id, title, *, hours=1, source='publisher', category='Tech'):
    return dict(id=id, title=title, published_at=(NOW - timedelta(hours=hours)).isoformat(),
                publisher_key=source, category=category, raw_excerpt='')


class RankingTests(unittest.TestCase):
    def test_topic_aliases_team_matches_and_recency_boundaries(self):
        interests = {'Tech': {'topics': ['Artificial intelligence']},
                     'Sports': {'topics': ['Basketball'], 'teams': {'Basketball': ['Toronto Raptors']}}}
        rows = [row(1, 'A new phone'), row(2, 'Machine learning research'),
                row(3, 'Artificial intelligence from yesterday', hours=25),
                row(4, 'Toronto Raptors win', category='Sports'),
                row(5, 'NBA results', category='Sports')]
        ranked = rank_articles(rows, interests, 10, NOW)
        self.assertEqual([4, 5, 2, 1, 3], [r['id'] for r in ranked])

    def test_word_boundaries_custom_phrases_and_deterministic_ties(self):
        rows = [row(1, 'An oil discovery'), row(2, 'A spoiled ballot'), row(3, 'Quantum batteries advance')]
        interests = {'Tech': {'topics': ['oil', 'quantum batteries']}}
        self.assertEqual([3, 1, 2], [r['id'] for r in rank_articles(rows, interests, 10, NOW)])
        self.assertEqual([3, 2, 1], [r['id'] for r in rank_articles(rows, {}, 10, NOW)])
        self.assertEqual([1, 2], [r['id'] for r in rank_articles(
            [row(1, 'AI investment grows'), row(2, 'A chair maker expands')],
            {'Tech': {'topics': ['Artificial intelligence']}}, 10, NOW)])

    def test_publisher_diversity_relaxes_when_no_alternatives(self):
        rows = [row(i, 'Story', source='large') for i in range(1, 12)] + [row(0, 'Other publisher', source='small')]
        ranked = rank_articles(rows, {}, 12, NOW)
        self.assertEqual(['large', 'large', 'small'], [r['publisher_key'] for r in ranked[:3]])
        self.assertEqual(12, len(ranked))

    def test_10000_candidates_rank_before_limit_with_bounded_runtime(self):
        rows = [row(i, 'Ordinary story', source=str(i % 10)) for i in range(10000)]
        rows[0]['title'] = 'Cybersecurity investigation'
        started = time.monotonic()
        ranked = rank_articles(rows, {'Tech': {'topics': ['Cybersecurity']}}, 50, NOW)
        self.assertEqual(0, ranked[0]['id'])
        self.assertLess(time.monotonic() - started, 2)


class RankingAPITests(IsolatedDatabase, unittest.TestCase):
    def setUp(self):
        self.setup_database()
        self.client = TestClient(app)  # No lifespan: no real scheduler or network.
        self.addCleanup(self.client.close)

    def insert(self, title, category='World', published=None, status='unrequested'):
        with db.get_conn() as conn:
            return conn.execute('''INSERT INTO articles
                (feed_id,url,title,source,category,published_at,fetched_at,summary_status,raw_excerpt)
                VALUES(1,?,?,?,?,?,?,?,?) RETURNING id''',
                ('https://pub.example/' + title.replace(' ', '-'), title, 'Publisher', category,
                 (published or NOW).isoformat(), NOW.isoformat(), status, 'Private excerpt')).fetchone()[0]

    def test_recent_and_briefing_expose_fresh_article_beyond_50_completed(self):
        for i in range(55):
            self.insert(f'Old done {i}', published=NOW - timedelta(days=1), status='done')
        fresh = self.insert('Fresh arrival')
        self.assertNotIn(fresh, [r['id'] for r in self.client.get('/api/articles').json()])
        for mode in ('recent', 'briefing'):
            result = self.client.get('/api/articles', params={'sort': mode, 'limit': 50}).json()
            self.assertEqual(fresh, result[0]['id'])
            self.assertNotIn('raw_excerpt', result[0])
            self.assertNotIn('publisher_key', result[0])

    def test_secondary_category_membership_search_and_preferences(self):
        article_id = self.insert('Climate research', category='Science')
        other = self.insert('World ordinary story')
        self.insert('Sports irrelevant', category='Sports')
        with db.get_conn() as conn:
            conn.execute('''INSERT INTO article_discoveries
                (article_id,feed_id,observed_url,category,first_seen_at,last_seen_at)
                VALUES(?,1,'https://pub.example/climate','World',?,?)''', (article_id, NOW.isoformat(), NOW.isoformat()))
            conn.execute('UPDATE preferences SET focused_interests = ?',
                         (json.dumps({'World': {'topics': ['Climate']}}),))
        result = self.client.get('/api/articles?category=World&sort=briefing').json()
        self.assertEqual([article_id], [r['id'] for r in result])
        self.assertEqual('Science', result[0]['category'])
        for field in ('raw_excerpt', 'categories', 'publisher_key'):
            self.assertNotIn(field, result[0])
        self.assertEqual([article_id], [r['id'] for r in self.client.get('/api/articles?category=World&sort=briefing&q=climate').json()])
        self.assertEqual([], self.client.get('/api/articles?category=Tech&sort=briefing').json())
        # Empty details retain upstream's broad secondary-category inclusion.
        with db.get_conn() as conn:
            conn.execute("UPDATE preferences SET focused_interests = '{}' WHERE id = 1")
        self.assertCountEqual([article_id, other], [r['id'] for r in self.client.get('/api/articles?category=World&sort=briefing').json()])

    def test_secondary_membership_cannot_bypass_selected_interest_filters(self):
        selected = self.insert('Climate research', category='Science')
        unrelated = self.insert('Vaccine research', category='Science')
        with db.get_conn() as conn:
            for article_id in (selected, unrelated):
                conn.execute('''INSERT INTO article_discoveries
                    (article_id,feed_id,observed_url,category,first_seen_at,last_seen_at)
                    VALUES(?,1,?,'World',?,?)''',
                    (article_id, f'https://pub.example/discovery-{article_id}', NOW.isoformat(), NOW.isoformat()))
            conn.execute('UPDATE preferences SET focused_interests = ?',
                         (json.dumps({'World': {'topics': ['Climate']}}),))
        for mode in ('legacy', 'recent', 'briefing'):
            result = self.client.get('/api/articles', params={'category': 'World', 'sort': mode, 'limit': 1}).json()
            self.assertEqual([selected], [r['id'] for r in result])
            self.assertEqual([], self.client.get('/api/articles', params={'category': 'World', 'sort': mode, 'q': 'vaccine'}).json())

    def test_invalid_sort_rejected(self):
        self.assertEqual(422, self.client.get('/api/articles?sort=invalid').status_code)
