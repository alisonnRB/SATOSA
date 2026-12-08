"""
PROVISIONAL, for this test bed only.

How a request names its tenant and where tenants are stored are still to be
decided. Until then: the tenant is the second path segment
(<module>/<tenant>/<path>) and each tenant is a file in tenants/.
"""
import re
from pathlib import Path

from satosa.factories.backends.openid_connect_backend_factory import OpenIDConnectBackendFactory
from satosa.factories.config import TENANT_PATTERN
from satosa.factories.frontends.openid_connect_frontend_factory import OpenIDConnectFrontendFactory
from satosa.yaml import load as yaml_load

TENANTS_DIR = Path("/etc/satosa/tenants")


class _FileTenants:
    section = None

    def get_key_id(self, context):
        parts = context.path.split("/")
        return parts[1] if len(parts) >= 3 else None

    def _config_loader(self, key_id):
        # key_id comes from the URL: never let it leave the directory.
        if not re.fullmatch(TENANT_PATTERN, key_id):
            return None
        try:
            with (TENANTS_DIR / f"{key_id}.yaml").open() as tenant_file:
                return yaml_load(tenant_file).get(self.section)
        except FileNotFoundError:
            return None


class DevBackendFactory(_FileTenants, OpenIDConnectBackendFactory):
    section = "backend"


class DevFrontendFactory(_FileTenants, OpenIDConnectFrontendFactory):
    section = "frontend"
