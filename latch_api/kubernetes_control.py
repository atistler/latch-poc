"""TLS-verified cluster RBAC and recorded Warpgate admission drivers."""
import base64
import json
import re
import secrets
import ssl
import urllib.error
import urllib.parse
import urllib.request

from latch_api.access import AccessError
from latch_api.gateway import GatewayControl
from latch_api.identity import NoRedirect

NAMESPACE = r'latch-kubernetes-[0-9a-f]{32}'
LABEL = 'latch.rackspace.net/grant-id'
RBAC = '/apis/rbac.authorization.k8s.io/v1'


def grant_name(name):
    if not re.fullmatch(NAMESPACE, name):
        raise AccessError('Invalid Kubernetes grant namespace')
    return name


class KubernetesCluster:
    """Controller identity only; never uses the impersonating proxy credential."""
    def __init__(self, provider):
        self.provider = provider

    def _request(self, target, method, path, body=None):
        credential = self.provider.credential(target.cluster_id, 'controller')
        ca = target.certificate_authority_data
        context = (ssl.create_default_context(cadata=base64.b64decode(ca).decode('ascii'))
                   if ca else ssl.create_default_context())
        client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
                                            urllib.request.HTTPSHandler(context=context))
        request = urllib.request.Request(target.cluster_url.rstrip('/') + path, method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={'Authorization': 'Bearer ' + credential.token, 'Content-Type': 'application/json'})
        try:
            with client.open(request, timeout=10) as response:
                raw = response.read(262145)
                if len(raw) > 262144:
                    raise AccessError('Oversized Kubernetes control response')
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            status = error.code
            error.close()
            if status == 404 and method in ('GET', 'DELETE'):
                return None
            raise AccessError(f'Kubernetes control {method} failed: HTTP {status}') from None
        except (OSError, ValueError):
            raise AccessError('Kubernetes control request failed') from None

    @staticmethod
    def _objects(target, name, role):
        metadata = {'name': name, 'labels': {LABEL: name.removeprefix('latch-kubernetes-')}}
        return [
            ('/clusterroles', {'apiVersion': 'rbac.authorization.k8s.io/v1', 'kind': 'ClusterRole',
                'metadata': metadata, 'rules': [{'apiGroups': [''], 'resources': ['users'],
                    'verbs': ['impersonate'], 'resourceNames': [name]}]}),
            ('/clusterrolebindings', {'apiVersion': 'rbac.authorization.k8s.io/v1', 'kind': 'ClusterRoleBinding',
                'metadata': metadata, 'roleRef': {'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'ClusterRole', 'name': name},
                'subjects': [{'kind': 'ServiceAccount', 'name': target.proxy_service_account,
                              'namespace': target.proxy_namespace}]}),
            ('/namespaces/' + target.namespace + '/rolebindings', {
                'apiVersion': 'rbac.authorization.k8s.io/v1', 'kind': 'RoleBinding',
                'metadata': dict(metadata, namespace=target.namespace),
                'roleRef': dict(target.access_roles[role], apiGroup='rbac.authorization.k8s.io'),
                'subjects': [{'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'User', 'name': name}]})]

    def ensure(self, target, name, role):
        grant_name(name)
        for collection, body in self._objects(target, name, role):
            self._request(target, 'POST', RBAC + collection, body)

    def cleanup(self, target, name):
        grant_name(name)
        failed = False
        # Entitlement first, then impersonation permission. All deletes use UID
        # preconditions and an ownership label; never remove a replacement object.
        paths = ['/namespaces/' + target.namespace + '/rolebindings', '/clusterrolebindings', '/clusterroles']
        for path in paths:
            try:
                resource = RBAC + path + '/' + name
                existing = self._request(target, 'GET', resource)
                if existing is None:
                    continue
                metadata = existing['metadata']
                if metadata.get('labels', {}).get(LABEL) != name.removeprefix('latch-kubernetes-'):
                    raise AccessError('Kubernetes resource ownership mismatch')
                self._request(target, 'DELETE', resource, {'apiVersion': 'v1', 'kind': 'DeleteOptions',
                              'preconditions': {'uid': metadata['uid']}})
            except Exception:
                failed = True
        if failed:
            raise AccessError('Kubernetes RBAC cleanup incomplete')


class KubernetesGateway(GatewayControl):
    @staticmethod
    def _target(name, target, credential):
        return {'name': name, 'description': 'Latch Kubernetes grant ' + name.removeprefix('latch-kubernetes-'),
                'options': {'kind': 'Kubernetes', 'cluster_url': target.cluster_url,
                    'tls': {'mode': 'Required', 'verify': True},
                    'auth': {'kind': 'Token', 'token': credential.token}, 'impersonation': 'WarpgateUsername'},
                'ticket_requests_disabled': True, 'ticket_require_approval': False, 'require_approval': False}

    def provision(self, name, target, credential, expires_at):
        grant_name(name)
        if not self.api.request('GET', '/parameters').get('recordings_enable'):
            raise AccessError('Warpgate must record sessions')
        if any(role.get('is_default') for role in self.api.request('GET', '/roles')):
            raise AccessError('Default Warpgate roles must be disabled')
        role = self.api.request('POST', '/roles', {'name': name, 'is_default': False})
        user = self.api.request('POST', '/users', {'username': name})
        password = secrets.token_urlsafe(32)
        self.api.request('POST', '/users/' + user['id'] + '/credentials/passwords', {'password': password})
        token = self.api.user_token(name, password, expires_at)
        remote = self.api.request('POST', '/targets', self._target(name, target, credential))
        self.api.request('POST', '/targets/' + remote['id'] + '/roles/' + role['id'])
        self.api.request('POST', '/users/' + user['id'] + '/roles/' + role['id'], {'expires_at': expires_at})
        return token

    def refresh(self, name, target, credential):
        grant_name(name)
        remote = next((item for item in self.api.request('GET', '/targets') if item['name'] == name), None)
        if remote is None or remote['options']['kind'] != 'Kubernetes':
            raise AccessError('Kubernetes gateway target missing')
        self.api.request('PUT', '/targets/' + remote['id'], self._target(name, target, credential))

    def cleanup(self, name):
        grant_name(name)
        failed = False

        def attempt(operation):
            nonlocal failed
            try:
                return operation()
            except Exception:
                failed = True
                return []

        targets = attempt(lambda: self.api.request('GET', '/targets'))
        users = attempt(lambda: self.api.request('GET', '/users'))
        roles = attempt(lambda: self.api.request('GET', '/roles'))
        # Break target admission before enumerating/closing sessions. Continue
        # independent barriers even when a dependency request fails.
        for target in targets:
            if target['name'] == name:
                path = '/targets/' + target['id']
                assignments = attempt(lambda: self.api.request('GET', path + '/roles'))
                for role in assignments:
                    attempt(lambda: self._delete_or_close('DELETE', path + '/roles/' + role['id']))
        for user in users:
            if user['username'] == name:
                path = '/users/' + user['id']
                assignments = attempt(lambda: self.api.request('GET', path + '/roles'))
                for role in assignments:
                    attempt(lambda: self._delete_or_close('DELETE', path + '/roles/' + role['id']))
        query = '/sessions?' + urllib.parse.urlencode({'username': name, 'active_only': 'true', 'limit': 100})
        # Closing sessions changes the first page. Drain it rather than skipping
        # entries with an offset; leave an incomplete drain for reconciliation.
        for _ in range(10):
            sessions = attempt(lambda: self.api.request('GET', query)['items'])
            if not sessions:
                break
            for session in sessions:
                attempt(lambda: self._delete_or_close('POST', '/sessions/' + session['id'] + '/close'))
        if attempt(lambda: self.api.request('GET', query)['items']):
            failed = True
        for objects, key, prefix in ((targets, 'name', '/targets/'), (users, 'username', '/users/'), (roles, 'name', '/role/')):
            for item in objects:
                if item[key] == name:
                    attempt(lambda: self._delete_or_close('DELETE', prefix + item['id']))
        if failed:
            raise AccessError('Kubernetes gateway cleanup incomplete')
