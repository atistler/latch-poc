"""Windows config-drive user data is the self-contained platform bootstrap."""
import base64
import json
import io
import ipaddress
import os
import runpy
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from contextlib import redirect_stderr, redirect_stdout

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from latch_common.windows import render_windows

ROOT = Path(__file__).resolve().parents[1]
RENDER = ROOT / 'scripts/windows/render-user-data.py'
IMAGE = 'bfdf2d3c-e1ad-4218-bcad-5cd1f950a2df'
PROFILE = {'account_name': 'latch_access',
           'ssh_ca_public_key': 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA',
           'gateway_sources': ['192.0.2.10/32'], 'management_sources': ['192.0.2.20/32'], 'rdp_dns_name': 'win.example.test',
           'rdp_certificate_thumbprint': 'A' * 40}


class WindowsUserData(unittest.TestCase):
    def render(self, profiles, image=IMAGE, revision='openbao-v1', existing=False):
        self.assertTrue(RENDER.exists(), 'Windows config-drive renderer is required')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile_path = root / 'profiles.json'
            profile_path.write_text(json.dumps(profiles))
            output = root / 'user-data.ps1'
            if existing:
                output.write_text('existing provisioning data')
            result = subprocess.run([sys.executable, str(RENDER), '--profiles', str(profile_path),
                                     '--image-id', image, '--revision', revision, '--output', str(output)],
                                    capture_output=True, text=True, timeout=10)
            return result, output.read_text() if output.exists() else None

    def test_config_drive_payload_is_the_same_self_contained_platform_bootstrap(self):
        result, payload = self.render({IMAGE: PROFILE})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload, render_windows(PROFILE, 'openbao-v1'))
        self.assertNotIn('169.254.169.254', payload)
        self.assertIn('Invoke-LatchWindowsBootstrap', payload)

    def test_unmapped_image_and_invalid_profile_fail_without_output(self):
        cases = [({}, IMAGE), ({IMAGE: PROFILE}, 'not-an-image-id'),
                 ({IMAGE: dict(PROFILE, password='DO-NOT-EXPOSE')}, IMAGE)]
        for profiles, image in cases:
            with self.subTest(image=image, mapped=bool(profiles)):
                result, payload = self.render(profiles, image)
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(payload)
                self.assertNotIn('DO-NOT-EXPOSE', result.stdout + result.stderr)

    def test_invalid_revision_fails_without_output(self):
        result, payload = self.render({IMAGE: PROFILE}, revision='invalid revision')
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(payload)

    def test_existing_output_is_preserved(self):
        result, payload = self.render({IMAGE: PROFILE}, existing=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(payload, 'existing provisioning data')

    def test_nova_encoded_limit_rejects_oversized_payload_before_creating_file(self):
        module = runpy.run_path(str(RENDER))
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); profiles=root/'profiles.json'; output=root/'userdata.ps1'
            profiles.write_text(json.dumps({IMAGE: PROFILE}))
            with patch.dict(module['main'].__globals__, render_windows=lambda *a, **kw: 'x'*49150):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                    module['main'](['--profiles',str(profiles),'--image-id',IMAGE,'--output',str(output)])
            self.assertEqual(raised.exception.code, 2)
            self.assertFalse(output.exists())

    def test_pfx_certificate_delivery_checks_identity_and_rejects_exposed_passphrase(self):
        module = runpy.run_path(str(RENDER))
        now=datetime.now(timezone.utc)
        ca_key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        ca_name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'Acceptance CA')])
        ca=(x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
            .serial_number(1).not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=True,path_length=None),True).sign(ca_key,hashes.SHA256()))
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        leaf=(x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'unused')]))
              .issuer_name(ca_name).public_key(key.public_key()).serial_number(2)
              .not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=1))
              .add_extension(x509.SubjectAlternativeName([x509.DNSName('win.example.test'), x509.IPAddress(ipaddress.ip_address('100.64.10.121'))]),False)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False).sign(ca_key,hashes.SHA256()))
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); pfx=root/'rdp.pfx'; password=root/'password'; ca_file=root/'ca.pem'
            pfx.write_bytes(pkcs12.serialize_key_and_certificates(b'rdp',key,leaf,[ca],serialization.BestAvailableEncryption(b'Pfx-only-passphrase')))
            password.write_text('Pfx-only-passphrase'); pfx.chmod(0o600); password.chmod(0o600)
            ca_file.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
            expected=leaf.fingerprint(hashes.SHA1()).hex().upper()
            bundle=module['load_rdp_certificate'](pfx,password,ca_file,dict(PROFILE,rdp_certificate_thumbprint=expected))
            self.assertEqual(base64.b64decode(bundle['pfx']),pfx.read_bytes())
            self.assertEqual(base64.b64decode(bundle['password']),b'Pfx-only-passphrase')
            for changed in ({'rdp_dns_name':'wrong.example.test'},{'rdp_certificate_thumbprint':'A'*40}):
                with self.assertRaisesRegex(ValueError,'RDP certificate'):
                    module['load_rdp_certificate'](pfx,password,ca_file,{**PROFILE,'rdp_certificate_thumbprint':expected,**changed})
            module['load_rdp_certificate'](pfx,password,ca_file,dict(PROFILE,rdp_dns_name='100.64.10.121',rdp_certificate_thumbprint=expected))
            with self.assertRaisesRegex(ValueError,'RDP certificate'):
                module['load_rdp_certificate'](pfx,password,ca_file,dict(PROFILE,rdp_dns_name='100.64.10.122',rdp_certificate_thumbprint=expected))
            profiles=root/'profiles.json'; output=root/'userdata.ps1'
            profiles.write_text(json.dumps({IMAGE:dict(PROFILE,rdp_dns_name='100.64.10.121',rdp_certificate_thumbprint=expected)}))
            with redirect_stdout(io.StringIO()):
                module['main'](['--profiles',str(profiles),'--image-id',IMAGE,'--output',str(output),
                                '--rdp-pfx-file',str(pfx),'--rdp-pfx-password-file',str(password),'--rdp-ca-file',str(ca_file)])
            self.assertEqual(output.stat().st_mode & 0o777,0o600)
            self.assertLessEqual(len(base64.b64encode(output.read_bytes())),65535)
            self.assertNotIn('Pfx-only-passphrase', output.read_text())
            password.chmod(0o644)
            with self.assertRaisesRegex(ValueError,'protected'):
                module['load_rdp_certificate'](pfx,password,ca_file,dict(PROFILE,rdp_certificate_thumbprint=expected))


if __name__ == '__main__':
    unittest.main()
