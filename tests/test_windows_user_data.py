"""Windows config-drive user data is the self-contained platform bootstrap."""
import base64
import json
import io
import runpy
from unittest.mock import patch
from contextlib import redirect_stderr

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

    def test_certificate_delivery_options_are_rejected_without_output(self):
        module = runpy.run_path(str(RENDER))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profiles = root / 'profiles.json'
            output = root / 'userdata.ps1'
            profiles.write_text(json.dumps({IMAGE: PROFILE}))
            for option in ('--rdp-pfx-file', '--rdp-pfx-password-file', '--rdp-ca-file'):
                error = io.StringIO()
                with self.subTest(option=option), redirect_stderr(error):
                    with self.assertRaises(SystemExit) as raised:
                        module['main'](['--profiles', str(profiles), '--image-id', IMAGE,
                                        '--output', str(output), option, str(root / 'unused')])
                    self.assertEqual(raised.exception.code, 2)
                    self.assertFalse(output.exists())
                    self.assertIn('unrecognized arguments', error.getvalue())

    def test_target_certificate_import_is_not_a_bootstrap_profile_option(self):
        result, payload = self.render({IMAGE: dict(PROFILE, ca_certificate_path=r'C:\ProgramData\Latch\ca.cer')})
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(payload)


if __name__ == '__main__':
    unittest.main()
