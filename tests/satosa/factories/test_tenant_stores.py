from unittest.mock import Mock

import pytest

from satosa.exception import SATOSAConfigurationError
from satosa.exception import SATOSANoBoundEndpointError
from satosa.factories.backends.openid_connect_backend_factory import (
    OpenIDConnectBackendFactory,
)
from satosa.factories.stores import DirectoryTenantStore
from satosa.factories.stores import TemplateTenantStore
from satosa.factories.stores import TenantStore
from satosa.factories.stores import create_tenant_store


class BackendOnlyStore(TenantStore):
    def get_backend(self, key_id):
        return {}


BACKEND_ONLY = __name__ + ".BackendOnlyStore"


class TestCreateTenantStore:
    def test_creates_the_named_class_with_its_config(self):
        config = {"tenant_store": {"module": BACKEND_ONLY, "config": {"x": 1}}}

        store = create_tenant_store(config, "name", "get_backend")

        assert isinstance(store, BackendOnlyStore)
        assert store.config == {"x": 1}

    def test_method_needed_by_the_plugin_is_missing(self):
        with pytest.raises(SATOSAConfigurationError):
            create_tenant_store(
                {"tenant_store": {"module": BACKEND_ONLY}}, "name", "get_frontend"
            )

    @pytest.mark.parametrize(
        "config",
        [
            {},
            {"tenant_store": {"module": "no.such.Store"}},
            {"tenant_store": {"module": "satosa.context.Context"}},
        ],
    )
    def test_invalid_configuration(self, config):
        with pytest.raises(SATOSAConfigurationError):
            create_tenant_store(config, "name", "get_backend")


class TestDirectoryTenantStore:
    @pytest.fixture
    def store(self, tmp_path):
        (tmp_path / "tenants").mkdir()
        (tmp_path / "tenants" / "a.yaml").write_text(
            "frontend: {x: 1}\nbackend: {y: 2}\n"
        )
        (tmp_path / "outside.yaml").write_text("backend: {secret: 1}\n")
        return DirectoryTenantStore({"path": str(tmp_path / "tenants")})

    def test_each_side_has_its_section(self, store):
        assert store.get_frontend("a") == {"x": 1}
        assert store.get_backend("a") == {"y": 2}

    @pytest.mark.parametrize("key_id", ["b", "../outside", "a.yaml", ""])
    def test_unknown_tenant(self, store, key_id):
        assert store.get_backend(key_id) is None

    def test_tenant_added_while_running(self, store, tmp_path):
        (tmp_path / "tenants" / "b.yaml").write_text("backend: {y: 3}\n")

        assert store.get_backend("b") == {"y": 3}
        assert store.get_frontend("b") is None


class TestTemplateTenantStore:
    TEMPLATE = {
        "backend": {
            "provider_metadata": {"issuer": "https://op.example.com/realms/{tenant}"},
            "scopes": ["openid", "{tenant}"],
            "other": {"{tenant}_key": 1, "braces": "{x}"},
        }
    }

    def test_name_replaces_the_placeholder(self):
        record = TemplateTenantStore(self.TEMPLATE).get_backend("a")

        assert (
            record["provider_metadata"]["issuer"] == "https://op.example.com/realms/a"
        )
        assert record["scopes"] == ["openid", "a"]
        assert record["other"] == {"a_key": 1, "braces": "{x}"}

    def test_side_without_template(self):
        assert TemplateTenantStore(self.TEMPLATE).get_frontend("a") is None

    @pytest.mark.parametrize("key_id", ["a/b", "a.example.org", "a?x", ""])
    def test_name_that_could_change_a_url(self, key_id):
        assert TemplateTenantStore(self.TEMPLATE).get_backend(key_id) is None

    def test_only_allowed_tenants(self):
        store = TemplateTenantStore(dict(self.TEMPLATE, allowed_tenants=["a"]))

        assert store.get_backend("a") is not None
        assert store.get_backend("b") is None


def test_factory_reads_its_tenants_from_the_store():
    config = {
        "tenant_store": {
            "module": "satosa.factories.stores.TemplateTenantStore",
            "config": {"allowed_tenants": ["a"], "backend": {"x": "{tenant}"}},
        }
    }
    factory = OpenIDConnectBackendFactory(
        Mock(), {"attributes": {}}, config, "https://proxy.example.com", "op"
    )

    assert factory._config_loader("a") == {"x": "a"}
    assert "tenant_store" not in factory.shared_config
    with pytest.raises(SATOSANoBoundEndpointError):
        factory._get_or_create_instance("b")


@pytest.mark.parametrize("method", ["get_frontend", "get_backend"])
def test_base_store_implements_nothing(method):
    with pytest.raises(NotImplementedError):
        getattr(TenantStore({}), method)("a")


def test_empty_tenant_file(tmp_path):
    (tmp_path / "a.yaml").write_text("")

    assert DirectoryTenantStore({"path": str(tmp_path)}).get_backend("a") is None
