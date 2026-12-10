"""Shared SSH management pins trust and retains stable recoverable admissions."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from uuid import NAMESPACE_URL, uuid5

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from latch_api.device_access import AccessError
from latch_api.management_ssh import GatewayAccountManager
from latch_api.windows_accounts import WindowsAccountManager


class SharedManagementSsh(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.key=Ed25519PrivateKey.generate().public_key().public_bytes(serialization.Encoding.OpenSSH,serialization.PublicFormat.OpenSSH).decode()
        self.gateway=Mock();self.runner=Mock(return_value=SimpleNamespace(returncode=0,stdout='{"ok":true}'))
        self.connection={'host':'gateway.test','port':2222,'host_public_key':self.key}
        self.target=SimpleNamespace(host='win.test',port=22002,host_public_key=self.key)
        self.lease={'grant_id':'2'*32,'username':'alice','password':'Sensitive-secret-For-stdin'}

    def manager(self):
        return GatewayAccountManager(self.gateway,self.temp.name,self.connection,runner=self.runner)

    def name(self):
        return self.gateway.provision_management.call_args.args[0]

    def test_endpoint_identity_needs_no_nova_id_and_survives_restart(self):
        self.manager().ensure(self.target,self.lease);name=self.name()
        self.target.server_id=None
        self.manager().release(self.target,self.lease)
        self.assertEqual(self.name(),name)
        self.assertIsNone(self.gateway.provision_management.call_args.args[1].server_id)
        self.target.port=22003;self.manager().ensure(self.target,self.lease)
        self.assertNotEqual(self.name(),name)

    def test_legacy_linux_and_windows_namespace_remain_cleanable(self):
        self.target.server_id='11111111-1111-1111-1111-111111111111'
        self.manager().ensure(self.target,self.lease)
        self.assertEqual(self.name(),'latch-bootstrap-'+'1'*32)
        del self.target.server_id
        self.target.management_identity='latch:windows:win.test:22002'
        self.manager().ensure(self.target,self.lease)
        self.assertEqual(self.name(),'latch-bootstrap-'+uuid5(NAMESPACE_URL,self.target.management_identity).hex)

    def test_windows_actor_protocol_dispatch_keeps_secret_on_stdin_and_legacy_cleanup(self):
        target=SimpleNamespace(transports={'ssh':vars(self.target)})
        manager=WindowsAccountManager(self.gateway,self.temp.name,self.connection,runner=self.runner)
        for transport in ('ssh','rdp'):
            manager.ensure(target,dict(self.lease,transport=transport,actor_id='immutable-alice'))
            payload=json.loads(self.runner.call_args.kwargs['input'])
            self.assertEqual(payload['operation'],'ensure_'+transport)
            self.assertNotIn('transport',payload)
            self.assertEqual(payload['actor_id'],'immutable-alice')
            self.assertEqual(self.runner.call_args.kwargs['timeout'],90)
        manager.release(target,self.lease)
        self.assertEqual(json.loads(self.runner.call_args.kwargs['input'])['operation'],'release')

    def test_pins_no_tty_secret_stdin_and_cleanup_hold_on_invalid_ack(self):
        self.runner.return_value.stdout='not-json Sensitive-secret-For-stdin'
        with self.assertRaisesRegex(AccessError,'^Local account operation failed$'):
            self.manager().ensure(self.target,self.lease)
        args=self.runner.call_args.args[0]
        self.assertNotIn(self.lease['password'],' '.join(args))
        self.assertIn('StrictHostKeyChecking=yes',args);self.assertIn('BatchMode=yes',args)
        self.assertIn('-T',args)
        self.assertEqual(json.loads(self.runner.call_args.kwargs['input']),dict(self.lease,operation='ensure'))
        self.assertEqual(self.runner.call_args.kwargs['timeout'],35)
        self.assertEqual(self.gateway.cleanup.call_count,2)
        self.gateway.cleanup.assert_called_with(self.name())
        self.assertEqual(Path(self.temp.name,'management_ed25519').stat().st_mode&0o777,0o600)

    def test_invalid_endpoints_and_explicit_identity_fail_before_gateway_changes(self):
        for changed in ({'host':'-oProxyCommand=evil'},{'host':'bad host'},{'port':True},{'port':0},
                        {'host_public_key':'invalid'},{'management_identity':''},{'management_identity':'x'*1025}):
            with self.subTest(changed=changed),self.assertRaises((ValueError, AccessError)):
                self.manager().ensure(SimpleNamespace(**{**vars(self.target),**changed}),self.lease)
            self.gateway.cleanup.assert_not_called()
            self.runner.assert_not_called()

    def test_gateway_pin_rotation_rejected_and_cleanup_failure_sanitized(self):
        self.manager()
        Path(self.temp.name,'gateway_known_hosts').write_text('changed key')
        with self.assertRaisesRegex(ValueError,'host key changed'):
            self.manager()
        Path(self.temp.name,'gateway_known_hosts').unlink()
        self.gateway.cleanup.side_effect=RuntimeError('Sensitive-secret-For-stdin')
        with self.assertRaisesRegex(AccessError,'^Local management admission cleanup failed$'):
            self.manager().ensure(self.target,self.lease)
        self.runner.assert_not_called()
