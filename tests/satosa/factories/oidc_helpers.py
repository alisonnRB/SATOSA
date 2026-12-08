"""Minimal concrete OIDC factories: how tenants are named and stored is not part of src."""
from satosa.factories.backends.openid_connect_backend_factory import OpenIDConnectBackendFactory
from satosa.factories.frontends.openid_connect_frontend_factory import OpenIDConnectFrontendFactory

RP_REDIRECT_URI = "https://rp.example.com/cb"


def backend_record(tenant):
    issuer = "https://{}.example.com".format(tenant)
    return {
        "provider_metadata": {
            "issuer": issuer,
            "subject_types_supported": ["public"],
            "authorization_endpoint": issuer + "/authorization",
            "token_endpoint": issuer + "/token",
            "userinfo_endpoint": issuer + "/userinfo",
        },
        "client": {"client_metadata": {"client_id": "proxy-" + tenant, "client_secret": "secret"}},
    }


def frontend_record():
    # Every tenant registers the same client: only isolation can tell them apart.
    client = {
        "client_id": "rp",
        "client_secret": "secret",
        "redirect_uris": [RP_REDIRECT_URI],
        "response_types": ["code"],
    }
    return {"clients": {"rp": client}}


class PathTenant(object):
    def get_key_id(self, context):
        parts = context.path.split("/")
        return parts[1] if len(parts) >= 3 else None


class BackendFactory(PathTenant, OpenIDConnectBackendFactory):
    def _config_loader(self, key_id):
        return backend_record(key_id) if key_id in ("a", "b") else None


class FrontendFactory(PathTenant, OpenIDConnectFrontendFactory):
    def _config_loader(self, key_id):
        return frontend_record() if key_id in ("a", "b") else None
