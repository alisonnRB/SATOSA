"""
Behaviour common to frontend and backend factories.
"""

import copy
import logging
from abc import ABC
from abc import abstractmethod

import satosa.logging_util as lu
from satosa.exception import SATOSAAuthenticationFlowError
from satosa.exception import SATOSABadRequestError
from satosa.exception import SATOSAConfigurationError
from satosa.exception import SATOSAError
from satosa.exception import SATOSANoBoundEndpointError

from .cache_manager import DEFAULT_EXPIRATION_SECONDS
from .cache_manager import DEFAULT_LOCAL_INSTANCE_CACHE_MAXSIZE
from .cache_manager import MultitenantCacheManager

logger = logging.getLogger(__name__)

KEY_ID_STATE_KEY = "key_id"
# Context decoration naming the tenant of the authentication request being processed.
KEY_ID_DECORATION = "factory_key_id"


class FactoryModule(ABC):
    """
    Creates and caches one instance per tenant. A tenant is identified by its
    ``key_id``.

    Must be combined with FrontendModule or BackendModule, which provide the
    ``name`` used as the key of the session state.

    Subclasses define how a request names its tenant (get_key_id), where the
    configuration comes from (_config_loader) and how an instance is built from
    it (_instance_builder).
    """

    def __init__(
        self,
        namespace,
        expiration_seconds=DEFAULT_EXPIRATION_SECONDS,
        redis_client=None,
        local_instance_cache_maxsize=DEFAULT_LOCAL_INSTANCE_CACHE_MAXSIZE,
    ):
        """
        See satosa.factories.cache_manager.MultitenantCacheManager
        """
        self.cache_manager = MultitenantCacheManager(
            namespace=namespace,
            expiration_seconds=expiration_seconds,
            redis_client=redis_client,
            local_instance_cache_maxsize=local_instance_cache_maxsize,
        )

    @abstractmethod
    def get_key_id(self, context):
        """
        :type context: satosa.context.Context
        :rtype: str | None
        :return: the tenant named by the current request, or None if it names none
        """

    @abstractmethod
    def _config_loader(self, key_id):
        """
        Load the configuration of a tenant from its source. Only called when it
        is not cached.

        ``key_id`` comes from the request and is therefore untrusted.

        :type key_id: str
        :rtype: dict | None
        :return: JSON serializable configuration, or None if there is no such tenant
        """

    @abstractmethod
    def _instance_builder(self, key_id, entity_record):
        """
        :type key_id: str
        :type entity_record: dict

        :param entity_record: configuration returned by _config_loader
        :return: the instance serving the tenant
        """

    def set_key_id(self, context, key_id):
        """
        Remember in the session state which tenant the flow belongs to.

        :type context: satosa.context.Context
        :type key_id: str
        """
        context.state.setdefault(self.name, {})[KEY_ID_STATE_KEY] = key_id

    def get_key_id_from_state(self, state):
        """
        :type state: satosa.state.State
        :rtype: str | None
        """
        return state.get(self.name, {}).get(KEY_ID_STATE_KEY)

    def _resolve_instance(self, context):
        """
        Instance for a request that starts a flow, or that is not part of one.

        :type context: satosa.context.Context
        :return: tuple of key_id and instance
        :raise SATOSABadRequestError: if the request names no tenant
        """
        key_id = self.get_key_id(context)
        if not key_id:
            msg = "The request does not name a tenant"
            logline = lu.LOG_FMT.format(
                id=lu.get_session_id(context.state), message=msg
            )
            logger.debug(logline)
            raise SATOSABadRequestError(msg)
        return key_id, self._get_or_create_instance(key_id)

    def _resolve_instance_of_flow(self, state):
        """
        Instance of the tenant the flow in the session state started with.

        :type state: satosa.state.State
        :return: tuple of key_id and instance
        :raise SATOSAAuthenticationFlowError: if the state names no tenant
        """
        key_id = self.get_key_id_from_state(state)
        if not key_id:
            msg = "No tenant in the session state"
            logline = lu.LOG_FMT.format(id=lu.get_session_id(state), message=msg)
            logger.debug(logline)
            raise SATOSAAuthenticationFlowError(msg)
        return key_id, self._get_or_create_instance(key_id)

    def _resolve_instance_from_state(self, context):
        """
        Instance for a request that continues a flow. The tenant is the one the
        flow started with: a request cannot switch to another one.

        :type context: satosa.context.Context
        :return: tuple of key_id and instance
        :raise SATOSAAuthenticationFlowError: if the state names no tenant
        :raise SATOSABadRequestError: if the request names another tenant
        """
        key_id = self.get_key_id_from_state(context.state)
        requested = self.get_key_id(context)
        if key_id and requested and requested != key_id:
            msg = "Request for tenant {!r} in a session of tenant {!r}".format(
                requested, key_id
            )
            logline = lu.LOG_FMT.format(
                id=lu.get_session_id(context.state), message=msg
            )
            logger.warning(logline)
            raise SATOSABadRequestError(
                "The request does not belong to the tenant of this session"
            )

        return self._resolve_instance_of_flow(context.state)

    def _get_or_create_instance(self, key_id):
        """
        Return the instance of a tenant, building it if needed.

        Only one request of a process builds the instance of a given tenant.
        There is no lock between processes: on a miss, several of them may load
        the same configuration, and the last one written wins.

        :type key_id: str
        :raise SATOSANoBoundEndpointError: if there is no such tenant
        :raise SATOSAConfigurationError: if the configuration cannot be loaded
        """
        entry = self.cache_manager.get_config(key_id)
        if entry is not None:
            instance = self.cache_manager.get_instance(key_id, entry["version"])
            if instance is not None:
                return instance

        with self.cache_manager.get_or_create_entity_lock(key_id):
            entry = self.cache_manager.get_config(key_id)
            if entry is None:
                entry = self._load_config(key_id)

            instance = self.cache_manager.get_instance(key_id, entry["version"])
            if instance is None:
                logger.info("Building instance for tenant {!r}".format(key_id))
                instance = self._instance_builder(
                    key_id, copy.deepcopy(entry["config"])
                )
                self.cache_manager.set_instance(key_id, instance, entry["version"])

            return instance

    def _load_config(self, key_id):
        try:
            config = self._config_loader(key_id)
        except SATOSAError:
            raise
        except Exception as error:
            raise SATOSAConfigurationError(
                "Failed to load tenant {!r}".format(key_id)
            ) from error

        if config is None:
            raise SATOSANoBoundEndpointError("Unknown tenant {!r}".format(key_id))

        return self.cache_manager.set_config(key_id, config)
