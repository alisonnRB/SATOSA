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


class OpenIDConnectBackendFactory(BackendFactory):
    """
    Uses one OpenID Connect provider per tenant.

    The redirect URI to register at the provider of a tenant is
    ``<base_url>/<name>/<tenant>/callback``.

    The plugin configuration is the OpenIDConnectBackend configuration shared by
    all tenants, plus the optional cache settings. The record of a tenant is
    merged over it and has to provide ``provider_metadata`` and
    ``client.client_metadata.client_id``.

    Still abstract: subclasses implement get_key_id and _config_loader.
    """

    def __init__(self, auth_callback_func, internal_attributes, config, base_url, name):
        super().__init__(auth_callback_func, internal_attributes, base_url, name, **cache_options(config, name))
        self.config = config
        self.shared_config = {key: value for key, value in config.items() if key not in CACHE_KEYS}

    def register_endpoints(self):
        regex = "^{}/{}/callback$".format(re.escape(self.name), TENANT_PATTERN)
        return [(regex, self.response_endpoint)]

    def _instance_builder(self, key_id, entity_record):
        if not re.fullmatch(TENANT_PATTERN, key_id):
            raise SATOSAConfigurationError("Tenant {!r} cannot be used in a URL path".format(key_id))

        config = merge_config(self.shared_config, entity_record)
        client = config.get("client") or {}
        client_metadata = client.get("client_metadata") or {}
        # Without a client_id every rebuild would register a new client.
        if "provider_metadata" not in config or "client_id" not in client_metadata:
            raise SATOSAConfigurationError(
                "Tenant {!r} needs provider_metadata and a client_id".format(key_id)
            )

        client_metadata["redirect_uris"] = [
            "{}/{}/{}/callback".format(self.base_url.rstrip("/"), self.name, key_id)
        ]
        client_metadata.setdefault("token_endpoint_auth_method", "client_secret_basic")
        auth_req_params = client.setdefault("auth_req_params", {})
        auth_req_params.setdefault("response_type", "code")
        auth_req_params.setdefault("scope", "openid")

        try:
            return OpenIDConnectBackend(
                self.auth_callback_func, self.internal_attributes, config, self.base_url, self.name
            )
        except Exception as error:
            raise SATOSAError("Failed to initialize the backend of tenant {!r}".format(key_id)) from error
