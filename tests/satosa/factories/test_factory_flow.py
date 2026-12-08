"""A whole authentication through a frontend factory and a backend factory."""

from unittest.mock import Mock

from satosa.state import State

from .test_factory_backend import ConcreteBackendFactory
from .test_factory_frontend import ConcreteFrontendFactory
from .test_factory_frontend import make_context


def test_both_factories_keep_the_tenant_across_requests():
    backend = ConcreteBackendFactory()
    frontend = ConcreteFrontendFactory(
        lambda context, request: backend.start_auth(context, request)
    )

    # First request: the requester asks for tenant a.
    context = make_context("a")
    assert frontend.handle_authn_request(context) == "redirect to a"

    # Second request: only the session cookie says what the flow is about.
    state = State(context.state.urlstate("key"), "key")
    assert (
        backend.response_endpoint(make_context(state=state)) == "response handled by a"
    )
    assert (
        frontend.handle_authn_response(make_context(state=state), Mock())
        == "response of a"
    )
