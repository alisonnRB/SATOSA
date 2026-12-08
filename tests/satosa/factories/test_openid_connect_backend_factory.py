import re
from unittest.mock import Mock
from urllib.parse import parse_qsl
from urllib.parse import urlparse

import pytest
import responses

from satosa.backends.openid_connect import OpenIDConnectBackend
from satosa.context import Context
from satosa.exception import SATOSABadRequestError
from satosa.exception import SATOSAConfigurationError
from satosa.exception import SATOSAError
from satosa.factories.backends.openid_connect_backend_factory import (
    OpenIDConnectBackendFactory,
)
from satosa.factories.factory_base import KEY_ID_DECORATION
from satosa.internal import InternalData
from satosa.state import State

from .helpers import TENANT_STORE
from .helpers import backend_record

BASE_URL = "https://proxy.example.com"


@pytest.fixture
def factory():
    config = {
        "tenant_store": TENANT_STORE,
        "client": {"auth_req_params": {"scope": "openid email"}},
    }
    return OpenIDConnectBackendFactory(
        Mock(), {"attributes": {}}, config, BASE_URL, "op"
    )


def make_context(path, state=None, chosen_by_frontend=None):
    context = Context()
    context.path = path
    context.state = state if state is not None else State()
    if chosen_by_frontend:
        context.decorate(KEY_ID_DECORATION, chosen_by_frontend)
    return context


def authorization_context(tenant):
    return make_context(
        "oidc/{}/authorization".format(tenant), chosen_by_frontend=tenant
    )


class TestOpenIDConnectBackendFactory:
    @pytest.mark.parametrize("tenant", ["a", "b"])
    def test_start_auth_uses_the_provider_of_the_tenant(self, factory, tenant):
        context = authorization_context(tenant)

        response = factory.start_auth(context, InternalData())

        url = urlparse(response.message)
        params = dict(parse_qsl(url.query))
        assert url.netloc == tenant + ".example.com"
        assert params["client_id"] == "proxy-" + tenant
        assert params["scope"] == "openid email"
        assert params["redirect_uri"] == "{}/op/{}/callback".format(BASE_URL, tenant)
        assert context.state["op"]["key_id"] == tenant

    def test_callback_of_another_tenant_is_rejected(self, factory):
        context = authorization_context("a")
        factory.start_auth(context, InternalData())

        with pytest.raises(SATOSABadRequestError):
            factory.response_endpoint(make_context("op/b/callback", context.state))

    @pytest.mark.parametrize("path", ["op/a/callback", "op/a-1_B/callback"])
    def test_callback_path_names_the_tenant(self, factory, path):
        assert factory.get_key_id(make_context(path)) == path.split("/")[1]

    @pytest.mark.parametrize(
        "path",
        [
            "oidc/a/authorization",
            # Route of a frontend that is not a factory: its name is not a tenant.
            "op/OIDC/authorization",
            "other/a/callback",
        ],
    )
    def test_other_paths_name_no_tenant(self, factory, path):
        assert factory.get_key_id(make_context(path)) is None

    def test_frontend_choice_names_the_tenant(self, factory):
        context = make_context("oidc/a/authorization", chosen_by_frontend="b")

        assert factory.get_key_id(context) == "b"

    @pytest.mark.parametrize(
        "record", [{}, {"provider_metadata": {"issuer": "https://x.example.com"}}]
    )
    def test_incomplete_record(self, factory, record):
        with pytest.raises(SATOSAConfigurationError):
            factory._instance_builder("a", record)

    def test_tenant_that_does_not_fit_a_path(self, factory):
        with pytest.raises(SATOSAConfigurationError):
            factory._instance_builder("a/b", {})

    def test_factory_settings_are_not_given_to_the_instances(self):
        config = {
            "tenant_store": TENANT_STORE,
            "cache_expiration_seconds": 10,
            "redis_url": "redis://localhost/0",
            "redis_namespace": "ns",
        }

        factory = OpenIDConnectBackendFactory(
            Mock(), {"attributes": {}}, config, BASE_URL, "op"
        )

        assert factory.shared_config == {}


class TestBackendInstances:
    def test_tenant_settings_override_the_shared_ones(self, factory):
        record = backend_record("a")
        record["client"]["auth_req_params"] = {"scope": "openid"}

        backend = factory._instance_builder("a", record)

        assert backend.config["client"]["auth_req_params"]["scope"] == "openid"
        assert backend.config["client"]["auth_req_params"]["response_type"] == "code"

    def test_redirect_uri_cannot_be_chosen_by_the_tenant(self):
        factory = OpenIDConnectBackendFactory(
            Mock(),
            {"attributes": {}},
            {"tenant_store": TENANT_STORE},
            BASE_URL + "/",
            "op",
        )
        record = backend_record("a")
        record["client"]["client_metadata"]["redirect_uris"] = ["https://x.test/cb"]

        backend = factory._instance_builder("a", record)

        assert backend.client.registration_response["redirect_uris"] == [
            BASE_URL + "/op/a/callback"
        ]

    @responses.activate
    def test_unreachable_provider(self, factory):
        issuer = "https://down.example.com"
        responses.add(
            responses.GET, issuer + "/.well-known/openid-configuration", status=500
        )
        record = backend_record("a")
        record["provider_metadata"] = {"issuer": issuer}

        with pytest.raises(SATOSAError):
            factory._instance_builder("a", record)

    def test_registered_endpoint_matches_only_callbacks(self, factory):
        ((regex, handler),) = factory.register_endpoints()

        assert handler == factory.response_endpoint
        assert re.search(regex, "op/a-1_B/callback")
        assert not re.search(regex, "op/callback")
        assert not re.search(regex, "op/a/b/callback")


def make_factory(factory_class=OpenIDConnectBackendFactory, **settings):
    config = dict(tenant_store=TENANT_STORE, **settings)
    return factory_class(Mock(), {"attributes": {}}, config, BASE_URL, "op")


class TestCallbackPath:
    @pytest.mark.parametrize(
        "callback_path, path",
        [
            ("op/callback", "op/callback"),
            ("<name>/callback", "op/callback"),
            ("op", "op"),
            ("<name>/cb.d/<tenant>", "op/cb.d/a"),
        ],
    )
    def test_redirect_uri_and_route_follow_the_setting(self, callback_path, path):
        factory = make_factory(callback_path=callback_path)
        context = authorization_context("a")

        response = factory.start_auth(context, InternalData())

        params = dict(parse_qsl(urlparse(response.message).query))
        assert params["redirect_uri"] == "{}/{}".format(BASE_URL, path)
        ((regex, handler),) = factory.register_endpoints()
        assert handler == factory.response_endpoint
        assert re.search(regex, path)
        assert not re.search(regex, path + "/more")
        assert "callback_path" not in factory.shared_config

    def test_the_path_is_matched_literally(self):
        factory = make_factory(callback_path="<name>/cb.d/<tenant>")

        ((regex, _),) = factory.register_endpoints()

        assert not re.search(regex, "op/cbXd/a")
        assert factory.get_key_id(make_context("op/cb.d/b")) == "b"

    def test_shared_path_names_no_tenant(self):
        factory = make_factory(callback_path="<name>/callback")

        assert factory.get_key_id(make_context("op/callback")) is None

    @pytest.mark.parametrize(
        "callback_path",
        ["callback", "/op/callback", "opx/callback", BASE_URL + "/op/callback"],
    )
    def test_path_outside_the_plugin(self, callback_path):
        with pytest.raises(SATOSAConfigurationError):
            make_factory(callback_path=callback_path)


class CustomBackend(OpenIDConnectBackend):
    def start_auth(self, context, request_info):
        response = super().start_auth(context, request_info)
        return (self.config["custom_setting"], response)


class CustomBackendFactory(OpenIDConnectBackendFactory):
    backend_class = CustomBackend


def test_own_backend_class_receives_its_settings():
    factory = make_factory(CustomBackendFactory, custom_setting="shared")

    setting, response = factory.start_auth(authorization_context("a"), InternalData())

    assert setting == "shared"
    assert urlparse(response.message).netloc == "a.example.com"
