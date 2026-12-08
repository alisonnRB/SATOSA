from unittest.mock import Mock
from urllib.parse import parse_qsl
from urllib.parse import urlparse

import pytest

from satosa.context import Context
from satosa.exception import SATOSABadRequestError
from satosa.exception import SATOSAConfigurationError
from satosa.internal import InternalData
from satosa.state import State

from .oidc_helpers import BackendFactory

BASE_URL = "https://proxy.example.com"


@pytest.fixture
def factory():
    config = {"client": {"auth_req_params": {"scope": "openid email"}}}
    return BackendFactory(Mock(), {"attributes": {}}, config, BASE_URL, "op")


def make_context(path, state=None):
    context = Context()
    context.path = path
    context.state = state if state is not None else State()
    return context


class TestOpenIDConnectBackendFactory:
    @pytest.mark.parametrize("tenant", ["a", "b"])
    def test_start_auth_uses_the_provider_of_the_tenant(self, factory, tenant):
        context = make_context("oidc/{}/authorization".format(tenant))

        response = factory.start_auth(context, InternalData())

        url = urlparse(response.message)
        params = dict(parse_qsl(url.query))
        assert url.netloc == tenant + ".example.com"
        assert params["client_id"] == "proxy-" + tenant
        assert params["scope"] == "openid email"
        assert params["redirect_uri"] == "{}/op/{}/callback".format(BASE_URL, tenant)
        assert context.state["op"]["key_id"] == tenant

    def test_callback_of_another_tenant_is_rejected(self, factory):
        context = make_context("oidc/a/authorization")
        factory.start_auth(context, InternalData())

        with pytest.raises(SATOSABadRequestError):
            factory.response_endpoint(make_context("op/b/callback", context.state))

    @pytest.mark.parametrize("record", [{}, {"provider_metadata": {"issuer": "https://x.example.com"}}])
    def test_incomplete_record(self, factory, record):
        with pytest.raises(SATOSAConfigurationError):
            factory._instance_builder("a", record)

    def test_tenant_that_does_not_fit_a_path(self, factory):
        with pytest.raises(SATOSAConfigurationError):
            factory._instance_builder("a/b", {})

    def test_cache_settings_are_not_given_to_the_instances(self):
        config = {"cache_expiration_seconds": 10, "redis_url": "redis://localhost/0", "redis_namespace": "ns"}

        factory = BackendFactory(Mock(), {"attributes": {}}, config, BASE_URL, "op")

        assert factory.shared_config == {}
