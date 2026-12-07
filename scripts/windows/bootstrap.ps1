<#
.SYNOPSIS
Prepare temporary actor accounts and restricted management on Windows Server.
.DESCRIPTION
Run in an elevated Windows PowerShell session on the acceptance target, after
installing a CA-issued RDP certificate (Server Authentication EKU, endpoint DNS/IP SAN and
private key) in LocalMachine\My. Supply its public issuing CA to the gateway's
system trust store separately. No self-signed leaf bypass is provided.

Example (supply only the public SSH CA; local account passwords are generated and discarded):
  .\bootstrap.ps1 -SshCaPublicKey <PUBLIC_CA> -GatewaySources 192.0.2.10/32 -ManagementSources 192.0.2.20/32 `
    -RdpDnsName win-server.example.test -RdpCertificateThumbprint <THUMBPRINT>

This changes target services and restricts the standard inbound SSH/RDP firewall
rules. Run from a console or an independently verified management path. Existing
unmanaged accounts are never adopted. Domain controllers are unsupported because
they do not have the normal local account database used by this workflow.
#>
[CmdletBinding()]
param(
    # Compatibility only: identifies an owned legacy standing actor to disable.
    [string]$AccountName,
    [string]$SshCaPublicKey,
    [string]$HelperScript,
    [string[]]$GatewaySources,
    [string[]]$ManagementSources = @(),
    [string]$RdpDnsName,
    [string]$RdpCertificateThumbprint,
    [string]$CaCertificatePath,
    [switch]$ValidateOnly
)

function Assert-LatchWindowsServer {
    param([Parameter(Mandatory)]$OperatingSystem, [Parameter(Mandatory)]$ComputerSystem)
    if ([int]$ComputerSystem.DomainRole -ge 4 -or [int]$OperatingSystem.ProductType -eq 2) {
        throw 'Domain controllers are unsupported: a normal local account database is required.'
    }
    if ([int]$OperatingSystem.ProductType -ne 3) {
        throw 'A Windows Server target is required; Windows client editions do not satisfy acceptance.'
    }
    if ($OperatingSystem.OSArchitecture -notmatch '64') {
        throw 'An x64 Windows Server target is required.'
    }
}

function Assert-LatchSourceAddress {
    param([Parameter(Mandatory)][string]$Address)
    $parts = $Address.Split('/')
    $parsed = $null
    if ($parts.Count -gt 2 -or -not [System.Net.IPAddress]::TryParse($parts[0], [ref]$parsed)) {
        throw 'Firewall sources must be explicit IP addresses or CIDRs.'
    }
    $maximum = if ($parsed.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork) { 32 } else { 128 }
    if ($parts.Count -eq 2) {
        $prefix = 0
        if (-not [int]::TryParse($parts[1], [ref]$prefix) -or $prefix -lt 1 -or $prefix -gt $maximum) {
            throw 'Firewall source CIDRs must have a nonzero valid prefix.'
        }
    }
    if ($parsed.Equals([System.Net.IPAddress]::Any) -or $parsed.Equals([System.Net.IPAddress]::IPv6Any)) {
        throw 'Unrestricted firewall sources are forbidden.'
    }
}

function Test-LatchAccessPortFilter {
    param([Parameter(Mandatory)]$PortFilter)
    if ($PortFilter.Protocol -notin @('TCP', '6', 'Any', '256')) { return $false }
    foreach ($entry in @($PortFilter.LocalPort)) {
        foreach ($part in ([string]$entry).Split(',')) {
            $port = $part.Trim()
            if ($port -eq 'Any') { return $true }
            if ($port -match '^([0-9]+)\s*-\s*([0-9]+)$') {
                $first = 0
                $last = 0
                if ([int]::TryParse($Matches[1], [ref]$first) -and
                    [int]::TryParse($Matches[2], [ref]$last) -and
                    $first -le $last -and $first -ge 0 -and $last -le 65535 -and
                    (($first -le 22 -and $last -ge 22) -or ($first -le 3389 -and $last -ge 3389))) {
                    return $true
                }
            } elseif ($port -match '^[0-9]+$') {
                $number = 0
                if ([int]::TryParse($port, [ref]$number) -and $number -in @(22, 3389)) { return $true }
            }
        }
    }
    return $false
}

function Assert-LatchFirewallRules {
    # Other operator-defined rules/GPO can broaden access even when the two
    # managed rules are narrow. Include ranges and lists, not just exact ports.
    $otherRules = @(Get-NetFirewallRule -Enabled True -Direction Inbound -Action Allow |
        Where-Object { $_.Name -notin @('Latch-Windows-SSH', 'Latch-Windows-RDP') } |
        Where-Object { @($_ | Get-NetFirewallPortFilter | Where-Object {
            Test-LatchAccessPortFilter -PortFilter $_
        }).Count -gt 0 } | Select-Object -ExpandProperty Name)
    if ($otherRules.Count -gt 0) {
        throw ('Review additional inbound rules before acceptance: ' + ($otherRules -join ', '))
    }
}

function ConvertTo-LatchSourceKey {
    param([Parameter(Mandatory)][string]$Address)
    Assert-LatchSourceAddress -Address $Address
    $parts = $Address.Split('/')
    $ip = [Net.IPAddress]::Parse($parts[0])
    $bytes = $ip.GetAddressBytes()
    $prefix = if ($parts.Count -eq 2) { [int]$parts[1] } else { $bytes.Length * 8 }
    for ($index = 0; $index -lt $bytes.Length; $index++) {
        $bits = [Math]::Max(0, [Math]::Min(8, $prefix - 8 * $index))
        $mask = if ($bits -eq 0) { 0 } else { (255 -shl (8 - $bits)) -band 255 }
        $bytes[$index] = $bytes[$index] -band $mask
    }
    $network = New-Object Net.IPAddress -ArgumentList (, $bytes)
    return $network.ToString() + '/' + $prefix
}

function Assert-LatchManagedFirewallRules {
    param([Parameter(Mandatory)][string[]]$GatewaySources, [string[]]$ManagementSources = @())
    foreach ($name in @('Latch-Windows-SSH', 'Latch-Windows-RDP')) {
        $rules = @(Get-NetFirewallRule -Name $name -PolicyStore ActiveStore -ErrorAction Stop)
        if ($rules.Count -ne 1 -or [string]$rules[0].Enabled -ne 'True' -or
            [string]$rules[0].Direction -ne 'Inbound' -or [string]$rules[0].Action -ne 'Allow' -or
            [string]$rules[0].Profile -ne 'Any') {
            throw 'Managed Windows access firewall rule is missing, disabled or has unexpected policy.'
        }
        $ports = @($rules[0] | Get-NetFirewallPortFilter)
        $expectedPort = if ($name -eq 'Latch-Windows-SSH') { '22' } else { '3389' }
        if ($ports.Count -ne 1 -or [string]$ports[0].Protocol -notin @('TCP', '6') -or
            @($ports[0].LocalPort).Count -ne 1 -or [string]$ports[0].LocalPort -ne $expectedPort) {
            throw 'Managed Windows access firewall ports do not match the bootstrap policy.'
        }
        $addresses = @($rules[0] | Get-NetFirewallAddressFilter)
        $expected = @($GatewaySources)
        if ($name -eq 'Latch-Windows-SSH') { $expected += @($ManagementSources) }
        $expected = @($expected | ForEach-Object { ConvertTo-LatchSourceKey $_ } | Sort-Object -Unique)
        if ($addresses.Count -ne 1 -or -not $addresses[0].RemoteAddress) {
            throw 'Managed Windows access firewall source scope is missing.'
        }
        $actual = @($addresses[0].RemoteAddress | ForEach-Object { ConvertTo-LatchSourceKey $_ } | Sort-Object -Unique)
        if (@(Compare-Object -ReferenceObject $expected -DifferenceObject $actual).Count -ne 0) {
            throw 'Managed Windows access firewall sources do not match the bootstrap policy.'
        }
    }
}

function Assert-LatchLocalAccount {
    param([Parameter(Mandatory)][string]$Name, [switch]$Management)
    $user = Get-LocalUser -Name $Name -ErrorAction Stop
    if (-not $user -or -not $user.Enabled) { throw 'The dedicated local account must exist and be enabled.' }
    foreach ($sid in @('S-1-5-32-544', 'S-1-5-32-545', 'S-1-5-32-555')) {
        $group = Get-LocalGroup -SID $sid
        $member = $user.SID.Value -in @(Get-LocalGroupMember -Group $group | ForEach-Object { $_.SID.Value })
        $required = $sid -eq 'S-1-5-32-545' -or ($Management -and $sid -eq 'S-1-5-32-544')
        if ($member -ne $required) { throw 'Local SSH account groups do not match the standard actor or restricted management policy.' }
    }
    $sshGroup = Get-LocalGroup -Name 'OpenSSH Users' -ErrorAction SilentlyContinue
    if ($sshGroup -and $user.SID.Value -notin @(Get-LocalGroupMember -Group $sshGroup | ForEach-Object { $_.SID.Value })) {
        throw 'The dedicated local account must belong to the installed OpenSSH Users group.'
    }
}

function Invoke-LatchSshd {
    param([Parameter(Mandatory)][string[]]$Arguments)
    $output = & "$env:WINDIR\System32\OpenSSH\sshd.exe" @Arguments 2>&1
    return [pscustomobject]@{ ExitCode = $LASTEXITCODE; Output = ($output -join "`n") }
}

function Assert-LatchSshConfiguration {
    param([Parameter(Mandatory)][string]$Name, [Parameter(Mandatory)][string]$Configuration,
          [Parameter(Mandatory)][string[]]$Sources, [switch]$Management)
    if (-not (Test-Path -LiteralPath $Configuration -PathType Leaf)) { throw 'OpenSSH configuration is missing.' }
    $syntax = Invoke-LatchSshd -Arguments @('-t', '-f', $Configuration)
    if ($syntax.ExitCode -ne 0) { throw 'OpenSSH rejected the configuration; inspect the saved pre-Latch configuration.' }
    foreach ($source in @($Sources | Sort-Object -Unique)) {
        $address = $source.Split('/')[0]
        $context = "user=$Name,host=localhost,addr=$address,laddr=127.0.0.1,lport=22"
        $result = Invoke-LatchSshd -Arguments @('-T', '-f', $Configuration, '-C', $context)
        if ($result.ExitCode -ne 0) { throw 'OpenSSH could not validate the dedicated account configuration.' }
        $effective = @{}
        foreach ($line in ($result.Output -split '\r?\n')) {
            $fields = $line.Trim() -split '\s+', 2
            if ($fields.Count -eq 2) {
                if (-not $effective.ContainsKey($fields[0])) { $effective[$fields[0]] = @() }
                $effective[$fields[0]] += @($fields[1])
            }
        }
        foreach ($setting in @{port='22'; passwordauthentication='no'; authenticationmethods='publickey'; allowtcpforwarding='no'; authorizedkeysfile='none'}.GetEnumerator()) {
            if (@($effective[$setting.Key]).Count -ne 1 -or $effective[$setting.Key][0] -ne $setting.Value) {
                throw 'OpenSSH requires port 22, CA-only public-key authentication and no TCP forwarding.'
            }
        }
        $groups = @($effective['allowgroups'] -split '\s+' | Where-Object { $_ } | Sort-Object)
        if (($groups -join ',') -cne 'latch_ssh_actors,latch_ssh_management') {
            throw 'OpenSSH must admit only the managed actor and management groups.'
        }
        if (@($effective['trustedusercakeys']).Count -ne 1 -or $effective['trustedusercakeys'][0] -eq 'none' -or
            @($effective['authorizedprincipalsfile']).Count -ne 1 -or $effective['authorizedprincipalsfile'][0] -ne 'none') {
            throw 'OpenSSH requires a trusted CA and certificate principals matching the login username.'
        }
        $accepted = if ($effective.ContainsKey('pubkeyacceptedalgorithms')) { $effective['pubkeyacceptedalgorithms'] } else { $effective['pubkeyacceptedkeytypes'] }
        $algorithms = @($accepted -split ',')
        if (-not $algorithms.Count -or @($algorithms | Where-Object { $_ -notmatch '-cert-v01@openssh\.com$' }).Count) {
            throw 'OpenSSH must reject ordinary public keys and accept only user certificates.'
        }
        if ($Management) {
            if ($effective['permittty'][0] -ne 'no' -or $effective['disableforwarding'][0] -ne 'yes' -or
                $effective['forcecommand'][0] -notmatch '^([A-Za-z]:/Windows/System32/WindowsPowerShell/v1.0/)?powershell\.exe -NoProfile -NonInteractive -File C:/ProgramData/Latch/WindowsAccess/accounts\.ps1$') {
                throw 'The management SSH account must run only the account helper without TTY or forwarding.'
            }
        }
    }
}

function Protect-LatchDirectory {
    param([Parameter(Mandatory)][string]$Path)
    if ((Test-Path -LiteralPath $Path) -and ((Get-Item -LiteralPath $Path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Latch directories cannot be reparse points.' }
    New-Item -ItemType Directory -Path $Path -Force | Out-Null
    $acl = New-Object System.Security.AccessControl.DirectorySecurity
    $acl.SetAccessRuleProtection($true, $false)
    $acl.SetOwner((New-Object System.Security.Principal.SecurityIdentifier('S-1-5-32-544')))
    foreach ($sid in @('S-1-5-18', 'S-1-5-32-544')) {
        $identity = New-Object System.Security.Principal.SecurityIdentifier($sid)
        $rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
            $identity, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $Path -AclObject $acl
}

function Assert-LatchProtectedPath {
    param([Parameter(Mandatory)][string]$Path)
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Latch paths cannot be reparse points.' }
    $acl = Get-Acl -LiteralPath $Path
    if ($item.PSIsContainer -and -not $acl.AreAccessRulesProtected) { throw 'Latch paths must disable inherited permissions.' }
    if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin @('S-1-5-18','S-1-5-32-544')) {
        throw 'Latch paths require SYSTEM or Administrators ownership.'
    }
    foreach ($rule in $acl.Access) {
        if ($rule.AccessControlType -eq 'Allow' -and $rule.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value -notin @('S-1-5-18','S-1-5-32-544')) {
            throw 'Latch paths require SYSTEM/Administrators-only ACLs.'
        }
    }
}

function New-LatchRandomPassword {
    $bytes = New-Object byte[] 48
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $random.GetBytes($bytes) } finally { $random.Dispose() }
    # Complexity is guaranteed independently of the random Base64 sample.
    $plain = 'aA1!' + [Convert]::ToBase64String($bytes)
    try { return ConvertTo-SecureString $plain -AsPlainText -Force } finally { $plain=$null; [Array]::Clear($bytes,0,$bytes.Length) }
}

function Get-LatchSshConfiguration {
    param([string]$Name, [string[]]$GatewaySources, [string[]]$ManagementSources)
    $allowed = @($GatewaySources | ForEach-Object { '*@' + $_ }) + @($ManagementSources | ForEach-Object { 'latch@' + $_ })
    $managementAllowed = @($ManagementSources | ForEach-Object { 'latch@' + $_ })
    $algorithms = 'ssh-ed25519-cert-v01@openssh.com,rsa-sha2-512-cert-v01@openssh.com,rsa-sha2-256-cert-v01@openssh.com,ecdsa-sha2-nistp256-cert-v01@openssh.com'
    return @"
# Latch-managed dedicated Windows access policy. Previous config: sshd_config.before-latch
Port 22
PasswordAuthentication no
ChallengeResponseAuthentication no
PubkeyAuthentication yes
AuthenticationMethods publickey
AuthorizedKeysFile none
AuthorizedPrincipalsFile none
TrustedUserCAKeys C:/ProgramData/ssh/latch_ca.pub
PubkeyAcceptedKeyTypes $algorithms
AllowUsers $($allowed -join ' ')
AllowGroups latch_ssh_actors latch_ssh_management
AllowTcpForwarding no
DisableForwarding yes
Match User latch
    AllowUsers $($managementAllowed -join ' ')
    ForceCommand C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -NoProfile -NonInteractive -File C:/ProgramData/Latch/WindowsAccess/accounts.ps1
    PermitTTY no
    DisableForwarding yes
"@
}

function Initialize-LatchSshGroups {
    param([string]$Directory, [switch]$ValidateOnly)
    foreach ($name in @('latch_ssh_actors','latch_ssh_management')) {
        $markerPath=Join-Path $Directory ($name+'.group.json')
        $group=Get-LocalGroup -Name $name -ErrorAction SilentlyContinue
        if ($group) {
            if (-not (Test-Path -LiteralPath $markerPath)) { throw 'Refusing to adopt an unmanaged SSH group.' }
            Assert-LatchProtectedPath $markerPath
            $marker=Get-Content -LiteralPath $markerPath -Raw | ConvertFrom-Json
            if ($marker.name -cne $name -or $marker.sid -cne $group.SID.Value) { throw 'SSH group ownership mismatch.' }
        } elseif ($ValidateOnly) { throw 'A managed SSH group is missing.' }
        else {
            $group=New-LocalGroup -Name $name -Description 'Latch managed SSH admission group'
            @{name=$name;sid=$group.SID.Value} | ConvertTo-Json | Set-Content -LiteralPath $markerPath -Encoding UTF8
            Assert-LatchProtectedPath $markerPath
        }
        if ($name -eq 'latch_ssh_management') {
            $members=@(Get-LocalGroupMember -Group $group)
            $management=Get-LocalUser -Name latch -ErrorAction Stop
            if (@($members | Where-Object {$_.SID.Value -ne $management.SID.Value}).Count) { throw 'Only latch may belong to the management SSH group.' }
            if ($management.SID.Value -notin @($members | ForEach-Object {$_.SID.Value})) {
                if ($ValidateOnly) { throw 'Management SSH group membership is missing.' }
                Add-LocalGroupMember -Group $group -Member $management
            }
        }
    }
}

function Disable-LatchLegacyActor {
    param([string]$Name,[string]$Directory,[switch]$ValidateOnly)
    if (-not $Name) { return }
    $account=Get-LocalUser -Name $Name -ErrorAction SilentlyContinue
    if (-not $account) { return }
    $markerPath=Join-Path $Directory ($Name+'.json')
    if (-not (Test-Path -LiteralPath $markerPath)) { throw 'Refusing to alter an unmanaged legacy local account.' }
    Assert-LatchProtectedPath $markerPath
    $marker=Get-Content -LiteralPath $markerPath -Raw | ConvertFrom-Json
    if ($marker.username -cne $Name -or $marker.sid -cne $account.SID.Value) { throw 'Legacy account ownership mismatch.' }
    if ($ValidateOnly) {
        if ($account.Enabled) { throw 'Legacy standing actor account must be disabled.' }
    } else { Disable-LocalUser -Name $Name -ErrorAction Stop }
}

function Read-LatchDerLength {
    param([byte[]]$Bytes, [ref]$Offset, [int]$Limit)
    if ($Offset.Value -ge $Limit) { throw 'Truncated certificate SAN.' }
    $length=[int]$Bytes[$Offset.Value]; $Offset.Value++
    if ($length -band 128) {
        $count=$length -band 127
        if ($count -lt 1 -or $count -gt 2 -or $Offset.Value+$count -gt $Limit) { throw 'Invalid certificate SAN length.' }
        $length=0
        for ($i=0;$i -lt $count;$i++) { $length=($length*256)+$Bytes[$Offset.Value];$Offset.Value++ }
    }
    if ($length -gt $Limit-$Offset.Value) { throw 'Truncated certificate SAN value.' }
    return $length
}

function Assert-LatchRdpCertificateIdentity {
    param($Certificate, [string]$Name)
    # DnsNameList is unsuitable for IP identities: require typed SAN entries,
    # never a common name or a DNS SAN containing the textual IP address.
    $extensions=@($Certificate.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.17' })
    if ($extensions.Count -ne 1) { throw 'Exactly one certificate SAN is required.' }
    [byte[]]$bytes=$extensions[0].RawData
    if ($bytes.Count -lt 2 -or $bytes.Count -gt 65536 -or $bytes[0] -ne 48) { throw 'Invalid certificate SAN.' }
    $offset=1
    $length=Read-LatchDerLength $bytes ([ref]$offset) $bytes.Count
    if ($offset+$length -ne $bytes.Count) { throw 'Invalid certificate SAN sequence.' }
    $address=$null
    $isIp=[Net.IPAddress]::TryParse($Name,[ref]$address)
    $matched=$false
    while ($offset -lt $bytes.Count) {
        $tag=$bytes[$offset];$offset++
        $length=Read-LatchDerLength $bytes ([ref]$offset) $bytes.Count
        if ($length -eq 0) { throw 'Empty certificate SAN.' }
        [byte[]]$value=$bytes[$offset..($offset+$length-1)]
        if ($isIp -and $tag -eq 135 -and $length -in @(4,16)) {
            if ((New-Object Net.IPAddress -ArgumentList (,$value)).Equals($address)) { $matched=$true }
        } elseif (-not $isIp -and $tag -eq 130) {
            if ([Text.Encoding]::ASCII.GetString($value) -ieq $Name) { $matched=$true }
        }
        $offset+=$length
    }
    if (-not $matched) { throw 'RDP certificate SAN must match the endpoint DNS name or IP address.' }
}

function Assert-LatchLeaseTask {
    $task = Get-ScheduledTask -TaskName 'Latch-RdpLeaseSweep' -ErrorAction Stop
    if ($task.Principal.UserId -notin @('SYSTEM','S-1-5-18') -or $task.Principal.RunLevel -ne 'Highest' -or
        @($task.Actions).Count -ne 1 -or $task.Actions[0].Execute -ne 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' -or
        $task.Actions[0].Arguments -ne '-NoProfile -NonInteractive -File C:\ProgramData\Latch\WindowsAccess\accounts.ps1 -Sweep' -or
        @($task.Triggers | Where-Object { $_.Enabled -and $_.Repetition.Interval -eq 'PT1M' }).Count -ne 1 -or
        $task.State -eq 'Disabled') { throw 'The SYSTEM account lease sweeper must run every minute.' }
}

function Install-LatchRdpCertificate {
    param([Parameter(Mandatory)]$Delivery, [Parameter(Mandatory)][string]$Thumbprint)
    # Called only after the platform check, before bootstrap certificate binding.
    $directory=Join-Path $env:ProgramData 'Latch'
    Protect-LatchDirectory $directory
    Assert-LatchProtectedPath $directory
    $temporary=Join-Path $directory ([Guid]::NewGuid().ToString('N')+'.pfx')
    $password=$null
    try {
        [IO.File]::WriteAllBytes($temporary,[Convert]::FromBase64String($Delivery.pfx))
        Assert-LatchProtectedPath $temporary
        $plain=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Delivery.password))
        $password=ConvertTo-SecureString $plain -AsPlainText -Force
        $plain=$null
        # Omitting -Exportable keeps the imported private key non-exportable.
        $imported=@(Import-PfxCertificate -FilePath $temporary -Password $password -CertStoreLocation Cert:\LocalMachine\My)
        $certificate=@($imported | Where-Object { $_.Thumbprint -eq $Thumbprint -and $_.HasPrivateKey })
        if ($certificate.Count -ne 1) { throw 'RDP certificate import identity mismatch.' }
        foreach ($value in @($Delivery.ca_certificates)) {
            $ca=New-Object Security.Cryptography.X509Certificates.X509Certificate2 -ArgumentList (,[Convert]::FromBase64String($value))
            $storeName=if ($ca.Subject -eq $ca.Issuer) { 'Root' } else { 'CA' }
            $store=New-Object Security.Cryptography.X509Certificates.X509Store($storeName,'LocalMachine')
            try { $store.Open('ReadWrite');$store.Add($ca) } finally { $store.Close();$ca.Dispose() }
        }
        $rsa=[Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($certificate[0])
        try {
            if ($rsa -is [Security.Cryptography.RSACng]) {
                $keyPath=Join-Path $env:ProgramData ('Microsoft\Crypto\Keys\'+$rsa.Key.UniqueName)
            } elseif ($rsa -is [Security.Cryptography.RSACryptoServiceProvider]) {
                $keyPath=Join-Path $env:ProgramData ('Microsoft\Crypto\RSA\MachineKeys\'+$rsa.CspKeyContainerInfo.UniqueKeyContainerName)
            } else { throw 'RDP certificate requires a supported machine RSA private key.' }
            if ((Get-Item -LiteralPath $keyPath -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'RDP private key cannot be a reparse point.' }
            $acl=Get-Acl -LiteralPath $keyPath
            $identity=New-Object Security.Principal.SecurityIdentifier('S-1-5-20')
            $rule=New-Object Security.AccessControl.FileSystemAccessRule($identity,'Read','Allow')
            $acl.AddAccessRule($rule)
            Set-Acl -LiteralPath $keyPath -AclObject $acl
        } finally { if ($rsa) { $rsa.Dispose() } }
    } finally {
        if ($password) { $password.Dispose() }
        if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Force }
    }
}

function Invoke-LatchWindowsBootstrap {
    $ErrorActionPreference = 'Stop'
    # Reject DC/client targets before local-account queries or any modifications.
    $os = Get-CimInstance Win32_OperatingSystem
    $machine = Get-CimInstance Win32_ComputerSystem
    Assert-LatchWindowsServer -OperatingSystem $os -ComputerSystem $machine
    $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run this script elevated.' }
    if ($AccountName -and ($AccountName -cnotmatch '^[a-z][a-z0-9_-]{0,19}$' -or
        $AccountName.ToLowerInvariant() -in @('latch','administrator','guest','defaultaccount','wdagutilityaccount','krbtgt'))) {
        throw 'A legacy AccountName must be a dedicated lowercase local account distinct from management latch.'
    }
    if (-not $GatewaySources -or -not $ManagementSources -or -not $RdpDnsName -or -not $RdpCertificateThumbprint -or
        $SshCaPublicKey -notmatch '^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp256) [A-Za-z0-9+/=]+(?: [^\r\n]*)?$') {
        throw 'Restricted gateway/management sources, public SSH CA and RDP certificate identity are required.'
    }
    foreach ($source in @($GatewaySources)+@($ManagementSources)) { Assert-LatchSourceAddress $source }
    if ($RdpDnsName -notmatch '^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$') { throw 'Use the RDP certificate endpoint DNS name or IP SAN.' }
    $thumbprint = $RdpCertificateThumbprint.Replace(' ','')
    if ($thumbprint -notmatch '^[A-Fa-f0-9]{40}$') { throw 'Invalid RDP certificate thumbprint.' }
    $certificate = Get-Item -LiteralPath ('Cert:\LocalMachine\My\'+$thumbprint)
    Assert-LatchRdpCertificateIdentity -Certificate $certificate -Name $RdpDnsName
    if (-not $certificate.HasPrivateKey -or
        $certificate.NotAfter -le (Get-Date) -or $certificate.NotBefore -gt (Get-Date) -or
        '1.3.6.1.5.5.7.3.1' -notin @($certificate.EnhancedKeyUsageList | ForEach-Object { $_.ObjectId.Value })) {
        throw 'RDP needs a current certificate with private key, Server Authentication EKU and matching endpoint SAN.'
    }
    if ($CaCertificatePath -and -not $ValidateOnly) { Import-Certificate -FilePath $CaCertificatePath -CertStoreLocation Cert:\LocalMachine\Root | Out-Null }
    if (-not $certificate.Verify()) { throw 'The RDP certificate chain must be trusted on target and gateway.' }
    $root = Join-Path $env:ProgramData 'Latch'
    $directory = Join-Path $root 'WindowsAccess'
    $helperPath = Join-Path $directory 'accounts.ps1'
    $configuration = Join-Path $env:ProgramData 'ssh\sshd_config'
    # Never follow an existing junction while establishing ownership.
    foreach ($path in @($root,$directory,(Join-Path $root 'RdpLeases'))) {
        if (Test-Path -LiteralPath $path) {
            if ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Latch paths cannot be reparse points.' }
        }
        if (-not $ValidateOnly) { Protect-LatchDirectory $path }
        Assert-LatchProtectedPath $path
    }
    Disable-LatchLegacyActor -Name $AccountName -Directory $directory -ValidateOnly:$ValidateOnly
    foreach ($name in @('latch')) {
        $markerPath = Join-Path $directory ($name+'.json')
        $account = Get-LocalUser -Name $name -ErrorAction SilentlyContinue
        if ($account) {
            if (-not (Test-Path -LiteralPath $markerPath)) { throw 'Refusing to adopt an unmanaged existing local account.' }
            Assert-LatchProtectedPath $markerPath
            $marker = Get-Content -LiteralPath $markerPath -Raw | ConvertFrom-Json
            if ($marker.username -cne $name -or $marker.sid -ne $account.SID.Value) { throw 'Local account ownership marker mismatch.' }
        } elseif ($ValidateOnly) { throw 'A required local SSH account has not been bootstrapped.' }
        if (-not $ValidateOnly) {
            $password = New-LatchRandomPassword
            try {
                if (-not $account) {
                    $account = New-LocalUser -Name $name -Password $password -Description 'Latch managed CA-only SSH account' -UserMayNotChangePassword -PasswordNeverExpires
                    @{username=$name;sid=$account.SID.Value} | ConvertTo-Json | Set-Content -LiteralPath $markerPath -Encoding UTF8
                } else { Set-LocalUser -Name $name -Password $password -PasswordNeverExpires $true }
            } finally { $password.Dispose() }
            Enable-LocalUser -Name $name
            foreach ($sid in @('S-1-5-32-545','S-1-5-32-544','S-1-5-32-555')) {
                $group = Get-LocalGroup -SID $sid
                $member = $account.SID.Value -in @(Get-LocalGroupMember -Group $group | ForEach-Object { $_.SID.Value })
                $required = $sid -eq 'S-1-5-32-545' -or ($name -eq 'latch' -and $sid -eq 'S-1-5-32-544')
                if ($required -and -not $member) { Add-LocalGroupMember -Group $group -Member $account }
                if (-not $required -and $member) { Remove-LocalGroupMember -Group $group -Member $account -Confirm:$false }
            }
        }
    }
    Initialize-LatchSshGroups -Directory $directory -ValidateOnly:$ValidateOnly
    if (-not $ValidateOnly) {
        $capability = Get-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0'
        if ($capability.State -ne 'Installed') { Add-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0' | Out-Null }
        $sshGroup = Get-LocalGroup -Name 'OpenSSH Users' -ErrorAction SilentlyContinue
        if ($sshGroup) {
            foreach ($name in @('latch')) {
                $user=Get-LocalUser -Name $name
                if ($user.SID.Value -notin @(Get-LocalGroupMember -Group $sshGroup | ForEach-Object { $_.SID.Value })) { Add-LocalGroupMember -Group $sshGroup -Member $user }
            }
        }
        if (-not $HelperScript) { $HelperScript = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'accounts.ps1') -Raw }
        if (Test-Path -LiteralPath $helperPath) { Assert-LatchProtectedPath $helperPath; Remove-Item -LiteralPath $helperPath -Force }
        [IO.File]::WriteAllText($helperPath,$HelperScript,(New-Object Text.UTF8Encoding($false)))
        Assert-LatchProtectedPath $helperPath
        Protect-LatchDirectory (Split-Path -Parent $configuration)
        foreach ($path in @($configuration,(Join-Path $env:ProgramData 'ssh\latch_ca.pub'))) {
            if ((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'OpenSSH policy files cannot be reparse points.' }
        }
        $caPath = Join-Path $env:ProgramData 'ssh\latch_ca.pub'
        if (Test-Path -LiteralPath $caPath) { Remove-Item -LiteralPath $caPath -Force }
        [IO.File]::WriteAllText($caPath,$SshCaPublicKey+"`n",(New-Object Text.UTF8Encoding($false)))
        if ((Test-Path -LiteralPath $configuration) -and -not (Test-Path -LiteralPath ($configuration+'.before-latch'))) { Copy-Item -LiteralPath $configuration -Destination ($configuration+'.before-latch') }
        if (Test-Path -LiteralPath $configuration) { Remove-Item -LiteralPath $configuration -Force }
        [IO.File]::WriteAllText($configuration,(Get-LatchSshConfiguration -Name $AccountName -GatewaySources $GatewaySources -ManagementSources $ManagementSources),(New-Object Text.UTF8Encoding($false)))
        $syntax=Invoke-LatchSshd -Arguments @('-t','-f',$configuration)
        if ($syntax.ExitCode -ne 0) { throw 'OpenSSH rejected the CA-only configuration; a compatible Windows OpenSSH is required.' }
        $action=New-ScheduledTaskAction -Execute 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' -Argument '-NoProfile -NonInteractive -File C:\ProgramData\Latch\WindowsAccess\accounts.ps1 -Sweep'
        $trigger=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
        Register-ScheduledTask -TaskName 'Latch-RdpLeaseSweep' -Action $action -Trigger $trigger -User 'SYSTEM' -RunLevel Highest -Force | Out-Null
        Set-Service sshd -StartupType Automatic
        Restart-Service sshd
        Set-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections -Value 0
        $rdp=Get-CimInstance -Namespace root/cimv2/terminalservices -ClassName Win32_TSGeneralSetting -Filter "TerminalName='RDP-tcp'"
        $rdp | Set-CimInstance -Property @{UserAuthenticationRequired=1;SecurityLayer=2;MinEncryptionLevel=3;SSLCertificateSHA1Hash=$thumbprint} | Out-Null
        foreach ($name in @('OpenSSH-Server-In-TCP','RemoteDesktop-UserMode-In-TCP','RemoteDesktop-UserMode-In-UDP','RemoteDesktop-Shadow-In-TCP')) { Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue | Disable-NetFirewallRule }
        foreach ($name in @('Latch-Windows-SSH','Latch-Windows-RDP')) { Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule }
        New-NetFirewallRule -Name 'Latch-Windows-SSH' -DisplayName 'Latch Windows SSH' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 22 -RemoteAddress (@($GatewaySources)+@($ManagementSources)) -Profile Any | Out-Null
        New-NetFirewallRule -Name 'Latch-Windows-RDP' -DisplayName 'Latch Windows native RDP' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 3389 -RemoteAddress $GatewaySources -Profile Any | Out-Null
        Set-Service TermService -StartupType Automatic
        Restart-Service TermService -Force
    }
    $rdp=Get-CimInstance -Namespace root/cimv2/terminalservices -ClassName Win32_TSGeneralSetting -Filter "TerminalName='RDP-tcp'"
    if ([int]$rdp.UserAuthenticationRequired -ne 1 -or [int]$rdp.SecurityLayer -ne 2 -or $rdp.SSLCertificateSHA1Hash.Replace(' ','') -ne $thumbprint) { throw 'RDP NLA/TLS binding validation failed.' }
    foreach ($service in @('sshd','TermService')) { if ((Get-Service $service).Status -ne 'Running') { throw 'A required access service is not running.' } }
    Assert-LatchLocalAccount -Name latch -Management
    # No standing actor account is required to audit the effective CA policy.
    Assert-LatchSshConfiguration -Name latch_validation -Configuration $configuration -Sources $GatewaySources
    Assert-LatchSshConfiguration -Name latch -Configuration $configuration -Sources $ManagementSources -Management
    Assert-LatchProtectedPath $helperPath
    Assert-LatchLeaseTask
    Assert-LatchManagedFirewallRules -GatewaySources $GatewaySources -ManagementSources $ManagementSources
    Assert-LatchFirewallRules
    [ordered]@{os=$os.Caption;version=$os.Version;architecture=$os.OSArchitecture;domain_controller=$false;actor_accounts='temporary';management_username='latch';nla=$true;rdp_dns_name=$RdpDnsName;certificate_thumbprint=$thumbprint;gateway_sources=$GatewaySources;management_sources=$ManagementSources;validated_only=[bool]$ValidateOnly} | ConvertTo-Json -Depth 4
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-LatchWindowsBootstrap }
