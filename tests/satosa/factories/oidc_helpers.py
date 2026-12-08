"""Tenants shared by the tests of the OIDC factories."""
from satosa.factories.stores import TenantStore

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


class Store(TenantStore):
    """The tenants a and b."""

    def get_frontend(self, key_id):
        return frontend_record() if key_id in ("a", "b") else None

    def get_backend(self, key_id):
        return backend_record(key_id) if key_id in ("a", "b") else None


TENANT_STORE = {"module": "tests.satosa.factories.oidc_helpers.Store"}
