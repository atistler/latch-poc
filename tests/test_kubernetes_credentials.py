import json
import os
from pathlib import Path
import tempfile
import unittest

from latch_api.access import AccessError
from latch_api.kubernetes_credentials import TestFileCredentialProvider


class CredentialProviderTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'credentials.json'
        self.body = {'clusters': {'test': {
            'proxy': {'token': 'proxy-secret', 'expires_at': '2030-01-01T00:00:00Z'},
            'controller': {'token': 'controller-secret', 'expires_at': '2030-01-01T00:00:00Z'}}}}
        self.write()

    def write(self):
        self.path.write_text(json.dumps(self.body))
        self.path.chmod(0o600)

    def provider(self):
        return TestFileCredentialProvider(self.path, enabled=True, clock=lambda: 100)

    def test_explicit_enable_required(self):
        with self.assertRaises(ValueError):
            TestFileCredentialProvider(self.path)

    def test_reads_current_file_and_separates_purposes(self):
        provider = self.provider()
        credential = provider.credential('test', 'proxy')
        self.assertEqual(credential.token, 'proxy-secret')
        self.assertNotIn('proxy-secret', repr(credential))
        self.assertEqual(provider.credential('test', 'controller').token, 'controller-secret')
        self.body['clusters']['test']['proxy']['token'] = 'renewed-secret'
        self.write()
        self.assertEqual(provider.credential('test', 'proxy').token, 'renewed-secret')

    def test_rejects_expired_missing_or_malformed_credentials_without_secret_in_error(self):
        valid = self.body['clusters']['test']['proxy'].copy()
        for change in ({'expires_at': '1970-01-01T00:00:01Z'},
                       {'expires_at': '2030-01-01T00:00:00'},
                       {'token': 'secret\nheader'}, {'token': ''}):
            with self.subTest(change=change):
                self.body['clusters']['test']['proxy'] = {**valid, **change}
                self.write()
                with self.assertRaises(AccessError) as error:
                    self.provider().credential('test', 'proxy')
                self.assertNotIn('secret', str(error.exception))
        with self.assertRaises(AccessError):
            self.provider().credential('unknown', 'proxy')

    def test_rejects_loose_permissions_and_symlinks(self):
        self.path.chmod(0o644)
        with self.assertRaises(AccessError):
            self.provider().credential('test', 'proxy')
        self.path.chmod(0o600)
        link = self.path.with_name('link')
        os.symlink(self.path, link)
        with self.assertRaises(AccessError):
            TestFileCredentialProvider(link, enabled=True).credential('test', 'proxy')
