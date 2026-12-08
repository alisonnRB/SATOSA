"""
OIDC -> OIDC authentications through the proxy with the frontend and backend
factories. The providers of the tenants are simulated.
"""

import base64
import json
import time
from urllib.parse import parse_qsl
from urllib.parse import urlencode
from urllib.parse import urlparse

import pytest
import responses
from Cryptodome.PublicKey import RSA
from jwkest.jwk import RSAKey
from oic.oic.message import IdToken
from werkzeug.test import Client
from werkzeug.wrappers import Response

from satosa.factories.factory_base import KEY_ID_DECORATION
from satosa.micro_services.base import RequestMicroService
from satosa.proxy_server import make_app
from satosa.satosa_config import SATOSAConfig
from tests.satosa.factories.helpers import RP_REDIRECT_URI
from tests.satosa.factories.helpers import TENANT_STORE
from tests.satosa.factories.helpers import frontend_record

BASE_URL = "https://proxy.example.com"
FRONTEND_MODULE = (
    "satosa.factories.frontends.openid_connect_frontend_factory"
    ".OpenIDConnectFrontendFactory"
)
BACKEND_MODULE = (
    "satosa.factories.backends.openid_connect_backend_factory"
    ".OpenIDConnectBackendFactory"
)


class ChooseTenant(RequestMicroService):
    """How a deployment without a frontend factory chooses the tenant."""

    def __init__(self, config, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = config["tenant"]

    def process(self, context, data):
        context.decorate(KEY_ID_DECORATION, self.tenant)
        return super().process(context, data)


def make_client(signing_key_path, frontend=None, micro_services=(), **backend):
    config = {
        "BASE": BASE_URL,
        "STATE_ENCRYPTION_KEY": "state-key",
        "COOKIE_STATE_NAME": "SATOSA_STATE",
        "INTERNAL_ATTRIBUTES": {"attributes": {"mail": {"openid": ["email"]}}},
        "FRONTEND_MODULES": [
            frontend
            or {
                "module": FRONTEND_MODULE,
                "name": "oidc",
                "config": {
                    "tenant_store": TENANT_STORE,
                    "signing_key_path": signing_key_path,
                    "db_uri": "stateless://user:encryption-key@localhost",
                    "sub_hash_salt": "salt",
                    "provider": {
                        "response_types_supported": ["code"],
                        "scopes_supported": ["openid", "email"],
                    },
                },
            }
        ],
        "BACKEND_MODULES": [
            {
                "module": BACKEND_MODULE,
                "name": "op",
                "config": dict(tenant_store=TENANT_STORE, **backend),
            }
        ],
        "MICRO_SERVICES": list(micro_services),
        "LOGGING": {"version": 1},
    }
    return Client(make_app(SATOSAConfig(config)), Response)


def authorization_url(tenant):
    params = {
        "client_id": "rp",
        "redirect_uri": RP_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email",
        "state": "state",
        "nonce": "nonce",
    }
    return "/oidc/{}/authorization?{}".format(tenant, urlencode(params))


def test_discovery_per_tenant(signing_key_path):
    client = make_client(signing_key_path)

    for tenant in ("a", "b"):
        response = client.get(
            "/oidc/{}/.well-known/openid-configuration".format(tenant)
        )
        assert json.loads(response.data)["issuer"] == "{}/oidc/{}".format(
            BASE_URL, tenant
        )

    assert client.get("/oidc/nope/.well-known/openid-configuration").status_code == 404
    assert client.get(authorization_url("nope")).status_code == 404


def test_authentication_goes_to_the_provider_of_the_tenant(signing_key_path):
    client = make_client(signing_key_path)

    response = client.get(authorization_url("b"))

    location = urlparse(response.headers["Location"])
    assert location.netloc == "b.example.com"
    assert (
        dict(parse_qsl(location.query))["redirect_uri"] == BASE_URL + "/op/b/callback"
    )


def test_callback_on_the_path_of_another_tenant(signing_key_path):
    client = make_client(signing_key_path)
    started = client.get(authorization_url("a"))
    cookie = started.headers["Set-Cookie"].split(";")[0]

    response = client.get("/op/b/callback?code=x&state=y", headers={"Cookie": cookie})

    assert response.status_code == 400


@pytest.fixture(scope="module")
def provider_key():
    return RSAKey(key=RSA.generate(2048), alg="RS256")


def start(client, tenant, url=None):
    """Send an authentication request and return what the proxy asked the provider."""
    response = client.get(url or authorization_url(tenant))
    upstream = dict(parse_qsl(urlparse(response.headers["Location"]).query))
    cookie = response.headers["Set-Cookie"].split(";")[0]
    return upstream, {"Cookie": cookie}


def simulate_provider(tenant, key, nonce):
    issuer = "https://{}.example.com".format(tenant)
    id_token = IdToken(
        iss=issuer,
        sub="user-of-" + tenant,
        aud="proxy-" + tenant,
        nonce=nonce,
        iat=int(time.time()),
        exp=int(time.time()) + 600,
    ).to_jwt([key], key.alg)
    for method, path, body in [
        (responses.GET, "/jwks", {"keys": [key.serialize()]}),
        (
            responses.POST,
            "/token",
            {"access_token": "token", "token_type": "Bearer", "id_token": id_token},
        ),
        (
            responses.GET,
            "/userinfo",
            {"sub": "user-of-" + tenant, "email": "user@{}.test".format(tenant)},
        ),
    ]:
        responses.add(
            method,
            issuer + path,
            body=json.dumps(body),
            content_type="application/json",
        )


def finish(client, tenant, upstream, headers):
    """Answer as the provider and return the parameters sent to the relying party."""
    query = urlencode({"code": "upstream-code", "state": upstream["state"]})
    response = client.get("/op/{}/callback?{}".format(tenant, query), headers=headers)
    location = response.headers["Location"]
    assert location.startswith(RP_REDIRECT_URI)
    return dict(parse_qsl(urlparse(location).query))


def exchange(client, tenant, code):
    credentials = base64.b64encode(b"rp:secret").decode()
    return client.post(
        "/oidc/{}/token".format(tenant),
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": RP_REDIRECT_URI,
        },
        headers={"Authorization": "Basic " + credentials},
    )


@pytest.mark.parametrize("tenant, other", [("a", "b"), ("b", "a")])
@responses.activate
def test_whole_authentication(signing_key_path, provider_key, tenant, other):
    client = make_client(signing_key_path)
    upstream, headers = start(client, tenant)
    simulate_provider(tenant, provider_key, upstream["nonce"])

    answer = finish(client, tenant, upstream, headers)

    assert answer["state"] == "state"
    assert exchange(client, other, answer["code"]).status_code == 400
    tokens = json.loads(exchange(client, tenant, answer["code"]).data)
    userinfo = client.get(
        "/oidc/{}/userinfo".format(tenant),
        headers={"Authorization": "Bearer " + tokens["access_token"]},
    )
    assert json.loads(userinfo.data)["email"] == "user@{}.test".format(tenant)
    # The code was exchanged with the credentials and the URI of the tenant.
    (upstream_exchange,) = [
        call.request for call in responses.calls if call.request.method == "POST"
    ]
    assert upstream_exchange.url == "https://{}.example.com/token".format(tenant)
    assert "%2Fop%2F{}%2Fcallback".format(tenant) in upstream_exchange.body


def test_error_of_the_provider_reaches_the_relying_party(signing_key_path):
    client = make_client(signing_key_path)
    upstream, headers = start(client, "a")
    query = urlencode({"error": "access_denied", "state": upstream["state"]})

    response = client.get("/op/a/callback?" + query, headers=headers)

    location = response.headers["Location"]
    assert location.startswith(RP_REDIRECT_URI)
    assert dict(parse_qsl(urlparse(location).query))["error"] == "access_denied"


def test_backend_factory_behind_a_frontend_that_is_not_a_factory(
    signing_key_path, tmp_path
):
    client_db = tmp_path / "clients.json"
    client_db.write_text(json.dumps(frontend_record()["clients"]))
    frontend = {
        "module": "satosa.frontends.openid_connect.OpenIDConnectFrontend",
        "name": "oidc",
        "config": {
            "signing_key_path": signing_key_path,
            "client_db_path": str(client_db),
            "provider": {"response_types_supported": ["code"]},
        },
    }
    choose_tenant = {
        "module": __name__ + ".ChooseTenant",
        "name": "choose_tenant",
        "config": {"tenant": "b"},
    }
    client = make_client(signing_key_path, frontend, [choose_tenant])
    # Route of a regular frontend: <backend name>/<frontend name>/<endpoint>.
    url = authorization_url("x").replace("/oidc/x/", "/op/oidc/")
    upstream, headers = start(client, "b", url)

    assert upstream["client_id"] == "proxy-b"
    assert upstream["redirect_uri"] == BASE_URL + "/op/b/callback"


@responses.activate
def test_redirect_uri_shared_by_the_tenants(signing_key_path, provider_key):
    client = make_client(signing_key_path, callback_path="<name>/callback")
    upstream, headers = start(client, "b")
    assert upstream["redirect_uri"] == BASE_URL + "/op/callback"
    simulate_provider("b", provider_key, upstream["nonce"])
    query = urlencode({"code": "upstream-code", "state": upstream["state"]})

    # Without the session cookie there is no way to know the tenant. The test
    # client keeps cookies by itself, so another one is needed.
    stranger = Client(client.application, Response, use_cookies=False)
    refused = stranger.get("/op/callback?" + query)
    assert not refused.headers.get("Location", "").startswith(RP_REDIRECT_URI)
    assert len(responses.calls) == 0

    response = client.get("/op/callback?" + query, headers=headers)

    answer = dict(parse_qsl(urlparse(response.headers["Location"]).query))
    assert exchange(client, "b", answer["code"]).status_code == 200
