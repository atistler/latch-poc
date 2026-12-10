"""Public API docs must describe real operations without touching dependencies."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

AVAILABLE = all(importlib.util.find_spec(name) for name in ('fastapi', 'httpx', 'cryptography'))
if AVAILABLE:
    from fastapi.testclient import TestClient
    from latch_api.app import create_app as vendor_app
    from latch_api.device_app import create_app as device_app
    from latch_api.server_app import create_app as server_app
    from latch_api.documentation import yaml_text


@unittest.skipUnless(AVAILABLE, 'Install latch_api/requirements.txt')
class APIDocumentation(unittest.TestCase):
    def apps(self):
        return (vendor_app(bao=Mock()),
                device_app(Mock()),
                server_app(Mock()))

    def test_redoc_and_both_schema_formats_are_public_and_side_effect_free(self):
        for app in self.apps():
            with self.subTest(app=app.title):
                # No lifespan: documentation must not require OpenBao or LDAP.
                client = TestClient(app)
                docs = client.get('/docs')
                self.assertEqual(docs.status_code, 200)
                self.assertIn('<redoc spec-url="/openapi.json">', docs.text)
                self.assertNotIn('SwaggerUIBundle', docs.text)
                schema = client.get('/openapi.json')
                self.assertEqual(schema.status_code, 200)
                download = client.get('/openapi.yaml')
                self.assertEqual(download.status_code, 200)
                self.assertEqual(download.text, yaml_text(schema.json()))
                self.assertTrue(download.headers['content-type'].startswith('application/yaml'))
                self.assertNotIn('/docs', schema.json()['paths'])
                self.assertNotIn('/openapi.yaml', schema.json()['paths'])

    def test_grant_security_and_successful_response_shapes_are_documented(self):
        for app in self.apps()[1:]:
            schema = app.openapi()
            security = schema['components']['securitySchemes']['RackspaceIdentity']
            self.assertEqual((security['type'], security['in'], security['name']),
                             ('apiKey', 'header', 'X-Auth-Token'))
            for path, methods in schema['paths'].items():
                for method, operation in methods.items():
                    if path.startswith('/v1/'):
                        self.assertEqual(operation['security'], [{'RackspaceIdentity': []}])
                        self.assertIn('401', operation['responses'])
                        code = '201' if method == 'post' else '200'
                        self.assertIn('GrantCredentials' if path.endswith('/credentials') else 'GrantResponse',
                                      str(operation['responses'][code]))
                        self.assertFalse(any(p['in'] == 'header' and p['name'].lower() == 'authorization'
                                             for p in operation.get('parameters', [])))
                    else:
                        self.assertNotIn('security', operation)
            self.assertNotIn('documentation-test-token-', str(schema))

    def test_vendor_data_remains_a_string_and_has_no_bearer_scheme(self):
        schema = self.apps()[0].openapi()
        operation = schema['paths']['/v1/vendor-data']['post']
        self.assertEqual(operation['responses']['200']['content']['application/json']['schema']['type'], 'string')
        self.assertIn('503', operation['responses'])
        self.assertNotIn('securitySchemes', schema['components'])

    def test_shared_target_models_and_transport_specific_credential_route(self):
        device, server = [app.openapi() for app in self.apps()[1:]]
        self.assertEqual(device['components']['schemas']['GrantResponse'], server['components']['schemas']['GrantResponse'])
        for schema in (device, server):
            models = schema['components']['schemas']
            body = schema['paths']['/v1/grants']['post']['requestBody']
            self.assertTrue(body['required'])
            union = body['content']['application/json']['schema']
            self.assertIn('oneOf', union)
            mapping = {'ssh': '#/components/schemas/SSHGrantRequest',
                       'rdp': '#/components/schemas/RDPGrantRequest',
                       'kubernetes': '#/components/schemas/KubernetesGrantRequest'}
            self.assertEqual(union['discriminator'], {'propertyName': 'transport', 'mapping': mapping})
            self.assertCountEqual(union['oneOf'], [{'$ref': ref} for ref in mapping.values()])
            response = models['GrantResponse']['properties']
            for transport, reference in mapping.items():
                name = reference.rsplit('/', 1)[1]
                self.assertEqual(device['components']['schemas'][name], server['components']['schemas'][name])
                model = models[name]
                request = model['properties']
                self.assertIn('target_id', request)
                self.assertNotIn('format', request['target_id'])
                self.assertFalse(model['additionalProperties'])
                self.assertIn('target_id', model['required'])
                self.assertIn('transport', model['required'])
                self.assertEqual(request['transport']['const'], transport)
                if transport == 'ssh':
                    self.assertIn('public_key', model['required'])
                    self.assertEqual(request['public_key']['type'], 'string')
                    self.assertEqual(request['public_key']['minLength'], 20)
                    self.assertEqual(request['public_key']['maxLength'], 16384)
                else:
                    self.assertEqual(request['public_key']['type'], 'null')
                if transport == 'rdp':
                    self.assertEqual(request['access_role']['type'], 'null')
                self.assertIn('access_role', request)
                for old_field in ('server_id', 'device_id', 'account_id', 'account_type',
                                  'connection_protocol', 'role', 'principal', 'actor_id'):
                    self.assertNotIn(old_field, request)
                    self.assertNotIn(old_field, response)
            self.assertEqual(response['target_type']['enum'], ['linux', 'windows', 'network_device', 'kubernetes'])
            self.assertEqual(response['transport']['enum'], ['ssh', 'rdp', 'kubernetes'])
            self.assertIn('access_role', response)
            expected = {'/health/live', '/v1/grants', '/v1/grants/{grant_id}'}
            if schema is server:
                expected.add('/v1/grants/{grant_id}/credentials')
            self.assertEqual(set(schema['paths']), expected)

    def test_exporter_merges_matching_routes_and_rejects_conflicting_operations_or_components(self):
        from scripts.export_openapi import application_schemas, combined_schema
        schemas = application_schemas()
        combined = combined_schema()
        self.assertEqual([server['url'] for server in combined['paths']['/v1/grants']['post']['servers']],
                         ['http://device-api:8310', 'http://server-api:8320'])
        changed = deepcopy(schemas)
        changed[-1][0]['paths']['/v1/grants']['post']['description'] = 'Different operation semantics'
        with patch('scripts.export_openapi.application_schemas', return_value=changed):
            with self.assertRaisesRegex(ValueError, 'Conflicting operation'):
                combined_schema()
        changed = deepcopy(schemas)
        changed[-1][0]['components']['schemas']['SSHGrantRequest']['properties']['transport']['const'] = 'rdp'
        with patch('scripts.export_openapi.application_schemas', return_value=changed):
            with self.assertRaisesRegex(ValueError, 'Conflicting schema component'):
                combined_schema()

    def test_checked_in_contract_has_not_drifted(self):
        root = Path(__file__).resolve().parents[1]
        subprocess.run([sys.executable, 'scripts/export_openapi.py', '--check'], cwd=root, check=True)

    def test_combined_contract_references_resolve_and_operations_identify_their_service(self):
        from scripts.export_openapi import combined_schema
        schema = combined_schema()

        def check(value):
            if isinstance(value, dict):
                if '$ref' in value:
                    reference = value['$ref']
                    self.assertTrue(reference.startswith('#/'))
                    resolved = schema
                    for part in reference[2:].split('/'):
                        resolved = resolved[part.replace('~1', '/').replace('~0', '~')]
                for child in value.values():
                    check(child)
            elif isinstance(value, list):
                for child in value:
                    check(child)

        check(schema)
        operation_ids = []
        for methods in schema['paths'].values():
            for operation in methods.values():
                self.assertTrue(operation['servers'])
                operation_ids.append(operation['operationId'])
        self.assertEqual(len(operation_ids), len(set(operation_ids)))


if __name__ == '__main__':
    unittest.main()
