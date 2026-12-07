"""Cloud-init platform policy shared by vendor data and the static CLI."""
from pathlib import Path


def cloud_config(ca):
    return {
        'groups': ['latch-management', 'latch-actors'],
        'users': ['default', {'name': 'latch', 'lock_passwd': True, 'shell': '/bin/sh',
                             'primary_group': 'latch-management'}],
        'ssh_pwauth': False,
        'disable_root': True,
        'write_files': [
            {'path': '/usr/local/libexec/latch-accounts', 'owner': 'root:root', 'permissions': '0755',
             'content': Path(__file__).with_name('account_helper.py').read_text()},
            {'path': '/etc/sudoers.d/latch-accounts', 'owner': 'root:root', 'permissions': '0440',
             'content': 'latch ALL=(root) NOPASSWD: /usr/local/libexec/latch-accounts ""\n'},
            {'path': '/etc/systemd/timesyncd.conf.d/latch.conf', 'permissions': '0644',
             'content': '[Time]\nNTP=100.64.10.1\nFallbackNTP=\n'
                        'PollIntervalMinSec=16\nPollIntervalMaxSec=32\n'},
            {'path': '/etc/ssh/latch-user-ca.pub', 'permissions': '0644', 'content': ca.strip() + '\n'},
            {'path': '/etc/ssh/sshd_config.d/00-latch-certificates.conf', 'permissions': '0644',
             'content': 'TrustedUserCAKeys /etc/ssh/latch-user-ca.pub\n'
                        'AuthorizedKeysFile none\nAuthorizedKeysCommand none\n'
                        'AuthorizedPrincipalsFile none\n'
                        'AuthorizedPrincipalsCommand /usr/local/libexec/latch-accounts --principal %u %i\n'
                        'AuthorizedPrincipalsCommandUser root\n'
                        'PasswordAuthentication no\nKbdInteractiveAuthentication no\n'
                        'AuthenticationMethods publickey\nPermitRootLogin no\n'
                        'DenyUsers root admin ubuntu latch-other\n'
                        'AllowGroups latch-management latch-actors\n'
                        'Match User latch\n'
                        '    ForceCommand sudo -n /usr/local/libexec/latch-accounts\n'
                        '    DisableForwarding yes\n'
                        '    PermitTTY no\n'
                        '    PermitUserRC no\n'
                        'Match all\n'},
        ],
        'runcmd': [['systemctl', 'enable', '--now', 'systemd-timesyncd'],
                   ['systemctl', 'restart', 'systemd-timesyncd'],
                   ['visudo', '-cf', '/etc/sudoers.d/latch-accounts'],
                   ['sshd', '-t'], ['systemctl', 'restart', 'ssh']],
    }
