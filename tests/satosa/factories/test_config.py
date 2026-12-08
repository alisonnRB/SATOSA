import sys

import pytest

from satosa.exception import SATOSAConfigurationError
from satosa.factories.config import cache_options
from satosa.factories.config import merge_config


class TestMergeConfig:
    def test_dictionaries_are_merged_and_other_values_replaced(self):
        shared = {"client": {"verify_ssl": True, "scope": ["openid"]}, "x": 1}
        tenant = {"client": {"scope": ["openid", "email"]}, "y": 2}

        merged = merge_config(shared, tenant)

        assert merged == {
            "client": {"verify_ssl": True, "scope": ["openid", "email"]},
            "x": 1,
            "y": 2,
        }

    def test_arguments_are_not_altered_by_changes_to_the_result(self):
        shared = {"a": {"list": [1]}}
        tenant = {"b": {"list": [2]}}

        merged = merge_config(shared, tenant)
        merged["a"]["list"].append(0)
        merged["b"]["list"].append(0)

        assert shared == {"a": {"list": [1]}}
        assert tenant == {"b": {"list": [2]}}


class TestCacheOptions:
    def test_defaults_to_the_memory_of_the_process(self):
        assert cache_options({}, "OIDC") == {
            "namespace": "satosa:factory:OIDC",
            "expiration_seconds": 300,
            "redis_client": None,
            "local_instance_cache_maxsize": 1024,
        }

    def test_redis(self, monkeypatch):
        redis = pytest.importorskip("redis")
        monkeypatch.setattr(redis.Redis, "from_url", lambda url: "client of " + url)
        config = {
            "redis_url": "redis://redis.example.com/1",
            "redis_namespace": "ns",
            "cache_expiration_seconds": 10,
            "local_instance_cache_maxsize": 2,
        }

        assert cache_options(config, "OIDC") == {
            "namespace": "ns",
            "expiration_seconds": 10,
            "redis_client": "client of redis://redis.example.com/1",
            "local_instance_cache_maxsize": 2,
        }

    def test_redis_without_the_package(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "redis", None)

        with pytest.raises(SATOSAConfigurationError):
            cache_options({"redis_url": "redis://redis.example.com/1"}, "OIDC")
