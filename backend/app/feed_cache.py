"""Short-lived, process-local article snapshots for hosted database reads."""

from collections import OrderedDict
from threading import Condition
from time import monotonic

from app import config


class FeedCache:
    def __init__(self, *, ttl=30, max_entries=32):
        self.ttl = ttl
        self.max_entries = max_entries
        self._condition = Condition()
        self._entries = OrderedDict()
        self._loading = set()
        self._generation = 0

    def load(self, key, loader):
        """Share one load per key. Loaders and callers must not mutate snapshots."""
        with self._condition:
            while key in self._loading:
                self._condition.wait()
            entry = self._entries.get(key)
            if entry is not None and entry[0] > monotonic():
                self._entries.move_to_end(key)
                return entry[1]
            self._entries.pop(key, None)
            self._loading.add(key)
            generation = self._generation
        try:
            value = loader()
            with self._condition:
                # A write committed while loading must not repopulate old data.
                if generation == self._generation:
                    now = monotonic()
                    self._entries = OrderedDict(
                        (k, entry) for k, entry in self._entries.items() if entry[0] > now
                    )
                    self._entries[key] = (now + self.ttl, value)
                    while len(self._entries) > self.max_entries:
                        self._entries.popitem(last=False)
            return value
        finally:
            with self._condition:
                self._loading.remove(key)
                self._condition.notify_all()

    def invalidate(self):
        with self._condition:
            self._generation += 1
            self._entries.clear()


_cache = FeedCache()


def cached_candidates(key, loader):
    # SQLite has no hosted-transfer cost. Existing local/operator reads stay fresh.
    if not config.DATABASE_URL:
        return loader()
    return _cache.load((config.DATABASE_URL, key), loader)


def invalidate_feed():
    _cache.invalidate()
