#!/usr/bin/env python3
"""Record real Latch CLI workflows; administrative proof runs through explicit hooks."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import pty
import re
import select
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import fcntl
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_GRANT_FIELDS = {
    'grant_id', 'target_id', 'target_type', 'transport', 'state', 'access_role',
    'expires_at', 'created_at', 'namespace', 'gateway_username',
    'gateway_ssh_username', 'gateway_host', 'gateway_port', 'username',
}
KINDS = {'linux', 'windows', 'network_device', 'kubernetes'}


class DemoError(RuntimeError):
    """A safe, actionable error that contains no credential-source output."""


def load_plan(path):
    plan = json.loads(path.read_text())
    if plan.get('version') != 1:
        raise DemoError('Demo plan version must be 1')
    argv(plan.get('latch'), 'latch')
    for slug, scenario in plan.get('scenarios', {}).items():
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,60}', slug):
            raise DemoError('Scenario names must be lowercase filename slugs')
        if scenario.get('kind') not in KINDS or not scenario.get('target'):
            raise DemoError(f'{slug}: kind and target are required')
        if scenario.get('network_mode') not in {'provisioned', 'preconfigured'}:
            raise DemoError(f'{slug}: network_mode must be provisioned or preconfigured')
        for phase in ('before', 'during', 'after'):
            hooks = scenario.get('evidence', {}).get(phase)
            if not isinstance(hooks, list) or not hooks:
                raise DemoError(f'{slug}: {phase} evidence hooks are required')
            for hook in hooks:
                argv(hook.get('argv'), f'{slug}/{phase}')
                if not hook.get('title') or not isinstance(hook.get('expect'), list) or not hook['expect']:
                    raise DemoError(f'{slug}/{phase}: hook title and expect patterns are required')
                for pattern in hook['expect'] + hook.get('reject', []):
                    re.compile(pattern)
        commands = scenario.get('commands')
        if not isinstance(commands, list) or not commands:
            raise DemoError(f'{slug}: commands are required')
        if scenario['kind'] == 'kubernetes':
            for command in commands:
                argv(command, f'{slug} kubectl command')
        elif not all(isinstance(c, str) and c and '\n' not in c and '\r' not in c for c in commands):
            raise DemoError(f'{slug}: SSH commands must be single lines')
        re.compile(scenario.get('prompt', r'(?m)[^\r\n]*[>$#] ?$'))
    if not plan.get('scenarios'):
        raise DemoError('At least one scenario is required')
    return plan


def argv(value, label):
    if not isinstance(value, list) or not value or not all(isinstance(x, str) and x and '\0' not in x for x in value):
        raise DemoError(label + ' must be a nonempty argv list')
    return value


def execute(command, *, timeout=60, env=None):
    # Capture stderr privately: authentication tools may include sensitive detail.
    result = subprocess.run(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, timeout=timeout)
    if result.returncode:
        raise DemoError(f'{Path(command[0]).name} failed (exit {result.returncode}); stderr was not recorded')
    return result.stdout


def preflight(plan, slugs):
    command = plan['latch']
    if not (Path(command[0]).is_file() or shutil.which(command[0])):
        raise DemoError('Latch executable is unavailable')
    execute(command + ['--help'], timeout=20)
    for slug in slugs:
        scenario = plan['scenarios'][slug]
        if scenario['kind'] == 'kubernetes' and not shutil.which(scenario.get('kubectl', 'kubectl')):
            raise DemoError(f'{slug}: kubectl is unavailable')
        for hooks in scenario['evidence'].values():
            for hook in hooks:
                if not (Path(hook['argv'][0]).is_file() or shutil.which(hook['argv'][0])):
                    raise DemoError(f'{slug}: evidence executable unavailable: {hook["argv"][0]}')
    # An optional read-only probe can validate Identity/authorization without creating a grant.
    if plan.get('authentication_probe'):
        execute(argv(plan['authentication_probe'], 'authentication_probe'))
    else:
        # Token acquisition is private and deliberately not represented as API validation.
        execute(['tok', '--internal', '--no-clipboard', '--no-prompt', 'racker'])
    return 'CLI, evidence executables and operator token acquisition checked; grant APIs enforce authentication and authorization.'


def public_grant(output):
    result = json.loads(output)
    UUID(result['grant_id'])
    return {key: value for key, value in result.items() if key in PUBLIC_GRANT_FIELDS}


def terminal_session(command, commands, prompt, recorder, timeout=65):
    """Drive the actual interactive CLI using a PTY; preserve target output."""
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 32, 120, 0, 0))
    process = subprocess.Popen(command, cwd=ROOT, stdin=slave, stdout=slave, stderr=slave,
                               start_new_session=True, close_fds=True)
    os.close(slave)
    regex = re.compile(prompt)
    deadline = time.monotonic() + timeout

    def read_prompt():
        output = ''
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], .25)
            if ready:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    data = b''
                if not data:
                    raise DemoError('SSH connection closed before the expected prompt')
                text = data.decode(errors='replace')
                recorder.write(text)
                output += text
                clean = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', output)
                if regex.search(clean):
                    return
            if process.poll() is not None:
                raise DemoError('SSH client exited before the expected prompt')
        raise DemoError('Timed out waiting for the SSH target prompt')

    try:
        read_prompt()
        for command in commands:
            os.write(master, (command + '\n').encode())
            read_prompt()
        os.write(master, b'exit\n')
        while process.poll() is None and time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], .25)
            if ready:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    break
                if data:
                    recorder.write(data.decode(errors='replace'))
        result = process.wait(timeout=5)
        if result:
            raise DemoError(f'SSH client failed (exit {result})')
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
        os.close(master)


def record_scenario(plan, slug, output):
    from demo_recording import Recorder
    scenario = plan['scenarios'][slug]
    recorder = Recorder(output, slug, scenario.get('title', slug))
    grant = None
    cleanup_confirmed = False
    checks = []
    success = False
    context = {'target': scenario['target'], 'kind': scenario['kind'],
               'network_mode': scenario['network_mode'], 'username': scenario.get('username'),
               'grant_id': None, 'grant': None}
    latch = plan['latch']

    def cli(arguments, *, show=True):
        recorder.command(shlex.join(['latch'] + arguments))
        text = execute(latch + arguments, timeout=150)
        if show:
            recorder.write(text + ('\n' if not text.endswith('\n') else ''))
        return text

    with tempfile.TemporaryDirectory(prefix='latch-demo-') as temporary:
        context_path = Path(temporary) / 'context.json'

        def evidence(phase):
            context['phase'] = phase
            context_path.write_text(json.dumps(context))
            context_path.chmod(0o600)
            env = dict(os.environ, LATCH_DEMO_CONTEXT=str(context_path))
            for hook in scenario['evidence'][phase]:
                recorder.write('\n# Independent inspection: ' + hook['title'] + '\n')
                recorder.command(shlex.join(hook['argv']))
                result = execute(hook['argv'], timeout=hook.get('timeout', 60), env=env)
                recorder.write(result + ('\n' if not result.endswith('\n') else ''))
                if not all(re.search(p, result) for p in hook['expect']):
                    raise DemoError(f'{phase} evidence assertion failed: {hook["title"]}')
                if any(re.search(p, result) for p in hook.get('reject', [])):
                    raise DemoError(f'{phase} evidence rejection matched: {hook["title"]}')
                checks.append({'phase': phase, 'title': hook['title'], 'passed': True})

        try:
            recorder.write('# Live lab demonstration: commands and outputs are captured from this run.\n')
            if scenario['kind'] == 'kubernetes':
                recorder.write('# Kubernetes access creates per-grant RBAC bindings, not a local user account.\n')
            elif scenario['kind'] == 'network_device':
                recorder.write('# Device login uses a temporary directory account; no device-local account is created.\n')
            if scenario['network_mode'] == 'preconfigured':
                recorder.write('# This target uses preconfigured routing. A successful grant does not create a network firewall rule.\n')
            evidence('before')
            arguments = ['grant', '--target', scenario['target'], '--transport',
                         'kubernetes' if scenario['kind'] == 'kubernetes' else 'ssh', '--ttl', '300']
            if scenario['kind'] != 'windows':
                arguments += ['--access-role', scenario.get('access_role', 'standard' if scenario['kind'] == 'linux' else 'readonly')]
            raw = cli(arguments, show=False)
            grant = public_grant(raw)
            context.update(grant_id=grant['grant_id'], grant=grant)
            recorder.write(json.dumps(grant, indent=2) + '\n')
            if grant.get('state') != 'active':
                raise DemoError('Grant did not become active')
            status = public_grant(cli(['grant-status', '--grant', grant['grant_id']], show=False))
            recorder.write(json.dumps(status, indent=2) + '\n')
            if status.get('state') != 'active':
                raise DemoError('Grant status is no longer active')
            evidence('during')
            if scenario['kind'] == 'kubernetes':
                path = cli(['kubeconfig', '--grant', grant['grant_id']]).strip()
                if not Path(path).is_file():
                    raise DemoError('CLI did not return an existing kubeconfig path')
                for arguments in scenario['commands']:
                    recorder.command(shlex.join(['kubectl', '--kubeconfig', path] + arguments))
                    recorder.write(execute([scenario.get('kubectl', 'kubectl'), '--kubeconfig', path] + arguments) + '\n')
            else:
                recorder.command('latch connect --grant ' + grant['grant_id'])
                terminal_session(latch + ['connect', '--grant', grant['grant_id']], scenario['commands'],
                                 scenario.get('prompt', r'(?m)[^\r\n]*[>$#] ?$'), recorder)
            revoked = public_grant(cli(['revoke', '--grant', grant['grant_id']], show=False))
            cleanup_confirmed = revoked.get('state') == 'revoked'
            recorder.write(json.dumps(revoked, indent=2) + '\n')
            if not cleanup_confirmed:
                raise DemoError('Grant cleanup is not confirmed revoked')
            evidence('after')
            success = True
            recorder.write('\n# COMPLETE: grant, login and configured independent evidence checks passed.\n')
        except BaseException as error:
            # Never print exception text from arbitrary subprocesses or credential sources.
            recorder.write('\n# INCOMPLETE: ' + type(error).__name__ + '; review local preflight and evidence checks.\n')
            raise
        finally:
            cleanup_error = None
            if grant and not cleanup_confirmed:
                try:
                    revoked = public_grant(cli(['revoke', '--grant', grant['grant_id']], show=False))
                    cleanup_confirmed = revoked.get('state') == 'revoked'
                except Exception:
                    cleanup_error = 'Automatic revoke failed; inspect this grant and retry cleanup.'
                if not cleanup_confirmed:
                    cleanup_error = cleanup_error or 'Grant cleanup remains pending.'
                    recorder.write('# CLEANUP REQUIRED: ' + cleanup_error + '\n')
            recorder.finish(success, metadata={'scenario': slug, 'target': scenario['target'],
                            'grant_id': grant['grant_id'] if grant else None,
                            'cleanup_confirmed': cleanup_confirmed, 'checks': checks,
                            'network_mode': scenario['network_mode'], 'cleanup_error': cleanup_error})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--scenario', action='append', help='Scenario slug; repeat to select several (default: all)')
    parser.add_argument('--output', type=Path, default=ROOT / '.state/terminal-demos')
    parser.add_argument('--check', action='store_true', help='Check configuration and prerequisites without issuing a grant')
    args = parser.parse_args()
    os.umask(0o077)
    plan = load_plan(args.plan)
    slugs = args.scenario or list(plan['scenarios'])
    if any(slug not in plan['scenarios'] for slug in slugs):
        parser.error('Unknown scenario')
    print(preflight(plan, slugs))
    if args.check:
        return
    args.output.mkdir(parents=True, exist_ok=True, mode=0o700)
    args.output.chmod(0o700)
    for slug in slugs:
        record_scenario(plan, slug, args.output)
        print(f'{slug}: recorded in {args.output}')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        detail = str(error) if isinstance(error, DemoError) else type(error).__name__
        print(f'Demo failed: {detail}. No successful completion is claimed.', file=sys.stderr)
        sys.exit(1)
