"""Exercise the shipped HTTPS filter against a TLS upstream, when nginx exists."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]


def unused_port():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        return listener.getsockname()[1]


@unittest.skipUnless(shutil.which('nginx') and shutil.which('openssl'),
                     'requires nginx and openssl; also run in the gateway image')
class GatewayHTTPFilter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.root = Path(cls.directory.name)
        cls.certificate = cls.root / 'gateway.crt'
        key = cls.root / 'gateway.key'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', str(key), '-out', str(cls.certificate), '-days', '1',
                        '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost'],
                       check=True, capture_output=True)
        cls.requests = []

        class Upstream(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def do_GET(self):
                cls.requests.append(self.path)
                if self.headers.get('Upgrade') == 'websocket':
                    self.send_response(101)
                    self.send_header('Upgrade', 'websocket')
                    self.send_header('Connection', 'Upgrade')
                    self.end_headers()
                    return
                body = json.dumps({'path': self.path, 'host': self.headers.get('Host'),
                                   'scheme': self.headers.get('X-Forwarded-Proto')}).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_POST = do_GET
            do_DELETE = do_GET

            def log_message(self, *args):
                pass

        cls.upstream = ThreadingHTTPServer(('127.0.0.1', 0), Upstream)
        upstream_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        upstream_tls.load_cert_chain(str(cls.certificate), str(key))
        cls.upstream.socket = upstream_tls.wrap_socket(cls.upstream.socket, server_side=True)
        cls.thread = threading.Thread(target=cls.upstream.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = unused_port()
        config = (ROOT / 'containers/warpgate-http.conf').read_text()
        config = config.replace('/run/latch-gateway-http.pid', str(cls.root / 'nginx.pid'))
        config = config.replace('/run/latch-gateway.crt', str(cls.certificate))
        config = config.replace('/run/latch-gateway.key', str(key))
        config = config.replace('0.0.0.0:8888', f'127.0.0.1:{cls.port}')
        config = config.replace('127.0.0.1:18888', f'127.0.0.1:{cls.upstream.server_port}')
        config_path = cls.root / 'nginx.conf'
        config_path.write_text(config)
        cls.stderr = (cls.root / 'nginx.stderr').open('w+')
        cls.nginx = subprocess.Popen(['nginx', '-p', str(cls.root), '-c', str(config_path),
                                      '-g', 'daemon off;'], stderr=cls.stderr)
        # Trust this test certificate and verify its localhost identity. No TLS
        # verification exception is needed by the filter or its public client.
        cls.context = ssl.create_default_context(cafile=str(cls.certificate))
        for _ in range(100):
            if cls.nginx.poll() is not None:
                cls.stderr.seek(0)
                raise RuntimeError(f'nginx failed: {cls.stderr.read()}')
            try:
                with socket.create_connection(('127.0.0.1', cls.port), timeout=.1):
                    break
            except OSError:
                time.sleep(.02)
        else:
            raise RuntimeError('nginx did not start')

    @classmethod
    def tearDownClass(cls):
        cls.nginx.terminate()
        cls.nginx.wait(timeout=5)
        cls.upstream.shutdown()
        cls.upstream.server_close()
        cls.thread.join(timeout=5)
        cls.stderr.close()
        cls.directory.cleanup()

    def request(self, path, method='GET', headers=None):
        connection = http.client.HTTPSConnection('localhost', self.port, context=self.context,
                                                timeout=3)
        try:
            connection.request(method, path, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read() if response.status != 101 else b''
        finally:
            connection.close()

    def test_desktop_creation_metadata_and_stream_never_reach_upstream(self):
        paths = [
            '/@warpgate/api/web-desktop/sessions',
            '/@warpgate/api/web-desktop/sessions/one',
            '/@warpgate/api/web-desktop/sessions/one/stream',
            '/_warpgate/api/web-desktop/sessions/one/stream',
            '/@warpgate/api/web%2ddesktop/sessions',
            '/@warpgate/api//web-desktop/sessions',
            '/@warpgate/api/unused/../web-desktop/sessions',
        ]
        before = len(self.requests)
        for path in paths:
            for method in ('GET', 'POST', 'DELETE'):
                with self.subTest(path=path, method=method):
                    self.assertEqual(self.request(path, method)[0], 404)
            self.assertEqual(self.request(path, headers={'Upgrade': 'websocket',
                                                        'Connection': 'Upgrade'})[0], 404)
        self.assertEqual(len(self.requests), before)

    def test_admin_and_recording_requests_retain_host_and_https(self):
        for path in ('/@warpgate/admin/api/targets', '/@warpgate/api/recordings/one',
                     '/@warpgate/admin'):
            with self.subTest(path=path):
                status, body = self.request(path, headers={'Host': 'gateway.example:9201'})
                self.assertEqual(status, 200)
                data = json.loads(body)
                self.assertEqual(data, {'path': path, 'host': 'gateway.example:9201',
                                        'scheme': 'https'})

    def test_other_websocket_routes_retain_upgrade(self):
        self.assertEqual(self.request('/@warpgate/api/recordings/one/stream',
                                     headers={'Upgrade': 'websocket',
                                              'Connection': 'Upgrade'})[0], 101)


if __name__ == '__main__':
    unittest.main()
