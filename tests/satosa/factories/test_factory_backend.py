from unittest.mock import Mock

import pytest

from satosa.context import Context
from satosa.exception import SATOSAAuthenticationFlowError
from satosa.exception import SATOSABadRequestError
from satosa.factories.factory_backend import BackendFactory
from satosa.state import State


class Instance(object):
    """Behaves like the OIDC backend, which replaces the state under its name."""

    def __init__(self, factory, tenant):
        self.name = factory.name
        self.tenant = tenant

    def start_auth(self, context, internal_request):
        context.state[self.name] = {"nonce": "n"}
        return "redirect to " + self.tenant

    def response_endpoint(self, context, *args):
        return "response handled by " + self.tenant


class ConcreteBackendFactory(BackendFactory):
    def __init__(self):
        super().__init__(
            Mock(), {"attributes": {}}, "https://proxy.example.com", "backend", "ns"
        )

    def register_endpoints(self):
        return []

    def get_key_id(self, context):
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
def factory():
    return ConcreteBackendFactory()


class TestBackendFactory:
    def test_endpoints_are_left_to_subclasses(self):
        assert "register_endpoints" in BackendFactory.__abstractmethods__

    def test_start_auth_delegates_and_records_the_tenant(self, factory):
        context = make_context("a")

        assert factory.start_auth(context, Mock()) == "redirect to a"
        assert context.state["backend"] == {"nonce": "n", "key_id": "a"}

    def test_response_is_handled_by_the_tenant_of_the_flow(self, factory):
        context = make_context("b")
        factory.start_auth(context, Mock())

        response = factory.response_endpoint(make_context(state=context.state))

        assert response == "response handled by b"

    def test_response_cannot_switch_tenant(self, factory):
        context = make_context("a")
        factory.start_auth(context, Mock())

        with pytest.raises(SATOSABadRequestError):
            factory.response_endpoint(make_context("b", state=context.state))

    def test_response_without_flow(self, factory):
        with pytest.raises(SATOSAAuthenticationFlowError):
            factory.response_endpoint(make_context("a"))

    def test_start_auth_without_tenant(self, factory):
        with pytest.raises(SATOSABadRequestError):
            factory.start_auth(make_context(), Mock())
