from unittest.mock import Mock

import pytest

from satosa.context import Context
from satosa.exception import SATOSAAuthenticationError
from satosa.exception import SATOSAAuthenticationFlowError
from satosa.factories.factory_frontend import FrontendFactory
from satosa.state import State


class Instance(object):
    """
    Behaves like the OIDC frontend: it replaces the state under its name and
    calls its callback right away.
    """

    def __init__(self, factory, tenant):
        self.name = factory.name
        self.auth_req_callback_func = factory.auth_req_callback_func
        self.tenant = tenant

    def handle_authn_request(self, context):
        context.state[self.name] = {"oidc_request": "request"}
        return self.auth_req_callback_func(context, "internal request")

    def handle_authn_response(self, context, internal_resp):
        return "response of " + self.tenant

    def handle_backend_error(self, exception):
        return "error of " + self.tenant


class ConcreteFrontendFactory(FrontendFactory):
    def __init__(self, callback):
        super().__init__(
            callback, {"attributes": {}}, "https://proxy.example.com", "frontend", "ns"
        )

    def register_endpoints(self, backend_names):
        return []

    def get_key_id(self, context):
        # Like a route based implementation, it reads whatever request it is given.
        return context.request.get("tenant")

    def _config_loader(self, key_id):
        return {} if key_id in ("a", "b") else None

    def _instance_builder(self, key_id, entity_record):
        return Instance(self, key_id)


def make_context(tenant=None, state=None):
    context = Context()
    context.request = {"tenant": tenant} if tenant else {}
    context.state = state if state is not None else State()
    return context


@pytest.fixture
def callback():
    return Mock(return_value="to backend")


@pytest.fixture
def factory(callback):
    return ConcreteFrontendFactory(callback)


class TestFrontendFactory:
    def test_endpoints_are_left_to_subclasses(self):
        assert "register_endpoints" in FrontendFactory.__abstractmethods__

    def test_request_is_delegated_to_the_proxy_with_the_tenant_recorded(
        self, factory, callback
    ):
        context = make_context("a")
        recorded = []
        callback.side_effect = (
            lambda ctx, req: recorded.append(dict(ctx.state["frontend"]))
            or "to backend"
        )

        assert factory.handle_authn_request(context) == "to backend"

        callback.assert_called_once_with(context, "internal request")
        assert recorded == [{"oidc_request": "request", "key_id": "a"}]

    @pytest.mark.parametrize("requested", [None, "b"])
    def test_response_uses_the_tenant_of_the_flow(self, factory, requested):
        context = make_context("a")
        factory.handle_authn_request(context)

        # Whatever the backend request carries does not matter here.
        response = factory.handle_authn_response(
            make_context(requested, context.state), Mock()
        )

        assert response == "response of a"

    def test_error_while_the_backend_runs_goes_back_through_the_tenant(
        self, factory, callback
    ):
        def failing_backend(context, internal_request):
            raise SATOSAAuthenticationError(context.state, "denied")

        callback.side_effect = failing_backend
        with pytest.raises(SATOSAAuthenticationError) as error:
            factory.handle_authn_request(make_context("b"))

        assert factory.handle_backend_error(error.value) == "error of b"

    def test_response_without_flow(self, factory):
        with pytest.raises(SATOSAAuthenticationFlowError):
            factory.handle_authn_response(make_context("a"), Mock())

    def test_callback_without_a_tenant_records_nothing(self, factory, callback):
        context = make_context()

        assert factory.auth_req_callback_func(context, "request") == "to backend"

        assert "frontend" not in context.state
