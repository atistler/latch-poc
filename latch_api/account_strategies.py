"""Account lifecycle strategies; backend credentials are never represented."""


class LocalAccountManagement:
    """Manage a target-local lease through its platform's restricted helper."""
    name = 'local'

    def __init__(self, helper):
        self.helper = helper

    def ensure(self, target, lease):
        return self.helper.ensure(target, lease)

    def release(self, target, lease):
        return self.helper.release(target, lease)

    def check_rdp(self, target):
        return self.helper.check_rdp(target)

    def __repr__(self):
        return 'LocalAccountManagement()'


class LDAPAccountManagement:
    """Issue and revoke directory credentials using the configured LDAP engine."""
    name = 'ldap'

    def __init__(self, backend):
        if backend is None:
            raise ValueError('LDAP account management requires a backend')
        self.backend = backend

    def issue(self, access_role):
        return self.backend.issue(access_role)

    def revoke(self, lease_id):
        return self.backend.revoke(lease_id)

    def __repr__(self):
        return 'LDAPAccountManagement()'
