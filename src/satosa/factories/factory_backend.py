"""
Base class of backend factories.
"""

import logging
from abc import ABC
from abc import abstractmethod

import satosa.logging_util as lu
from satosa.backends.base import BackendModule

from .cache_manager import DEFAULT_EXPIRATION_SECONDS
from .cache_manager import DEFAULT_LOCAL_INSTANCE_CACHE_MAXSIZE
from .factory_base import FactoryModule

logger = logging.getLogger(__name__)


class BackendFactory(FactoryModule, BackendModule, ABC):
    """
    A backend that delegates to the backend instance of a tenant.

    The tenant is chosen when the authentication starts and is kept in the
    session state until the provider answers.

    Instances built by subclasses must use ``self.name`` as their name and
    ``self.auth_callback_func`` as their callback, and implement ``start_auth``
    and ``response_endpoint``.

    On top of the FactoryModule methods, subclasses register the endpoints that
    lead to ``response_endpoint``.
    """

    def __init__(
        self,
        auth_callback_func,
        internal_attributes,
        base_url,
        name,
        namespace,
        expiration_seconds=DEFAULT_EXPIRATION_SECONDS,
        redis_client=None,
        local_instance_cache_maxsize=DEFAULT_LOCAL_INSTANCE_CACHE_MAXSIZE,
    ):
        """
        See satosa.backends.base.BackendModule and
        satosa.factories.factory_base.FactoryModule
        """
        FactoryModule.__init__(
            self,
            namespace=namespace,
            expiration_seconds=expiration_seconds,
            redis_client=redis_client,
            local_instance_cache_maxsize=local_instance_cache_maxsize,
        )
        BackendModule.__init__(
            self, auth_callback_func, internal_attributes, base_url, name
        )

    @abstractmethod
    def register_endpoints(self):
        """
        See satosa.backends.base.BackendModule#register_endpoints
        """

    def start_auth(self, context, internal_request):
        """
        See satosa.backends.base.BackendModule#start_auth
        """
        key_id, backend = self._resolve_instance(context)
        msg = "Starting authentication for tenant {!r}".format(key_id)
        logline = lu.LOG_FMT.format(id=lu.get_session_id(context.state), message=msg)
        logger.debug(logline)

        response = backend.start_auth(context, internal_request)
        # Only now: the instance may replace the state under our name.
        self.set_key_id(context, key_id)
        return response

    def response_endpoint(self, context, *args, **kwargs):
        """
        Handle the answer of the provider with the instance of the tenant the
        authentication was started with.

        :type context: satosa.context.Context
        :rtype: satosa.response.Response
        """
        key_id, backend = self._resolve_instance_from_state(context)
        msg = "Handling the authentication response of tenant {!r}".format(key_id)
        logline = lu.LOG_FMT.format(id=lu.get_session_id(context.state), message=msg)
        logger.debug(logline)

        return backend.response_endpoint(context, *args, **kwargs)
