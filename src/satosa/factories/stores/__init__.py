"""
Sources of tenant configuration.

Subclass TenantStore to read tenants from any database or service.
"""

from .base import TenantStore
from .base import create_tenant_store
from .directory import DirectoryTenantStore
from .template import TemplateTenantStore

__all__ = [
    "DirectoryTenantStore",
    "TemplateTenantStore",
    "TenantStore",
    "create_tenant_store",
]
