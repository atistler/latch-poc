"""Authentication builders keep transport and target authentication independent."""
import unittest
from unittest.mock import Mock

from latch_api.access import AccessError
from latch_api.authentication import CertificateSSH, TacacsSSH, TemporaryPasswordRDP, ssh_options, rdp_options


class AuthenticationStrategies(unittest.TestCase):
    def test_certificate_authentication_checks_signer_and_never_contains_password(self):
        api = Mock()
        api.request.side_effect = [[{'id': 'b', 'name': 'signer'}], {}]
        options = ssh_options({'host': 'target', 'port': 22}, 'alice',
                              CertificateSSH('signer', 'ssh-client-signer', 'actor'), api=api)
        self.assertEqual(options['auth'], {'kind': 'Certificate', 'backend': 'signer',
                                          'mount': 'ssh-client-signer', 'role': 'actor'})
        self.assertEqual(options['username'], 'alice')
        self.assertNotIn('password', str(options))
        api.request.side_effect = [[], {}]
        with self.assertRaises(AccessError):
            ssh_options({'host': 'target', 'port': 22}, 'alice', CertificateSSH('signer', 'm', 'r'), api=api)

    def test_tacacs_and_rdp_passwords_are_hidden_in_representations_and_transport_bound(self):
        tacacs = TacacsSSH('temporary-directory-password')
        desktop = TemporaryPasswordRDP('a-distinct-temporary-desktop-password')
        self.assertNotIn('temporary-directory-password', repr(tacacs))
        self.assertNotIn('a-distinct-temporary-desktop-password', repr(desktop))
        ssh = ssh_options({'host': 'router', 'port': 22}, 'ldap-user', tacacs)
        self.assertEqual(ssh['auth'], {'kind': 'Password', 'password': 'temporary-directory-password'})
        rdp = rdp_options({'host': 'desktop', 'port': 3389}, 'temporary-user', desktop)
        self.assertTrue(rdp['verify_tls'])
        self.assertFalse(rdp['interactive_logon'])
        self.assertEqual(rdp['tls_security'], 'Tls12')
        self.assertEqual(rdp['compression'], 'remotefx')
        for wrong in (tacacs, CertificateSSH()):
            with self.assertRaises(AccessError):
                rdp_options({'host': 'desktop', 'port': 3389}, 'temporary-user', wrong)
        with self.assertRaises(AccessError):
            ssh_options({'host': 'router', 'port': 22}, 'user', desktop)

    def test_shared_key_validation_preserves_the_public_error_contract(self):
        from latch_api.access import validate_public_key
        from latch_api.device_access import AccessError as OldAccessError
        with self.assertRaises(OldAccessError) as failure:
            validate_public_key('invalid\nkey')
        self.assertEqual(failure.exception.status_code, 422)


if __name__ == '__main__':
    unittest.main()
