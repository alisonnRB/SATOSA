"""
Base class of frontend factories.
"""

import logging
from abc import ABC
from abc import abstractmethod

import satosa.logging_util as lu
from satosa.frontends.base import FrontendModule

from .cache_manager import DEFAULT_EXPIRATION_SECONDS
from .cache_manager import DEFAULT_LOCAL_INSTANCE_CACHE_MAXSIZE
from .factory_base import FactoryModule
from .factory_base import KEY_ID_DECORATION

logger = logging.getLogger(__name__)


class FrontendFactory(FactoryModule, FrontendModule, ABC):
    """
    A frontend that delegates to the frontend instance of a tenant.

    The tenant is chosen by the authentication request and is kept in the
    session state until the answer is sent back to the requester.

    Instances built by subclasses must use ``self.name`` as their name and
    ``self.auth_req_callback_func`` as their callback, which is what records the
    tenant of the flow. They implement ``handle_authn_request``,
    ``handle_authn_response`` and ``handle_backend_error``.

    On top of the FactoryModule methods, subclasses register the endpoints of
    their protocol, leading the authentication requests to
    ``handle_authn_request``.
    """

    def __init__(
        self,
        auth_req_callback_func,
        internal_attributes,
        base_url,
        name,
        namespace,
        expiration_seconds=DEFAULT_EXPIRATION_SECONDS,
        redis_client=None,
        local_instance_cache_maxsize=DEFAULT_LOCAL_INSTANCE_CACHE_MAXSIZE,
    ):
        """
        See satosa.frontends.base.FrontendModule and
        satosa.factories.factory_base.FactoryModule
        """
        FactoryModule.__init__(
            self,
            namespace=namespace,
            expiration_seconds=expiration_seconds,
            redis_client=redis_client,
            local_instance_cache_maxsize=local_instance_cache_maxsize,
        )
        FrontendModule.__init__(
            self, auth_req_callback_func, internal_attributes, base_url, name
        )
        self._proxy_auth_req_callback_func = auth_req_callback_func
        self.auth_req_callback_func = self._record_key_id_and_continue

    @abstractmethod
    def register_endpoints(self, backend_names):
        """
        See satosa.frontends.base.FrontendModule#register_endpoints
        """

    def handle_authn_request(self, context):
        """
        Handle an authentication request with the instance of its tenant.

        :type context: satosa.context.Context
        :rtype: satosa.response.Response
        """
        key_id, frontend = self._resolve_instance(context)
        msg = "Authentication request for tenant {!r}".format(key_id)
        logline = lu.LOG_FMT.format(id=lu.get_session_id(context.state), message=msg)
        logger.debug(logline)

        # Also tells the backend, which receives this context, about the tenant.
        context.decorate(KEY_ID_DECORATION, key_id)
        return frontend.handle_authn_request(context)

    def handle_authn_response(self, context, internal_resp):
        """
        See satosa.frontends.base.FrontendModule#handle_authn_response
        """
        # The current request is the one received by the backend, so only the
        # state says which tenant this frontend is answering for.
        _, frontend = self._resolve_instance_of_flow(context.state)
        return frontend.handle_authn_response(context, internal_resp)

    def handle_backend_error(self, exception):
        """
        See satosa.frontends.base.FrontendModule#handle_backend_error
        """
        _, frontend = self._resolve_instance_of_flow(exception.state)
        return frontend.handle_backend_error(exception)

    def _record_key_id_and_continue(self, context, internal_request):
        """
        Callback of the instances. Records the tenant after the instance has
        written its own state and before the backend runs, so that it is also
        known if the backend fails.
        """
        key_id = context.get_decoration(KEY_ID_DECORATION)
        if key_id:
            self.set_key_id(context, key_id)
        return self._proxy_auth_req_callback_func(context, internal_request)
