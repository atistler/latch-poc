"""Runtime gateway policy preserves HTTPS while excluding browser desktops."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

try:
    import yaml
except ImportError:
    yaml = None

ROOT = Path(__file__).resolve().parents[1]


class GatewayRDPConfig(unittest.TestCase):
    @unittest.skipIf(yaml is None, 'PyYAML is installed in the gateway image')
    def test_existing_config_is_preserved_and_native_listener_uses_explicit_tls(self):
        spec = importlib.util.spec_from_file_location('gateway_config', ROOT / 'containers/warpgate_config.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'warpgate.yaml'
            original = {'database_url': 'sqlite:/data/db', 'http': {'listen': '0.0.0.0:8888',
                        'certificate': '/custom/http.crt', 'key': '/custom/http.key'},
                        'ssh': {'listen': '0.0.0.0:2222'}, 'recordings': {'enable': True}}
            path.write_text(yaml.safe_dump(original))
            module.configure(path)
            configured = yaml.safe_load(path.read_text())
            self.assertEqual(configured['database_url'], original['database_url'])
            self.assertEqual(configured['recordings'], original['recordings'])
            self.assertEqual(configured['ssh'], original['ssh'])
            self.assertEqual(configured['http']['listen'], '127.0.0.1:18888')
            self.assertEqual(configured['rdp']['listen'], '0.0.0.0:3389')
            self.assertTrue(configured['rdp']['enable'])
            self.assertEqual(configured['rdp']['certificate'], '/custom/http.crt')
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            module.configure(path)
            self.assertEqual(yaml.safe_load(path.read_text()), configured)
            with patch.dict('os.environ', {'LATCH_KUBERNETES_ENABLE': 'true'}):
                module.configure(path)
            kubernetes = yaml.safe_load(path.read_text())['kubernetes']
            self.assertEqual(kubernetes, {'enable': True, 'listen': '0.0.0.0:8443',
                'certificate': '/custom/http.crt', 'key': '/custom/http.key'})

    def test_http_filter_denies_browser_api_and_stream_and_keeps_upgrades(self):
        content = (ROOT / 'containers/warpgate-http.conf').read_text()
        self.assertIn('web-desktop', content)
        self.assertIn('return 404', content)
        self.assertIn('proxy_set_header Upgrade $http_upgrade', content)
        self.assertIn('proxy_set_header Host $http_host', content)
        self.assertIn('proxy_set_header X-Forwarded-Proto https', content)


if __name__ == '__main__':
    unittest.main()
