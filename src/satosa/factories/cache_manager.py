"""
Cache of tenant configurations and of the instances built from them.

Configurations are plain data, cached in Redis (shared by all processes) or in
memory. Instances cannot be shared between processes and are always kept in
memory. Every cached configuration has a version: an instance built from another
version is discarded.
"""

import json
import threading
import time
import weakref
from collections import OrderedDict
from uuid import uuid4

DEFAULT_EXPIRATION_SECONDS = 300
DEFAULT_LOCAL_INSTANCE_CACHE_MAXSIZE = 1024


class _MemoryStorage(object):
    """Per process storage with expiry and least recently used eviction."""

    def __init__(self, expiration_seconds, maxsize, clock):
        self._expiration_seconds = expiration_seconds
        self._maxsize = maxsize
        self._clock = clock
        self._entries = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            if key not in self._entries:
                return None
            expires_at, value = self._entries[key]
            if self._clock() >= expires_at:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return value

    def set(self, key, value):
        with self._lock:
            self._entries[key] = (self._clock() + self._expiration_seconds, value)
            self._entries.move_to_end(key)
            while len(self._entries) > self._maxsize:
                self._entries.popitem(last=False)

    def delete(self, key):
        with self._lock:
            self._entries.pop(key, None)


class _RedisStorage(object):
    """Storage shared by all processes, under the keys ``<namespace>:<key>``."""

    def __init__(self, redis_client, namespace, expiration_seconds):
        self._redis_client = redis_client
        self._namespace = namespace
        self._expiration_seconds = expiration_seconds

    def _key(self, key):
        return "{}:{}".format(self._namespace, key)

    def get(self, key):
        value = self._redis_client.get(self._key(key))
        return None if value is None else json.loads(value)

    def set(self, key, value):
        self._redis_client.set(
            self._key(key), json.dumps(value), ex=self._expiration_seconds
        )

    def delete(self, key):
        self._redis_client.delete(self._key(key))


class _EntityLock(object):
    """A lock that can be weakly referenced, also under gevent."""

    def __init__(self):
        self._lock = threading.Lock()

    def __enter__(self):
        self._lock.acquire()
        return self

    def __exit__(self, *exc_info):
        self._lock.release()


class MultitenantCacheManager(object):
    """
    Keeps the configuration and the instance of each tenant.

    It only manages the cache: it does not know where configurations come from
    nor how instances are built.
    """

    def __init__(
        self,
        namespace,
        expiration_seconds=DEFAULT_EXPIRATION_SECONDS,
        redis_client=None,
        local_instance_cache_maxsize=DEFAULT_LOCAL_INSTANCE_CACHE_MAXSIZE,
        clock=time.monotonic,
    ):
        """
        :type namespace: str
        :type expiration_seconds: int
        :type redis_client: redis.Redis | None
        :type local_instance_cache_maxsize: int
        :type clock: () -> float

        :param namespace: prefix of the Redis keys, unique per plugin
        :param expiration_seconds: lifetime of a cached configuration
        :param redis_client: caches configurations in Redis; in memory if None
        :param local_instance_cache_maxsize: tenants kept in memory by a process
        :param clock: time source of the in memory cache
        """
        expiration_seconds = int(expiration_seconds)
        maxsize = int(local_instance_cache_maxsize)
        if expiration_seconds < 1 or maxsize < 1:
            raise ValueError("Cache expiration and size must be positive")

        if redis_client is None:
            self._configs = _MemoryStorage(expiration_seconds, maxsize, clock)
        else:
            self._configs = _RedisStorage(redis_client, namespace, expiration_seconds)

        self._maxsize = maxsize
        self._instances = OrderedDict()
        self._instances_lock = threading.Lock()
        # Weak values: the lock of a tenant disappears once nobody holds it.
        self._entity_locks = weakref.WeakValueDictionary()
        self._entity_locks_guard = threading.Lock()

    def get_config(self, key_id):
        """
        :type key_id: str
        :rtype: dict | None
        :return: ``{"version": ..., "config": ...}``, or None if not cached
        """
        entry = self._configs.get(key_id)
        if (
            not isinstance(entry, dict)
            or "version" not in entry
            or "config" not in entry
        ):
            # A configuration that is gone must not keep serving its instance.
            self._discard_instance(key_id)
            return None
        return entry

    def set_config(self, key_id, config):
        """
        Cache a configuration under a new version.

        :type key_id: str
        :type config: dict

        :param config: JSON serializable configuration of the tenant
        :return: the stored entry, with the same shape as get_config
        :rtype: dict
        """
        # Same data types whether the configuration is read back from Redis or not.
        entry = {"version": str(uuid4()), "config": json.loads(json.dumps(config))}
        self._configs.set(key_id, entry)
        self._discard_instance(key_id)
        return entry

    def invalidate(self, key_id):
        """
        Forget a tenant, so that it is loaded again on the next request. Without
        Redis this only affects the current process.

        :type key_id: str
        """
        self._configs.delete(key_id)
        self._discard_instance(key_id)

    def get_instance(self, key_id, version):
        """
        :type key_id: str
        :type version: str
        :return: the instance built from that version of the configuration, or None
        """
        with self._instances_lock:
            entry = self._instances.get(key_id)
            if entry is None:
                return None
            if entry[0] != version:
                del self._instances[key_id]
                return None
            self._instances.move_to_end(key_id)
            return entry[1]

    def set_instance(self, key_id, instance, version):
        """
        :type key_id: str
        :type version: str

        :param version: version of the configuration the instance was built from
        """
        with self._instances_lock:
            self._instances[key_id] = (version, instance)
            self._instances.move_to_end(key_id)
            while len(self._instances) > self._maxsize:
                self._instances.popitem(last=False)

    def get_or_create_entity_lock(self, key_id):
        """
        :type key_id: str
        :return: the lock of the tenant in this process, usable as context manager
        """
        with self._entity_locks_guard:
            lock = self._entity_locks.get(key_id)
            if lock is None:
                lock = _EntityLock()
                self._entity_locks[key_id] = lock
            return lock

    def _discard_instance(self, key_id):
        with self._instances_lock:
            self._instances.pop(key_id, None)
