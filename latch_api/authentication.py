"""Target authentication strategies and their supported transport options.

These describe gateway-to-target authentication. Actor authentication to Latch
and client authentication to the gateway remain separate boundaries.
"""
from dataclasses import dataclass, field

from latch_api.access import AccessError


@dataclass(frozen=True)
class CertificateSSH:
    backend: str = 'latch-openbao'
    mount: str = 'ssh-client-signer'
    role: str = 'latch-warpgate'

    def options(self, api):
        backends = [item for item in api.request('GET', '/secret-backends')
                    if item['name'] == self.backend]
        if len(backends) != 1:
            raise AccessError('Warpgate SSH signing backend is not configured')
        health = api.request('POST', '/secret-backends/' + backends[0]['id'] + '/health')
        if health and health.get('error'):
            raise AccessError('Warpgate SSH signing backend is unavailable')
        return {'kind': 'Certificate', 'backend': self.backend, 'mount': self.mount, 'role': self.role}


@dataclass(frozen=True)
class TacacsSSH:
    """A leased LDAP credential presented over SSH to a TACACS+-backed device."""
    password: str = field(repr=False)

    def options(self, api=None):
        if not isinstance(self.password, str) or not self.password:
            raise AccessError('A temporary directory credential is required')
        return {'kind': 'Password', 'password': self.password}


@dataclass(frozen=True)
class TemporaryPasswordRDP:
    password: str = field(repr=False)

    def options(self):
        if not isinstance(self.password, str) or not 24 <= len(self.password) <= 128:
            raise AccessError('A temporary RDP credential is required')
        return {'kind': 'Password', 'password': self.password}


def ssh_options(endpoint, username, authentication, *, api=None):
    if not isinstance(authentication, (CertificateSSH, TacacsSSH)):
        raise AccessError('Authentication strategy does not support SSH')
    return {'kind': 'Ssh', 'host': endpoint['host'], 'port': endpoint['port'],
            'username': username, 'allow_insecure_algos': False,
            'auth': authentication.options(api)}


def rdp_options(endpoint, username, authentication):
    if not isinstance(authentication, TemporaryPasswordRDP):
        raise AccessError('Authentication strategy does not support RDP')
    # The pinned RDP implementation negotiates NLA/CredSSP; bootstrap requires
    # NLA server-side. TLS destination matching uses endpoint.host, with native
    # gateway system roots. There is deliberately no insecure option here.
    return {'kind': 'Rdp', 'host': endpoint['host'], 'port': endpoint['port'],
            'username': username, 'domain': None, 'kdc_url': None,
            'verify_tls': True, 'tls_security': 'Tls12', 'compression': 'remotefx',
            'interactive_logon': False,
            'auth': authentication.options()}
