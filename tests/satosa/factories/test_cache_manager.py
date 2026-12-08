import json

import pytest

from satosa.factories.cache_manager import MultitenantCacheManager


class Clock(object):
    now = 0

    def __call__(self):
        return self.now


class FakeRedis(object):
    def __init__(self):
        self.data = {}
        self.expirations = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex=None):
        self.data[key] = value
        self.expirations[key] = ex

    def delete(self, key):
        self.data.pop(key, None)


@pytest.fixture(params=["memory", "redis"])
def cache(request):
    redis_client = FakeRedis() if request.param == "redis" else None
    return MultitenantCacheManager("ns", redis_client=redis_client)


class TestConfig:
    def test_set_and_get(self, cache):
        entry = cache.set_config("a", {"x": (1, 2)})

        assert entry["config"] == {"x": [1, 2]}
        assert cache.get_config("a") == entry
        assert cache.get_config("b") is None

    def test_every_write_has_a_new_version(self, cache):
        first = cache.set_config("a", {})
        second = cache.set_config("a", {})

        assert first["version"] != second["version"]

    def test_invalidate(self, cache):
        entry = cache.set_config("a", {})
        cache.set_instance("a", object(), entry["version"])

        cache.invalidate("a")

        assert cache.get_config("a") is None
        assert cache.get_instance("a", entry["version"]) is None


class TestMemoryStorage:
    def test_expiration(self):
        clock = Clock()
        cache = MultitenantCacheManager("ns", expiration_seconds=10, clock=clock)
        cache.set_config("a", {})

        clock.now = 9
        assert cache.get_config("a") is not None
        clock.now = 10
        assert cache.get_config("a") is None

    def test_size_is_bounded(self):
        cache = MultitenantCacheManager("ns", local_instance_cache_maxsize=2)
        for key in ("a", "b"):
            cache.set_config(key, {})
        cache.get_config("a")

        cache.set_config("c", {})

        assert cache.get_config("b") is None
        assert cache.get_config("a") is not None


class TestRedisStorage:
    def test_keys_are_namespaced_and_expire(self):
        redis_client = FakeRedis()
        cache = MultitenantCacheManager("ns", expiration_seconds=10, redis_client=redis_client)

        cache.set_config("a", {"x": 1})

        assert json.loads(redis_client.data["ns:a"])["config"] == {"x": 1}
        assert redis_client.expirations["ns:a"] == 10

    def test_deleted_key_discards_the_instance(self):
        redis_client = FakeRedis()
        cache = MultitenantCacheManager("ns", redis_client=redis_client)
        entry = cache.set_config("a", {})
        cache.set_instance("a", object(), entry["version"])

        redis_client.delete("ns:a")

        assert cache.get_config("a") is None
        assert cache.get_instance("a", entry["version"]) is None

    def test_entry_in_another_format_is_a_miss(self):
        redis_client = FakeRedis()
        redis_client.set("ns:a", json.dumps({"x": 1}))

        assert MultitenantCacheManager("ns", redis_client=redis_client).get_config("a") is None


class TestInstances:
    def test_instance_of_another_version_is_discarded(self):
        cache = MultitenantCacheManager("ns")
        instance = object()
        cache.set_instance("a", instance, "v1")

        assert cache.get_instance("a", "v1") is instance
        assert cache.get_instance("a", "v2") is None
        assert cache.get_instance("a", "v1") is None

    def test_least_recently_used_is_evicted(self):
        cache = MultitenantCacheManager("ns", local_instance_cache_maxsize=2)
        cache.set_instance("a", 1, "v")
        cache.set_instance("b", 2, "v")
        cache.get_instance("a", "v")

        cache.set_instance("c", 3, "v")

        assert cache.get_instance("b", "v") is None
        assert cache.get_instance("a", "v") == 1

    def test_one_lock_per_tenant(self):
        cache = MultitenantCacheManager("ns")
        lock = cache.get_or_create_entity_lock("a")

        assert cache.get_or_create_entity_lock("a") is lock
        assert cache.get_or_create_entity_lock("b") is not lock


@pytest.mark.parametrize("kwargs", [{"expiration_seconds": 0}, {"local_instance_cache_maxsize": 0}])
def test_invalid_settings(kwargs):
    with pytest.raises(ValueError):
        MultitenantCacheManager("ns", **kwargs)
