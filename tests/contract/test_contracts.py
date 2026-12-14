"""Contract tests: prove that every adapter satisfies its interface.

These tests ensure the abstraction boundaries hold: if a provider stops
honoring its Protocol, these tests fail before dependent packages break.
"""

from __future__ import annotations

from backend.interfaces.cache import CacheBackend
from backend.interfaces.memory import MemoryBackend
from backend.providers.caches.memory_cache import InMemoryCache


class TestCacheContract:
    """InMemoryCache must satisfy CacheBackend behaviour."""

    def test_conforms(self, cache_backend: CacheBackend):
        assert isinstance(cache_backend, CacheBackend)
        key = "contract:k"
        cache_backend.set(key, {"v": 1})
        assert cache_backend.get(key) == {"v": 1}
        assert cache_backend.exists(key)
        cache_backend.delete(key)
        assert not cache_backend.exists(key)
        cache_backend.close()

    def test_swap_to_other_backend(self):
        # A different backend implementation must work identically.
        other = InMemoryCache()
        other.set("k", 7)
        assert other.get("k") == 7


class TestMemoryContract:
    """InMemoryMemoryBackend must satisfy MemoryBackend behaviour."""

    def test_conforms(self, memory_backend: MemoryBackend):
        assert isinstance(memory_backend, MemoryBackend)
        memory_backend.put("t", "fact", {"a": 1})
        assert memory_backend.get("t", "fact") == {"a": 1}
        memory_backend.add_history("t", "user", "hello")
        assert memory_backend.history("t")[-1]["content"] == "hello"
        memory_backend.clear("t")
        assert memory_backend.get("t", "fact") is None
