"""Explicit lab setup stays outside grants and always releases its setup path."""
import contextlib
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import lab_cli
import windows_lab
from latch_api import windows_lab as remote
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


class WindowsLabCLI(unittest.TestCase):
    def certificate(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, '192.0.2.1')])
        return x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1).not_valid_before(datetime.now(timezone.utc)).not_valid_after(datetime.now(timezone.utc)+timedelta(days=1)).sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()

    def test_dispatch_requires_explicit_target_and_lima(self):
        with patch.object(lab_cli.access, 'backend', return_value='lima'), patch.object(lab_cli.access, 'settings', return_value={}), patch.object(windows_lab, 'enable_rdp') as enable:
            lab_cli.main(['windows-enable-rdp', '--target', 'windows'])
            enable.assert_called_once_with('windows', {})
        for args in (['windows-enable-rdp'], ['status','--target','windows']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                lab_cli.main(args)
        with patch.object(lab_cli.access, 'backend', return_value='legacy'), self.assertRaisesRegex(RuntimeError,'Lima'):
            lab_cli.main(['windows-enable-rdp','--target','windows'])

    def test_setup_restarts_api_and_persists_public_trust(self):
        run=Mock(side_effect=[SimpleNamespace(stdout='server-api\n'),SimpleNamespace(),SimpleNamespace(returncode=0,stdout=self.certificate()),SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),SimpleNamespace()])
        with patch('server_integration.compose', side_effect=lambda args,options:args), patch.object(windows_lab.subprocess,'run',run), contextlib.redirect_stdout(io.StringIO()):
            windows_lab.enable_rdp('windows', {})
        calls=run.call_args_list[1:]
        self.assertEqual(calls[0].args[0],['stop','server-api'])
        self.assertEqual(json.loads(calls[1].kwargs['input']),{'target':'windows'})
        self.assertIn('latch_api.windows_lab',calls[1].args[0])
        self.assertIn('windows-rdp-ca',calls[2].args[0][-1])
        self.assertEqual(calls[-1].args[0],['up','-d','--no-deps','--wait','server-api'])

    def test_failures_restart_api_and_hide_remote_text(self):
        for response in (SimpleNamespace(returncode=1,stdout='secret',stderr='secret'),SimpleNamespace(returncode=0,stdout='secret')):
            run=Mock(side_effect=[SimpleNamespace(stdout='server-api\n'),SimpleNamespace(),response,SimpleNamespace()])
            with patch('server_integration.compose',side_effect=lambda args,options:args),patch.object(windows_lab.subprocess,'run',run), self.assertRaises((RuntimeError,ValueError)) as caught:
                windows_lab.enable_rdp('windows',{})
            self.assertNotIn('secret',str(caught.exception))
            self.assertEqual(run.call_args_list[-1].args[0],['up','-d','--no-deps','--wait','server-api'])

    def test_invalid_target_is_rejected_before_stopping_services(self):
        with patch.object(windows_lab.subprocess,'run') as run, self.assertRaises(ValueError):
            windows_lab.enable_rdp('windows;echo secret',{})
        run.assert_not_called()


class WindowsLabRemote(unittest.TestCase):
    def test_management_network_cleanup_on_remote_failure(self):
        target=Mock()
        target.network_path.return_value=SimpleNamespace(strategy='neutron_dnat')
        target.transports={'rdp':{'host':'192.0.2.1'}}
        manager=Mock()
        manager._operate.side_effect=RuntimeError('private')
        network=Mock()
        with tempfile.TemporaryDirectory() as temporary:
            directory=Path(temporary)
            (directory/'inventory.json').write_text('{}')
            (directory/'openstack.json').write_text('{}')
            with patch.object(remote,'migrate_inventory',return_value={'targets':{'windows':{'target_type':'windows'}},'management_gateway':{}}),patch.object(remote,'WindowsTarget',return_value=target),patch.object(remote,'OpenStackNetwork'),patch.object(remote,'NetworkAccess',return_value=network),patch.object(remote,'Api',return_value=SimpleNamespace(request=lambda *args:{'items':[]})),patch.object(remote,'ServerGateway'),patch.object(remote,'WindowsAccountManager',return_value=manager),self.assertRaises(RuntimeError):
                remote.enable('windows',directory,directory)
        network.ensure.assert_called_once_with(target.network_path.return_value)
        network.remove.assert_called_once_with(target.network_path.return_value)
        manager._operate.assert_called_once_with('enable_rdp',target,{'name':'192.0.2.1','port':3389})

    def test_outstanding_grants_prevent_any_network_or_account_change(self):
        import sqlite3
        target=Mock()
        target.network_path.return_value=SimpleNamespace(strategy='neutron_dnat')
        with tempfile.TemporaryDirectory() as temporary:
            directory=Path(temporary)
            (directory/'inventory.json').write_text('{}')
            with sqlite3.connect(directory/'windows.sqlite') as connection:
                connection.execute('CREATE TABLE windows_grants(state TEXT)')
                connection.execute("INSERT INTO windows_grants VALUES ('cleanup_pending')")
            with patch.object(remote,'migrate_inventory',return_value={'targets':{'windows':{'target_type':'windows'}}}),patch.object(remote,'WindowsTarget',return_value=target),patch.object(remote,'NetworkAccess') as network,self.assertRaisesRegex(ValueError,'Revoke all'):
                remote.enable('windows',directory,directory)
            network.assert_not_called()

    @unittest.skipUnless(shutil.which('pwsh'), 'PowerShell is required')
    def test_home_edition_returns_actionable_allowlisted_error_before_modification(self):
        command=". ./scripts/windows/enable-rdp.ps1; function Get-CimInstance {param($ClassName);if($ClassName -eq 'Win32_OperatingSystem'){return [pscustomobject]@{ProductType=1;BuildNumber=26100;OperatingSystemSKU=101}};return [pscustomobject]@{DomainRole=1}}; Enable-LatchLabRdp -Name 192.0.2.1 -Port3389 -PolicyPath unused | ConvertTo-Json -Compress"
        command=command.replace('-Port3389','-Port 3389')
        result=subprocess.run(['pwsh','-NoProfile','-Command',command],capture_output=True,text=True,check=True)
        self.assertEqual(json.loads(result.stdout),{'ok':False,'error':'rdp_unsupported_edition'})

    @unittest.skipUnless(shutil.which('pwsh'), 'PowerShell is required')
    def test_lab_operation_requires_explicit_installed_protected_helper(self):
        command = r'''        . ./scripts/windows/accounts.ps1
        $script:checked=@()
        function Assert-LatchRdpNoReparse {param($Path);$script:checked+=,$Path;throw 'No lab helper installed'}
        $reader=[IO.StringReader]::new('{"operation":"enable_rdp","name":"192.0.2.1","port":3389}')
        try { Invoke-LatchRdpAccountHelper -InputReader $reader;throw 'Unexpected success' }
        catch { if ($_.Exception.Message -ne 'RDP account operation rejected or incomplete.') {throw} }
        if ($script:checked.Count -ne 1 -or -not $script:checked[0].EndsWith('enable-rdp.ps1')) {throw 'Opt-in helper must be checked first'}
        foreach ($json in @('{"operation":"enable_rdp","name":"192.0.2.1","port":0}',
          '{"operation":"enable_rdp","name":"192.0.2.1","port":3389,"source":"0.0.0.0/0"}',
          '{"operation":"enable_rdp","name":"x;bad","port":3389}')) {
            $rejected=$false
            try { Assert-LatchRdpRequest (ConvertFrom-LatchRdpRequest $json) } catch {$rejected=$true}
            if (-not $rejected) {throw 'Untrusted setup field accepted'}
        }
        '''
        subprocess.run(['pwsh','-NoProfile','-Command',command],capture_output=True,text=True,check=True)

    @unittest.skipUnless(shutil.which('pwsh'), 'PowerShell is required')
    def test_security_configuration_uses_wmi_methods_and_checks_return_codes(self):
        command = r'''        . ./scripts/windows/enable-rdp.ps1
        $script:calls=@()
        $script:failure=$false
        function Invoke-CimMethod {param($InputObject,$MethodName,$Arguments)
            $script:calls+=,$MethodName
            return @{ReturnValue=$(if($script:failure){5}else{0})}
        }
        function Set-CimInstance {param([Parameter(ValueFromPipeline)]$InputObject,$Property)
            if ($Property.Count -ne 1 -or $Property.SSLCertificateSHA1Hash -ne 'thumb') {throw 'Tried to set read-only security properties'}
        }
        Set-LatchLabRdpSecurity -Listener @{Name='RDP-tcp'} -Thumbprint thumb
        if (($script:calls -join ',') -ne 'SetEncryptionLevel,SetSecurityLayer,SetUserAuthenticationRequired') {throw 'Missing security provider methods'}
        $script:failure=$true
        $rejected=$false
        try {Set-LatchLabRdpSecurity -Listener @{} -Thumbprint thumb} catch {$rejected=$true}
        if(-not $rejected){throw 'Ignored provider security error'}
        '''
        subprocess.run(['pwsh','-NoProfile','-Command',command],capture_output=True,text=True,check=True)

    def test_gateway_quiescence_ignores_only_empty_admin_http_control_sessions(self):
        control={'protocol':'HTTP','username':'admin','target_sessions':[]}
        api=Mock()
        api.request.return_value={'items':[control]}
        remote.require_quiescent_gateway(api)
        for session in (
            dict(control,protocol='SSH'), dict(control,protocol='RDP'),
            dict(control,username='alice'), dict(control,target_sessions=[{'target':{'name':'actor-target'}}]),
            {'protocol':'HTTP','username':'admin'}, dict(control,target_sessions=None),
            {'protocol':None,'username':'admin','target_sessions':[]},
        ):
            with self.subTest(session=session):
                api.request.return_value={'items':[session]}
                with self.assertRaisesRegex(ValueError,'Close all gateway target sessions'):
                    remote.require_quiescent_gateway(api)

    def test_gateway_quiescence_checks_sessions_after_a_full_page_of_control_sessions(self):
        control={'protocol':'http','username':'admin','target_sessions':[]}
        for tail,blocked in (([],False),([control],False),([dict(control,protocol='SSH')],True)):
            with self.subTest(blocked=blocked,tail=tail):
                api=Mock()
                api.request.side_effect=[{'items':[control]*100},{'items':tail}]
                if blocked:
                    with self.assertRaisesRegex(ValueError,'Close all gateway target sessions'):
                        remote.require_quiescent_gateway(api)
                else:
                    remote.require_quiescent_gateway(api)
                self.assertEqual([call.args[1] for call in api.request.call_args_list],[
                    '/sessions?active_only=true&limit=100&offset=0',
                    '/sessions?active_only=true&limit=100&offset=100'])

    def test_gateway_quiescence_fails_closed_for_invalid_or_unending_pagination(self):
        control={'protocol':'http','username':'admin','target_sessions':[]}
        for items in (None, {}, [control]*101, [control]*100):
            with self.subTest(items_type=type(items)):
                api=Mock()
                api.request.return_value={'items':items}
                with self.assertRaisesRegex(ValueError,'verifying gateway|verify gateway'):
                    remote.require_quiescent_gateway(api)
                self.assertLessEqual(api.request.call_count,100)
