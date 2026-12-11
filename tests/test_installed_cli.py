"""Checkout discovery and executable boundaries outside the source directory."""
import ast
import configparser
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import latch_cli
import latch_lab_cli


class InstalledCommand(unittest.TestCase):
    def test_source_checkout_resolves_without_package_metadata(self):
        root = Path(__file__).resolve().parents[1]
        with patch.dict('os.environ', {}, clear=True), \
             patch.object(latch_cli, '__file__', str(root / 'latch_cli.py')), \
             patch.object(latch_cli, 'distribution') as metadata:
            self.assertEqual(latch_cli.checkout(), root)
        metadata.assert_not_called()

    def test_entry_point_dispatches_to_cli_module(self):
        commands = Mock()
        root = Path(__file__).resolve().parents[1]
        with patch.object(latch_cli, 'checkout', return_value=root), \
             patch.object(sys, 'path', sys.path.copy()), \
             patch.dict(sys.modules, {'cli': commands}):
            latch_cli.main()
        commands.cli.assert_called_once_with()

    def test_lab_entry_point_dispatches_to_lab_module(self):
        commands = Mock()
        root = Path(__file__).resolve().parents[1]
        with patch.object(latch_lab_cli, 'checkout', return_value=root), \
             patch.object(sys, 'path', sys.path.copy()), \
             patch.dict(sys.modules, {'lab_cli': commands}):
            latch_lab_cli.main()
        commands.cli.assert_called_once_with()

    def test_pip_source_checkout_used_outside_repository(self):
        metadata = Mock()
        metadata.read_text.return_value = json.dumps({'url': 'file:///tmp/Latch%20POC'})
        with patch.dict('os.environ', {}, clear=True), \
             patch.object(latch_cli, '__file__', '/venv/site-packages/latch_cli.py'), \
             patch.object(latch_cli, 'distribution', return_value=metadata):
            self.assertEqual(latch_cli.checkout(), Path('/tmp/Latch POC').resolve())

    def test_explicit_checkout_overrides_install_location(self):
        with tempfile.TemporaryDirectory() as temporary, \
             patch.dict('os.environ', {'LATCH_ROOT': temporary}):
            self.assertEqual(latch_cli.checkout(), Path(temporary).resolve())


class InstalledEntrypointProcesses(unittest.TestCase):
    """Stage installed module/metadata fixtures without pip or network dependencies.

    Execute the project's declared entrypoints in fresh processes. Keeping only
    the two installed modules outside the checkout exercises real direct_url.json
    discovery rather than accidentally importing the source entrypoint modules.
    Wheel construction/installation is a separate packaging smoke check.
    """

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='Latch installed commands ')
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.caller = base / 'external working directory'
        self.caller.mkdir()
        self.installed = base / 'site-packages'
        self.installed.mkdir()
        root = Path(__file__).resolve().parents[1]
        for filename in ('latch_cli.py', 'latch_lab_cli.py'):
            shutil.copyfile(root / filename, self.installed / filename)
        project = configparser.ConfigParser()
        project.read(root / 'pyproject.toml')
        entrypoints = {name: ast.literal_eval(value)
                       for name, value in project['project.scripts'].items()}
        self.assertEqual(entrypoints, {'latch': 'latch_cli:main', 'latch-lab': 'latch_lab_cli:main'})
        metadata = self.installed / 'latch_poc-0.1.0.dist-info'
        metadata.mkdir()
        (metadata / 'METADATA').write_text('Metadata-Version: 2.1\nName: latch-poc\nVersion: 0.1.0\n')
        (metadata / 'direct_url.json').write_text(json.dumps({'url': root.as_uri()}))
        (metadata / 'entry_points.txt').write_text('[console_scripts]\n' + ''.join(
            f'{name} = {value}\n' for name, value in entrypoints.items()))
        self.entrypoints = {}
        for name in entrypoints:
            script = base / name
            script.write_text(
                'from importlib.metadata import distribution\n'
                f'next(ep for ep in distribution("latch-poc").entry_points if ep.name == {name!r}).load()()\n')
            self.entrypoints[name] = script
        self.environment = {key: value for key, value in os.environ.items()
                            if not key.startswith(('LAB_', 'LATCH_'))}
        self.environment.update(PYTHONPATH=str(self.installed), PYTHONDONTWRITEBYTECODE='1',
                                LAB_BACKEND='legacy', PATH='')

    def invoke(self, entrypoint, *arguments):
        result = subprocess.run([sys.executable, str(self.entrypoints[entrypoint]), *arguments],
                                cwd=self.caller, env=self.environment, text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(list(self.caller.iterdir()), [], 'CLI created files in the caller directory')
        return result

    def test_both_entrypoints_resolve_checkout_and_display_distinct_help(self):
        for name, choices in (
            ('latch', '{grant,grant-status,revoke,connect,sessions,kubeconfig}'),
            ('latch-lab', '{up,install,provision,status,logs,host-shell,certificate,verify,down,doctor,network-up,network-verify,network-down,windows-enable-rdp}'),
        ):
            with self.subTest(entrypoint=name):
                result = self.invoke(name, '--help')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('usage: ' + name + ' ', result.stdout)
                self.assertIn(choices, result.stdout)
                self.assertEqual(result.stderr, '')

    def test_moved_commands_are_rejected_by_access_executable_without_running_tools(self):
        for name in ('up', 'install', 'provision', 'status', 'logs', 'host-shell',
                     'certificate', 'verify', 'down', 'doctor', 'network-up',
                     'network-verify', 'network-down'):
            with self.subTest(command=name):
                result = self.invoke('latch', name)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('use latch-lab ' + name, result.stderr)
                self.assertNotIn('Traceback', result.stderr)

    def test_lab_executable_rejects_access_commands(self):
        for name in ('grant', 'grant-status', 'revoke', 'connect', 'sessions'):
            with self.subTest(command=name):
                result = self.invoke('latch-lab', name)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('invalid choice', result.stderr)
                self.assertNotIn('Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
