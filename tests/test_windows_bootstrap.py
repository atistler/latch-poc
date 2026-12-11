"""Execute bootstrap validators in PowerShell; stub Windows cmdlet boundaries only."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which('pwsh'), 'PowerShell is required for bootstrap validation')
class WindowsBootstrapChecks(unittest.TestCase):
    def test_live_platform_evidence_distinguishes_arm64_from_x64(self):
        from tests.live_windows_gateway import supported_platform
        data = {'product_type': 1, 'build_number': '26100', 'domain_role': 1,
                'architecture': '64-bit', 'processor_architecture': 12}
        self.assertTrue(supported_platform(data, 'windows11', 'arm64'))
        self.assertFalse(supported_platform(data, 'server', 'arm64'))
        self.assertFalse(supported_platform(data, 'windows11', 'x64'))
        self.assertFalse(supported_platform(dict(data, build_number='19045')))
        self.assertFalse(supported_platform(dict(data, domain_role=4)))
        self.assertFalse(supported_platform(dict(data, processor_architecture=0)))
        self.assertTrue(supported_platform(dict(data, product_type=3, processor_architecture=9), 'server', 'x64'))

    def test_windows_11_arm64_and_x64_are_supported_without_accepting_older_clients_or_dcs(self):
        fixture = r'''
        function Test-WindowsPlatform {
            $os=[pscustomobject]@{ProductType=1;BuildNumber='26100';OSArchitecture='ARM 64-bit Processor'}
            $machine=[pscustomobject]@{DomainRole=1}
            switch($script:scenario) {
                'windows11-x64' {$os.OSArchitecture='64-bit'}
                'first-windows11' {$os.BuildNumber='22000'}
                'windows10' {$os.BuildNumber='19045'}
                'missing-build' {$os.BuildNumber=$null}
                'invalid-build' {$os.BuildNumber='unknown'}
                '32-bit' {$os.OSArchitecture='32-bit'}
                'domain-controller' {$os.ProductType=2;$machine.DomainRole=4}
                'dc-role' {$machine.DomainRole=5}
                'server' {$os.ProductType=3;$os.BuildNumber='20348';$os.OSArchitecture='64-bit';$machine.DomainRole=3}
                'unknown-product' {$os.ProductType=0}
            }
            Assert-LatchWindowsServer -OperatingSystem $os -ComputerSystem $machine
        }
        '''
        self.check_cases(fixture, 'Test-WindowsPlatform', [
            ('windows11-arm64', True), ('windows11-x64', True), ('first-windows11', True),
            ('windows10', False), ('missing-build', False), ('invalid-build', False), ('32-bit', False),
            ('domain-controller', False), ('dc-role', False), ('server', True), ('unknown-product', False)])

    def test_bootstrap_validation_does_not_require_rdp_configuration(self):
        fixture = r'''
        $env:ProgramData='/unused-programdata'
        $script:SshCaPublicKey='ssh-ed25519 AAAA'
        $script:GatewaySources=@('192.0.2.10/32')
        $script:ManagementSources=@('192.0.2.20/32')
        $script:ValidateOnly=$true
        function Assert-LatchAdministrator {}
        function Get-CimInstance { param($ClassName)
            if ($ClassName -eq 'Win32_OperatingSystem') {
                return [pscustomobject]@{ProductType=3;OSArchitecture='64-bit';Caption='Windows Server';Version='10.0'}
            }
            if ($ClassName -eq 'Win32_ComputerSystem') { return [pscustomobject]@{DomainRole=3} }
            throw 'Bootstrap must not inspect the RDP listener'
        }
        function Get-ItemProperty { throw 'Bootstrap must not inspect RDP registry configuration' }
        function Get-Service { param($Name)
            if ($Name -ne 'sshd') { throw 'Bootstrap must not inspect the RDP service' }
            return [pscustomobject]@{Status='Running'}
        }
        function Assert-LatchRdpPrerequisites { throw 'RDP readiness is not a bootstrap prerequisite' }
        function Test-Path { return $true }
        function Get-Item { return [pscustomobject]@{Attributes=0} }
        function Get-LocalUser { return [pscustomobject]@{SID=[pscustomobject]@{Value='owned'}} }
        function Get-Content { return '{"username":"latch","sid":"owned"}' }
        function Assert-LatchProtectedPath {}
        function Initialize-LatchSshGroups {}
        function Assert-LatchLocalAccount {}
        function Assert-LatchSshConfiguration {}
        function Assert-LatchLeaseTask {}
        function Assert-LatchManagedFirewallRules {}
        function Assert-LatchFirewallRules {}
        function Test-Bootstrap {
            # Old callers may still supply these. Their values must not gate SSH setup.
            $script:RdpDnsName=if($script:scenario -eq 'disabled'){''}else{'unconfigured'}
            $script:RdpCertificateThumbprint=if($script:scenario -eq 'disabled'){''}else{'not-installed'}
            $result=Invoke-LatchWindowsBootstrap | ConvertFrom-Json
            if($result.rdp_readiness -ne 'checked_at_grant_time' -or
               'nla' -in $result.PSObject.Properties.Name) { throw 'Bootstrap claimed RDP readiness' }
        }
        '''
        self.check_cases(fixture, 'Test-Bootstrap', [('disabled', True), ('misconfigured', True)])

    def test_legacy_standing_actor_is_only_disabled_when_owned(self):
        fixture=r'''
        $script:disabled=$false
        function Get-LocalUser {
            if($script:scenario -eq 'absent'){return}
            [pscustomobject]@{SID=[pscustomobject]@{Value='owned'};Enabled=$true}
        }
        function Test-Path { return ($script:scenario -ne 'native') }
        function Assert-LatchProtectedPath { if($script:scenario -eq 'bad-acl'){throw 'Unsafe marker'} }
        function Get-Content {return ('{"username":"latch_access","sid":"'+$(if($script:scenario -eq 'replaced'){'other'}else{'owned'})+'"}')}
        function Disable-LocalUser {param($Name);if($Name -ne 'latch_access'){throw 'Wrong account'};$script:disabled=$true}
        function Test-Legacy {
            Disable-LatchLegacyActor -Name latch_access -Directory unused
            if($script:scenario -eq 'owned' -and -not $script:disabled){throw 'Standing actor left enabled'}
        }
        '''
        self.check_cases(fixture,'Test-Legacy', [('owned',True),('absent',True),('native',False),('bad-acl',False),('replaced',False)])

    def test_generated_actor_policy_uses_managed_group_and_management_source_override(self):
        self.check_cases(r'''
        function Test-ManagedGroups {
            $config=Get-LatchSshConfiguration -Name latch_access -GatewaySources @('192.0.2.10/32') -ManagementSources @('192.0.2.20/32')
            if ($config -notmatch '(?m)^AllowGroups latch_ssh_actors latch_ssh_management$' -or
                $config -notmatch '(?m)^AllowUsers \*@192.0.2.10/32 latch@192.0.2.20/32$' -or
                $config -notmatch '(?s)Match User latch.*AllowUsers latch@192.0.2.20/32' -or
                $config.Contains('latch_access')) { throw 'Standing actor login or unrestricted management source' }
        }
        ''', 'Test-ManagedGroups', [('valid', True), ('repeat', True)])

    def check_cases(self, fixture, command, cases, script_name='bootstrap.ps1'):
        script = Path(__file__).resolve().parents[1] / 'scripts/windows' / script_name
        source = '''$ErrorActionPreference='Stop'; . $env:LATCH_WINDOWS_BOOTSTRAP
        ''' + fixture + '''
        $results = foreach ($case in (ConvertFrom-Json $env:LATCH_CASES)) {
            $script:scenario = $case[0]
            try { ''' + command + '''; [pscustomobject]@{name=$case[0]; accepted=$true} }
            catch { [pscustomobject]@{name=$case[0]; accepted=$false; message=$_.Exception.Message} }
        }
        ConvertTo-Json -Compress -Depth 5 -InputObject @($results)
        '''
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-Command', source], cwd=directory,
                                    env={**os.environ, 'LATCH_WINDOWS_BOOTSTRAP': str(script),
                                         'LATCH_CASES': json.dumps(cases), 'TMPDIR': directory},
                                    capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(result.stdout)
        self.assertEqual([(item['name'], item['accepted']) for item in actual], cases, actual)

    def test_certificate_identity_uses_typed_san_and_not_common_name(self):
        fixture = r"""
        function Test-CertificateIdentity {
        $identity='100.64.10.121'
        $raw=[byte[]](0x30,6,0x87,4,100,64,10,121)
        if ($script:scenario -eq 'dns-only') { $raw=[byte[]](0x30,15,0x82,13)+[Text.Encoding]::ASCII.GetBytes('100.64.10.121') }
        if ($script:scenario -eq 'wrong-ip') { $raw=[byte[]](0x30,6,0x87,4,100,64,10,122) }
        if ($script:scenario -eq 'truncated') { $raw=[byte[]](0x30,7,0x87,4,100,64,10,121) }
        if ($script:scenario -eq 'dns') { $identity='WIN.test';$raw=[byte[]](0x30,10,0x82,8)+[Text.Encoding]::ASCII.GetBytes('win.test') }
        $certificate=[pscustomobject]@{Extensions=@([pscustomobject]@{Oid=[pscustomobject]@{Value='2.5.29.17'};RawData=$raw})}
        Assert-LatchRuntimeRdpCertificateIdentity -Certificate $certificate -Name $identity
        }
        """
        self.check_cases(fixture, 'Test-CertificateIdentity', [
            ('valid',True),('wrong-ip',False),('dns-only',False),('truncated',False),('dns',True)], script_name='accounts.ps1')

    def test_system_sweeper_checks_program_arguments_identity_and_interval(self):
        fixture = r"""
        function Get-ScheduledTask {
            $task=[pscustomobject]@{Principal=[pscustomobject]@{UserId='SYSTEM';RunLevel='Highest'};
              Actions=@([pscustomobject]@{Execute='C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe';Arguments='-NoProfile -NonInteractive -File C:\ProgramData\Latch\WindowsAccess\accounts.ps1 -Sweep'});
              Triggers=@([pscustomobject]@{Enabled=$true;Repetition=[pscustomobject]@{Interval='PT1M'}});State='Ready'}
            if($script:scenario -eq 'user'){$task.Principal.UserId='someone'}
            if($script:scenario -eq 'unelevated'){$task.Principal.RunLevel='Limited'}
            if($script:scenario -eq 'command'){$task.Actions[0].Execute='cmd.exe'}
            if($script:scenario -eq 'arguments'){$task.Actions[0].Arguments+=' extra'}
            if($script:scenario -eq 'interval'){$task.Triggers[0].Repetition.Interval='PT5M'}
            if($script:scenario -eq 'disabled'){$task.State='Disabled'}
            $task
        }
        """
        self.check_cases(fixture, 'Assert-LatchLeaseTask', [('valid',True),('user',False),('unelevated',False),('command',False),('arguments',False),('interval',False),('disabled',False)])

    def test_owned_account_is_enabled_standard_and_in_required_groups(self):
        fixture = '''
        function Get-LocalUser { param($Name)
            if ($script:scenario -eq 'missing') { return }
            [pscustomobject]@{Enabled=($script:scenario -ne 'disabled'); SID=[pscustomobject]@{Value='account-sid'}}
        }
        function Get-LocalGroup { param($SID, $Name)
            if ($Name -and $script:scenario -eq 'no-optional-ssh-group') { return }
            [pscustomobject]@{Name=$(if($SID){$SID}else{$Name})}
        }
        function Get-LocalGroupMember { param($Group)
            $member = $Group.Name -notin @('S-1-5-32-544','S-1-5-32-555')
            if ($script:scenario -eq 'administrator' -and $Group.Name -eq 'S-1-5-32-544') { $member=$true }
            if ($script:scenario -eq 'missing-users' -and $Group.Name -eq 'S-1-5-32-545') { $member=$false }
            if ($script:scenario -eq 'rdp-member' -and $Group.Name -eq 'S-1-5-32-555') { $member=$true }
            if ($script:scenario -eq 'missing-ssh' -and $Group.Name -eq 'OpenSSH Users') { $member=$false }
            if ($member) { [pscustomobject]@{SID=[pscustomobject]@{Value='account-sid'}} }
        }
        '''
        self.check_cases(fixture, 'Assert-LatchLocalAccount -Name latch_access', [
            ('valid', True), ('no-optional-ssh-group', True), ('missing', False), ('disabled', False),
            ('administrator', False), ('missing-users', False), ('rdp-member', False), ('missing-ssh', False)])

    def test_owned_firewall_rules_match_exact_transport_and_source_policy(self):
        fixture = '''
        function Get-NetFirewallRule { param($Name, $PolicyStore)
            if ($PolicyStore -ne 'ActiveStore') { throw 'Effective policy store required' }
            if ($Name -ne 'Latch-Windows-SSH') { throw 'RDP firewall is externally managed' }
            if ($script:scenario -eq 'missing') { return }
            $rule = [pscustomobject]@{Name=$Name; Enabled='True'; Direction='Inbound'; Action='Allow'; Profile='Any'}
            if ($script:scenario -eq 'disabled') { $rule.Enabled='False' }
            if ($script:scenario -eq 'outbound') { $rule.Direction='Outbound' }
            if ($script:scenario -eq 'blocked') { $rule.Action='Block' }
            if ($script:scenario -eq 'profile') { $rule.Profile='Domain' }
            $rule
            if ($script:scenario -eq 'duplicate') { $rule }
        }
        function Get-NetFirewallPortFilter {
            [CmdletBinding()] param([Parameter(ValueFromPipeline)]$InputObject)
            process {
                $port = if($InputObject.Name -eq 'Latch-Windows-SSH'){'22'}else{'3389'}
                if ($script:scenario -eq 'extra-port') { $port=@($port,'443') }
                if ($script:scenario -eq 'range') { $port='20-4000' }
                [pscustomobject]@{Protocol=$(if($script:scenario -eq 'udp'){'UDP'}else{'6'}); LocalPort=$port}
            }
        }
        function Get-NetFirewallAddressFilter {
            [CmdletBinding()] param([Parameter(ValueFromPipeline)]$InputObject)
            process {
                $addresses = @('192.0.2.10')
                if($InputObject.Name -eq 'Latch-Windows-SSH') { $addresses+= '192.0.2.20/32' }
                if($script:scenario -eq 'any-source') { $addresses=@('Any') }
                if($script:scenario -eq 'extra-source') { $addresses+= '198.51.100.1' }
                [pscustomobject]@{RemoteAddress=$addresses}
            }
        }
        '''
        self.check_cases(fixture, "Assert-LatchManagedFirewallRules -GatewaySources @('192.0.2.10/32') -ManagementSources @('192.0.2.20')", [
            ('valid', True), ('missing', False), ('disabled', False), ('outbound', False),
            ('blocked', False), ('profile', False), ('duplicate', False), ('extra-port', False),
            ('range', False), ('udp', False), ('any-source', False), ('extra-source', False)])

    def test_ssh_syntax_and_effective_account_configuration_are_checked(self):
        fixture = '''
        $configuration = New-TemporaryFile
        function Invoke-LatchSshd {
            param([string[]]$Arguments)
            $output = "port 22`npasswordauthentication no`nauthenticationmethods publickey`nallowtcpforwarding no`nauthorizedkeysfile none`ntrustedusercakeys C:/ProgramData/ssh/latch_ca.pub`npubkeyacceptedalgorithms ssh-ed25519-cert-v01@openssh.com,rsa-sha2-512-cert-v01@openssh.com,rsa-sha2-256-cert-v01@openssh.com,ecdsa-sha2-nistp256-cert-v01@openssh.com`nauthorizedprincipalsfile none`nallowgroups latch_ssh_actors latch_ssh_management"
            $exitCode = 0
            if ($Arguments -ccontains '-t' -and $script:scenario -eq 'syntax') { $exitCode=1 }
            if ($Arguments -ccontains '-T') {
                if ($Arguments -notcontains '-C') { throw 'Effective user context required' }
                if ($script:scenario -eq 'effective-exit') { $exitCode=1 }
                if ($script:scenario -eq 'password-disabled') { $output=$output.Replace('passwordauthentication no','passwordauthentication yes') }
                if ($script:scenario -eq 'key-bypass') { $output=$output.Replace('authenticationmethods publickey','authenticationmethods any') }
                if ($script:scenario -eq 'forwarding') { $output=$output.Replace('allowtcpforwarding no','allowtcpforwarding yes') }
                if ($script:scenario -eq 'raw-key') { $output=$output.Replace('authorizedkeysfile none','authorizedkeysfile .ssh/authorized_keys') }
                if ($script:scenario -eq 'missing-group') { $output=$output.Replace('allowgroups latch_ssh_actors latch_ssh_management','allowgroups latch_ssh_management') }
                if ($script:scenario -eq 'extra-group') { $output=$output.Replace('allowgroups latch_ssh_actors latch_ssh_management','allowgroups latch_ssh_actors latch_ssh_management administrators') }
                if ($script:scenario -eq 'wrong-port') { $output=$output.Replace('port 22','port 2222') }
                if ($script:scenario -eq 'source-override' -and ($Arguments -join ' ') -match 'addr=192.0.2.20') {
                    $output=$output.Replace('authenticationmethods publickey','authenticationmethods password')
                }
            }
            [pscustomobject]@{ExitCode=$exitCode; Output=$output}
        }
        '''
        self.check_cases(fixture, "Assert-LatchSshConfiguration -Name latch_access -Configuration $configuration.FullName -Sources @('192.0.2.10/32','192.0.2.20')", [
            ('valid', True), ('syntax', False), ('effective-exit', False), ('password-disabled', False),
            ('key-bypass', False), ('forwarding', False), ('wrong-port', False), ('source-override', False), ('raw-key', False), ('missing-group', False), ('extra-group', False)])

    def test_generated_management_policy_cannot_open_shell_or_use_raw_keys(self):
        fixture = r"""
        function Invoke-LatchSshd {
            param([string[]]$Arguments)
            $output = "port 22`npasswordauthentication no`nauthenticationmethods publickey`nallowtcpforwarding no`nauthorizedkeysfile none`ntrustedusercakeys C:/ProgramData/ssh/latch_ca.pub`npubkeyacceptedalgorithms ssh-ed25519-cert-v01@openssh.com`nauthorizedprincipalsfile none`nallowgroups latch_ssh_actors latch_ssh_management`npermittty no`ndisableforwarding yes`nforcecommand powershell.exe -NoProfile -NonInteractive -File C:/ProgramData/Latch/WindowsAccess/accounts.ps1"
            if ($script:scenario -eq 'shell') { $output=$output.Replace('forcecommand powershell.exe -NoProfile -NonInteractive -File C:/ProgramData/Latch/WindowsAccess/accounts.ps1','forcecommand none') }
            if ($script:scenario -eq 'tty') { $output=$output.Replace('permittty no','permittty yes') }
            if ($script:scenario -eq 'forwarding') { $output=$output.Replace('disableforwarding yes','disableforwarding no') }
            if ($script:scenario -eq 'raw-key') { $output=$output.Replace('ssh-ed25519-cert-v01@openssh.com','ssh-ed25519') }
            [pscustomobject]@{ ExitCode=0; Output=$output }
        }
        $configuration = New-TemporaryFile
        """
        self.check_cases(fixture, "Assert-LatchSshConfiguration -Name latch -Configuration $configuration.FullName -Sources @('192.0.2.20') -Management", [
            ('valid', True), ('shell', False), ('tty', False), ('forwarding', False), ('raw-key', False)])


if __name__ == '__main__':
    unittest.main()
