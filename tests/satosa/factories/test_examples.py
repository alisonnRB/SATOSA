"""The example configurations must keep working."""

import json
from pathlib import Path
from shutil import copyfile
from unittest.mock import Mock

import pytest
import responses

from satosa.factories.backends.openid_connect_backend_factory import (
    OpenIDConnectBackendFactory,
)
from satosa.factories.frontends.openid_connect_frontend_factory import (
    OpenIDConnectFrontendFactory,
)
from satosa.yaml import load as yaml_load

from .helpers import FakeRedis

EXAMPLES = Path(__file__).resolve().parents[3] / "example"
BASE_URL = "https://proxy.example.com"
ISSUER = "https://op.example.com"


@pytest.fixture
def tenants_path(tmp_path):
    copyfile(EXAMPLES / "tenants" / "tenant.yaml.example", tmp_path / "acme.yaml")
    return str(tmp_path)


def load_plugin(path, tenants_path):
    with (EXAMPLES / "plugins" / path).open() as example:
        plugin = yaml_load(example)
    plugin["config"]["tenant_store"]["config"]["path"] = tenants_path
    return plugin


def test_frontend_factory_example(tenants_path, signing_key_path, monkeypatch):
    monkeypatch.setattr("pyop.storage.Redis", FakeRedis())
    plugin = load_plugin(
        "frontends/openid_connect_frontend_factory.yaml.example", tenants_path
    )
    plugin["config"]["signing_key_path"] = signing_key_path
    factory = OpenIDConnectFrontendFactory(
        Mock(), {"attributes": {}}, plugin["config"], BASE_URL, plugin["name"]
    )
    factory.register_endpoints(["openid_connect"])

    frontend = factory._get_or_create_instance("acme")

    metadata = frontend.provider.configuration_information
    assert metadata["issuer"] == BASE_URL + "/OIDC/acme"
    assert list(frontend.provider.clients) == ["my-relying-party"]


@responses.activate
def test_backend_factory_example(tenants_path):
    responses.add(
        responses.GET,
        ISSUER + "/.well-known/openid-configuration",
        body=json.dumps(
            {
                "issuer": ISSUER,
                "authorization_endpoint": ISSUER + "/authorization",
                "token_endpoint": ISSUER + "/token",
                "jwks_uri": ISSUER + "/jwks",
                "response_types_supported": ["code"],
                "subject_types_supported": ["public"],
                "id_token_signing_alg_values_supported": ["RS256"],
            }
        ),
        content_type="application/json",
    )
    plugin = load_plugin(
        "backends/openid_connect_backend_factory.yaml.example", tenants_path
    )
    factory = OpenIDConnectBackendFactory(
        Mock(), {"attributes": {}}, plugin["config"], BASE_URL, plugin["name"]
    )

    backend = factory._get_or_create_instance("acme")

    assert backend.client.client_id == "satosa"
    assert backend.client.authorization_endpoint == ISSUER + "/authorization"
    assert backend.config["client"]["client_metadata"]["redirect_uris"] == [
        BASE_URL + "/openid_connect/acme/callback"
    ]
