"""Uniform target dispatch preserves adapter policy and durable ownership."""
from concurrent.futures import ThreadPoolExecutor
import threading
import time
import unittest
from unittest.mock import Mock, patch
import uuid

from latch_api.access import AccessError
from latch_api.identity import Actor


class Coordinator:
    def __init__(self, target_type):
        self.target_type = target_type
        self.inventory = {target_type: object()}
        self.calls, self.grants, self.keys = [], {}, {}

    def issue(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        actor, target_id = args[:2]
        actor_id = actor.actor_id if isinstance(actor, Actor) else actor
        key = args[4] if self.target_type != 'network_device' else None
        if key is not None:
            previous = self.keys.get((actor_id, key))
            if previous is not None:
                return next(grant for grant in self.grants.values() if grant['target_id'] == previous and grant['actor_id'] == actor_id)
            self.keys[actor_id, key] = target_id
        grant = {'grant_id': str(uuid.uuid4()), 'target_id': target_id,
                 'target_type': self.target_type, 'transport': kwargs.get('transport', 'ssh'),
                 'actor_id': actor_id, 'state': 'active'}
        self.grants[grant['grant_id']] = grant
        return grant

    def idempotency_target(self, actor_id, key):
        return self.keys.get((actor_id, key))

    def get(self, actor_id, grant_id):
        grant = self.grants.get(grant_id)
        if grant is None or grant['actor_id'] != actor_id:
            raise AccessError('Grant not found', 404)
        return grant

    def revoke(self, actor_id, grant_id):
        grant = self.get(actor_id, grant_id)
        grant['state'] = 'revoked'
        return grant

    def credentials(self, actor_id, grant_id):
        return dict(self.get(actor_id, grant_id), password='private-password')

    def sweep(self):
        return 1


class TargetRegistry(unittest.TestCase):
    def setUp(self):
        from latch_api.target_access import (TargetAccess, LinuxTargetAdapter,
                                            WindowsTargetAdapter, NetworkDeviceTargetAdapter)
        self.linux, self.windows, self.device = (Coordinator(name) for name in ('linux', 'windows', 'network_device'))
        self.adapters = [LinuxTargetAdapter(self.linux), WindowsTargetAdapter(self.windows),
                         NetworkDeviceTargetAdapter(self.device)]
        self.registry = TargetAccess(self.adapters)
        self.actor = Actor('identity-id', 'Alice')

    def test_uniform_issue_preserves_actor_until_platform_specific_boundary(self):
        self.registry.issue(self.actor, 'linux', 'public-key', 100, 'linux-key', access_role='standard', transport='ssh')
        self.registry.issue(self.actor, 'windows', None, 90, 'windows-key', transport='rdp')
        self.registry.issue(self.actor, 'network_device', 'public-key', 80, access_role='readonly', transport='ssh')
        self.assertEqual(self.linux.calls, [((self.actor, 'linux', 'public-key', 100, 'linux-key'),
                                          {'access_role': 'standard', 'transport': 'ssh'})])
        self.assertEqual(self.windows.calls, [((self.actor, 'windows', None, 90, 'windows-key'), {'transport': 'rdp'})])
        self.assertEqual(self.device.calls, [(('identity-id', 'network_device', 'readonly', 'public-key', 80), {})])

    def test_adapter_constraints_reject_before_backend_provisioning(self):
        invalid = [('linux', None, 'ssh', None), ('linux', 'operator', 'ssh', None),
                   ('linux', 'standard', 'rdp', None), ('windows', 'admin', 'ssh', None),
                   ('windows', None, 'telnet', None), ('network_device', None, 'ssh', None),
                   ('network_device', 'standard', 'ssh', None), ('network_device', 'readonly', 'rdp', None),
                   ('network_device', 'readonly', 'ssh', 'retry-key')]
        for target, role, transport, key in invalid:
            with self.subTest(target=target, role=role, transport=transport, key=key), self.assertRaises(AccessError) as error:
                self.registry.issue(self.actor, target, 'public-key', idempotency_key=key,
                                    access_role=role, transport=transport)
            self.assertEqual(error.exception.status_code, 422)
        self.assertFalse(self.linux.calls or self.windows.calls or self.device.calls)

    def test_invalid_retry_keys_and_unknown_target_never_issue(self):
        for key in ('contains spaces', '', True, [], 'a' * 129):
            with self.subTest(key=key), self.assertRaises(AccessError) as error:
                self.registry.issue(self.actor, 'linux', 'public-key', idempotency_key=key, access_role='standard')
            self.assertEqual(error.exception.status_code, 422)
        with self.assertRaises(AccessError) as error:
            self.registry.issue(self.actor, 'unknown', 'public-key')
        self.assertEqual(error.exception.status_code, 403)
        self.assertFalse(self.linux.calls or self.windows.calls or self.device.calls)

    def test_inventory_ambiguity_is_rejected_and_merged_inventory_is_read_only(self):
        from latch_api.target_access import TargetAccess
        self.assertEqual(set(self.registry.inventory), {'linux', 'windows', 'network_device'})
        with self.assertRaises(TypeError):
            self.registry.inventory['other'] = object()
        self.device.inventory['linux'] = object()
        with self.assertRaises(ValueError):
            TargetAccess(self.adapters)

    def test_cross_database_retry_key_conflicts_are_actor_scoped_and_survive_registry_recreation(self):
        from latch_api.target_access import TargetAccess
        for first, second in (('linux', 'windows'), ('windows', 'linux')):
            key = first + '-key'
            first_role = 'standard' if first == 'linux' else None
            second_role = 'standard' if second == 'linux' else None
            grant = self.registry.issue(self.actor, first, 'public-key', idempotency_key=key, access_role=first_role)
            self.assertEqual(self.registry.issue(self.actor, first, 'public-key', idempotency_key=key,
                             access_role=first_role)['grant_id'], grant['grant_id'])
            restarted = TargetAccess(self.adapters)
            with self.assertRaises(AccessError) as error:
                restarted.issue(self.actor, second, 'public-key', idempotency_key=key, access_role=second_role)
            self.assertEqual(error.exception.status_code, 409)
            restarted.issue(Actor('another-id', 'Bob'), second, 'public-key', idempotency_key=key, access_role=second_role)

    def test_global_issue_lock_covers_separate_registry_instances(self):
        from latch_api.target_access import TargetAccess
        other = TargetAccess(self.adapters)
        gate = threading.Barrier(2)
        original_linux = self.linux.issue
        original_windows = self.windows.issue
        def slow(operation, *args, **kwargs):
            # Without the shared lock, both registries pass the peer database
            # key lookup before either durable coordinator stores its key.
            time.sleep(.03)
            return operation(*args, **kwargs)
        def issue(target):
            gate.wait(timeout=5)
            try:
                registry = self.registry if target == 'linux' else other
                registry.issue(self.actor, target, 'public-key', idempotency_key='race',
                               access_role='standard' if target == 'linux' else None)
                return 'active'
            except AccessError as error:
                return error.status_code
        with patch.object(self.linux, 'issue', side_effect=lambda *args, **kwargs: slow(original_linux, *args, **kwargs)), \
             patch.object(self.windows, 'issue', side_effect=lambda *args, **kwargs: slow(original_windows, *args, **kwargs)), \
             ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(issue, ('linux', 'windows'))), ['active', 409])

    def test_lookup_falls_back_only_on_404_and_credentials_require_owner_first(self):
        grant = self.registry.issue(self.actor, 'windows', None, transport='rdp')
        with patch.object(self.windows, 'credentials', wraps=self.windows.credentials) as credentials:
            with self.assertRaises(AccessError) as error:
                self.registry.credentials('another-id', grant['grant_id'])
            self.assertEqual(error.exception.status_code, 404)
            credentials.assert_not_called()
            self.assertEqual(self.registry.credentials(self.actor.actor_id, grant['grant_id'])['password'], 'private-password')
        ssh = self.registry.issue(self.actor, 'network_device', 'public-key', access_role='operator')
        with patch.object(self.device, 'credentials') as credentials:
            with self.assertRaises(AccessError) as error:
                self.registry.credentials(self.actor.actor_id, ssh['grant_id'])
            self.assertEqual(error.exception.status_code, 422)
            credentials.assert_not_called()
        for operation in ('get', 'revoke', 'credentials'):
            with patch.object(self.linux, 'get' if operation == 'credentials' else operation,
                              side_effect=AccessError('Unavailable', 503)), \
                 patch.object(self.windows, 'get' if operation == 'credentials' else operation) as windows:
                with self.assertRaises(AccessError) as error:
                    getattr(self.registry, operation)(self.actor.actor_id, grant['grant_id'])
                self.assertEqual(error.exception.status_code, 503)
                windows.assert_not_called()

    def test_sweep_attempts_all_adapters_despite_multiple_dependency_failures(self):
        self.assertEqual(self.registry.sweep(), 3)
        with patch.object(self.linux, 'sweep', side_effect=AccessError('private failure', 503)), \
             patch.object(self.windows, 'sweep', side_effect=RuntimeError('secret')), \
             patch.object(self.device, 'sweep', return_value=4) as device:
            with self.assertRaises(AccessError) as error:
                self.registry.sweep()
            self.assertNotIn('secret', str(error.exception))
            device.assert_called_once()


if __name__ == '__main__':
    unittest.main()
