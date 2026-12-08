import base64
import json
from urllib.parse import parse_qsl
from urllib.parse import urlparse

import pytest

from satosa.context import Context
from satosa.exception import SATOSAConfigurationError
from satosa.exception import SATOSANoBoundEndpointError
from satosa.factories.factory_base import KEY_ID_DECORATION
from satosa.factories.frontends.openid_connect_frontend_factory import OpenIDConnectFrontendFactory
from satosa.internal import AuthenticationInformation
from satosa.internal import InternalData
from satosa.state import State

from .oidc_helpers import RP_REDIRECT_URI
from .oidc_helpers import TENANT_STORE

BASE_URL = "https://proxy.example.com"
INTERNAL_ATTRIBUTES = {"attributes": {"mail": {"openid": ["email"]}}}


class FakeRedis(object):
    def __init__(self):
        self.data = {}

    def from_url(self, *args, **kwargs):
        return self

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex=None):
        self.data[key] = value

    def delete(self, key):
        self.data.pop(key, None)

    def keys(self, pattern):
        return [key for key in self.data if key.startswith(pattern.rstrip("*"))]


@pytest.fixture(params=["redis://localhost/0", "stateless://user:encryption-key@localhost"])
def config(request, signing_key_path, monkeypatch):
    monkeypatch.setattr("pyop.storage.Redis", FakeRedis())
    return {
        "tenant_store": TENANT_STORE,
        "signing_key_path": signing_key_path,
        "db_uri": request.param,
        "sub_hash_salt": "salt",
        "provider": {"response_types_supported": ["code"], "scopes_supported": ["openid", "email"]},
    }


def make_factory(config, backends=("op",)):
    requests = []

    def auth_req_callback(context, internal_request):
        requests.append(context)
        return "to backend"

    factory = OpenIDConnectFrontendFactory(auth_req_callback, INTERNAL_ATTRIBUTES, config, BASE_URL, "oidc")
    factory.register_endpoints(list(backends))
    return factory, requests


def make_context(path, request=None, authorization=None, state=None):
    context = Context()
    context.path = path
    context.request = request or {}
    context.request_authorization = authorization
    context.state = state if state is not None else State()
    return context


def authorize(factory, tenant):
    """Run an authentication at the tenant and return the authorization code."""
    request = {
        "client_id": "rp",
        "redirect_uri": RP_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email",
        "state": "rp-state",
        "nonce": "nonce",
    }
    context = make_context("oidc/{}/authorization".format(tenant), request)
    assert factory.handle_authn_request(context) == "to backend"

    response = InternalData(auth_info=AuthenticationInformation(issuer="https://op.example.com"))
    response.subject_id = "user"
    response.attributes = {"mail": ["user@example.com"]}
    redirect = factory.handle_authn_response(make_context("op/x/callback", state=context.state), response)
    return dict(parse_qsl(urlparse(redirect.message).query))["code"]


def exchange(factory, tenant, code):
    authorization = "Basic " + base64.b64encode(b"rp:secret").decode()
    request = {"grant_type": "authorization_code", "code": code, "redirect_uri": RP_REDIRECT_URI}
    return factory.token_endpoint(make_context("oidc/{}/token".format(tenant), request, authorization))


def userinfo(factory, tenant, access_token):
    context = make_context("oidc/{}/userinfo".format(tenant), {}, "Bearer " + access_token)
    return factory.userinfo_endpoint(context)


def jwt_claims(token):
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


class TestOpenIDConnectFrontendFactory:
    def test_each_tenant_is_its_own_provider(self, config):
        factory, _ = make_factory(config)
        issuer = BASE_URL + "/oidc/a"

        response = factory.provider_config(make_context("oidc/a/.well-known/openid-configuration"))

        metadata = json.loads(response.message)
        assert metadata["issuer"] == issuer
        for name, path in [("authorization_endpoint", "authorization"), ("token_endpoint", "token"),
                           ("userinfo_endpoint", "userinfo"), ("jwks_uri", "jwks")]:
            assert metadata[name] == "{}/{}".format(issuer, path)

    def test_unknown_tenant(self, config):
        factory, _ = make_factory(config)

        with pytest.raises(SATOSANoBoundEndpointError):
            factory.provider_config(make_context("oidc/nope/.well-known/openid-configuration"))

    def test_request_goes_to_the_backend(self, config):
        factory, requests = make_factory(config)

        authorize(factory, "a")

        assert requests[0].target_backend == "op"
        assert requests[0].get_decoration(KEY_ID_DECORATION) == "a"

    @pytest.mark.parametrize("path, key_id", [
        ("oidc/a/authorization", "a"),
        ("oidc/a-1_B/.well-known/openid-configuration", "a-1_B"),
        ("oidc/a", None),
        ("op/a/callback", None),
        ("oidc/a.b/token", None),
    ])
    def test_tenant_named_by_a_path(self, config, path, key_id):
        factory, _ = make_factory(config)

        assert factory.get_key_id(make_context(path)) == key_id

    def test_code_flow(self, config):
        factory, _ = make_factory(config)

        tokens = json.loads(exchange(factory, "a", authorize(factory, "a")).message)

        assert jwt_claims(tokens["id_token"])["iss"] == BASE_URL + "/oidc/a"
        claims = json.loads(userinfo(factory, "a", tokens["access_token"]).message)
        assert claims["email"] == "user@example.com"

    def test_code_of_a_tenant_is_rejected_by_another(self, config):
        factory, _ = make_factory(config)

        response = exchange(factory, "b", authorize(factory, "a"))

        assert response.status.startswith("400")
        assert "id_token" not in response.message

    def test_access_token_of_a_tenant_is_rejected_by_another(self, config):
        factory, _ = make_factory(config)
        tokens = json.loads(exchange(factory, "a", authorize(factory, "a")).message)

        response = userinfo(factory, "b", tokens["access_token"])

        assert response.status.startswith("401")

    def test_backend_must_be_named_when_there_are_several(self, config):
        with pytest.raises(SATOSAConfigurationError):
            make_factory(config, backends=("one", "two"))

        config["backend"] = "two"
        factory, _ = make_factory(config, backends=("one", "two"))
        assert factory.backend_name == "two"

    @pytest.mark.parametrize("key", ["db_uri", "sub_hash_salt"])
    def test_mandatory_settings(self, config, key):
        del config[key]
        factory, _ = make_factory(config)

        with pytest.raises(SATOSAConfigurationError):
            factory._get_or_create_instance("a")
