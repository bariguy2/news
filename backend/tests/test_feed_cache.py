"""Bounded caching, concurrent loads and invalidation races."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
import unittest
from unittest.mock import Mock, patch

from app.feed_cache import FeedCache


class FeedCacheTests(unittest.TestCase):
    def test_empty_results_expire_and_errors_are_not_cached(self):
        cache = FeedCache(ttl=30)
        loader = Mock(return_value=[])
        with patch("app.feed_cache.monotonic", return_value=0) as clock:
            self.assertEqual([], cache.load("feed", loader))
            clock.return_value = 29
            self.assertEqual([], cache.load("feed", loader))
            loader.assert_called_once()
            clock.return_value = 30
            cache.load("feed", loader)
            self.assertEqual(2, loader.call_count)
        failing = Mock(side_effect=[RuntimeError("database unavailable"), ["recovered"]])
        with self.assertRaisesRegex(RuntimeError, "database unavailable"):
            cache.load("failure", failing)
        self.assertEqual(["recovered"], cache.load("failure", failing))

    def test_lru_eviction_bounds_different_filter_entries(self):
        cache = FeedCache(max_entries=2)
        loader = Mock(return_value=["articles"])
        cache.load("tech", loader)
        cache.load("sports", loader)
        cache.load("tech", loader)
        cache.load("business", loader)
        cache.load("sports", loader)
        self.assertEqual(4, loader.call_count)

    def test_concurrent_requests_share_a_single_load(self):
        cache = FeedCache()
        started, release = Event(), Event()

        def load():
            started.set()
            if not release.wait(5):
                raise RuntimeError("test release timed out")
            return ["articles"]

        loader = Mock(side_effect=load)
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(cache.load, "same-feed", loader) for _ in range(4)]
            try:
                self.assertTrue(started.wait(5))
            finally:
                release.set()
            self.assertEqual([["articles"]] * 4, [future.result(5) for future in futures])
        loader.assert_called_once()

    def test_invalidation_prevents_inflight_old_results_from_repopulating_cache(self):
        cache = FeedCache()
        started, release = Event(), Event()

        def old_load():
            started.set()
            if not release.wait(5):
                raise RuntimeError("test release timed out")
            return ["old"]

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(cache.load, "feed", old_load)
            try:
                self.assertTrue(started.wait(5))
                cache.invalidate()
            finally:
                release.set()
            self.assertEqual(["old"], future.result(5))
        fresh = Mock(return_value=["new"])
        self.assertEqual(["new"], cache.load("feed", fresh))
        self.assertEqual(["new"], cache.load("feed", fresh))
        fresh.assert_called_once()
