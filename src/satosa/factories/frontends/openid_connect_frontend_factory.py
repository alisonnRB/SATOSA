"""
OpenID Connect frontend factory.
"""
import hashlib
import hmac
import re
from urllib.parse import urlsplit
from urllib.parse import urlunsplit

from oic.oic.provider import AuthorizationEndpoint
from oic.oic.provider import TokenEndpoint
from oic.oic.provider import UserinfoEndpoint
from pyop.storage import StorageBase

from satosa.exception import SATOSAConfigurationError
from satosa.frontends.openid_connect import OpenIDConnectFrontend

from ..config import CACHE_KEYS
from ..config import TENANT_PATTERN
from ..config import cache_options
from ..config import merge_config
from ..factory_frontend import FrontendFactory
from ..stores import create_tenant_store


class OpenIDConnectFrontendFactory(FrontendFactory):
    """
    Serves one OpenID Provider per tenant, with the issuer
    ``<base_url>/<name>/<tenant>``.

    The plugin configuration is the OpenIDConnectFrontend configuration shared by
    all tenants, plus ``tenant_store``, the optional cache settings and
    ``backend``, the name of the backend to use when more than one is configured.
    What TenantStore.get_frontend returns for a tenant is merged over the shared
    configuration and may declare its ``clients``.

    ``db_uri`` and ``sub_hash_salt`` are mandatory, because instances are
    rebuilt on demand. Codes and tokens of a tenant are not accepted by another.

    The tenant is read from the path, ``<name>/<tenant>/<endpoint>``. To name
    tenants in another way, override both get_key_id and register_endpoints.
    """

    def __init__(self, auth_req_callback_func, internal_attributes, config, base_url, name):
        super().__init__(auth_req_callback_func, internal_attributes, base_url, name, **cache_options(config, name))
        self.config = config
        self.backend_name = config.get("backend")
        self.tenant_store = create_tenant_store(config, name, "get_frontend")
        self.shared_config = {
            key: value for key, value in config.items() if key not in CACHE_KEYS + ("backend", "tenant_store")
        }

    def get_key_id(self, context):
        match = re.match("{}/({})/".format(re.escape(self.name), TENANT_PATTERN), context.path or "")
        return match.group(1) if match else None

    def register_endpoints(self, backend_names):
        if self.backend_name is None:
            if len(backend_names) != 1:
                raise SATOSAConfigurationError(
                    "Set 'backend' in the configuration of {!r}: there is more than one".format(self.name)
                )
            self.backend_name = backend_names[0]
        elif self.backend_name not in backend_names:
            raise SATOSAConfigurationError("Unknown backend {!r}".format(self.backend_name))

        prefix = "^{}/{}/".format(re.escape(self.name), TENANT_PATTERN)
        endpoints = [
            (r"\.well-known/openid-configuration", self.provider_config),
            ("jwks", self.jwks),
            (AuthorizationEndpoint.url, self.handle_authn_request),
            (TokenEndpoint.url, self.token_endpoint),
            (UserinfoEndpoint.url, self.userinfo_endpoint),
        ]
        return [(prefix + path + "$", handler) for path, handler in endpoints]

    def handle_authn_request(self, context):
        # The path starts with the frontend name, so the proxy cannot infer it.
        context.target_backend = self.backend_name
        return super().handle_authn_request(context)

    def provider_config(self, context):
        _, frontend = self._resolve_instance(context)
        return frontend.provider_config(context)

    def jwks(self, context):
        _, frontend = self._resolve_instance(context)
        return frontend.jwks(context)

    def token_endpoint(self, context):
        _, frontend = self._resolve_instance(context)
        return frontend.token_endpoint(context)

    def userinfo_endpoint(self, context):
        _, frontend = self._resolve_instance(context)
        return frontend.userinfo_endpoint(context)

    def _config_loader(self, key_id):
        return self.tenant_store.get_frontend(key_id)

    def _instance_builder(self, key_id, entity_record):
        if not re.fullmatch(TENANT_PATTERN, key_id):
            raise SATOSAConfigurationError("Tenant {!r} cannot be used in a URL path".format(key_id))

        config = merge_config(self.shared_config, entity_record)
        clients = config.pop("clients", None)

        missing = [key for key in ("db_uri", "sub_hash_salt") if not config.get(key)]
        if missing:
            raise SATOSAConfigurationError("Missing {} for tenant {!r}".format(", ".join(missing), key_id))
        if (config.get("provider") or {}).get("client_registration_supported"):
            raise SATOSAConfigurationError("Dynamic client registration is not supported per tenant")

        # A shared database is partitioned, stateless tokens get a key per tenant.
        namespace = "{}:{}:".format(self.name, key_id)
        config["db_collection_prefix"] = namespace
        if StorageBase.type(config["db_uri"]) == "stateless":
            config["db_uri"] = _derive_stateless_uri(config["db_uri"], namespace)

        frontend = OpenIDConnectFrontend(
            self.auth_req_callback_func, self.internal_attributes, config, self.base_url, self.name
        )

        issuer = "{}/{}/{}".format(self.base_url.rstrip("/"), self.name, key_id)
        metadata = frontend.provider.configuration_information
        metadata["issuer"] = issuer
        metadata["authorization_endpoint"] = "{}/{}".format(issuer, AuthorizationEndpoint.url)
        metadata["jwks_uri"] = "{}/jwks".format(issuer)
        if "token_endpoint" in metadata:
            metadata["token_endpoint"] = "{}/{}".format(issuer, TokenEndpoint.url)
            metadata["userinfo_endpoint"] = "{}/{}".format(issuer, UserinfoEndpoint.url)
        if clients is not None:
            frontend.provider.clients = clients

        return frontend


def _derive_stateless_uri(db_uri, namespace):
    """
    Replace the encryption key of a ``stateless://`` URI by one derived for the
    namespace, so that a token of one tenant cannot be decrypted by another.
    """
    url = urlsplit(db_uri)
    if not url.password:
        raise SATOSAConfigurationError("A stateless db_uri needs the form stateless://user:key@host")

    key = hmac.new(url.password.encode(), namespace.encode(), hashlib.sha256).hexdigest()
    netloc = "{}:{}@{}".format(url.username or "", key, url.hostname or "")
    return urlunsplit((url.scheme, netloc, url.path, url.query, ""))
