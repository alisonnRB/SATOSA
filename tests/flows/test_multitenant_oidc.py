"""Routing of the OIDC frontend and backend factories through the proxy."""
import json
from urllib.parse import parse_qsl
from urllib.parse import urlencode
from urllib.parse import urlparse

from werkzeug.test import Client
from werkzeug.wrappers import Response

from satosa.proxy_server import make_app
from satosa.satosa_config import SATOSAConfig
from tests.satosa.factories.oidc_helpers import RP_REDIRECT_URI
from tests.satosa.factories.oidc_helpers import TENANT_STORE

BASE_URL = "https://proxy.example.com"


def make_client(signing_key_path):
    config = {
        "BASE": BASE_URL,
        "STATE_ENCRYPTION_KEY": "state-key",
        "COOKIE_STATE_NAME": "SATOSA_STATE",
        "INTERNAL_ATTRIBUTES": {"attributes": {"mail": {"openid": ["email"]}}},
        "FRONTEND_MODULES": [{
            "module": "satosa.factories.frontends.openid_connect_frontend_factory.OpenIDConnectFrontendFactory",
            "name": "oidc",
            "config": {
                "tenant_store": TENANT_STORE,
                "signing_key_path": signing_key_path,
                "db_uri": "stateless://user:encryption-key@localhost",
                "sub_hash_salt": "salt",
                "provider": {"response_types_supported": ["code"]},
            },
        }],
        "BACKEND_MODULES": [{
            "module": "satosa.factories.backends.openid_connect_backend_factory.OpenIDConnectBackendFactory",
            "name": "op",
            "config": {"tenant_store": TENANT_STORE},
        }],
        "LOGGING": {"version": 1},
    }
    return Client(make_app(SATOSAConfig(config)), Response)


def authorization_url(tenant):
    params = {
        "client_id": "rp",
        "redirect_uri": RP_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid",
        "state": "state",
        "nonce": "nonce",
    }
    return "/oidc/{}/authorization?{}".format(tenant, urlencode(params))


def test_discovery_per_tenant(signing_key_path):
    client = make_client(signing_key_path)

    for tenant in ("a", "b"):
        response = client.get("/oidc/{}/.well-known/openid-configuration".format(tenant))
        assert json.loads(response.data)["issuer"] == "{}/oidc/{}".format(BASE_URL, tenant)

    assert client.get("/oidc/nope/.well-known/openid-configuration").status_code == 404
    assert client.get(authorization_url("nope")).status_code == 404


def test_authentication_goes_to_the_provider_of_the_tenant(signing_key_path):
    client = make_client(signing_key_path)

    response = client.get(authorization_url("b"))

    location = urlparse(response.headers["Location"])
    assert location.netloc == "b.example.com"
    assert dict(parse_qsl(location.query))["redirect_uri"] == BASE_URL + "/op/b/callback"


def test_callback_on_the_path_of_another_tenant(signing_key_path):
    client = make_client(signing_key_path)
    started = client.get(authorization_url("a"))
    cookie = started.headers["Set-Cookie"].split(";")[0]

    response = client.get("/op/b/callback?code=x&state=y", headers={"Cookie": cookie})

    assert response.status_code == 400
