"""Windows platform policy is delivered by Nova, never selected by tenant metadata."""
import base64
import gzip
import json
import os
from pathlib import Path
import shutil
import re
import subprocess
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient

from latch_api.app import create_app
from latch_common.windows import WINDOWS_VENDOR_HEADER, render_windows, validate_windows_profiles

ROOT = Path(__file__).resolve().parents[1]
IMAGE = 'bfdf2d3c-e1ad-4218-bcad-5cd1f950a2df'


def profile():
    return {'account_name': 'latch_access',
            'ssh_ca_public_key': 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA',
            'gateway_sources': ['192.0.2.10/32'],
            'management_sources': ['192.0.2.20/32']}


class WindowsVendorData(unittest.TestCase):
    def test_new_windows_profile_has_no_standing_actor_account(self):
        current=profile()
        current.pop('account_name')
        self.assertEqual(validate_windows_profiles({IMAGE: current})[IMAGE], current)
        self.assertTrue(render_windows(current, 'temporary-accounts').startswith(WINDOWS_VENDOR_HEADER))

    def test_legacy_rdp_identity_fields_are_optional_and_validated_when_present(self):
        for legacy in ({'rdp_dns_name': 'win.example.test'},
                       {'rdp_certificate_thumbprint': 'A' * 40},
                       {'rdp_dns_name': 'win.example.test', 'rdp_certificate_thumbprint': 'A' * 40}):
            current = dict(profile(), **legacy)
            self.assertEqual(validate_windows_profiles({IMAGE: current})[IMAGE], current)

    def setUp(self):
        self.context = {'instance-id': '13fdcc3d-0b86-4cc7-a460-13143ea2267e',
                        'project-id': 'd0c0b9f5-1426-4702-9ee7-1c485adc7490', 'image-id': IMAGE}

    def test_operator_image_profile_returns_powershell_without_ca_dependency_or_secrets(self):
        bao = Mock(public_ca=AsyncMock(side_effect=AssertionError('Windows must not need Linux CA')))
        client = TestClient(create_app(bao=bao, windows_profiles={IMAGE: profile()}))
        response = client.post('/v1/vendor-data', json=self.context)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload.startswith(WINDOWS_VENDOR_HEADER))
        self.assertIn('Invoke-LatchWindowsBootstrap', payload)
        self.assertNotIn('Upstream-Password-Do-Not-Embed', payload)
        self.assertNotIn('Read-Host', payload.split('# LATCH VENDOR WRAPPER', 1)[1])
        bao.public_ca.assert_not_called()
        changed = dict(self.context, metadata={'profile': 'root', 'account_name': 'Administrator',
                                             'credential_file': 'tenant-secret'},
                       **{'user-data': '#ps1_sysnative\nWrite-Output tenant-secret'})
        self.assertEqual(client.post('/v1/vendor-data', json=changed).json(), payload)

    def test_tenant_metadata_cannot_select_windows_profile(self):
        bao = Mock(public_ca=AsyncMock(return_value=('ssh-ed25519 trusted', 'SHA256:test')))
        client = TestClient(create_app(bao=bao, windows_profiles={IMAGE: profile()}))
        context = dict(self.context, **{'image-id': '4e45b3f9-5ac2-4d54-80cd-d842f23590be'},
                       metadata={'os_type': 'windows', 'image-id': IMAGE, 'profile': IMAGE})
        self.assertTrue(client.post('/v1/vendor-data', json=context).json().startswith('#cloud-config\n'))
        bao.public_ca.assert_awaited_once()

    def test_untrusted_or_incomplete_profiles_fail_before_delivery(self):
        changes = [{'password': 'Upstream-Password-Do-Not-Embed'}, {'account_name': 'Administrator'}, {'account_name': 'Latch_Access'},
                   {'credential_file': r'C:\Users\Public\secret'}, {'ssh_ca_public_key': 'not a public key'}, {'ssh_ca_public_key':'ssh-ed25519 invalid'}, {'management_sources': []}, {'gateway_sources': ['0.0.0.0/0']},
                   {'gateway_sources': ['Any']}, {'rdp_certificate_thumbprint': 'invalid'},
                   {'rdp_dns_name': "win'; Invoke-Evil"}, {'gateway_sources': []}]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_windows_profiles({IMAGE: dict(profile(), **change)})
        with self.assertRaises(ValueError):
            validate_windows_profiles({'not-an-image-id': profile()})

    def test_environment_file_is_validated_at_startup_and_explicit_empty_disables_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'profiles.json'
            path.write_text(json.dumps({IMAGE: profile()}))
            with patch.dict('os.environ', {'LATCH_WINDOWS_PROFILES_FILE': str(path)}):
                client = TestClient(create_app())
                self.assertTrue(client.post('/v1/vendor-data', json=self.context).json().startswith(WINDOWS_VENDOR_HEADER))
                path.write_text('{"invalid": {}}')
                with self.assertRaises(ValueError):
                    create_app()
                create_app(windows_profiles={})

    def test_self_contained_rendered_powershell_parses(self):
        executable = shutil.which('pwsh')
        if not executable:
            self.skipTest('PowerShell parser is unavailable')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'vendor.ps1'
            path.write_text(render_windows(profile(), 'openbao-v1'))
            parser = ('$tokens=$null; $errors=$null; '
                      '[System.Management.Automation.Language.Parser]::ParseFile($args[0], [ref]$tokens, [ref]$errors) | Out-Null; '
                      'if ($errors.Count) { $errors | ForEach-Object { $_.Message }; exit 1 }')
            # Use an environment variable because -Command positional arguments
            # have different parsing rules between PowerShell versions.
            parser = parser.replace('$args[0]', '$env:LATCH_WINDOWS_VENDOR_SCRIPT')
            result = subprocess.run([executable, '-NoProfile', '-NonInteractive', '-Command', parser],
                                    cwd=directory,
                                    env=dict(os.environ, LATCH_WINDOWS_VENDOR_SCRIPT=str(path)),
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_renderer_embeds_the_same_bootstrap_used_by_operators(self):
        payload = render_windows(profile(), 'openbao-v1')
        encoded = re.search(r"Expand-LatchScript '([A-Za-z0-9+/=]+)'", payload)[1]
        self.assertEqual(gzip.decompress(base64.b64decode(encoded)), (ROOT / 'scripts/windows/bootstrap.ps1').read_bytes())

    @unittest.skipUnless(shutil.which('pwsh'), 'PowerShell is required to execute the vendor wrapper')
    def test_wrapper_calls_shared_ca_bootstrap_and_embeds_helper_without_password_input(self):
        bootstrap = r'''param()
function Assert-LatchWindowsServer { param($OperatingSystem,$ComputerSystem) }
function Assert-LatchProtectedPath { param($Path) }
function Invoke-LatchWindowsBootstrap {
    if (-not $SshCaPublicKey.StartsWith('ssh-ed25519 ') -or -not $HelperScript) { throw 'CA and helper required' }
    if (Get-Variable AccountPassword -ErrorAction SilentlyContinue) { throw 'No supplied local account password allowed' }
    New-Item -ItemType Directory -Path (Join-Path $env:ProgramData 'Latch') -Force | Out-Null
    @{account=$AccountName;gateway=$GatewaySources;management=$ManagementSources} |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $env:ProgramData 'observed.json')
}
'''
        preamble = 'function Get-CimInstance { param($ClassName) return @{} }\n'
        with patch('latch_common.windows.Path.read_bytes', return_value=bootstrap.encode()):
            payload = render_windows(profile(), 'openbao-v1')
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); path=root/'vendor.ps1'; path.write_text(preamble+payload)
            result=subprocess.run([shutil.which('pwsh'),'-NoProfile','-NonInteractive','-File',str(path)],
                                  cwd=root,env=dict(os.environ,ProgramData=str(root),TMPDIR=directory),
                                  capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual(result.stdout,'')
            observed=json.loads((root/'observed.json').read_text(encoding='utf-8-sig'))
            self.assertEqual(observed,{'account':'latch_access','gateway':['192.0.2.10/32'],
                'management':['192.0.2.20/32']})
            self.assertEqual(json.loads((root/'Latch/bootstrap.json').read_text(encoding='utf-8-sig')),
                             {'schema_version':1,'profile_revision':'openbao-v1'})


if __name__ == '__main__':
    unittest.main()
