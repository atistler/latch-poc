"""Transport-specific grant validation must also hold outside the HTTP handler."""
import unittest

from pydantic import TypeAdapter, ValidationError

from latch_api.grant_app import GrantRequest


class GrantRequestValidation(unittest.TestCase):
    def setUp(self):
        self.adapter = TypeAdapter(GrantRequest)
        self.key = 'ssh-ed25519 ' + 'A' * 40

    def test_transport_selects_required_and_forbidden_fields(self):
        invalid = [
            {'transport': 'ssh'},
            {'transport': 'ssh', 'public_key': None},
            {'transport': 'rdp', 'public_key': self.key},
            {'transport': 'rdp', 'access_role': 'admin'},
            {'transport': 'kubernetes', 'public_key': self.key},
            {'transport': 'https'},
            {'transport': None},
            {},
        ]
        for fields in invalid:
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                self.adapter.validate_python({'target_id': 'web', **fields})

    def test_optional_nulls_roles_and_defaults_are_preserved(self):
        valid = [
            {'transport': 'ssh', 'public_key': self.key},
            {'transport': 'rdp'},
            {'transport': 'rdp', 'public_key': None, 'access_role': None},
            {'transport': 'kubernetes'},
            {'transport': 'kubernetes', 'public_key': None, 'access_role': None},
        ]
        for role in ('standard', 'readonly', 'operator', 'admin'):
            valid.extend([
                {'transport': 'ssh', 'public_key': self.key, 'access_role': role},
                {'transport': 'kubernetes', 'access_role': role},
            ])
        for fields in valid:
            with self.subTest(fields=fields):
                request = self.adapter.validate_python({'target_id': 'web', **fields})
                self.assertEqual(request.ttl_seconds, 300)
                self.assertEqual(request.access_role, fields.get('access_role'))
                self.assertEqual(request.public_key, fields.get('public_key'))

    def test_common_constraints_remain_strict_for_every_transport(self):
        invalid = [
            {'target_id': '../bad'}, {'target_id': 123},
            {'ttl_seconds': 0}, {'ttl_seconds': 301}, {'ttl_seconds': True},
            {'ttl_seconds': '30'}, {'ttl_seconds': 30.0}, {'ttl_seconds': None},
            {'access_role': 'superuser'}, {'actor_id': 'admin'},
            {'target_type': 'linux'}, {'namespace': 'other'},
        ]
        for transport in ('ssh', 'rdp', 'kubernetes'):
            base = {'target_id': 'web', 'transport': transport}
            if transport == 'ssh':
                base['public_key'] = self.key
            for fields in invalid:
                with self.subTest(transport=transport, fields=fields), self.assertRaises(ValidationError):
                    self.adapter.validate_python({**base, **fields})
            for ttl in (1, 300):
                request = self.adapter.validate_python({**base, 'ttl_seconds': ttl})
                self.assertEqual(request.ttl_seconds, ttl)

    def test_ssh_key_length_and_type_constraints_are_preserved(self):
        for key in ('a' * 19, 'a' * 16385, 123):
            with self.subTest(key_length=len(key) if isinstance(key, str) else None), self.assertRaises(ValidationError):
                self.adapter.validate_python({'target_id': 'web', 'transport': 'ssh', 'public_key': key})
        for length in (20, 16384):
            request = self.adapter.validate_python({'target_id': 'web', 'transport': 'ssh', 'public_key': 'a' * length})
            self.assertEqual(len(request.public_key), length)
