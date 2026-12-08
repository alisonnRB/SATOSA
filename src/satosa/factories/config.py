"""
Configuration helpers of the concrete factories.
"""

import copy

from satosa.exception import SATOSAConfigurationError

from .cache_manager import DEFAULT_EXPIRATION_SECONDS
from .cache_manager import DEFAULT_LOCAL_INSTANCE_CACHE_MAXSIZE

# Tenant segment of the <module name>/<tenant>/<path> routes.
TENANT_PATTERN = r"[A-Za-z0-9_-]+"

CACHE_KEYS = (
    "redis_url",
    "redis_namespace",
    "cache_expiration_seconds",
    "local_instance_cache_maxsize",
)


def cache_options(config, name):
    """
    Constructor arguments of FactoryModule taken from a plugin configuration.

    :type config: dict
    :type name: str
    :rtype: dict

    :param config: the plugin configuration, with the optional CACHE_KEYS
    :param name: name of the plugin
    """
    redis_client = None
    if config.get("redis_url"):
        try:
            from redis import Redis
        except ImportError as error:
            raise SATOSAConfigurationError(
                "'redis_url' requires the redis package"
            ) from error
        redis_client = Redis.from_url(config["redis_url"])

    return {
        "namespace": config.get("redis_namespace", "satosa:factory:{}".format(name)),
        "expiration_seconds": config.get(
            "cache_expiration_seconds", DEFAULT_EXPIRATION_SECONDS
        ),
        "redis_client": redis_client,
        "local_instance_cache_maxsize": config.get(
            "local_instance_cache_maxsize", DEFAULT_LOCAL_INSTANCE_CACHE_MAXSIZE
        ),
    }


def merge_config(shared, tenant):
    """
    Recursively merge the configuration of a tenant over the shared one.
    Dictionaries are merged key by key, any other value is replaced.

    :type shared: dict
    :type tenant: dict
    :rtype: dict
    """
    merged = copy.deepcopy(shared)
    for key, value in tenant.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_config(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged
