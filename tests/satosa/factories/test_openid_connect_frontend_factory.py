import base64
import json
import re
from unittest.mock import Mock
from urllib.parse import parse_qsl
from urllib.parse import urlparse

import pytest

from satosa.context import Context
from satosa.exception import SATOSAConfigurationError
from satosa.exception import SATOSANoBoundEndpointError
from satosa.factories.factory_base import KEY_ID_DECORATION
from satosa.factories.frontends.openid_connect_frontend_factory import (
    OpenIDConnectFrontendFactory,
)
from satosa.frontends.openid_connect import OpenIDConnectFrontend
from satosa.internal import AuthenticationInformation
from satosa.internal import InternalData
from satosa.state import State

from .helpers import RP_REDIRECT_URI
from .helpers import FakeRedis
from .helpers import TENANT_STORE

BASE_URL = "https://proxy.example.com"
INTERNAL_ATTRIBUTES = {"attributes": {"mail": {"openid": ["email"]}}}


@pytest.fixture(
    params=["redis://localhost/0", "stateless://user:encryption-key@localhost"]
)
def config(request, signing_key_path, monkeypatch):
    monkeypatch.setattr("pyop.storage.Redis", FakeRedis())
    return {
        "tenant_store": TENANT_STORE,
        "signing_key_path": signing_key_path,
        "db_uri": request.param,
        "sub_hash_salt": "salt",
        "provider": {
            "response_types_supported": ["code"],
            "scopes_supported": ["openid", "email"],
        },
    }


def make_factory(config, backends=("op",)):
    requests = []

    def auth_req_callback(context, internal_request):
        requests.append(context)
        return "to backend"

    factory = OpenIDConnectFrontendFactory(
        auth_req_callback, INTERNAL_ATTRIBUTES, config, BASE_URL, "oidc"
    )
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

    response = InternalData(
        auth_info=AuthenticationInformation(issuer="https://op.example.com")
    )
    response.subject_id = "user"
    response.attributes = {"mail": ["user@example.com"]}
    redirect = factory.handle_authn_response(
        make_context("op/x/callback", state=context.state), response
    )
    return dict(parse_qsl(urlparse(redirect.message).query))["code"]


def exchange(factory, tenant, code):
    authorization = "Basic " + base64.b64encode(b"rp:secret").decode()
    request = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": RP_REDIRECT_URI,
    }
    return factory.token_endpoint(
        make_context("oidc/{}/token".format(tenant), request, authorization)
    )


def userinfo(factory, tenant, access_token):
    context = make_context(
        "oidc/{}/userinfo".format(tenant), {}, "Bearer " + access_token
    )
    return factory.userinfo_endpoint(context)


def jwt_claims(token):
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


class TestOpenIDConnectFrontendFactory:
    def test_each_tenant_is_its_own_provider(self, config):
        factory, _ = make_factory(config)
        issuer = BASE_URL + "/oidc/a"

        response = factory.provider_config(
            make_context("oidc/a/.well-known/openid-configuration")
        )

        metadata = json.loads(response.message)
        assert metadata["issuer"] == issuer
        for name, path in [
            ("authorization_endpoint", "authorization"),
            ("token_endpoint", "token"),
            ("userinfo_endpoint", "userinfo"),
            ("jwks_uri", "jwks"),
        ]:
            assert metadata[name] == "{}/{}".format(issuer, path)

    def test_unknown_tenant(self, config):
        factory, _ = make_factory(config)

        with pytest.raises(SATOSANoBoundEndpointError):
            factory.provider_config(
                make_context("oidc/nope/.well-known/openid-configuration")
            )

    def test_request_goes_to_the_backend(self, config):
        factory, requests = make_factory(config)

        authorize(factory, "a")

        assert requests[0].target_backend == "op"
        assert requests[0].get_decoration(KEY_ID_DECORATION) == "a"

    @pytest.mark.parametrize(
        "path, key_id",
        [
            ("oidc/a/authorization", "a"),
            ("oidc/a-1_B/.well-known/openid-configuration", "a-1_B"),
            ("oidc/a", None),
            ("op/a/callback", None),
            ("oidc/a.b/token", None),
        ],
    )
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


class TestFrontendInstances:
    def test_unknown_backend(self, config):
        config["backend"] = "missing"

        with pytest.raises(SATOSAConfigurationError):
            make_factory(config)

    def test_registered_endpoints(self, config):
        factory, _ = make_factory(config)

        endpoints = factory.register_endpoints(["op"])

        for path, handler in [
            (".well-known/openid-configuration", factory.provider_config),
            ("jwks", factory.jwks),
            ("authorization", factory.handle_authn_request),
            ("token", factory.token_endpoint),
            ("userinfo", factory.userinfo_endpoint),
        ]:
            url = "oidc/a/" + path
            assert [h for regex, h in endpoints if re.search(regex, url)] == [handler]
        assert not any(re.search(regex, "oidc/token") for regex, _ in endpoints)

    def test_jwks(self, config):
        factory, _ = make_factory(config)

        response = factory.jwks(make_context("oidc/a/jwks"))

        assert json.loads(response.message)["keys"]

    def test_tenant_settings_override_the_shared_ones(self, config):
        factory, _ = make_factory(config)
        record = {"provider": {"scopes_supported": ["openid"]}}

        frontend = factory._instance_builder("a", record)

        metadata = frontend.provider.configuration_information
        assert metadata["scopes_supported"] == ["openid"]
        assert metadata["response_types_supported"] == ["code"]
        assert not frontend.provider.clients

    def test_implicit_flow_has_no_token_endpoint(self, config):
        config["provider"] = {"response_types_supported": ["id_token"]}
        factory, _ = make_factory(config)

        frontend = factory._get_or_create_instance("a")

        metadata = frontend.provider.configuration_information
        assert "token_endpoint" not in metadata
        assert metadata["authorization_endpoint"] == BASE_URL + "/oidc/a/authorization"

    def test_dynamic_client_registration_is_refused(self, config):
        config["provider"]["client_registration_supported"] = True
        factory, _ = make_factory(config)

        with pytest.raises(SATOSAConfigurationError):
            factory._get_or_create_instance("a")

    def test_stateless_uri_needs_a_key(self, config):
        config["db_uri"] = "stateless://localhost"
        factory, _ = make_factory(config)

        with pytest.raises(SATOSAConfigurationError):
            factory._get_or_create_instance("a")

    def test_tenant_that_does_not_fit_a_path(self, config):
        factory, _ = make_factory(config)

        with pytest.raises(SATOSAConfigurationError):
            factory._instance_builder("a/b", {})

    def test_storage_is_partitioned_by_tenant(self, config):
        factory, _ = make_factory(config)

        a, b = (factory._get_or_create_instance(tenant) for tenant in "ab")

        assert a.config["db_collection_prefix"] == "oidc:a:"
        assert b.config["db_collection_prefix"] == "oidc:b:"
        if a.stateless:
            assert a.config["db_uri"] != b.config["db_uri"]
            assert "encryption-key" not in a.config["db_uri"]


class CustomFrontend(OpenIDConnectFrontend):
    pass


class CustomFrontendFactory(OpenIDConnectFrontendFactory):
    frontend_class = CustomFrontend


def test_own_frontend_class(config):
    factory = CustomFrontendFactory(
        Mock(), INTERNAL_ATTRIBUTES, config, BASE_URL, "oidc"
    )

    frontend = factory._get_or_create_instance("a")

    assert type(frontend) is CustomFrontend
    metadata = frontend.provider.configuration_information
    assert metadata["issuer"] == BASE_URL + "/oidc/a"
