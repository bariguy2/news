"""Diagnostics use existing isolated storage, never start or migrate the app."""

from datetime import date
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app import db, diagnostics


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, 'DATABASE_URL', None))
        self.enterContext(patch.object(db, 'DB_PATH', Path(directory) / 'news.db'))
        db.init_db()
        with db.get_conn() as conn:
            conn.execute('''UPDATE preferences SET selected_categories = ?, focused_interests = ?''',
                         (json.dumps(['Sports']), json.dumps({'Sports': {'topics': ['Basketball'],
                                                                        'teams': {'Basketball': ['Toronto Raptors']}}})))
            self.article_id = conn.execute('''INSERT INTO articles(feed_id, url, title, source,
                category, published_at, fetched_at, raw_excerpt, summary_facts, summary_status)
                VALUES (1, 'https://secret.example', 'Raptors basketball', 'Fixture', 'World',
                '2026-11-06T00:00:00+00:00', '2026-11-06', 'private excerpt', 'secret summary', 'pending')
                RETURNING id''').fetchone()['id']
            conn.execute('''INSERT INTO article_discoveries
                (article_id, feed_id, observed_url, category, first_seen_at, last_seen_at)
                VALUES (?, 1, 'https://secret.example', 'Sports', 'now', 'now')''', (self.article_id,))

    def test_reports_are_read_only_and_do_not_expose_content(self):
        before = db.DB_PATH.read_bytes()
        with patch.object(db, 'init_db', side_effect=AssertionError('must not migrate')):
            with diagnostics.readonly_connection() as conn:
                health = diagnostics.health(conn)
                explanation = diagnostics.explain(conn, self.article_id)
                with self.assertRaises(sqlite3.OperationalError):
                    conn.execute('DELETE FROM articles')
        self.assertEqual(before, db.DB_PATH.read_bytes())
        self.assertEqual(1, health['article_status_counts']['pending'])
        self.assertTrue(explanation['eligible'])
        output = json.dumps([health, explanation])
        for forbidden in ('private excerpt', 'secret summary', 'secret.example', 'Raptors basketball'):
            self.assertNotIn(forbidden, output)

    def test_missing_database_is_not_created(self):
        missing = db.DB_PATH.parent / 'missing.db'
        with patch.object(db, 'DB_PATH', missing), self.assertRaises(sqlite3.OperationalError):
            with diagnostics.readonly_connection():
                self.fail('missing database opened')
        self.assertFalse(missing.exists())

    def test_explanation_matches_secondary_membership_team_date_publisher_and_literal_search(self):
        with diagnostics.readonly_connection() as conn:
            self.assertTrue(diagnostics.explain(conn, self.article_id, publisher='fixture',
                            published_on=date(2026, 11, 6), q='secret summary')['eligible'])
            reasons = diagnostics.explain(conn, self.article_id, publisher='other',
                            published_from=date(2026, 11, 7), q='%')['reasons']
            self.assertCountEqual(['publisher_not_matched', 'publication_date_not_matched', 'search_not_matched'], reasons)
            self.assertEqual(['no_categories_selected'], diagnostics.explain(conn, self.article_id, category=[])['reasons'])
            self.assertFalse(diagnostics.explain(conn, 9999)['found'])
        with db.get_conn() as conn:
            conn.execute("UPDATE articles SET title = 'Lakers basketball', summary_facts = 'Raptors' WHERE id = ?", (self.article_id,))
        with diagnostics.readonly_connection() as conn:
            self.assertEqual(['detailed_interests_not_matched'], diagnostics.explain(conn, self.article_id)['reasons'])

    def test_health_samples_are_bounded_and_unknown_timing_stays_unknown(self):
        with db.get_conn() as conn:
            for index in range(25):
                conn.execute('''INSERT INTO feed_fetch_runs(id,feed_id,started_at,finished_at,outcome)
                    VALUES (?, 1, '2099-01-01T00:00:00+00:00', '2099-01-01T00:00:00+00:00', 'timeout')''', (str(index),))
        with diagnostics.readonly_connection() as conn:
            report = diagnostics.health(conn)
        self.assertEqual(20, len(report['recent_feed_failures']))
        self.assertEqual(0, report['fetch_to_commit_ms']['known_count'])
        self.assertIsNone(report['fetch_to_commit_ms']['median'])
