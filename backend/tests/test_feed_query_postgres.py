"""Real SQL parity/transfer checks against disposable, connection-local tables."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
import os
import random
import unittest
from unittest.mock import patch

from fastapi import Header
from fastapi.testclient import TestClient

from app import db, feed_cache
from app.accounts import Account
from app.feed_query import refresh_features, select_articles
from app.interests import build_interest_filters, source_text
from app.main import app
from app.ranking import rank_articles
from app.routes import articles


NOW = datetime(2026, 11, 5, 12, tzinfo=UTC)
STATUS = "summary_status IN ('unrequested', 'pending', 'done', 'failed')"
ORDERS = {
    'legacy': "CASE WHEN summary_status = 'done' THEN 0 ELSE 1 END, published_at DESC NULLS LAST, id DESC",
    'recent': 'published_at DESC NULLS LAST, id DESC',
    'oldest': 'published_at ASC NULLS LAST, id ASC',
    'briefing': 'published_at DESC NULLS LAST, id DESC',
}


class RecordingConnection(db.PostgresConnection):
    def __init__(self, raw, reads):
        super().__init__(raw)
        self.reads = reads

    def execute(self, query, parameters=()):
        cursor = super().execute(query, parameters)
        reads = self.reads

        class Result:
            def fetchall(self):
                rows = cursor.fetchall()
                reads.append((query, [dict(row) for row in rows]))
                return rows

            def fetchone(self):
                return cursor.fetchone()

        return Result()


@unittest.skipUnless(os.environ.get('NEWS_TEST_POSTGRES_URL'), 'no PostgreSQL test connection configured')
class FeedQueryPostgresTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(db, 'DATABASE_URL', os.environ['NEWS_TEST_POSTGRES_URL']))
        self.enterContext(patch.object(db, '_pool', None))
        self.raw = db.get_conn().connection
        self.addCleanup(self.raw.close)
        self.raw.execute('SET search_path TO pg_temp')
        self.schema_statements = []
        for statement in db.POSTGRES_SCHEMA_PATH.read_text().split(';'):
            if not statement.strip() or 'CREATE SCHEMA' in statement or 'ROW LEVEL SECURITY' in statement:
                continue
            statement = statement.replace('news.', '').replace('CREATE TABLE IF NOT EXISTS', 'CREATE TEMP TABLE IF NOT EXISTS')
            self.raw.execute(statement)
            self.schema_statements.append(statement)
        self.raw.execute("""INSERT INTO feeds (id, name, url, category, publisher_key) VALUES
            (1, 'Source A', 'https://fixture.invalid/a', 'Tech', 'same-publisher'),
            (2, 'Source B', 'https://fixture.invalid/b', 'Sports', 'other-publisher'),
            (3, 'Source C', 'https://fixture.invalid/c', 'World', 'same-publisher')""")
        self.raw.execute("INSERT INTO preferences(id, selected_categories) VALUES (1, '[]')")
        self.raw.commit()
        self.reads = []

        @contextmanager
        def connection():
            with self.raw.transaction():
                yield RecordingConnection(self.raw, self.reads)
        self.connection = connection
        self.enterContext(patch.object(articles, 'get_conn', connection))
        # No lifespan, scheduler, collection, live news, or AI requests.
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        feed_cache.invalidate_feed()
        self.addCleanup(feed_cache.invalidate_feed)

    def insert(self, title, *, category='Tech', excerpt='', hours=1, feed=1, stamp='auto', status='unrequested'):
        if stamp == 'auto':
            stamp = (NOW - timedelta(hours=hours)).isoformat()
        return self.raw.execute("""INSERT INTO articles
            (feed_id, url, title, source, category, published_at, fetched_at,
             raw_excerpt, summary_status, extracted_text, summary_facts, summary_impact)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'PRIVATE extraction', 'Facts', 'Impact')
            RETURNING id""", (feed, f'https://fixture.invalid/story/{self.counter}', title,
                                f'Source {chr(64 + feed)}', category, stamp, NOW.isoformat(), excerpt, status)).fetchone()['id']

    @property
    def counter(self):
        self._counter = getattr(self, '_counter', 0) + 1
        return self._counter

    def discovery(self, article_id, category):
        self.raw.execute("""INSERT INTO article_discoveries
            (article_id, feed_id, observed_url, category, first_seen_at, last_seen_at)
            VALUES (%s, 1, %s, %s, %s, %s)""",
                         (article_id, f'https://fixture.invalid/discovery/{article_id}/{category}', category,
                          NOW.isoformat(), NOW.isoformat()))

    def reference(self, conn, interests, categories, sort, limit, where, parameters):
        membership = articles.article_memberships(conn)
        rows = conn.execute(f"""SELECT articles.*,
            COALESCE((SELECT publisher_key FROM feeds WHERE feeds.id = articles.feed_id), source) AS publisher_key
            FROM articles
            WHERE {' AND '.join(where)} ORDER BY {ORDERS[sort]}""", parameters).fetchall()
        filters = build_interest_filters(json.dumps(interests))
        result = []
        for row in rows:
            row = dict(row)
            matching = articles.matching_article_categories(row, membership, set(categories), filters, source_text(row))
            if matching:
                row['categories'] = matching
                result.append(row)
        return rank_articles(result, interests, limit, NOW) if sort == 'briefing' else result[:limit]

    def assert_parity(self, interests, categories, *, limit=15, where=None, parameters=()):
        where = where or [STATUS]
        with self.connection() as conn:
            for sort in ORDERS:
                with self.subTest(sort=sort, categories=categories, interests=interests):
                    actual = select_articles(conn, where, parameters, categories,
                                             build_interest_filters(json.dumps(interests)), interests,
                                             sort, ORDERS[sort], limit, now=NOW)
                    expected = self.reference(conn, interests, categories, sort, limit, where, parameters)
                    self.assertEqual([row['id'] for row in expected], [row['id'] for row in actual])

    def test_exact_matching_unicode_html_custom_teams_secondary_categories_and_scores(self):
        for title, category, excerpt in (
            ('Raptors win', 'Sports', ''), ('Toronto weather', 'Sports', ''),
            ('ＦＣ Ｂａｒｃｅｌｏｎａ wins', 'Sports', ''), ('Barça returns', 'Sports', ''),
            ('Team update', 'Sports', '<b>Montréal Stars</b> win'),
            ('Nothing related', 'Sports', '<script>Raptors</script><style>Golf</style>'),
            ('Research', 'Tech', '<b>Artificial</b> intelligence &amp; software'),
            ('A chair maker', 'Tech', ''), ('ＡＩ systems', 'Tech', ''),
            ('Quoted custom phrase', 'Tech', 'Quantum_% batteries'),
            ('Climate research', 'Science', ''), ('Vaccine update', 'Science', ''),
            ('Ordinary world update', 'World', ''), ('Golf course update', 'Sports', ''),
        ):
            article_id = self.insert(title, category=category, excerpt=excerpt)
            if category == 'Science':
                self.discovery(article_id, 'World')
                self.discovery(article_id, 'World' + ' extra')
        interests = {
            'Sports': {'topics': ['Basketball', 'Soccer', 'Ice hockey'], 'teams': {
                'Basketball': ['Toronto Raptors'], 'Soccer': ['FC Barcelona'], 'Ice hockey': ['Montréal Stars']}},
            'Tech': {'topics': ['Artificial intelligence', 'Quantum_% batteries']},
            'World': {'topics': ['Climate']},
        }
        for categories in ([], ['Sports'], ['World'], ['Tech', 'Sports'], ['Science', 'World']):
            self.assert_parity(interests, categories)
        self.assert_parity({}, ['Sports'])

    def test_recency_edges_null_invalid_naive_offset_dates_and_diversity(self):
        for hours in (-2, 0, 1.999, 2, 5.999, 6, 23.999, 24, 47.999, 48, 100):
            for index in range(12):
                self.insert('AI news' if index % 3 else 'Other news', hours=hours, feed=1 if index < 10 else 2)
        for stamp in (None, '', 'invalid', '2026-11-05T10:30:00', '2026-11-05T12:30:00+02:00'):
            self.insert('AI offset test', stamp=stamp)
        for limit in (1, 3, 10, 50, 500):
            self.assert_parity({'Tech': {'topics': ['Artificial intelligence']}}, [], limit=limit)

    def test_randomized_multi_category_publisher_selection_matches_reference(self):
        rng = random.Random(37)
        for index in range(240):
            category = rng.choice(['Tech', 'Sports', 'World'])
            article_id = self.insert(rng.choice(['AI', 'Raptors', 'Golf', 'Climate', 'Ordinary']) + f' story {index}',
                                     category=category, hours=rng.choice([1, 3, 8, 30, 60]),
                                     feed=rng.choice([1, 2, 3]), status=rng.choice(['done', 'pending', 'failed', 'unrequested']))
            if index % 3 == 0:
                self.discovery(article_id, rng.choice(['Tech', 'Sports', 'World']))
        for interests in ({}, {'Tech': {'topics': ['Artificial intelligence']}, 'World': {'topics': ['Climate']}}):
            self.assert_parity(interests, ['Tech', 'World'], limit=37)
            self.assert_parity(interests, ['Tech', 'World'], limit=7,
                               where=[STATUS, 'LOWER(source) = LOWER(?)', 'SUBSTR(published_at, 1, 10) >= ?'],
                               parameters=('Source A', '2026-11-04'))

    def test_only_page_contents_and_bounded_metadata_transfer_after_one_time_backfill(self):
        for index in range(410):
            self.insert(f'AI story {index}', excerpt='Large description ' * 150, feed=1)
        with self.connection() as conn:
            refresh_features(conn, [STATUS], ())
            batches = [rows for query, rows in self.reads if 'AS input_hash' in query]
            self.assertEqual(410, sum(map(len, batches)))
            self.assertTrue(all(len(rows) <= 200 for rows in batches))
            self.reads.clear()
            rows = select_articles(conn, [STATUS], (), [], {}, {}, 'briefing', ORDERS['briefing'], 5, now=NOW)
        self.assertEqual(5, len(rows))
        self.assertEqual(0, sum(len(rows) for query, rows in self.reads if 'AS input_hash' in query))
        metadata = [rows for query, rows in self.reads if 'publisher_position <=' in query]
        self.assertEqual(5, len(metadata[0]))
        self.assertEqual({'id', 'publisher_key', 'band'}, set(metadata[0][0]))
        contents = [rows for query, rows in self.reads if 'SELECT id, title, source' in query]
        self.assertEqual(5, sum(map(len, contents)))
        self.assertFalse(any('SELECT DISTINCT article_id, category FROM article_discoveries' in query for query, _ in self.reads))

    def test_edited_inputs_rebuild_and_migration_is_additive_and_repeatable(self):
        article_id = self.insert('Ordinary story', category='Sports')
        with self.connection() as conn:
            refresh_features(conn, [STATUS], ())
        self.raw.execute("UPDATE articles SET title = 'Raptors win', published_at = NULL WHERE id = %s", (article_id,))
        for statement in self.schema_statements:
            self.raw.execute(statement)
        self.assert_parity({'Sports': {'topics': ['Basketball']}}, ['Tech', 'Sports'])
        with self.connection() as conn:
            row = conn.execute('SELECT feed_match_text, feed_published_epoch, extracted_text FROM articles WHERE id = ?',
                               (article_id,)).fetchone()
        self.assertIn(' raptors ', row['feed_match_text'])
        self.assertIsNone(row['feed_published_epoch'])
        self.assertEqual('PRIVATE extraction', row['extracted_text'])

    def test_strict_match_precedes_limit_and_broad_recent_does_not_backfill(self):
        match = self.insert('Golf event', category='Sports', hours=4)
        for index in range(110):
            self.insert(f'Tennis event {index}', category='Sports')
        with self.connection() as conn:
            select_articles(conn, [STATUS], (), ['Sports'], {}, {}, 'recent', ORDERS['recent'], 2)
        self.assertFalse(any('AS input_hash' in query for query, _ in self.reads))
        interests = {'Sports': {'topics': ['Golf']}}
        for sort in ORDERS:
            with self.connection() as conn:
                rows = select_articles(conn, [STATUS], (), ['Sports'], build_interest_filters(json.dumps(interests)),
                                       interests, sort, ORDERS[sort], 1, now=NOW)
            self.assertEqual([match], [row['id'] for row in rows])

    def test_api_privacy_cache_keys_preferences_and_filtered_publisher_choices(self):
        golf = self.insert('Golf update', category='Sports', excerpt='The event is in Canada.', feed=2, status='done')
        self.insert('Tennis update', category='Sports', feed=1)
        secondary = self.insert('Golf elsewhere', category='World', feed=3)
        self.raw.execute("UPDATE preferences SET selected_categories = '[\"Sports\"]', focused_interests = %s",
                         (json.dumps({'Sports': {'topics': ['Golf']}}),))
        self.raw.commit()
        with patch.object(feed_cache.config, 'DATABASE_URL', 'isolated-postgres-feed-cache'):
            for sort in ORDERS:
                result = self.client.get('/api/articles', params={'category': 'Sports', 'sort': sort, 'limit': 1})
                self.assertEqual(200, result.status_code)
                self.assertEqual([golf], [row['id'] for row in result.json()])
                self.assertEqual(set(articles.ArticleListItem.model_fields), set(result.json()[0]))
                self.assertEqual([
                    {'kind': 'topic', 'label': 'Golf', 'parent': None},
                    {'kind': 'country', 'label': 'Canada', 'parent': None},
                ], result.json()[0]['subcategory_tags'])
            self.assertEqual(['Source B'], self.client.get('/api/publishers').json())
            self.client.post(f'/api/articles/{golf}/read')
            self.client.post(f'/api/articles/{golf}/original-opened')
            updated = self.client.get('/api/articles?category=Sports&sort=briefing&limit=1').json()[0]
            self.assertTrue(updated['read_at'])
            self.assertTrue(updated['original_opened_at'])
            self.assertEqual([], self.client.get('/api/articles?category=Sports&q=tennis').json())
            self.assertEqual([], self.client.get('/api/articles?category=Sports&publisher=Source%20A').json())
            self.assertEqual([], self.client.get('/api/articles?category=Sports&published_on=2026-11-04').json())
            self.assertEqual(422, self.client.get('/api/articles?published_from=2026-11-05&published_to=2026-11-04').status_code)
            self.raw.execute('UPDATE preferences SET focused_interests = %s', (json.dumps({'Sports': {'topics': ['Tennis']}}),))
            self.raw.commit()
            # Preferences belong in the optimized cache key, even for external edits.
            result = self.client.get('/api/articles?category=Sports&limit=1').json()
            self.assertEqual('Tennis update', result[0]['title'])
            self.assertEqual(['Source A'], self.client.get('/api/publishers').json())
            self.raw.execute('UPDATE preferences SET focused_interests = %s', (json.dumps({'Sports': {'topics': ['Golf']}}),))
            self.discovery(secondary, 'Sports')
            self.raw.execute('UPDATE feeds SET enabled = 0 WHERE id = 2')
            self.raw.commit()
            self.assertEqual(['Source C'], self.client.get('/api/publishers').json())

    def test_shared_page_cache_keeps_account_read_markers_separate(self):
        article_id = self.insert('Shared article', status='done')
        for account_id in ('a', 'b'):
            self.raw.execute("INSERT INTO accounts (id, issuer, subject, created_at) VALUES (%s, 'fixture', %s, %s)",
                             (account_id, account_id, NOW.isoformat()))
        self.raw.execute("UPDATE articles SET read_at = 'legacy-read' WHERE id = %s", (article_id,))
        self.raw.commit()

        def resolve_account(authorization: str = Header()):
            return Account(authorization, f'{authorization}@example.test')

        with (
            patch.dict(app.dependency_overrides, {articles.require_account: resolve_account}),
            patch.object(feed_cache.config, 'DATABASE_URL', 'isolated-postgres-feed-cache'),
            patch.object(articles, 'select_articles', wraps=select_articles) as load_page,
        ):
            params = {'category': 'Tech', 'sort': 'briefing'}
            first = self.client.get('/api/articles', params=params, headers={'Authorization': 'a'})
            self.assertIsNone(first.json()[0]['read_at'])
            for suffix in ('read', 'original-opened'):
                response = self.client.post(f'/api/articles/{article_id}/{suffix}', headers={'Authorization': 'a'})
                self.assertEqual(200, response.status_code)
            second = self.client.get('/api/articles', params=params, headers={'Authorization': 'b'}).json()[0]
            updated = self.client.get('/api/articles', params=params, headers={'Authorization': 'a'}).json()[0]
            for field in ('read_at', 'original_opened_at'):
                self.assertIsNone(second[field])
                self.assertTrue(updated[field])
            load_page.assert_called_once()
