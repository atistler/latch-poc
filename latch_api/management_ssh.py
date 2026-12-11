"""OS-neutral pinned SSH transport for protected local-account helpers."""
from dataclasses import asdict, is_dataclass
import json
import ipaddress
import re
import os
from pathlib import Path
import subprocess
import threading
from types import SimpleNamespace
from uuid import UUID, NAMESPACE_URL, uuid5

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from latch_api.access import AccessError, validate_public_key


def _validate_endpoint(endpoint):
    host = endpoint.get('host')
    if not isinstance(host, str) or not host or len(host) > 253:
        raise ValueError('Invalid management SSH hostname or IP address')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                   for label in host.rstrip('.').split('.')):
            raise ValueError('Invalid management SSH hostname or IP address') from None
    if type(endpoint.get('port')) is not int or not 1 <= endpoint['port'] <= 65535:
        raise ValueError('Invalid management SSH port')
    validate_public_key(endpoint.get('host_public_key'))


class GatewayAccountManager:
    platform = 'Local'
    operation_timeout = 35
    def __init__(self, gateway, directory, connection, *, runner=subprocess.run):
        _validate_endpoint(connection)
        self.gateway, self.runner = gateway, runner
        self.directory = Path(directory)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory.chmod(0o700)
        self.connection = dict(connection)
        self.lock = threading.RLock()
        self.key_file = self.directory / 'management_ed25519'
        if not self.key_file.exists():
            key = Ed25519PrivateKey.generate()
            with open(self.key_file, 'xb', opener=lambda p, f: os.open(p, f, 0o600)) as stream:
                stream.write(key.private_bytes(serialization.Encoding.PEM,
                             serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()))
        self.key_file.chmod(0o600)
        key = serialization.load_ssh_private_key(self.key_file.read_bytes(), password=None)
        self.public_key = key.public_key().public_bytes(serialization.Encoding.OpenSSH,
                                                       serialization.PublicFormat.OpenSSH).decode()
        self.known_hosts = self.directory / 'gateway_known_hosts'
        expected = 'latch-management-gateway ' + connection['host_public_key'].strip() + '\n'
        if self.known_hosts.exists() and self.known_hosts.read_text() != expected:
            raise ValueError('Management gateway host key changed; review before replacing its pin')
        descriptor = os.open(self.known_hosts, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(expected)

    def ensure(self, target, lease):
        self._operate('ensure', target, lease)

    def release(self, target, lease):
        self._operate('release', target, lease)

    def _management_target(self, target):
        return target

    def _helper_rejection(self, operation, response):
        """Map a structured rejection to a safe, locally defined error, if known."""
        return None

    def _admission_name(self, target):
        """Keep resource names stable so interrupted admissions are recoverable.

        A real infrastructure server UUID retains its deployed bootstrap name.
        An explicit management_identity is an opaque stable namespace, not a
        fabricated infrastructure coordinate. Endpoint-only targets need no UUID.
        """
        if hasattr(target, 'management_identity'):
            identity = target.management_identity
            if (not isinstance(identity, str) or not identity or len(identity) > 1024
                    or any(ord(character) < 32 or ord(character) == 127 for character in identity)):
                raise ValueError('Invalid stable management identity')
            suffix = uuid5(NAMESPACE_URL, identity).hex
        elif getattr(target, 'server_id', None) is not None:
            suffix = UUID(target.server_id).hex
        else:
            identity = 'latch:management:ssh:' + json.dumps(
                [target.host.lower(), target.port], separators=(',', ':'))
            suffix = uuid5(NAMESPACE_URL, identity).hex
        return 'latch-bootstrap-' + suffix

    def _operate(self, operation, target, lease):
        target = self._management_target(target)
        _validate_endpoint(vars(target) if not is_dataclass(target) else asdict(target))
        name = self._admission_name(target)
        values = asdict(target) if is_dataclass(target) else vars(target).copy()
        values['username'] = 'latch'
        with self.lock:
            rejection = None
            try:
                # Stable management names make interrupted admissions
                # discoverable and removable on the next retry.
                self.gateway.cleanup(name)
                self.gateway.provision_management(name, SimpleNamespace(**values), self.public_key)
                arguments = ['ssh', '-F', '/dev/null', '-T', '-i', str(self.key_file),
                             '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes',
                             '-o', 'StrictHostKeyChecking=yes', '-o', 'HostKeyAlias=latch-management-gateway',
                             '-o', 'UserKnownHostsFile=' + str(self.known_hosts),
                             '-o', 'GlobalKnownHostsFile=/dev/null', '-o', 'ConnectTimeout=10',
                             '-p', str(self.connection['port']),
                             name + ':' + name + '@' + self.connection['host']]
                result = self.runner(arguments, input=json.dumps(dict(lease, operation=operation)),
                                     capture_output=True, text=True, timeout=self.operation_timeout, check=False)
                if result.returncode:
                    raise ValueError('Account helper did not acknowledge operation')
                response = json.loads(result.stdout)
                rejection = self._helper_rejection(operation, response)
                if response.get('ok') is not True and rejection is None:
                    raise ValueError('Account helper did not acknowledge operation')
            except Exception:
                raise AccessError(self.platform + ' account operation failed') from None
            finally:
                try:
                    self.gateway.cleanup(name)
                except Exception:
                    raise AccessError(self.platform + ' management admission cleanup failed') from None
            if rejection is not None:
                raise rejection
            return response
