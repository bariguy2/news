"""Authentication and cross-account isolation with isolated SQLite data."""

from datetime import UTC, datetime
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import config, db
from app.ingest.http import FetchResult
from app.ingest.schedule import get_schedule
from app.ingest.storage import publish, request_refresh
from app.main import app


class AccountTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, "DB_PATH", Path(directory) / "accounts.db"))
        self.enterContext(patch.object(db, "DATABASE_URL", None))
        self.enterContext(patch.object(config, "AUTH_MODE", "supabase"))
        self.enterContext(patch.object(config, "SUPABASE_AUTH_URL", "https://auth.example.test"))
        self.enterContext(patch.object(config, "SUPABASE_PUBLISHABLE_KEY", "public-test-key"))
        self.enterContext(patch("app.routes.preferences.run_pipeline"))
        self.enterContext(patch("app.routes.articles.run_requested_summaries"))
        self.auth = self.enterContext(patch("app.accounts.httpx.get", side_effect=self.verify))
        db.init_db()
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.a = {"Authorization": "Bearer a"}
        self.b = {"Authorization": "Bearer b"}
        with db.get_conn() as conn:
            feed_id = conn.execute("SELECT id FROM feeds ORDER BY id LIMIT 1").fetchone()["id"]
            self.article_id = conn.execute("""
                INSERT INTO articles(feed_id, url, title, source, category, fetched_at,
                                     summary_status, summary_facts, summary_impact, read_at, original_opened_at)
                VALUES (?, 'https://example.com/story', 'A story', 'Publisher', 'Tech', ?,
                        'done', 'Facts', 'Impact', 'legacy-read', 'legacy-original') RETURNING id
            """, (feed_id, datetime.now(UTC).isoformat())).fetchone()["id"]

    @staticmethod
    def verify(url, *, headers, timeout):
        subject = {"Bearer a": "00000000-0000-0000-0000-000000000001",
                   "Bearer b": "00000000-0000-0000-0000-000000000002"}.get(headers["Authorization"])
        if not subject:
            return SimpleNamespace(status_code=401)
        return SimpleNamespace(status_code=200, json=lambda: {
            "id": subject, "email": f"{subject}@example.com", "email_confirmed_at": "2026-11-04",
        })

    def test_requests_require_verified_credentials_and_fail_closed(self):
        for path in ("/api/preferences", "/api/bookmarks", "/api/articles", "/api/publishers", "/api/collection-status"):
            self.assertEqual(401, self.client.get(path).status_code)
            self.assertEqual(401, self.client.get(path, headers={"Authorization": "Bearer forged"}).status_code)
        self.auth.side_effect = httpx.ConnectError("offline")
        self.assertEqual(503, self.client.get("/api/bookmarks", headers=self.a).status_code)
        self.auth.side_effect = None
        self.auth.return_value = SimpleNamespace(status_code=200, json=lambda: {
            "id": "00000000-0000-0000-0000-000000000001",
            "email": "a@example.com", "email_confirmed_at": None,
        })
        self.assertEqual(403, self.client.get("/api/preferences", headers=self.a).status_code)

    def test_bookmarks_are_idempotent_owned_and_survive_article_purge(self):
        bookmark = {"url": "https://example.com/story", "title": "A story", "source": "Publisher"}
        first = self.client.put("/api/bookmarks", headers=self.a, json=bookmark)
        self.assertEqual(200, first.status_code)
        self.assertEqual(first.json(), self.client.put("/api/bookmarks", headers=self.a, json=bookmark).json())
        self.assertEqual([], self.client.get("/api/bookmarks", headers=self.b).json())
        self.client.delete("/api/bookmarks", params={"url": bookmark["url"]}, headers=self.b)
        self.assertEqual([first.json()], self.client.get("/api/bookmarks", headers=self.a).json())
        with db.get_conn() as conn:
            conn.execute("DELETE FROM articles")
        db.init_db()
        self.assertEqual([first.json()], self.client.get("/api/bookmarks", headers=self.a).json())
        self.assertEqual(422, self.client.put("/api/bookmarks", headers=self.a,
                         json={**bookmark, "url": "javascript:alert(1)"}).status_code)
        self.client.delete("/api/bookmarks", params={"url": bookmark["url"]}, headers=self.a)
        self.assertEqual([], self.client.get("/api/bookmarks", headers=self.a).json())

    def test_preferences_and_read_indicators_belong_to_each_account(self):
        self.assertFalse(self.client.get("/api/preferences", headers=self.a).json()["onboarded"])
        self.assertEqual(200, self.client.post("/api/preferences", headers=self.a,
                                             json={"selected_categories": ["Tech"],
                                                   "summary_style": {"tone": "analytical"}}).status_code)
        self.assertFalse(self.client.get("/api/preferences", headers=self.b).json()["onboarded"])
        self.client.post("/api/preferences", headers=self.b, json={"selected_categories": ["Sports"]})
        self.assertEqual(["Tech"], self.client.get("/api/preferences", headers=self.a).json()["selected_categories"])
        self.assertEqual(["Sports"], self.client.get("/api/preferences", headers=self.b).json()["selected_categories"])
        path = f"/api/articles/{self.article_id}"
        self.assertIsNone(self.client.get(path, headers=self.a).json()["read_at"])
        original = self.client.post(path + "/original-opened", headers=self.a).json()
        self.assertEqual(original, self.client.post(path + "/original-opened", headers=self.a).json())
        self.client.post(path + "/read", headers=self.a)
        a_state = self.client.get(path, headers=self.a).json()
        b_state = self.client.get(path, headers=self.b).json()
        self.assertTrue(a_state["read_at"])
        self.assertTrue(a_state["original_opened_at"])
        self.assertIsNone(b_state["read_at"])
        self.assertIsNone(b_state["original_opened_at"])
        listed = self.client.get("/api/articles", headers=self.b).json()[0]
        self.assertIsNone(listed["read_at"])
        with db.get_conn() as conn:
            self.assertEqual("legacy-read", conn.execute("SELECT read_at FROM articles").fetchone()["read_at"])
            ids = [row["id"] for row in conn.execute("SELECT id FROM accounts").fetchall()]
            self.assertEqual(2, len(set(ids)))
            self.assertNotIn("00000000-0000-0000-0000-000000000001", ids)
            from app.ingest.storage import selected_categories
            self.assertEqual({"Tech", "Sports"}, set(selected_categories(conn)))
            conn.execute("UPDATE articles SET summary_status = 'unrequested' WHERE id = ?", (self.article_id,))
        self.assertEqual(200, self.client.post(path + "/summarize", headers=self.a).status_code)
        self.assertEqual(200, self.client.post(path + "/summarize", headers=self.b).status_code)
        with db.get_conn() as conn:
            import json
            style = conn.execute("SELECT requested_summary_style FROM articles").fetchone()["requested_summary_style"]
            self.assertEqual("analytical", json.loads(style)["tone"])

    def test_calendar_and_read_filters_are_personal(self):
        now = datetime.now(UTC)
        with db.get_conn() as conn:
            conn.execute('UPDATE articles SET published_at = ?', (now.isoformat(),))
        for headers in (self.a, self.b):
            self.client.post('/api/preferences', headers=headers, json={'selected_categories': ['Tech']})
        for action in ('read', 'original-opened'):
            self.client.post(f'/api/articles/{self.article_id}/{action}', headers=self.a)
        for headers, count in ((self.a, 1), (self.b, 0)):
            page = self.client.get('/api/articles', headers=headers)
            self.assertEqual(200, page.status_code)
            story, = page.json()
            self.assertEqual(bool(count), bool(story['read_at']))
            self.assertEqual(bool(count), bool(story['original_opened_at']))
            self.assertEqual({str(now.date()): {'total': 1, 'read': count}},
                             self.client.get('/api/calendar', headers=headers).json())
            self.assertEqual(count, len(self.client.get('/api/articles?reading=read', headers=headers).json()))
            self.assertEqual(1 - count, len(self.client.get('/api/articles?reading=unread', headers=headers).json()))

    def test_collection_uses_union_and_revalidates_before_publishing(self):
        self.client.post('/api/preferences', headers=self.a, json={'selected_categories': ['Tech']})
        self.client.post('/api/preferences', headers=self.b, json={'selected_categories': ['Sports']})
        with db.get_conn() as conn:
            conn.execute("UPDATE preferences SET selected_categories = '[\"World\"]'")
            conn.execute("UPDATE feed_fetch_state SET next_fetch_at = '2099-01-01T00:00:00+00:00'")
        request_refresh()
        due = get_schedule().due_sources()
        self.assertEqual({'Tech', 'Sports'}, {feed['category'] for feed in due})
        tech = next(feed for feed in due if feed['category'] == 'Tech')
        sports = next(feed for feed in due if feed['category'] == 'Sports')
        result = FetchResult(datetime.now(UTC), 'ok', entries=[{
            'link': 'https://example.com/collected', 'title': 'Collected story',
        }])
        self.client.post('/api/preferences', headers=self.a, json={'selected_categories': []})
        self.assertEqual([], publish(tech, result))
        self.assertEqual(1, len(publish(sports, result)))
