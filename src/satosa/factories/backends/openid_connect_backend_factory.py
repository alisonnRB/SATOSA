"""
OpenID Connect backend factory.
"""

import re

from satosa.backends.openid_connect import OpenIDConnectBackend
from satosa.exception import SATOSAConfigurationError
from satosa.exception import SATOSAError

from ..config import CACHE_KEYS
from ..config import TENANT_PATTERN
from ..config import cache_options
from ..config import merge_config
from ..factory_backend import BackendFactory
from ..factory_base import KEY_ID_DECORATION
from ..stores import create_tenant_store

TENANT_PLACEHOLDER = "<tenant>"
DEFAULT_CALLBACK_PATH = "<name>/<tenant>/callback"


class OpenIDConnectBackendFactory(BackendFactory):
    """
    Uses one OpenID Connect provider per tenant.

    The redirect URI to register at the provider of a tenant is
    ``<base_url>/<callback_path>``. The optional ``callback_path`` setting is
    ``<name>/<tenant>/callback`` by default; it has to start with the name of
    the plugin and may leave ``<tenant>`` out, to share one redirect URI.

    The tenant of an authentication request is the one chosen by the frontend,
    read from the context decoration KEY_ID_DECORATION. OpenIDConnectFrontendFactory
    sets it; with another frontend, a request micro service has to.

    The plugin configuration is the OpenIDConnectBackend configuration shared by
    all tenants, plus ``tenant_store`` and the optional cache settings. What
    TenantStore.get_backend returns for a tenant is merged over it and has to
    provide ``provider_metadata`` and ``client.client_metadata.client_id``.

    To use your own backend, set ``backend_class`` in a subclass. A backend that
    is configured or constructed in another way needs its own
    ``_instance_builder``.
    """

    #: Class of the instances: OpenIDConnectBackend or a subclass of it.
    backend_class = OpenIDConnectBackend

    def __init__(self, auth_callback_func, internal_attributes, config, base_url, name):
        """
        :type auth_callback_func:
        (satosa.context.Context, satosa.internal.InternalData)
        -> satosa.response.Response
        :type internal_attributes: dict[str, dict[str, str | list[str]]]
        :type config: dict[str, Any]
        :type base_url: str
        :type name: str

        :param auth_callback_func: called when a provider has authenticated the user
        :param internal_attributes: attribute mapping of the proxy
        :param config: the plugin configuration
        :param base_url: base url of the proxy
        :param name: name of the plugin
        """
        super().__init__(
            auth_callback_func,
            internal_attributes,
            base_url,
            name,
            **cache_options(config, name)
        )
        self.config = config
        self.tenant_store = create_tenant_store(config, name, "get_backend")
        factory_keys = CACHE_KEYS + ("callback_path", "tenant_store")
        self.shared_config = {
            key: value for key, value in config.items() if key not in factory_keys
        }
        self.callback_path = config.get("callback_path", DEFAULT_CALLBACK_PATH).replace(
            "<name>", name
        )
        # The proxy only looks for the endpoints of a backend below its name.
        if self.callback_path != name and not self.callback_path.startswith(name + "/"):
            raise SATOSAConfigurationError(
                "'callback_path' of {!r} must start with the name of the plugin, "
                "without the base URL".format(name)
            )
        self._callback_regex = "^{}$".format(
            re.escape(self.callback_path).replace(
                re.escape(TENANT_PLACEHOLDER), "({})".format(TENANT_PATTERN)
            )
        )

    def get_callback_path(self, key_id):
        """
        Path, relative to the base URL, of the redirect URI of a tenant.

        :type key_id: str
        :rtype: str
        """
        return self.callback_path.replace(TENANT_PLACEHOLDER, key_id)

    def get_key_id(self, context):
        """
        On a callback path with the tenant, the tenant is read from it. Otherwise
        it is the one chosen by the frontend; on a shared callback path there is
        none, and only the session state tells the tenant.

        :type context: satosa.context.Context
        :rtype: str | None
        """
        match = re.fullmatch(self._callback_regex, context.path or "")
        if match and match.groups():
            return match.group(1)
        return context.get_decoration(KEY_ID_DECORATION)

    def register_endpoints(self):
        """
        See super class method satosa.backends.base.BackendModule#register_endpoints
        :rtype: list[(str, (satosa.context.Context) -> satosa.response.Response)]
        """
        return [(self._callback_regex, self.response_endpoint)]

    def _config_loader(self, key_id):
        """
        See super class method
        satosa.factories.factory_base.FactoryModule#_config_loader
        :type key_id: str
        :rtype: dict | None
        """
        return self.tenant_store.get_backend(key_id)

    def _instance_builder(self, key_id, entity_record):
        """
        See super class method
        satosa.factories.factory_base.FactoryModule#_instance_builder
        :type key_id: str
        :type entity_record: dict
        :raise SATOSAConfigurationError: if the configuration of the tenant is invalid
        """
        if not re.fullmatch(TENANT_PATTERN, key_id):
            raise SATOSAConfigurationError(
                "Tenant {!r} cannot be used in a URL path".format(key_id)
            )

        config = merge_config(self.shared_config, entity_record)
        client = config.get("client") or {}
        client_metadata = client.get("client_metadata") or {}
        # Without a client_id every rebuild would register a new client.
        if "provider_metadata" not in config or "client_id" not in client_metadata:
            raise SATOSAConfigurationError(
                "Tenant {!r} needs provider_metadata and a client_id".format(key_id)
            )

        client_metadata["redirect_uris"] = [
            "{}/{}".format(self.base_url.rstrip("/"), self.get_callback_path(key_id))
        ]
        client_metadata.setdefault("token_endpoint_auth_method", "client_secret_basic")
        auth_req_params = client.setdefault("auth_req_params", {})
        auth_req_params.setdefault("response_type", "code")
        auth_req_params.setdefault("scope", "openid")

        try:
            return self.backend_class(
                self.auth_callback_func,
                self.internal_attributes,
                config,
                self.base_url,
                self.name,
            )
        except Exception as error:
            raise SATOSAError(
                "Failed to initialize the backend of tenant {!r}".format(key_id)
            ) from error
