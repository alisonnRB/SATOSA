"""
Tenant configuration derived from the tenant name, with no storage at all.
"""

import re

from ..config import TENANT_PATTERN
from .base import TenantStore

PLACEHOLDER = "{tenant}"


class TemplateTenantStore(TenantStore):
    """
    Builds the configuration of a tenant by replacing ``{tenant}`` by its name in
    the ``frontend`` and ``backend`` templates::

        tenant_store:
          module: satosa.factories.stores.TemplateTenantStore
          config:
            allowed_tenants: [tenant-a, tenant-b]
            backend:
              provider_metadata:
                issuer: https://op.example.com/realms/{tenant}
              client:
                client_metadata:
                  client_id: satosa
                  client_secret: secret

    Without ``allowed_tenants`` every well formed name is a tenant: anyone can
    then make the proxy create instances and contact the providers derived from
    names of their choice.
    """

    def get_frontend(self, key_id):
        """
        See super class method satosa.factories.stores.base.TenantStore#get_frontend
        :type key_id: str
        :rtype: dict | None
        """
        return self._render(key_id, "frontend")

    def get_backend(self, key_id):
        """
        See super class method satosa.factories.stores.base.TenantStore#get_backend
        :type key_id: str
        :rtype: dict | None
        """
        return self._render(key_id, "backend")

    def _render(self, key_id, section):
        # The name ends up in URLs, so its characters are restricted.
        if not re.fullmatch(TENANT_PATTERN, key_id):
            return None

        allowed = self.config.get("allowed_tenants")
        if allowed is not None and key_id not in allowed:
            return None

        template = self.config.get(section)
        return None if template is None else _replace(template, key_id)


def _replace(value, key_id):
    if isinstance(value, str):
        return value.replace(PLACEHOLDER, key_id)
    if isinstance(value, dict):
        return {
            _replace(key, key_id): _replace(item, key_id) for key, item in value.items()
        }
    if isinstance(value, list):
        return [_replace(item, key_id) for item in value]
    return value
