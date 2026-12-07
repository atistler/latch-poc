"""Obtain internal Identity tokens through the user's installed tok command."""
import re
import subprocess


def internal_token():
    """Read one token without prompting, copying it, or exposing tok output."""
    try:
        result = subprocess.run(
            ['tok', '--internal', '--no-clipboard', '--no-prompt', 'racker'],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            check=True, timeout=60)
    except FileNotFoundError:
        raise RuntimeError('tok is required for Latch access; install tok and run tok rackersetup') from None
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError('Could not obtain an internal token; run tok rackersetup and tok --internal racker') from None
    # Only a single printable ASCII header value is accepted. Do not include
    # output in errors: tok may print sensitive details when it fails.
    token = result.stdout.removesuffix('\n').removesuffix('\r')
    if not re.fullmatch(r'[!-~]{1,8192}', token):
        raise RuntimeError('tok returned an invalid token; run tok --internal --no-clipboard racker')
    return token


def migrate_permissions(permissions):
    """Adopt the old single-user lab policy as the authenticated Racker policy."""
    permissions = dict(permissions)
    if 'lab-operator' in permissions and 'role:Racker' in permissions:
        raise RuntimeError('Inventory has both lab-operator and role:Racker policies; review permissions explicitly')
    if 'lab-operator' in permissions:
        permissions['role:Racker'] = permissions.pop('lab-operator')
    return permissions
