"""Pure inventory compatibility for API restarts with preserved configuration."""
import re


def migrate_inventory(configuration, target_type):
    """Normalize historical vocabulary without changing endpoints, pins or policy."""
    collections = {'linux': ('targets', 'accounts', 'servers', 'vms'),
                   'network_device': ('targets', 'accounts', 'devices')}[target_type]
    targets = {}
    for collection in collections:
        for target_id, definition in configuration.get(collection, {}).items():
            if not isinstance(target_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,79}', target_id):
                raise ValueError('Invalid target ID')
            target = dict(definition)
            aliases = [('connection_protocol', 'transport'), ('account_type', 'target_type')]
            aliases.append(('login', 'username') if target_type == 'linux' else ('roles', 'access_roles'))
            for old, new in aliases:
                if old in target:
                    value = target.pop(old)
                    if old == 'account_type' and value == 'linux_local':
                        value = 'linux'
                    if new in target and target[new] != value:
                        raise ValueError('Conflicting ' + old + ' and ' + new + ' for target ' + target_id)
                    target[new] = value
            target.setdefault('target_type', target_type)
            if target_type == 'linux' and target['target_type'] == 'kubernetes':
                target.setdefault('transport', 'kubernetes')
                if target['transport'] != 'kubernetes':
                    raise ValueError('Unsupported Kubernetes transport')
                if target_id in targets and targets[target_id] != target:
                    raise ValueError('Conflicting definitions for target ' + target_id)
                targets[target_id] = target
                continue
            if target_type == 'linux' and target['target_type'] == 'windows':
                if 'transport' in target:
                    raise ValueError('Windows targets declare transports, not a single transport')
                if target_id in targets and targets[target_id] != target:
                    raise ValueError('Conflicting old and new definitions for target ' + target_id)
                targets[target_id] = target
                continue
            target.setdefault('transport', 'ssh')
            if target_type == 'linux':
                # New target definitions use actor leases. Historical collections
                # and explicit native logins retain their compatibility intent.
                target.setdefault('username', '' if collection == 'targets' else 'ubuntu')
                target.setdefault('account_mode', 'legacy' if target['username'] == 'ubuntu' else 'temporary')
                if collection in ('servers', 'vms'):
                    target.setdefault('server_id', target_id)
            if target['target_type'] != target_type or target['transport'] != 'ssh':
                raise ValueError('Unsupported target type or transport for ' + target_id)
            if target_id in targets and targets[target_id] != target:
                raise ValueError('Conflicting old and new definitions for target ' + target_id)
            targets[target_id] = target
    permissions = dict(configuration.get('permissions', {}))
    if 'lab-operator' in permissions and 'role:Racker' in permissions:
        raise ValueError('Inventory has both lab-operator and role:Racker policies; review permissions explicitly')
    if 'lab-operator' in permissions:
        permissions['role:Racker'] = permissions.pop('lab-operator')
    return {**{key: value for key, value in configuration.items() if key not in collections},
            'targets': targets, 'permissions': permissions}
