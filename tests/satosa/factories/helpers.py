"""Tenants shared by the tests of the OIDC factories."""

from satosa.factories.stores import TenantStore

RP_REDIRECT_URI = "https://rp.example.com/cb"


class FakeRedis(object):
    """The part of redis.Redis used by the cache manager and by pyop."""

    def __init__(self):
        self.data = {}
        self.expirations = {}

    def from_url(self, *args, **kwargs):
        return self

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex=None):
        self.data[key] = value
        self.expirations[key] = ex

    def delete(self, key):
        self.data.pop(key, None)

    def keys(self, pattern):
        return [key for key in self.data if key.startswith(pattern.rstrip("*"))]


def backend_record(tenant):
    issuer = "https://{}.example.com".format(tenant)
    return {
        "provider_metadata": {
            "issuer": issuer,
            "subject_types_supported": ["public"],
            "authorization_endpoint": issuer + "/authorization",
            "token_endpoint": issuer + "/token",
            "userinfo_endpoint": issuer + "/userinfo",
            "jwks_uri": issuer + "/jwks",
        },
        "client": {
            "client_metadata": {
                "client_id": "proxy-" + tenant,
                "client_secret": "secret",
            }
        },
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


TENANT_STORE = {"module": "tests.satosa.factories.helpers.Store"}
