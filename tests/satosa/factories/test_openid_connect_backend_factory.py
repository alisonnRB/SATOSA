from unittest.mock import Mock
from urllib.parse import parse_qsl
from urllib.parse import urlparse

import pytest

from satosa.context import Context
from satosa.exception import SATOSABadRequestError
from satosa.exception import SATOSAConfigurationError
from satosa.factories.backends.openid_connect_backend_factory import OpenIDConnectBackendFactory
from satosa.factories.factory_base import KEY_ID_DECORATION
from satosa.internal import InternalData
from satosa.state import State

from .oidc_helpers import TENANT_STORE

BASE_URL = "https://proxy.example.com"


@pytest.fixture
def factory():
    config = {"tenant_store": TENANT_STORE, "client": {"auth_req_params": {"scope": "openid email"}}}
    return OpenIDConnectBackendFactory(Mock(), {"attributes": {}}, config, BASE_URL, "op")


def make_context(path, state=None, chosen_by_frontend=None):
    context = Context()
    context.path = path
    context.state = state if state is not None else State()
    if chosen_by_frontend:
        context.decorate(KEY_ID_DECORATION, chosen_by_frontend)
    return context


def authorization_context(tenant):
    return make_context("oidc/{}/authorization".format(tenant), chosen_by_frontend=tenant)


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

    @pytest.mark.parametrize("path", [
        "oidc/a/authorization",
        # Route of a frontend that is not a factory: its name is not a tenant.
        "op/OIDC/authorization",
        "other/a/callback",
    ])
    def test_other_paths_name_no_tenant(self, factory, path):
        assert factory.get_key_id(make_context(path)) is None

    def test_frontend_choice_names_the_tenant(self, factory):
        context = make_context("oidc/a/authorization", chosen_by_frontend="b")

        assert factory.get_key_id(context) == "b"

    @pytest.mark.parametrize("record", [{}, {"provider_metadata": {"issuer": "https://x.example.com"}}])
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

        factory = OpenIDConnectBackendFactory(Mock(), {"attributes": {}}, config, BASE_URL, "op")

        assert factory.shared_config == {}
