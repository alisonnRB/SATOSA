"""
Interface of the sources of tenant configuration.
"""

from pydoc import locate

from satosa.exception import SATOSAConfigurationError


class TenantStore(object):
    """
    Where the factories get the configuration of their tenants from.

    A frontend factory calls get_frontend and a backend factory get_backend; only
    the methods of the factories in use have to be implemented. Both return a
    JSON serializable dict that is merged over the configuration of the plugin,
    or None if there is no such tenant.

    Results are cached by the factories. The methods may be called concurrently,
    and ``key_id`` comes from the request, so it must be treated as untrusted.
    """

    def __init__(self, config):
        """
        :type config: dict

        :param config: the ``tenant_store.config`` section of the plugin configuration
        """
        self.config = config

    def get_frontend(self, key_id):
        """
        :type key_id: str
        :rtype: dict | None
        :return: frontend settings of the tenant, such as ``clients``
        """
        raise NotImplementedError()

    def get_backend(self, key_id):
        """
        :type key_id: str
        :rtype: dict | None
        :return: backend settings of the tenant, such as ``provider_metadata``
        and ``client``
        """
        raise NotImplementedError()


def create_tenant_store(config, name, method):
    """
    Create the store named by the ``tenant_store`` section of a plugin
    configuration.

    :type config: dict
    :type name: str
    :type method: str
    :rtype: TenantStore

    :param config: the plugin configuration
    :param name: name of the plugin
    :param method: the TenantStore method the plugin needs
    """
    store_config = config.get("tenant_store") or {}
    module = store_config.get("module")
    store_class = locate(module) if module else None

    if not (isinstance(store_class, type) and issubclass(store_class, TenantStore)):
        raise SATOSAConfigurationError(
            "'tenant_store.module' of {!r} must name a TenantStore subclass".format(
                name
            )
        )
    if getattr(store_class, method) is getattr(TenantStore, method):
        raise SATOSAConfigurationError(
            "{} does not implement {}".format(module, method)
        )

    return store_class(store_config.get("config") or {})
