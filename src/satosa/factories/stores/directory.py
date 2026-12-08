"""
One file per tenant.
"""

import re
from pathlib import Path

from satosa.yaml import load as yaml_load

from ..config import TENANT_PATTERN
from .base import TenantStore


class DirectoryTenantStore(TenantStore):
    """
    Reads the tenant ``<key_id>`` from ``<path>/<key_id>.yaml``, which has a
    ``frontend`` and a ``backend`` section::

        tenant_store:
          module: satosa.factories.stores.DirectoryTenantStore
          config:
            path: /etc/satosa/tenants

    Files can be added, changed and removed while the proxy runs.
    """

    def get_frontend(self, key_id):
        """
        See super class method satosa.factories.stores.base.TenantStore#get_frontend
        :type key_id: str
        :rtype: dict | None
        """
        return self._read(key_id, "frontend")

    def get_backend(self, key_id):
        """
        See super class method satosa.factories.stores.base.TenantStore#get_backend
        :type key_id: str
        :rtype: dict | None
        """
        return self._read(key_id, "backend")

    def _read(self, key_id, section):
        # Also keeps the path inside the directory.
        if not re.fullmatch(TENANT_PATTERN, key_id):
            return None

        try:
            with (
                Path(self.config["path"]) / "{}.yaml".format(key_id)
            ).open() as tenant_file:
                tenant = yaml_load(tenant_file)
        except FileNotFoundError:
            return None

        return (tenant or {}).get(section)
