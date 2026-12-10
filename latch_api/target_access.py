"""Uniform target adapters over platform-specific durable coordinators.

Run one process per database set. The shared issue lock spans registry instances
so actor retry keys cannot race across coordinator stores. Authentication,
accounts and networking remain independent dependencies of each coordinator.
"""
import re
import threading
from types import MappingProxyType

from latch_api.access import AccessError
from latch_api.identity import Actor

_ISSUE_LOCK = threading.RLock()


def _actor_id(actor):
    return actor.actor_id if isinstance(actor, Actor) else actor


class _TargetAdapter:
    supports_idempotency = True

    def __init__(self, coordinator):
        self.coordinator = coordinator

    @property
    def inventory(self):
        return self.coordinator.inventory

    def idempotency_target(self, actor, key):
        if self.supports_idempotency:
            return self.coordinator.idempotency_target(_actor_id(actor), key)
        return None

    def get(self, actor, grant_id):
        return self.coordinator.get(_actor_id(actor), grant_id)

    def revoke(self, actor, grant_id):
        return self.coordinator.revoke(_actor_id(actor), grant_id)

    def credentials(self, actor, grant_id):
        self.get(actor, grant_id)
        raise AccessError('SSH grants have no retrievable gateway password', 422)

    def sweep(self):
        return self.coordinator.sweep()


class LinuxTargetAdapter(_TargetAdapter):
    target_type = 'linux'

    def validate_request(self, *, access_role, transport, idempotency_key):
        if access_role not in ('standard', 'admin') or transport != 'ssh':
            raise AccessError('Linux targets require SSH and standard/admin access role', 422)

    def issue(self, actor, target_id, public_key, ttl_seconds=300, idempotency_key=None,
              *, access_role=None, transport='ssh'):
        self.validate_request(access_role=access_role, transport=transport, idempotency_key=idempotency_key)
        return self.coordinator.issue(actor, target_id, public_key, ttl_seconds, idempotency_key,
                                      access_role=access_role, transport=transport)


class WindowsTargetAdapter(_TargetAdapter):
    target_type = 'windows'

    def validate_request(self, *, access_role, transport, idempotency_key):
        if access_role is not None:
            raise AccessError('Windows grants do not accept a Linux access role', 422)
        if transport not in ('ssh', 'rdp'):
            raise AccessError('Windows transport must be ssh or rdp', 422)

    def issue(self, actor, target_id, public_key, ttl_seconds=300, idempotency_key=None,
              *, access_role=None, transport='ssh'):
        self.validate_request(access_role=access_role, transport=transport, idempotency_key=idempotency_key)
        # Managed Windows SSH accounts need the validated actor name too.
        return self.coordinator.issue(actor, target_id, public_key, ttl_seconds, idempotency_key,
                                      transport=transport)

    def credentials(self, actor, grant_id):
        return self.coordinator.credentials(_actor_id(actor), grant_id)


class NetworkDeviceTargetAdapter(_TargetAdapter):
    target_type = 'network_device'
    supports_idempotency = False

    def validate_request(self, *, access_role, transport, idempotency_key):
        if transport != 'ssh' or access_role not in ('readonly', 'operator', 'admin'):
            raise AccessError('Network device targets require SSH and an access role', 422)
        if idempotency_key is not None:
            raise AccessError('Network device targets do not support idempotency keys', 422)

    def issue(self, actor, target_id, public_key, ttl_seconds=300, idempotency_key=None,
              *, access_role=None, transport='ssh'):
        self.validate_request(access_role=access_role, transport=transport, idempotency_key=idempotency_key)
        return self.coordinator.issue(_actor_id(actor), target_id, access_role, public_key, ttl_seconds)


class KubernetesTargetAdapter(_TargetAdapter):
    target_type = 'kubernetes'

    def validate_request(self, *, access_role, transport, idempotency_key):
        if transport != 'kubernetes' or access_role not in ('readonly', 'operator', 'admin'):
            raise AccessError('Kubernetes targets require Kubernetes transport and an access role', 422)

    def issue(self, actor, target_id, public_key, ttl_seconds=300, idempotency_key=None,
              *, access_role=None, transport='kubernetes'):
        return self.coordinator.issue(actor, target_id, public_key, ttl_seconds, idempotency_key,
                                      access_role=access_role, transport=transport)

    def credentials(self, actor, grant_id):
        return self.coordinator.credentials(_actor_id(actor), grant_id)


class TargetAccess:
    """Select a registered adapter from trusted, unambiguous target inventory."""
    def __init__(self, adapters):
        self.adapters = tuple(adapters)
        inventory, targets = {}, {}
        for adapter in self.adapters:
            for target_id, target in adapter.inventory.items():
                if target_id in targets:
                    raise ValueError('A target cannot have two registered adapters')
                targets[target_id] = adapter
                inventory[target_id] = target
        self.inventory = MappingProxyType(inventory)
        self._targets = MappingProxyType(targets)

    def issue(self, actor, target_id, public_key, ttl_seconds=300, idempotency_key=None,
              *, access_role=None, transport='ssh'):
        if idempotency_key is not None and (not isinstance(idempotency_key, str)
                or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', idempotency_key)):
            raise AccessError('Invalid idempotency key', 422)
        with _ISSUE_LOCK:
            return self._issue(actor, target_id, public_key, ttl_seconds, idempotency_key,
                               access_role=access_role, transport=transport)

    def _issue(self, actor, target_id, public_key, ttl_seconds, idempotency_key, *, access_role, transport):
        adapter = self._targets.get(target_id)
        if adapter is None:
            raise AccessError('Target access is not authorized', 403)
        adapter.validate_request(access_role=access_role, transport=transport, idempotency_key=idempotency_key)
        if idempotency_key is not None:
            for other in self.adapters:
                if other is not adapter and other.idempotency_target(actor, idempotency_key) is not None:
                    raise AccessError('Idempotency key was used for a different request', 409)
        return adapter.issue(actor, target_id, public_key, ttl_seconds, idempotency_key,
                             access_role=access_role, transport=transport)

    def _lookup_adapter(self, operation, actor_id, grant_id):
        for adapter in self.adapters:
            try:
                return adapter, getattr(adapter, operation)(actor_id, grant_id)
            except AccessError as error:
                if error.status_code != 404:
                    raise
        raise AccessError('Grant not found', 404)

    def get(self, actor_id, grant_id):
        return self._lookup_adapter('get', actor_id, grant_id)[1]

    def revoke(self, actor_id, grant_id):
        return self._lookup_adapter('revoke', actor_id, grant_id)[1]

    def credentials(self, actor_id, grant_id):
        # Ownership precedes capability errors. Secret retrieval stays bound to
        # the coordinator that actually found and authorized this grant.
        adapter, grant = self._lookup_adapter('get', actor_id, grant_id)
        if grant['transport'] not in ('rdp', 'kubernetes'):
            raise AccessError('SSH grants have no retrievable gateway password', 422)
        return adapter.credentials(actor_id, grant_id)

    def sweep(self):
        failed, count = False, 0
        for adapter in self.adapters:
            try:
                count += adapter.sweep()
            except Exception:
                failed = True
        if failed:
            raise AccessError('Target grant reconciliation incomplete')
        return count


TargetAccessRegistry = TargetAccess
