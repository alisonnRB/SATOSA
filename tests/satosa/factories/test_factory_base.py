import threading
import time
from unittest.mock import Mock

import pytest

from satosa.context import Context
from satosa.exception import SATOSAAuthenticationFlowError
from satosa.exception import SATOSABadRequestError
from satosa.exception import SATOSAConfigurationError
from satosa.exception import SATOSAError
from satosa.exception import SATOSANoBoundEndpointError
from satosa.factories.factory_base import FactoryModule
from satosa.state import State


class ConcreteFactory(FactoryModule):
    name = "factory"

    def __init__(self, tenants):
        super().__init__(namespace="ns")
        self.tenants = tenants
        self.loader = Mock(side_effect=tenants.get)
        self.builder = Mock(side_effect=lambda key_id, record: object())

    def get_key_id(self, context):
        return context.request.get("tenant")

    def _config_loader(self, key_id):
        return self.loader(key_id)

    def _instance_builder(self, key_id, entity_record):
        return self.builder(key_id, entity_record)


@pytest.fixture
def factory():
    return ConcreteFactory({"a": {"x": 1}, "b": {"x": 2}})


def make_context(tenant=None, state=None):
    context = Context()
    context.request = {"tenant": tenant} if tenant else {}
    context.state = state if state is not None else State()
    return context


class TestGetOrCreateInstance:
    def test_loads_and_builds_once_per_tenant(self, factory):
        first = factory._get_or_create_instance("a")

        assert factory._get_or_create_instance("a") is first
        assert factory._get_or_create_instance("b") is not first
        assert factory.loader.call_count == 2
        assert factory.builder.call_count == 2
        factory.builder.assert_any_call("a", {"x": 1})

    def test_new_configuration_rebuilds_the_instance(self, factory):
        first = factory._get_or_create_instance("a")

        factory.cache_manager.set_config("a", {"x": 3})

        assert factory._get_or_create_instance("a") is not first
        factory.builder.assert_called_with("a", {"x": 3})

    def test_builder_cannot_alter_the_cached_configuration(self, factory):
        factory.builder.side_effect = lambda key_id, record: record.clear() or object()

        factory._get_or_create_instance("a")

        assert factory.cache_manager.get_config("a")["config"] == {"x": 1}

    def test_unknown_tenant(self, factory):
        with pytest.raises(SATOSANoBoundEndpointError):
            factory._get_or_create_instance("nope")
        factory.builder.assert_not_called()

    def test_loader_error(self, factory):
        factory.loader.side_effect = RuntimeError("database is down")

        with pytest.raises(SATOSAConfigurationError):
            factory._get_or_create_instance("a")

    def test_builder_error_releases_the_lock(self, factory):
        factory.builder.side_effect = [RuntimeError("boom"), "instance"]

        with pytest.raises(RuntimeError):
            factory._get_or_create_instance("a")

        assert factory._get_or_create_instance("a") == "instance"

    def test_concurrent_requests_build_once(self, factory):
        factory.builder.side_effect = (
            lambda key_id, record: time.sleep(0.05) or object()
        )
        instances = []

        threads = [
            threading.Thread(
                target=lambda: instances.append(factory._get_or_create_instance("a"))
            )
            for _ in range(8)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert factory.builder.call_count == 1
        assert len(instances) == 8
        assert len(set(instances)) == 1


class TestKeyId:
    def test_state_round_trip(self, factory):
        context = make_context()
        context.state["factory"] = {"other": "data"}

        factory.set_key_id(context, "a")

        assert factory.get_key_id_from_state(context.state) == "a"
        assert context.state["factory"]["other"] == "data"

    def test_resolve_from_request(self, factory):
        key_id, instance = factory._resolve_instance(make_context("a"))

        assert key_id == "a"
        assert instance is factory._get_or_create_instance("a")

    def test_request_without_tenant(self, factory):
        with pytest.raises(SATOSABadRequestError):
            factory._resolve_instance(make_context())

    @pytest.mark.parametrize("requested", [None, "a"])
    def test_resolve_from_state(self, factory, requested):
        context = make_context(requested)
        factory.set_key_id(context, "a")

        key_id, _ = factory._resolve_instance_from_state(context)

        assert key_id == "a"

    def test_request_cannot_switch_the_tenant_of_a_flow(self, factory):
        context = make_context("b")
        factory.set_key_id(context, "a")

        with pytest.raises(SATOSABadRequestError):
            factory._resolve_instance_from_state(context)

    def test_flow_without_tenant_in_state(self, factory):
        with pytest.raises(SATOSAAuthenticationFlowError):
            factory._resolve_instance_from_state(make_context("a"))


class TestErrors:
    def test_satosa_error_of_the_loader_is_not_wrapped(self, factory):
        error = SATOSAError("specific")
        factory.loader.side_effect = error

        with pytest.raises(SATOSAError) as raised:
            factory._get_or_create_instance("a")

        assert raised.value is error

    def test_tenant_switch_is_logged_with_the_session(self, factory, caplog):
        context = make_context("b")
        factory.set_key_id(context, "a")

        with pytest.raises(SATOSABadRequestError):
            factory._resolve_instance_from_state(context)

        (record,) = [r for r in caplog.records if r.levelname == "WARNING"]
        assert record.getMessage().startswith("[{}]".format(context.state.session_id))
