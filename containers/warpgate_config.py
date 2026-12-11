#!/usr/bin/env python3
"""Apply the lab's native RDP policy to an existing Warpgate configuration.

0.31.1 schema: warpgate-common/src/config/mod.rs RdpConfig. There is no
browser-desktop disable setting; the adjacent HTTPS filter denies those routes.
"""
import os
from pathlib import Path
import sys
import tempfile

import yaml


def configure(path, runtime_directory=None):
    path = Path(path)
    config = yaml.safe_load(path.read_text())
    if not isinstance(config, dict) or not isinstance(config.get('http'), dict):
        raise RuntimeError('Warpgate configuration must contain HTTP TLS settings')
    http = config['http']
    certificate, key = http.get('certificate'), http.get('key')
    if not certificate or not key:
        raise RuntimeError('Native RDP requires configured gateway TLS certificate and key')
    # The unfiltered HTTP API must never listen on a container network address.
    http['listen'] = '127.0.0.1:18888'
    config['rdp'] = {**config.get('rdp', {}), 'enable': True, 'listen': '0.0.0.0:3389',
                     'certificate': certificate, 'key': key}
    if os.environ.get('LATCH_KUBERNETES_ENABLE') == 'true':
        config['kubernetes'] = {**config.get('kubernetes', {}), 'enable': True,
            'listen': '0.0.0.0:8443', 'certificate': certificate, 'key': key}
    descriptor, temporary = tempfile.mkstemp(prefix='.warpgate.', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            yaml.safe_dump(config, stream, sort_keys=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    # Reuse exactly the existing ingress identity, including operator TLS paths.
    if runtime_directory is None:
        return
    for destination, source in (('latch-gateway.crt', certificate), ('latch-gateway.key', key)):
        link = Path(runtime_directory) / destination
        if link.is_symlink():
            link.unlink()
        elif link.exists():
            raise RuntimeError('Unexpected gateway TLS runtime file')
        # Warpgate resolves paths relative to its config directory.
        link.symlink_to((path.parent / source).resolve())


if __name__ == '__main__':
    configure(Path(sys.argv[1]), '/run')
