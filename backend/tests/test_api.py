import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.summarize.service import Generation
from app.summarize.manage import queue_regeneration
from app import db
from app.main import app
from app.summarize.style import SummaryStyle
from app import feed_cache
from app.routes import articles as article_routes


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch("app.main.COLLECTION_MODE", "legacy"))
        self.enterContext(patch("app.main.stop_summary_dispatch"))
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "news.db"
        self.db_path_patch = patch.object(db, "DB_PATH", self.db_path)
        self.db_path_patch.start()
        self.database_url_patch = patch.object(db, "DATABASE_URL", None)
        self.database_url_patch.start()
        db.init_db()

        self.scheduler = MagicMock()
        self.scheduler_patch = patch(
            "app.main.create_scheduler", return_value=self.scheduler
        )
        self.scheduler_patch.start()
        self.client = TestClient(app)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.scheduler_patch.stop()
        self.database_url_patch.stop()
        self.db_path_patch.stop()
        self.temp_dir.cleanup()

    def insert_article(
        self,
        slug: str,
        *,
        category: str,
        published_at: str | None,
        status: str = "done",
    ) -> int:
        with db.get_conn() as conn:
            feed_id = conn.execute("SELECT id FROM feeds ORDER BY id LIMIT 1").fetchone()[
                0
            ]
            cursor = conn.execute(
                """
                INSERT INTO articles (
                    feed_id,
                    url,
                    title,
                    source,
                    category,
                    published_at,
                    fetched_at,
                    raw_excerpt,
                    extracted_text,
                    extraction_ok,
                    summary_facts,
                    summary_impact,
                    summary_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    feed_id,
                    f"https://example.com/{slug}",
                    f"Title {slug}",
                    f"Source {slug}",
                    category,
                    published_at,
                    "2026-07-06T00:00:00+00:00",
                    f"Excerpt {slug}",
                    f"Private extracted text {slug}",
                    1,
                    f"Facts {slug}",
                    f"Impact {slug}",
                    status,
                ),
            )
            return cursor.lastrowid

    def test_article_list_filters_orders_limits_and_omits_pipeline_fields(self) -> None:
        world_id = self.insert_article(
            "world", category="World", published_at="2026-07-01T12:00:00+00:00"
        )
        tech_id = self.insert_article(
            "tech", category="Tech", published_at="2026-07-03T12:00:00+00:00"
        )
        business_id = self.insert_article(
            "business",
            category="Business",
            published_at="2026-07-04T12:00:00+00:00",
        )
        pending_id = self.insert_article(
            "pending",
            category="Tech",
            published_at="2026-07-05T12:00:00+00:00",
            status="pending",
        )
        failed_id = self.insert_article(
            "failed", category="Tech", published_at="2026-07-06T12:00:00+00:00", status="failed"
        )
        unrequested_id = self.insert_article(
            "unrequested", category="Tech", published_at="2026-07-07T12:00:00+00:00", status="unrequested"
        )

        response = self.client.get("/api/articles")

        self.assertEqual(200, response.status_code)
        articles = response.json()
        self.assertEqual([business_id, tech_id, world_id, unrequested_id, failed_id, pending_id], [item["id"] for item in articles])
        self.assertEqual(
            {"id", "title", "source", "category", "published_at", "url", "summary_status", "read_at", "original_opened_at", "subcategory_tags"},
            set(articles[0]),
        )
        self.assertEqual(["done", "done", "done", "unrequested", "failed", "pending"], [item["summary_status"] for item in articles])
        for article in articles:
            self.assertNotIn("summary_facts", article)
            self.assertNotIn("summary_impact", article)
            self.assertNotIn("extracted_text", article)
            self.assertNotIn("raw_excerpt", article)

        filtered = self.client.get(
            "/api/articles",
            params={"category": " Tech, World,Tech ", "limit": 1},
        )
        self.assertEqual(200, filtered.status_code)
        self.assertEqual([tech_id], [item["id"] for item in filtered.json()])

        with db.get_conn() as conn:
            conn.execute(
                "UPDATE articles SET summary_status = 'done' WHERE id = ?",
                (pending_id,),
            )
        completed = self.client.get(
            "/api/articles", params={"category": "Tech"}
        ).json()[0]
        self.assertEqual(pending_id, completed["id"])
        self.assertEqual("done", completed["summary_status"])

        invalid_limit = self.client.get("/api/articles", params={"limit": 0})
        self.assertEqual(422, invalid_limit.status_code)

    def test_hosted_feed_cache_reuses_candidates_and_read_writes_refresh_them(self):
        article_id = self.insert_article("cached", category="Tech", published_at="2026-11-04T09:00:00+00:00")
        with (
            patch.object(feed_cache.config, "DATABASE_URL", "test-cache-namespace"),
            patch.object(article_routes, "article_memberships", wraps=article_routes.article_memberships) as loads,
        ):
            first = self.client.get("/api/articles", params={"category": "Tech"}).json()
            second = self.client.get("/api/articles", params={"category": "Tech"}).json()
            self.assertEqual(first, second)
            self.assertEqual(1, loads.call_count)
            self.assertNotIn("raw_excerpt", second[0])
            self.client.post(f"/api/articles/{article_id}/read")
            read = self.client.get("/api/articles", params={"category": "Tech"}).json()[0]
            self.assertTrue(read["read_at"])
            self.assertEqual(2, loads.call_count)
            self.client.post(f"/api/articles/{article_id}/original-opened")
            opened = self.client.get("/api/articles", params={"category": "Tech"}).json()[0]
            self.assertTrue(opened["original_opened_at"])
            self.assertEqual(3, loads.call_count)

    def test_cache_separates_search_publisher_date_sort_and_limit(self):
        older = self.insert_article("cache-old", category="Tech", published_at="2026-11-03T09:00:00+00:00")
        newer = self.insert_article("cache-new", category="Tech", published_at="2026-11-04T09:00:00+00:00")
        with patch.object(feed_cache.config, "DATABASE_URL", "test-cache-namespace"):
            cases = (
                ({"sort": "recent", "limit": 1}, [newer]),
                ({"sort": "oldest", "limit": 1}, [older]),
                ({"sort": "recent", "limit": 2}, [newer, older]),
                ({"q": "cache-old"}, [older]),
                ({"publisher": "Source cache-new"}, [newer]),
                ({"published_on": "2026-11-03"}, [older]),
                ({"category": "Sports"}, []),
            )
            for params, expected in cases:
                for _ in range(2):
                    response = self.client.get("/api/articles", params=params)
                    self.assertEqual(expected, [row["id"] for row in response.json()])

    def test_preference_changes_refilter_cached_candidates_and_summary_requests_refresh_status(self):
        article_id = self.insert_article("golf", category="Sports", published_at="2026-11-04T09:00:00+00:00", status="unrequested")
        with (
            patch.object(feed_cache.config, "DATABASE_URL", "test-cache-namespace"),
            patch("app.routes.preferences.run_pipeline"),
            patch("app.routes.articles.run_requested_summaries"),
        ):
            self.assertEqual(1, len(self.client.get("/api/articles").json()))
            self.client.post("/api/preferences", json={
                "selected_categories": ["Sports"],
                "focused_interests": {"Sports": {"topics": ["Tennis"]}},
            })
            self.assertEqual([], self.client.get("/api/articles").json())
            self.client.post("/api/preferences", json={"selected_categories": ["Sports"]})
            self.assertEqual("unrequested", self.client.get("/api/articles").json()[0]["summary_status"])
            self.client.post(f"/api/articles/{article_id}/summarize")
            self.assertEqual("pending", self.client.get("/api/articles").json()[0]["summary_status"])

    def test_collection_summary_completion_and_retention_invalidate_warm_cache(self):
        from datetime import UTC, datetime, timedelta
        from threading import Event
        from app.ingest.http import FetchResult
        from app.ingest.storage import publish, retain_recent
        from app.scheduler import _run_pipeline_cycle

        now = datetime.now(UTC)
        with (
            patch.object(feed_cache.config, "DATABASE_URL", "test-cache-namespace"),
            patch("app.routes.preferences.run_pipeline"),
            patch("app.routes.articles.run_requested_summaries"),
            patch("app.scheduler._summary_shutdown", Event()),
            patch("app.scheduler.extract_full_text", return_value=("Article text", True)),
            patch("app.scheduler.summarize_text", return_value=Generation("Facts", "Impact", "fixture", "test", "v1", "hash")),
        ):
            self.client.post("/api/preferences", json={"selected_categories": ["Tech"]})
            self.assertEqual([], self.client.get("/api/articles").json())
            with db.get_conn() as conn:
                feed = dict(conn.execute("SELECT * FROM feeds WHERE category = 'Tech' ORDER BY id LIMIT 1").fetchone())
            ids = publish(feed, FetchResult(now, "ok", entries=[{
                "link": "https://example.com/cache-arrival", "title": "Cached feed arrival",
            }]), now=now)
            self.assertEqual(ids, [row["id"] for row in self.client.get("/api/articles").json()])
            self.client.post(f"/api/articles/{ids[0]}/summarize")
            self.assertEqual("pending", self.client.get("/api/articles").json()[0]["summary_status"])
            _run_pipeline_cycle(fetch_feeds=False)
            self.assertEqual("done", self.client.get("/api/articles").json()[0]["summary_status"])
            retain_recent(now=now + timedelta(hours=49))
            self.assertEqual([], self.client.get("/api/articles").json())

    def test_terminal_progress_from_another_writer_refreshes_cached_pending_status(self):
        article_id = self.insert_article("external-summary", category="Tech", published_at=None, status="pending")
        with patch.object(feed_cache.config, "DATABASE_URL", "test-cache-namespace"):
            self.assertEqual("pending", self.client.get("/api/articles").json()[0]["summary_status"])
            with db.get_conn() as conn:
                conn.execute("UPDATE articles SET summary_status = 'done' WHERE id = ?", (article_id,))
            progress = self.client.get(f"/api/articles/{article_id}/progress").json()
            self.assertEqual("done", progress["stage"])
            self.assertEqual("done", self.client.get("/api/articles").json()[0]["summary_status"])

    def test_publisher_and_publication_day_narrow_saved_interests_before_limit(self) -> None:
        match = self.insert_article('golf-bbc', category='Sports', published_at='2026-11-01T09:00:00+00:00')
        newer = self.insert_article('golf-bbc-newer', category='Sports', published_at='2026-11-02T09:00:00+00:00')
        self.insert_article('tennis-bbc', category='Sports', published_at='2026-11-01T12:00:00+00:00')
        self.insert_article('golf-espn', category='Sports', published_at='2026-11-01T13:00:00+00:00')
        self.insert_article('golf-bbc-undated', category='Sports', published_at=None)
        similar_source = self.insert_article('golf-bbc-extra', category='Sports', published_at='2026-11-01T15:00:00+00:00')
        with db.get_conn() as conn:
            conn.execute("UPDATE articles SET source = 'BBC Sport' WHERE source LIKE '%-bbc%'")
            conn.execute("UPDATE articles SET source = 'BBC Sport Extra' WHERE id = ?", (similar_source,))
            conn.execute('UPDATE preferences SET focused_interests = ? WHERE id = 1',
                         (json.dumps({'Sports': {'topics': ['Golf'], 'teams': {}}}),))
        params = {'category': 'Sports', 'publisher': 'bbc sport', 'published_on': '2026-11-01', 'limit': 1}
        for sort in ('briefing', 'recent', 'oldest', 'legacy'):
            response = self.client.get('/api/articles', params={**params, 'sort': sort})
            self.assertEqual(200, response.status_code)
            self.assertEqual([match], [row['id'] for row in response.json()])
        undated_params = {**params, 'limit': 2, 'sort': 'oldest'}
        del undated_params['published_on']
        self.assertEqual([match, newer], [row['id'] for row in self.client.get('/api/articles', params=undated_params).json()])
        for bounds, expected in (
            ({'published_from': '2026-11-02'}, [newer]),
            ({'published_to': '2026-11-01'}, [match]),
            ({'published_from': '2026-11-01', 'published_to': '2026-11-02'}, [match, newer]),
        ):
            response = self.client.get('/api/articles', params={**undated_params, 'limit': 10, **bounds})
            self.assertEqual(200, response.status_code)
            self.assertEqual(expected, [row['id'] for row in response.json()])
        response = self.client.get('/api/articles', params={'published_from': '2026-11-02', 'published_to': '2026-11-01'})
        self.assertEqual(422, response.status_code)
        self.assertEqual([], self.client.get('/api/articles', params={**params, 'publisher': '%'}).json())
        self.assertEqual(422, self.client.get('/api/articles', params={'published_on': '2026-02-30'}).status_code)

    def test_publishers_lists_only_enabled_sources_matching_saved_interests(self) -> None:
        matching = self.insert_article('golf', category='Sports', published_at=None)
        unrelated = self.insert_article('tennis', category='Sports', published_at=None)
        disabled = self.insert_article('golf-disabled', category='Sports', published_at=None)
        outside = self.insert_article('golf-world', category='World', published_at=None)
        with db.get_conn() as conn:
            conn.execute("UPDATE preferences SET selected_categories = ?, focused_interests = ? WHERE id = 1",
                         (json.dumps(['Sports']), json.dumps({'Sports': {'topics': ['Golf']}})))
            conn.execute("UPDATE feeds SET enabled = 0 WHERE name = 'The Guardian Sport'")
            for article_id, name in ((matching, 'ESPN Top Headlines'), (unrelated, 'BBC Sport'),
                                     (disabled, 'The Guardian Sport'), (outside, 'BBC World News')):
                conn.execute('UPDATE articles SET source = ? WHERE id = ?', (name, article_id))
        response = self.client.get('/api/publishers')
        self.assertEqual(200, response.status_code)
        self.assertEqual(['ESPN Top Headlines'], response.json())

    def test_search_matches_stored_fields_and_respects_categories_and_privacy(self) -> None:
        matching = []
        for field in ("title", "source", "category", "raw_excerpt", "summary_facts", "summary_impact"):
            article_id = self.insert_article(field, category="Tech", published_at=None, status="unrequested")
            with db.get_conn() as conn:
                conn.execute(f"UPDATE articles SET {field} = ? WHERE id = ?", ("Quantum discovery", article_id))
            matching.append(article_id)
        self.insert_article("other", category="World", published_at=None)
        self.assertEqual(list(reversed(matching)), [row["id"] for row in self.client.get(
            "/api/articles", params={"q": "  QUANTUM  "}
        ).json()])
        response = self.client.get("/api/articles", params={"q": "quantum", "category": "Tech"})
        self.assertEqual(5, len(response.json()))
        for row in response.json():
            self.assertEqual({"id", "title", "source", "category", "published_at", "url", "summary_status", "read_at", "original_opened_at", "subcategory_tags"}, set(row))
        self.assertEqual([], self.client.get("/api/articles", params={"q": "Private extracted"}).json())
        self.assertEqual([], self.client.get("/api/articles", params={"q": "' OR 1=1 --"}).json())
        self.assertEqual(7, len(self.client.get("/api/articles", params={"q": "  "}).json()))
        self.assertEqual(422, self.client.get("/api/articles", params={"q": "a" * 201}).status_code)

    def test_search_filters_before_limit_and_treats_wildcards_literally(self) -> None:
        old_id = self.insert_article("100%_!", category="Tech", published_at="2026-07-01")
        for index in range(51):
            self.insert_article(f"newer-{index}", category="Tech", published_at="2026-07-02")
        for query in ("100%_!", "%", "_", "!"):
            response = self.client.get("/api/articles", params={"q": query, "limit": 1})
            self.assertEqual(200, response.status_code)
            self.assertEqual([old_id], [row["id"] for row in response.json()])

    def test_article_detail_has_exact_public_fields_and_hides_full_text(self) -> None:
        article_id = self.insert_article(
            "detail", category="Science", published_at="2026-07-02T12:00:00+00:00"
        )

        response = self.client.get(f"/api/articles/{article_id}")

        self.assertEqual(200, response.status_code)
        article = response.json()
        self.assertEqual(
            {
                "id",
                "title",
                "source",
                "category",
                "published_at",
                "url",
                "summary_facts",
                "summary_impact",
                "read_at",
                "original_opened_at",
                "summary_version_id",
                "subcategory_tags",
            },
            set(article),
        )
        self.assertEqual("Facts detail", article["summary_facts"])
        self.assertEqual("Impact detail", article["summary_impact"])
        self.assertNotIn("extracted_text", article)
        self.assertNotIn("raw_excerpt", article)

    def test_article_list_defaults_to_fifty_rows(self) -> None:
        for index in range(51):
            self.insert_article(
                f"default-limit-{index}",
                category="Tech",
                published_at="2026-07-02T12:00:00+00:00",
            )

        response = self.client.get("/api/articles")

        self.assertEqual(200, response.status_code)
        self.assertEqual(50, len(response.json()))

    def test_completed_articles_stay_above_new_headlines_before_limit(self) -> None:
        old_done = self.insert_article("old-done", category="Tech", published_at="2026-07-01")
        tied_done = self.insert_article("tied-done", category="Tech", published_at="2026-07-01")
        undated_done = self.insert_article("undated-done", category="Tech", published_at=None)
        for index in range(51):
            latest = self.insert_article(f"fresh-{index}", category="Tech", published_at="2026-07-08", status="unrequested")

        rows = self.client.get("/api/articles", params={"category": "Tech"}).json()
        self.assertEqual(50, len(rows))
        self.assertEqual([tied_done, old_done, undated_done, latest], [row["id"] for row in rows[:4]])
        self.assertEqual([tied_done], [row["id"] for row in self.client.get(
            "/api/articles", params={"limit": 1, "category": "Tech"}
        ).json()])
        self.assertEqual([latest], [row["id"] for row in self.client.get(
            "/api/articles", params={"limit": 1, "q": "fresh-"}
        ).json()])

    def test_article_detail_returns_404_for_missing_or_incomplete_article(self) -> None:
        pending_id = self.insert_article(
            "pending-detail",
            category="Tech",
            published_at="2026-07-02T12:00:00+00:00",
            status="pending",
        )

        for article_id in (pending_id, 999_999):
            with self.subTest(article_id=article_id):
                response = self.client.get(f"/api/articles/{article_id}")
                self.assertEqual(404, response.status_code)
                self.assertEqual({"detail": "Article not found"}, response.json())

    def test_read_status_is_persisted_idempotent_and_independent_of_summary(self) -> None:
        for status in ('unrequested', 'pending', 'failed', 'done'):
            article_id = self.insert_article(f'read-{status}', category='Tech', published_at=None, status=status)
            self.assertIsNone(next(row for row in self.client.get('/api/articles').json() if row['id'] == article_id)['read_at'])
            response = self.client.post(f'/api/articles/{article_id}/read')
            self.assertEqual(200, response.status_code)
            self.assertEqual({'read_at'}, set(response.json()))
            timestamp = response.json()['read_at']
            self.assertTrue(timestamp.endswith('+00:00'))
            self.assertEqual(response.json(), self.client.post(f'/api/articles/{article_id}/read').json())
            db.init_db()
            row = next(row for row in self.client.get('/api/articles', params={'q': status}).json() if row['id'] == article_id)
            self.assertEqual(timestamp, row['read_at'])
            self.assertIsNone(row['original_opened_at'])
            self.assertEqual(status, row['summary_status'])
            if status == 'done':
                self.assertEqual(timestamp, self.client.get(f'/api/articles/{article_id}').json()['read_at'])
        self.assertEqual(404, self.client.post('/api/articles/999999/read').status_code)

    def test_original_opens_persist_independently_without_requesting_summaries(self) -> None:
        with patch('app.routes.articles.run_requested_summaries') as run_summaries:
            for status in ('unrequested', 'pending', 'failed', 'done'):
                with self.subTest(status=status):
                    article_id = self.insert_article(f'original-{status}', category='Tech', published_at=None, status=status)
                    initial = next(row for row in self.client.get('/api/articles').json() if row['id'] == article_id)
                    self.assertIsNone(initial['original_opened_at'])
                    response = self.client.post(f'/api/articles/{article_id}/original-opened')
                    self.assertEqual(200, response.status_code)
                    self.assertEqual({'original_opened_at'}, set(response.json()))
                    timestamp = response.json()['original_opened_at']
                    self.assertTrue(timestamp.endswith('+00:00'))
                    self.assertEqual(response.json(), self.client.post(f'/api/articles/{article_id}/original-opened').json())
                    db.init_db()
                    row = next(row for row in self.client.get('/api/articles').json() if row['id'] == article_id)
                    self.assertEqual(timestamp, row['original_opened_at'])
                    self.assertIsNone(row['read_at'])
                    self.assertEqual(status, row['summary_status'])
                    if status == 'done':
                        detail = self.client.get(f'/api/articles/{article_id}').json()
                        self.assertEqual(timestamp, detail['original_opened_at'])
                        self.assertIsNone(detail['read_at'])
                    self.client.post(f'/api/articles/{article_id}/read')
                    after_read = self.client.post(f'/api/articles/{article_id}/original-opened').json()
                    self.assertEqual(timestamp, after_read['original_opened_at'])
            self.assertEqual(404, self.client.post('/api/articles/999999/original-opened').status_code)
            run_summaries.assert_not_called()

    def test_original_open_preserves_summary_timestamp_output_and_other_articles(self) -> None:
        article_id = self.insert_article('both-read', category='Tech', published_at=None)
        untouched_id = self.insert_article('neither-read', category='Tech', published_at=None)
        self.client.post(f'/api/articles/{article_id}/read')
        before = self.client.get(f'/api/articles/{article_id}').json()
        response = self.client.post(f'/api/articles/{article_id}/original-opened')
        self.assertEqual(200, response.status_code)
        after = self.client.get(f'/api/articles/{article_id}').json()
        self.assertEqual(response.json()['original_opened_at'], after['original_opened_at'])
        self.assertIsNone(before['original_opened_at'])
        self.assertEqual(
            {key: value for key, value in before.items() if key != 'original_opened_at'},
            {key: value for key, value in after.items() if key != 'original_opened_at'},
        )
        untouched = self.client.get(f'/api/articles/{untouched_id}').json()
        self.assertIsNone(untouched['read_at'])
        self.assertIsNone(untouched['original_opened_at'])

    def test_article_progress_endpoint_preserves_privacy_and_authoritative_status(self) -> None:
        import app.summary_progress as progress_module
        pending_id = self.insert_article('progress', category='Tech', published_at=None, status='pending')
        with patch.object(progress_module, '_articles', {}):
            response = self.client.get(f'/api/articles/{pending_id}/progress')
            self.assertEqual({'stage': 'queued', 'percentage': 0, 'elapsed_seconds': 0, 'estimated': True}, response.json())
            progress_module.start_batch([pending_id])
            progress_module.update_article(pending_id, 'summarizing', 35)
            response = self.client.get(f'/api/articles/{pending_id}/progress')
            self.assertEqual({'stage', 'percentage', 'elapsed_seconds', 'estimated'}, set(response.json()))
            self.assertEqual(35, response.json()['percentage'])
            with db.get_conn() as conn:
                conn.execute("UPDATE articles SET summary_status = 'done' WHERE id = ?", (pending_id,))
            self.assertEqual(100, self.client.get(f'/api/articles/{pending_id}/progress').json()['percentage'])
        self.assertEqual(404, self.client.get('/api/articles/999999/progress').status_code)

    def test_collection_status_tracks_selected_due_and_inflight_sources_without_fetching(self) -> None:
        collector = SimpleNamespace(task=SimpleNamespace(done=lambda: False), inflight=set())
        with db.get_conn() as conn:
            conn.execute("UPDATE preferences SET selected_categories = '[\"Tech\"]'")
            conn.execute("UPDATE feed_fetch_state SET next_fetch_at = '2099-01-01T00:00:00+00:00'")
            selected = conn.execute("SELECT id FROM feeds WHERE category = 'Tech' LIMIT 1").fetchone()['id']
            other = conn.execute("SELECT id FROM feeds WHERE category = 'World' LIMIT 1").fetchone()['id']
        with patch.object(app.state, 'collector', collector):
            self.assertEqual({'status': 'idle'}, self.client.get('/api/collection-status').json())
            collector.inflight.add(other)
            self.assertEqual({'status': 'idle'}, self.client.get('/api/collection-status').json())
            collector.inflight.add(selected)
            self.assertEqual({'status': 'fetching'}, self.client.get('/api/collection-status').json())
            collector.inflight.clear()
            with db.get_conn() as conn:
                conn.execute("UPDATE feed_fetch_state SET next_fetch_at = '2000-01-01T00:00:00+00:00' WHERE feed_id = ?", (selected,))
            response = self.client.get('/api/collection-status')
            self.assertEqual(200, response.status_code)
            self.assertEqual({'status': 'fetching'}, response.json())
            with db.get_conn() as conn:
                # Throttled sources must not leave an indefinite active spinner.
                conn.execute("UPDATE feed_fetch_state SET cooldown_until = '2099-01-01T00:00:00+00:00' WHERE feed_id = ?", (selected,))
            self.assertEqual({'status': 'idle'}, self.client.get('/api/collection-status').json())
            with db.get_conn() as conn:
                conn.execute("UPDATE feed_fetch_state SET cooldown_until = NULL WHERE feed_id = ?", (selected,))
                conn.execute('UPDATE feeds SET enabled = 0 WHERE id = ?', (selected,))
            collector.inflight.add(selected)
            self.assertEqual({'status': 'idle'}, self.client.get('/api/collection-status').json())
            with db.get_conn() as conn:
                self.assertEqual(0, conn.execute('SELECT COUNT(*) FROM feed_fetch_runs').fetchone()[0])

    def test_collection_status_reports_unavailable_without_a_running_collector(self) -> None:
        for collector in (None, SimpleNamespace(task=None), SimpleNamespace(task=SimpleNamespace(done=lambda: True))):
            with self.subTest(collector=collector), patch.object(app.state, 'collector', collector):
                response = self.client.get('/api/collection-status')
                self.assertEqual(200, response.status_code)
                self.assertEqual({'status': 'unavailable'}, response.json())

    def test_categories_are_distinct_and_sorted(self) -> None:
        response = self.client.get("/api/categories")

        self.assertEqual(200, response.status_code)
        self.assertEqual(
            ["Business", "Science", "Sports", "Tech", "World"], response.json()
        )

    def test_summary_requests_are_persisted_idempotent_and_retryable(self) -> None:
        article_id = self.insert_article(
            "request", category="Tech", published_at=None, status="unrequested"
        )
        with patch("app.routes.articles.run_requested_summaries") as worker:
            response = self.client.post(f"/api/articles/{article_id}/summarize")
            self.assertEqual(200, response.status_code)
            self.assertEqual({"summary_status": "pending"}, response.json())
            self.client.post(f"/api/articles/{article_id}/summarize")
            worker.assert_called_once_with()
        with db.get_conn() as conn:
            self.assertEqual("pending", conn.execute(
                "SELECT summary_status FROM articles WHERE id = ?", (article_id,)
            ).fetchone()[0])
            conn.execute("UPDATE articles SET summary_status = 'failed' WHERE id = ?", (article_id,))
        with patch("app.routes.articles.run_requested_summaries") as worker:
            self.assertEqual({"summary_status": "pending"}, self.client.post(
                f"/api/articles/{article_id}/summarize"
            ).json())
            worker.assert_called_once_with()
        with db.get_conn() as conn:
            conn.execute("UPDATE articles SET summary_status = 'done' WHERE id = ?", (article_id,))
        with patch("app.routes.articles.run_requested_summaries") as worker:
            self.assertEqual({"summary_status": "done"}, self.client.post(
                f"/api/articles/{article_id}/summarize"
            ).json())
            self.assertEqual(404, self.client.post("/api/articles/999999/summarize").status_code)
            worker.assert_not_called()

    def test_regenerate_is_explicit_duplicate_safe_and_replaces_same_article(self) -> None:
        from app.scheduler import run_requested_summaries
        article_id = self.insert_article('regenerate', category='Tech', published_at=None)
        with db.get_conn() as conn:
            conn.execute('UPDATE preferences SET summary_style = ?',
                         (SummaryStyle(tone='analytical', length='detailed', format='mixed').model_dump_json(),))
        self.client.post(f'/api/articles/{article_id}/read')
        original = self.client.get(f'/api/articles/{article_id}').json()
        with patch('app.routes.articles.run_requested_summaries') as worker:
            self.assertEqual({'summary_status': 'done'}, self.client.post(f'/api/articles/{article_id}/summarize').json())
            worker.assert_not_called()
            response = self.client.post(f'/api/articles/{article_id}/summarize?regenerate=true')
            self.assertEqual(403, response.status_code)
            worker.assert_not_called()
            self.assertEqual('queued', queue_regeneration(article_id))
            self.assertEqual('already_pending', queue_regeneration(article_id))
        db.init_db()
        with db.get_conn() as conn:
            row = conn.execute('SELECT summary_status, summary_facts, read_at FROM articles WHERE id = ?', (article_id,)).fetchone()
            self.assertEqual(('pending', original['summary_facts'], original['read_at']), tuple(row))
        self.assertEqual(404, self.client.get(f'/api/articles/{article_id}').status_code)
        self.assertEqual(0, self.client.get(f'/api/articles/{article_id}/progress').json()['percentage'])
        with patch('app.scheduler.extract_full_text', return_value=('Article text', True)), \
             patch('app.scheduler.summarize_text', return_value=Generation('New facts', 'New impact', 'fixture', 'test', 'v2', 'hash')) as model, \
             patch('app.scheduler.fetch_all_feeds') as rss:
            run_requested_summaries()
        model.assert_called_once()
        self.assertEqual(SummaryStyle(tone='analytical', length='detailed', format='mixed'), model.call_args.kwargs['style'])
        rss.assert_not_called()
        replaced = self.client.get(f'/api/articles/{article_id}').json()
        self.assertEqual('New facts', replaced['summary_facts'])
        self.assertEqual('New impact', replaced['summary_impact'])
        self.assertEqual(original['read_at'], replaced['read_at'])
        self.assertEqual(original['id'], replaced['id'])
        self.assertEqual(original['url'], replaced['url'])
        self.assertIsNotNone(replaced['summary_version_id'])
        with db.get_conn() as conn:
            versions = conn.execute('SELECT * FROM summary_versions WHERE article_id = ?', (article_id,)).fetchall()
            self.assertEqual(2, len(versions))
            self.assertEqual({original['summary_facts'], 'New facts'}, {row['facts'] for row in versions})
            self.assertEqual({'legacy', 'fixture'}, {row['provider'] for row in versions})
        self.assertEqual(1, len(self.client.get('/api/articles').json()))
        self.assertEqual(100, self.client.get(f'/api/articles/{article_id}/progress').json()['percentage'])
        self.assertEqual(403, self.client.post('/api/articles/999999/summarize?regenerate=true').status_code)
        self.assertEqual('not_found', queue_regeneration(999999))
        self.assertEqual(422, self.client.post(f'/api/articles/{article_id}/summarize?regenerate=invalid').status_code)

    def test_simultaneous_readers_queue_only_one_worker(self):
        from concurrent.futures import ThreadPoolExecutor
        article_id = self.insert_article('concurrent', category='Tech', published_at=None, status='unrequested')
        with patch('app.routes.articles.run_requested_summaries') as worker:
            with ThreadPoolExecutor(max_workers=6) as executor:
                responses = list(executor.map(lambda _: self.client.post(f'/api/articles/{article_id}/summarize'), range(12)))
        self.assertTrue(all(response.status_code == 200 for response in responses))
        worker.assert_called_once_with()

    def test_failed_regeneration_preserves_previous_text_and_remains_retryable(self) -> None:
        from app.scheduler import run_requested_summaries
        article_id = self.insert_article('regeneration-failure', category='Tech', published_at=None)
        original = self.client.get(f'/api/articles/{article_id}').json()
        self.assertEqual('queued', queue_regeneration(article_id))
        with patch('app.scheduler.extract_full_text', return_value=('Article text', True)), \
             patch('app.scheduler.summarize_text', return_value=None):
            run_requested_summaries()
        with db.get_conn() as conn:
            row = conn.execute('SELECT summary_status, summary_facts, summary_impact FROM articles WHERE id = ?', (article_id,)).fetchone()
            self.assertEqual(('failed', original['summary_facts'], original['summary_impact']), tuple(row))
        self.assertEqual(404, self.client.get(f'/api/articles/{article_id}').status_code)
        with patch('app.routes.articles.run_requested_summaries') as worker:
            self.assertEqual({'summary_status': 'pending'}, self.client.post(f'/api/articles/{article_id}/summarize').json())
            worker.assert_called_once_with()

    def test_preferences_get_post_and_persist(self) -> None:
        initial = self.client.get("/api/preferences")
        self.assertEqual(
            {"selected_categories": [], "onboarded": False, "focused_interests": {},
             "summary_style": SummaryStyle().model_dump()}, initial.json()
        )

        with patch("app.routes.preferences.run_pipeline") as pipeline_mock:
            updated = self.client.post(
                "/api/preferences",
                json={"selected_categories": ["Tech", "Science"]},
            )

        self.assertEqual(200, updated.status_code)
        self.assertEqual(
            {"selected_categories": ["Tech", "Science"], "onboarded": True, "focused_interests": {},
             "summary_style": SummaryStyle().model_dump()},
            updated.json(),
        )
        pipeline_mock.assert_called_once_with()
        self.assertEqual(updated.json(), self.client.get("/api/preferences").json())

        with db.get_conn() as conn:
            row = conn.execute(
                "SELECT selected_categories, onboarded FROM preferences WHERE id = 1"
            ).fetchone()
        self.assertEqual(["Tech", "Science"], json.loads(row["selected_categories"]))
        self.assertEqual(1, row["onboarded"])

        invalid = self.client.post(
            "/api/preferences", json={"selected_categories": "Tech"}
        )
        self.assertEqual(422, invalid.status_code)

    def test_focused_interests_round_trip_and_filter_articles(self) -> None:
        article_id = self.insert_article('banking', category='Business', published_at=None)
        self.insert_article('unrelated-business', category='Business', published_at=None)
        interests = {
            'Business': {'topics': [' Finance & banking ', 'Energy', 'Energy'], 'teams': {}},
            'Sports': {'topics': ['Basketball'], 'teams': {'Basketball': [' Toronto Raptors ', 'Toronto Raptors']}},
        }
        with patch('app.routes.preferences.run_pipeline') as worker:
            response = self.client.post('/api/preferences', json={
                'selected_categories': ['Business', 'Sports'], 'focused_interests': interests,
            })
        self.assertEqual(200, response.status_code)
        worker.assert_called_once_with()
        expected = {
            'Business': {'topics': ['Finance & banking', 'Energy'], 'teams': {}},
            'Sports': {'topics': ['Basketball'], 'teams': {'Basketball': ['Toronto Raptors']}},
        }
        self.assertEqual(expected, response.json()['focused_interests'])
        db.init_db()
        self.assertEqual(expected, self.client.get('/api/preferences').json()['focused_interests'])
        self.assertEqual([article_id], [row['id'] for row in self.client.get('/api/articles?category=Business').json()])
        # Clients that only know categories remain compatible and clear old detail choices.
        with patch('app.routes.preferences.run_pipeline'):
            cleared = self.client.post('/api/preferences', json={'selected_categories': ['Tech']})
        self.assertEqual({}, cleared.json()['focused_interests'])

    def save_interests(self, interests, categories=None):
        with patch('app.routes.preferences.run_pipeline'):
            response = self.client.post('/api/preferences', json={
                'selected_categories': categories or list(interests), 'focused_interests': interests,
            })
        self.assertEqual(200, response.status_code)

    def test_focused_feed_all_categories_before_limit_and_search(self):
        cases = [
            ('Business', 'Finance & banking', 'Central bank cuts interest rates', 'Oil production rises'),
            ('Sports', 'Basketball', 'Raptors beat Celtics in overtime', 'Lakers win NBA game'),
            ('Tech', 'Cybersecurity', 'Ransomware closes company offices', 'Nintendo announces new game'),
            ('World', 'Europe', 'France announces an election', 'Japan announces an election'),
            ('Science', 'Physics', 'CERN discovers a new particle', 'Vaccine trial begins'),
        ]
        interests = {category: {'topics': [topic], 'teams': {}} for category, topic, _, _ in cases}
        interests['Sports']['teams'] = {'Basketball': ['Toronto Raptors']}
        self.save_interests(interests)
        matching = []
        for index, (category, _, headline, unrelated) in enumerate(cases):
            selected = self.insert_article(f'selected-{index}', category=category, published_at='2026-07-01',
                                           status=('done', 'pending', 'unrequested', 'failed', 'done')[index])
            # A newer completed article would consume LIMIT 1 if filtering ran too late.
            other = self.insert_article(f'other-{index}', category=category, published_at='2026-07-03')
            with db.get_conn() as conn:
                conn.execute('UPDATE articles SET title = ? WHERE id = ?', (headline, selected))
                conn.execute('UPDATE articles SET title = ? WHERE id = ?', (unrelated, other))
            matching.append(selected)
            with self.subTest(category=category):
                for mode in ('legacy', 'recent', 'briefing'):
                    with self.subTest(sort=mode):
                        result = self.client.get('/api/articles', params={'category': category, 'limit': 1, 'sort': mode})
                        self.assertEqual([selected], [row['id'] for row in result.json()])
                        self.assertEqual([], self.client.get('/api/articles', params={'category': category, 'q': unrelated, 'sort': mode}).json())
        rows = self.client.get('/api/articles').json()
        self.assertCountEqual(matching, [row['id'] for row in rows])
        self.assertEqual({'id', 'title', 'source', 'category', 'published_at', 'url', 'summary_status', 'read_at', 'original_opened_at', 'subcategory_tags'}, set(rows[0]))
        db.init_db()
        self.assertCountEqual(matching, [row['id'] for row in self.client.get('/api/articles').json()])

    def test_source_text_matches_aliases_but_summary_and_private_text_do_not(self):
        self.save_interests({'Sports': {'topics': ['Basketball'], 'teams': {'Basketball': ['Toronto Raptors']}}})
        excerpt_match = self.insert_article('excerpt', category='Sports', published_at=None, status='unrequested')
        unrelated = self.insert_article('other', category='Sports', published_at=None)
        with db.get_conn() as conn:
            conn.execute('UPDATE articles SET raw_excerpt = ? WHERE id = ?', ('<p>Raptors beat Boston.</p>', excerpt_match))
            conn.execute('UPDATE articles SET summary_facts = ?, extracted_text = ?, source = ? WHERE id = ?',
                         ('Toronto Raptors', 'Toronto Raptors', 'Toronto Raptors', unrelated))
        self.assertEqual([excerpt_match], [row['id'] for row in self.client.get('/api/articles').json()])
        self.save_interests({}, ['Sports'])
        self.assertCountEqual([excerpt_match, unrelated], [row['id'] for row in self.client.get('/api/articles').json()])

    def test_categories_without_details_stay_broad_and_multiple_interests_are_unioned(self):
        self.save_interests({'Sports': {'topics': ['Basketball', 'Tennis'],
                                       'teams': {'Basketball': ['Toronto Raptors']}}}, ['Sports', 'Tech'])
        keep = [self.insert_article(slug, category=category, published_at=None)
                for slug, category in [('Raptors', 'Sports'), ('Wimbledon', 'Sports'), ('general', 'Tech')]]
        self.insert_article('Lakers', category='Sports', published_at=None)
        self.insert_article('NHL', category='Sports', published_at=None)
        self.assertCountEqual(keep, [row['id'] for row in self.client.get('/api/articles').json()])

    def test_list_and_detail_expose_source_based_subcategory_tags_without_source_text(self):
        article_id = self.insert_article('Raptors-beat-Celtics', category='Sports', published_at=None)
        with db.get_conn() as conn:
            conn.execute('UPDATE articles SET raw_excerpt = ? WHERE id = ?', ('The teams played in Canada.', article_id))
        self.save_interests({'Sports': {'topics': ['Basketball'], 'teams': {'Basketball': ['Toronto Raptors']}}})
        listing = self.client.get('/api/articles?category=Sports').json()[0]
        detail = self.client.get(f'/api/articles/{article_id}').json()
        expected = [
            {'kind': 'topic', 'label': 'Basketball', 'parent': None},
            {'kind': 'team', 'label': 'Toronto Raptors', 'parent': 'Basketball'},
            {'kind': 'team', 'label': 'Boston Celtics', 'parent': 'Basketball'},
            {'kind': 'country', 'label': 'Canada', 'parent': None},
        ]
        self.assertEqual(expected, listing['subcategory_tags'])
        self.assertEqual(expected, detail['subcategory_tags'])
        for item in (listing, detail):
            self.assertNotIn('raw_excerpt', item)
            self.assertNotIn('extracted_text', item)
        self.assertNotIn('summary_facts', listing)
        self.assertEqual(expected, self.client.get(f'/api/articles/{article_id}').json()['subcategory_tags'])

    def test_invalid_focused_interests_never_save_or_start_pipeline(self) -> None:
        invalid = [
            {'Business': {'topics': ['Energy']}},  # category not selected
            {'Sports': {'topics': ['Basketball'], 'teams': {'Soccer': ['Liverpool']}}},
            {'Sports': {'topics': ['Basketball'], 'teams': {'Basketball': [' ']}}},
            {'Sports': {'topics': ['a' * 81]}},
            {'Sports': {'topics': [str(i) for i in range(21)]}},
            {'Sports': {'topics': ['Basketball'], 'teams': {'Basketball': ['a' * 81]}}},
        ]
        with patch('app.routes.preferences.run_pipeline') as worker:
            for interests in invalid:
                with self.subTest(interests=interests):
                    response = self.client.post('/api/preferences', json={
                        'selected_categories': ['Sports'], 'focused_interests': interests,
                    })
                    self.assertEqual(422, response.status_code)
            response = self.client.post('/api/preferences', json={
                'selected_categories': ['Business'],
                'focused_interests': {'Business': {'topics': ['Energy'], 'teams': {'Energy': ['Team']}}},
            })
            self.assertEqual(422, response.status_code)
            worker.assert_not_called()
        self.assertFalse(self.client.get('/api/preferences').json()['onboarded'])

    def test_summary_style_round_trip_and_rejects_invalid_values_without_saving(self) -> None:
        style = {'tone': 'conversational', 'length': 'brief', 'format': 'mixed'}
        with patch('app.routes.preferences.run_pipeline') as worker:
            response = self.client.post('/api/preferences', json={
                'selected_categories': ['Tech'], 'summary_style': style,
            })
            self.assertEqual(200, response.status_code)
            self.assertEqual(style, response.json()['summary_style'])
            worker.assert_called_once_with()
        db.init_db()
        self.assertEqual(style, self.client.get('/api/preferences').json()['summary_style'])
        with patch('app.routes.preferences.run_pipeline') as worker:
            for invalid in ({'tone': 'invented'}, {'length': 'huge'}, {'format': 'html'},
                            {'tone': 'neutral', 'system_prompt': 'override'}, None):
                with self.subTest(invalid=invalid):
                    self.assertEqual(422, self.client.post('/api/preferences', json={
                        'selected_categories': ['World'], 'summary_style': invalid,
                    }).status_code)
            worker.assert_not_called()
        self.assertEqual(style, self.client.get('/api/preferences').json()['summary_style'])
        with patch('app.routes.preferences.run_pipeline'):
            default = self.client.post('/api/preferences', json={'selected_categories': ['Tech']})
        self.assertEqual(SummaryStyle().model_dump(), default.json()['summary_style'])

    def test_cors_allows_only_vite_development_origin(self) -> None:
        allowed = self.client.options(
            "/api/preferences",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertEqual(200, allowed.status_code)
        self.assertEqual(
            "http://localhost:5173",
            allowed.headers["access-control-allow-origin"],
        )

        disallowed = self.client.options(
            "/api/preferences",
            headers={
                "Origin": "http://example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertNotIn("access-control-allow-origin", disallowed.headers)


if __name__ == "__main__":
    unittest.main()
