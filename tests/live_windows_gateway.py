"""Opt-in Windows Server/Windows 11 SSH and native RDP acceptance.

Prepare config/windows/inventory.example.json as real trusted inventory, run the
config-drive bootstrap on a 64-bit Windows Server or Windows 11 target with SSH CA trust,
install its RDP issuing CA in the gateway, and deploy the reviewed configuration.

  python tests/live_windows_gateway.py --run --target win-server-acceptance
  python tests/live_windows_gateway.py --run --target win-arm64 --expected-platform windows11 --expected-architecture arm64

Creates only its own grants and revokes them in finally. Native RDP requires an
installed client and an operator to complete its credential prompt. Passwords
are handled only by `latch connect` in protected files/UI, never this harness's
argv/logs. Optional negative targets must be operator-configured copies with an
untrusted RDP certificate; this harness does not edit inventory, services,
firewall or VM resources. SSH and RDP grants share an owned temporary actor account.

SSH usernames are derived from the authenticated Identity actor name. Run with
an actor whose name has not changed since its first grant on this target:
durable mappings intentionally retain the original username after a rename.

Offline test success is not live Windows evidence. This harness reports omitted
negative/direct-path checks explicitly, and labels operator observations.
"""
import argparse
import base64
import json
import re
from pathlib import Path
import select
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse


ROOT = Path(__file__).resolve().parents[1]


def supported_platform(data, expected_platform='any', expected_architecture='any'):
    """Validate actual CIM evidence; OSArchitecture alone does not identify Arm."""
    product = data['product_type']
    platform = 'server' if product == 3 else 'windows11' if product == 1 and int(data['build_number']) >= 22000 else None
    architecture = {9: 'x64', 12: 'arm64'}.get(data['processor_architecture'])
    return (platform is not None and architecture is not None and data['domain_role'] < 4
            and '64' in data['architecture']
            and expected_platform in ('any', platform)
            and expected_architecture in ('any', architecture))


def powershell(source):
    return 'powershell.exe -NoLogo -NoProfile -NonInteractive -EncodedCommand ' + base64.b64encode(source.encode('utf-16-le')).decode('ascii')


def authenticated_username():
    from latch_api.identity import RackspaceIdentity
    from latch_api.windows_access import _actor_username
    import identity_client
    try:
        actor = RackspaceIdentity()(identity_client.internal_token())
        return _actor_username(actor.name)
    except Exception:
        raise RuntimeError('Could not validate the authenticated Windows acceptance actor') from None


class Harness:
    def __init__(self, args):
        sys.path.insert(0, str(ROOT / 'scripts'))
        import cli
        import server_integration
        self.commands, self.servers = cli, server_integration
        self.expected_username = authenticated_username()
        self.args = args
        self.options = cli.settings()
        self.api = cli.gateway_api()
        self.inventory = json.loads((cli.STATE / 'vm/inventory.json').read_text())
        self.target = self.inventory['targets'][args.target]
        if self.target.get('target_type') != 'windows' or set(self.target.get('transports', {})) != {'ssh', 'rdp'}:
            raise RuntimeError('Acceptance requires SSH and RDP on the same Windows target')
        self.key = (cli.STATE / 'gateway_ed25519.pub').read_text().strip()
        self.grants, self.processes, self.checks, self.pending = [], [], [], []
        self.native_launcher = shutil.which(args.latch_executable)
        if not self.native_launcher:
            raise RuntimeError('Install latch and a supported native RDP client before live acceptance')

    def request(self, method, path, body=None):
        return self.servers.request(self.options, method, path, body)

    def issue(self, transport, ttl=240, target_id=None):
        body = {'target_id': target_id or self.args.target, 'transport': transport, 'ttl_seconds': ttl}
        if transport == 'ssh':
            body['public_key'] = self.key
        grant = self.request('POST', '/v1/grants', body)
        self.grants.append(grant)
        if grant['state'] != 'active' or grant['target_type'] != 'windows' or grant['transport'] != transport:
            raise RuntimeError('Expected an active Windows grant for the requested transport')
        if any(key in grant for key in ('password', 'credential_file', 'upstream_password')):
            raise RuntimeError('Ordinary grant status disclosed credentials')
        return grant

    def active(self, grant):
        username = grant.get('gateway_username', grant.get('gateway_ssh_username')).split(':', 1)[0]
        result, offset = [], 0
        while True:
            page = self.api.request('GET', '/sessions?' + urllib.parse.urlencode(
                {'username': username, 'active_only': 'true', 'limit': 100, 'offset': offset}))
            result.extend(page['items'])
            if len(page['items']) < 100:
                return result
            offset += len(page['items'])

    def wait_active(self, grant, expected, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if bool(self.active(grant)) is expected:
                return
            time.sleep(.5)
        raise RuntimeError('Gateway session state did not reach the expected state')

    def revoke(self, grant):
        result = self.request('DELETE', '/v1/grants/' + grant['grant_id'])
        if result['state'] != 'revoked':
            raise RuntimeError('Windows cleanup remains incomplete: ' + result['state'])
        self.wait_active(grant, False, 15)

    def ssh(self, grant, source, **kwargs):
        return self.servers.ssh_command(self.commands.STATE, self.options, grant, powershell(source), **kwargs)

    def platform(self):
        grant = self.issue('ssh')
        source = '''$ErrorActionPreference='Stop';
$os=Get-CimInstance Win32_OperatingSystem; $machine=Get-CimInstance Win32_ComputerSystem;
$processor=Get-CimInstance Win32_Processor | Select-Object -First 1;
$principal=New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent());
$rdp=Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Terminal Server\\WinStations\\RDP-Tcp';
@{os=$os.Caption;version=$os.Version;build_number=$os.BuildNumber;product_type=[int]$os.ProductType;
processor_architecture=[int]$processor.Architecture;
architecture=$os.OSArchitecture;domain_role=[int]$machine.DomainRole;username=$env:USERNAME;
administrator=$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator);
nla=([int]$rdp.UserAuthentication -eq 1);tls=([int]$rdp.SecurityLayer -eq 2)}|ConvertTo-Json -Compress'''
        response = subprocess.run(self.ssh(grant, source), capture_output=True, text=True, timeout=45)
        if response.returncode:
            raise RuntimeError('Windows SSH platform probe failed')
        try:
            data = json.loads(response.stdout.strip())
        except ValueError:
            raise RuntimeError('Windows SSH probe did not return valid platform evidence') from None
        if (not supported_platform(data, self.args.expected_platform, self.args.expected_architecture)
                or data['administrator'] or data['username'].lower() != self.expected_username
                or data['nla'] is not True or data['tls'] is not True):
            raise RuntimeError('Target must match the expected 64-bit Windows platform, non-DC, standard local account, NLA and TLS')
        print(json.dumps({'windows_target': data}, sort_keys=True))
        self.revoke(grant)
        self.checks.append('Windows platform/build/processor architecture, non-DC and standard account verified through real SSH; NLA/TLS required')

    def account_identity(self, grant):
        source = "@{username=$env:USERNAME;sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value}|ConvertTo-Json -Compress"
        response = subprocess.run(self.ssh(grant, source), capture_output=True, text=True, timeout=30)
        if response.returncode:
            raise RuntimeError('Temporary SSH account identity probe failed')
        data = json.loads(response.stdout.strip())
        if (data.get('username', '').lower() != self.expected_username or
                not re.fullmatch(r'S-1-5-21-(?:[0-9]+-){3}[0-9]+', data.get('sid', ''))):
            raise RuntimeError('Temporary SSH account does not match the authenticated actor')
        return data['sid']

    def ssh_overlap(self):
        first = self.issue('ssh')
        sid = self.account_identity(first)
        second = self.issue('ssh')
        if self.account_identity(second) != sid:
            raise RuntimeError('Overlapping SSH grants did not share the actor account')
        self.revoke(first)
        if self.account_identity(second) != sid:
            raise RuntimeError('Revoking one SSH grant changed its live peer account')
        self.revoke(second)
        successor = self.issue('ssh')
        if self.account_identity(successor) == sid:
            raise RuntimeError('Last SSH release did not delete the temporary actor account')
        self.revoke(successor)
        self.checks.append('Overlapping SSH grants share one actor account; peer survives revoke; final release deletes it (fresh SID on next grant)')

    def ssh_lifetime(self, expiry=False):
        grant = self.issue('ssh', ttl=25 if expiry else 90)
        process = subprocess.Popen(self.ssh(grant, "Write-Output 'LATCH_WINDOWS_SESSION'; while($true){Start-Sleep -Seconds 1}"),
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.processes.append(process)
        deadline, output = time.monotonic() + 20, b''
        while time.monotonic() < deadline and b'LATCH_WINDOWS_SESSION' not in output:
            readable, _, _ = select.select([process.stdout], [], [], .5)
            if readable:
                chunk = process.stdout.read1(4096)
                if not chunk:
                    break
                output += chunk
        if b'LATCH_WINDOWS_SESSION' not in output:
            raise RuntimeError('Persistent Windows SSH session did not establish')
        self.wait_active(grant, True, 10)
        if expiry:
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                if self.request('GET', '/v1/grants/' + grant['grant_id'])['state'] == 'revoked':
                    break
                time.sleep(.5)
            else:
                raise RuntimeError('Windows SSH grant did not expire and finish cleanup')
        else:
            self.revoke(grant)
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            raise RuntimeError('Established Windows SSH session survived grant teardown') from None
        self.wait_active(grant, False, 10)
        retry = subprocess.run(self.ssh(grant, "Write-Output 'RECONNECTED'"), capture_output=True, timeout=15)
        if retry.returncode == 0:
            raise RuntimeError('Windows SSH reconnected after grant teardown')
        self.checks.append('SSH expiry closes established sessions and denies reconnect' if expiry else
                           'SSH revocation closes established sessions and denies reconnect')

    def launch_native(self, grant):
        # The existing CLI owns secure credential delivery and native-client UX.
        process = subprocess.Popen([self.native_launcher, 'connect', '--grant', grant['grant_id']])
        self.processes.append(process)
        return process

    def assert_rdp_account(self, observer, grant, rdp_allowed):
        # Authenticated Identity naming is validated before building this probe.
        if not re.fullmatch(r'[a-z][a-z0-9_-]{0,19}', self.expected_username):
            raise RuntimeError('Invalid expected Windows actor name')
        username = self.expected_username
        source = "$ErrorActionPreference='Stop'; $u=Get-LocalUser -Name '" + username + "'; $g=Get-LocalGroup -SID 'S-1-5-32-555'; $m=@(Get-LocalGroupMember -Group $g | Where-Object {$_.SID.Value -eq $u.SID.Value}); @{enabled=$u.Enabled;rdp_allowed=($m.Count -eq 1)} | ConvertTo-Json -Compress"
        response = subprocess.run(self.ssh(observer, source), capture_output=True, text=True, timeout=30)
        if response.returncode:
            raise RuntimeError('Temporary RDP account probe failed')
        data = json.loads(response.stdout.strip())
        if data.get('enabled') is not True or data.get('rdp_allowed') is not rdp_allowed:
            raise RuntimeError('Temporary RDP account lifecycle did not match grant state')

    def rdp_lifetime(self, expiry=False):
        observer = self.issue('ssh', ttl=300)
        grant = self.issue('rdp', ttl=120 if expiry else 240)
        self.assert_rdp_account(observer, grant, True)
        print('Complete the native RDP login using the protected credentials prepared by latch connect.')
        self.launch_native(grant)
        self.wait_active(grant, True, 100)
        if expiry:
            deadline = time.monotonic() + 140
            while time.monotonic() < deadline:
                state = self.request('GET', '/v1/grants/' + grant['grant_id'])['state']
                if state == 'revoked':
                    break
                time.sleep(.5)
            else:
                raise RuntimeError('Native RDP grant did not expire and finish cleanup')
            self.wait_active(grant, False, 15)
        else:
            self.revoke(grant)
        self.assert_rdp_account(observer, grant, False)
        self.revoke(observer)
        print('The gateway session is closed. Retry the saved native connection with its former gateway credentials.')
        if input('Did the desktop disconnect and the reconnect fail? Type yes: ').strip().lower() != 'yes':
            raise RuntimeError('Operator did not confirm native RDP teardown and reconnect rejection')
        self.wait_active(grant, False, 5)
        self.checks.append('RDP expiry: gateway closure, RDP membership removal and SSH peer preservation verified; native disconnect/reconnect operator-observed' if expiry else
                           'RDP revoke: gateway closure, RDP membership removal and SSH peer preservation verified; native disconnect/reconnect operator-observed')

    def negative_rdp(self, target_id, label):
        if not target_id:
            self.pending.append(label + ' native RDP negative test requires a configured negative target')
            return
        target = self.inventory['targets'].get(target_id, {})
        if target.get('target_type') != 'windows' or target.get('transports', {}).get('rdp', {}).get('verify_tls') is not True:
            raise RuntimeError('Negative RDP targets must retain explicit TLS verification')
        grant = self.issue('rdp', target_id=target_id)
        self.launch_native(grant)
        if input('Confirm native RDP failed for ' + label + '. Type yes: ').strip().lower() != 'yes':
            raise RuntimeError('Operator did not confirm the required negative test')
        self.wait_active(grant, False, 10)
        self.revoke(grant)
        self.checks.append(label + ' failed in native client (operator-observed), no surviving gateway session')

    def direct_denial(self):
        if not self.args.check_direct_denial:
            self.pending.append('Direct-path denial from a source outside gateway/management allowlists')
            return
        for endpoint in self.target['transports'].values():
            # DNS failure is not evidence of firewall isolation.
            addresses = socket.getaddrinfo(endpoint['host'], endpoint['port'], type=socket.SOCK_STREAM)
            for family, kind, protocol, _, address in addresses:
                with socket.socket(family, kind, protocol) as probe:
                    probe.settimeout(3)
                    if probe.connect_ex(address) == 0:
                        raise RuntimeError('Direct Windows transport is reachable from the acceptance client')
        self.checks.append('Direct SSH/RDP denied from this client after gateway transport success')

    def run(self):
        try:
            self.platform()
            self.ssh_overlap()
            self.ssh_lifetime()
            self.ssh_lifetime(expiry=True)
            self.rdp_lifetime()
            self.rdp_lifetime(expiry=True)
            self.negative_rdp(self.args.untrusted_rdp_target, 'Incorrect upstream TLS trust')
            self.direct_denial()
            print(json.dumps({'verified': self.checks, 'not_verified': self.pending,
                              'note': 'RDP cleanup includes temporary account deletion. Native client observations and omitted checks are labeled separately.'}, indent=2))
        finally:
            failures = []
            for grant in self.grants:
                try:
                    self.revoke(grant)
                except Exception:
                    failures.append(grant['grant_id'])
            for process in self.processes:
                if process.poll() is None:
                    process.terminate()
            if failures:
                print(json.dumps({'cleanup_pending_grants': failures}), file=sys.stderr)
                raise RuntimeError('Windows acceptance cleanup remains incomplete') from None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--run', action='store_true', help='Explicitly authorize creating short-lived acceptance grants')
    parser.add_argument('--target', required=True, help='Configured real Windows Server or Windows 11 target ID')
    parser.add_argument('--expected-platform', choices=('any', 'server', 'windows11'), default='any',
                        help='Require this Windows product family in real CIM evidence')
    parser.add_argument('--expected-architecture', choices=('any', 'x64', 'arm64'), default='any',
                        help='Require this native processor architecture in real CIM evidence')
    parser.add_argument('--latch-executable', default='latch', help='Installed latch CLI executable')
    parser.add_argument('--untrusted-rdp-target', help='Preconfigured negative target with an untrusted upstream RDP certificate')
    parser.add_argument('--check-direct-denial', action='store_true', help='This client is outside all target source allowlists')
    args = parser.parse_args()
    if not args.run:
        parser.error('Live Windows acceptance requires --run and a reachable bootstrapped Windows target')
    try:
        Harness(args).run()
    except (RuntimeError, OSError, subprocess.SubprocessError, KeyError, ValueError):
        # Subprocess/API errors may contain sensitive upstream response text.
        raise SystemExit('Windows live acceptance did not complete; review protected diagnostics and pending cleanup.') from None


if __name__ == '__main__':
    main()
