"""Identity tokens are validated remotely before deriving a grant owner."""
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
import unittest
import urllib.error
from unittest.mock import Mock

AVAILABLE = importlib.util.find_spec('fastapi') is not None
if AVAILABLE:
    from fastapi import HTTPException
    from latch_api.identity import IDENTITY_ENDPOINT, MAX_RESPONSE_BYTES, NoRedirect, RackspaceIdentity, Actor


@unittest.skipUnless(AVAILABLE, 'Install latch_api/requirements.txt')
class IdentityValidation(unittest.TestCase):
    token = 'opaque/token+with=special?characters'
    now = datetime(2026, 11, 16, 12, tzinfo=timezone.utc)

    def setUp(self):
        self.body = {'access': {
            'token': {'id': self.token, 'expires': (self.now + timedelta(minutes=5)).isoformat()},
            'user': {'id': 'immutable-user-id', 'name': 'display-name',
                     'roles': [{'name': 'Racker'}]}}}
        self.opener = Mock()
        self.identity = RackspaceIdentity(opener=self.opener, clock=lambda: self.now)

    def respond(self, body=None, status=200):
        response = io.BytesIO(json.dumps(self.body if body is None else body).encode())
        response.status = status
        self.opener.return_value = response

    def assert_denied(self, status, token=None):
        with self.assertRaises(HTTPException) as caught:
            self.identity(self.token if token is None else token)
        self.assertEqual(caught.exception.status_code, status)
        self.assertNotIn(self.token, caught.exception.detail)
        self.assertNotIn('private-upstream-secret', caught.exception.detail)

    def test_validation_uses_internal_https_self_validation_and_immutable_id(self):
        self.respond()
        self.assertEqual(self.identity(self.token), Actor('immutable-user-id', 'display-name'))
        request = self.opener.call_args.args[0]
        self.assertEqual(request.full_url, IDENTITY_ENDPOINT +
                         '/tokens/opaque%2Ftoken%2Bwith%3Dspecial%3Fcharacters')
        self.assertEqual(request.get_method(), 'GET')
        self.assertEqual(request.get_header('X-auth-token'), self.token)
        self.assertEqual(request.get_header('Accept'), 'application/json')
        self.assertEqual(self.opener.call_args.kwargs, {'timeout': 5})

    def test_every_request_revalidates_and_rotated_token_preserves_owner(self):
        self.respond()
        first = self.identity(self.token)
        self.token = 'new-token-for-same-person'
        self.body['access']['token']['id'] = self.token
        self.respond()
        self.assertEqual(self.identity(self.token), first)
        self.assertEqual(self.opener.call_count, 2)

    def test_missing_or_unsafe_token_never_contacts_identity(self):
        for token in ('', ' ', 'abc def', 'line\nbreak', 'tab\tbreak', 'nonascii-\u2603',
                      'x' * 8193, None, 1):
            with self.subTest(token_type=type(token).__name__):
                with self.assertRaises(HTTPException) as caught:
                    self.identity(token)
                self.assertEqual(caught.exception.status_code, 401)
        self.opener.assert_not_called()

    def test_expired_or_exactly_expiring_token_is_rejected(self):
        for expiry in (self.now, self.now - timedelta(seconds=1)):
            self.body['access']['token']['expires'] = expiry.isoformat()
            self.respond()
            self.assert_denied(401)

    def test_timezone_offset_and_zulu_expiry_are_supported(self):
        for expiry in ('2026-11-16T12:05:00Z', '2026-11-16T07:05:00-05:00'):
            self.body['access']['token']['expires'] = expiry
            self.respond()
            self.assertEqual(self.identity(self.token), Actor('immutable-user-id', 'display-name'))

    def test_role_name_requires_exact_racker_match(self):
        for roles in ([], [{'name': 'racker'}], [{'name': 'RackerAdmin'}], [{'name': 'admin'}]):
            self.body['access']['user']['roles'] = roles
            self.respond()
            self.assert_denied(403)

    def test_racker_among_other_roles_is_accepted(self):
        self.body['access']['user']['roles'].append({'name': 'OtherRole'})
        self.respond()
        self.assertEqual(self.identity(self.token), Actor('immutable-user-id', 'display-name'))

    def test_identity_error_statuses_are_sanitized(self):
        for code in (301, 302, 307, 308, 400, 401, 403, 404, 429, 500, 503):
            with self.subTest(code=code):
                self.opener.side_effect = urllib.error.HTTPError(
                    IDENTITY_ENDPOINT + '/tokens/' + self.token, code,
                    'private-upstream-secret', {}, io.BytesIO(b'private-upstream-secret'))
                self.assert_denied(401 if code in (401, 403, 404) else 503)

    def test_network_and_parser_errors_fail_closed(self):
        for error in (TimeoutError(self.token), urllib.error.URLError(self.token),
                      OSError('private-upstream-secret')):
            self.opener.side_effect = error
            self.assert_denied(503)
        self.opener.side_effect = None
        response = io.BytesIO(b'private-upstream-secret: not json')
        response.status = 200
        self.opener.return_value = response
        self.assert_denied(503)

    def test_malformed_validation_payloads_fail_closed(self):
        mutations = (
            lambda a: a['token'].update(id='someone-elses-token'),
            lambda a: a['token'].update(expires='2026-11-16T12:05:00'),
            lambda a: a['token'].update(expires='not-a-time'),
            lambda a: a['user'].update(id=''),
            lambda a: a['user'].pop('name'),
            lambda a: a['user'].update(name=None),
            lambda a: a['user'].update(name=''),
            lambda a: a['user'].update(name='bad\nname'),
            lambda a: a['user'].update(id=123),
            lambda a: a['user'].update(id='role:Racker'),
            lambda a: a['user'].update(id='lab-operator'),
            lambda a: a['user'].update(roles='Racker'),
            lambda a: a['user'].update(roles=[{'name': 123}]),
            lambda a: a['user'].update(roles=[None]),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                body = json.loads(json.dumps(self.body))
                mutate(body['access'])
                self.respond(body)
                self.assert_denied(503)

    def test_oversized_payload_and_unexpected_success_status_are_rejected(self):
        response = io.BytesIO(b'x' * (MAX_RESPONSE_BYTES + 1))
        response.status = 200
        self.opener.return_value = response
        self.assert_denied(503)
        self.respond(status=204)
        self.assert_denied(503)

    def test_redirect_handler_refuses_to_forward_credentials(self):
        self.assertIsNone(NoRedirect().redirect_request(
            None, None, 302, 'Found', {}, 'https://attacker.example/token'))


if __name__ == '__main__':
    unittest.main()
