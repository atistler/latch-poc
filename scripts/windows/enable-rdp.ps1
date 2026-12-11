<# Explicit lab-only RDP setup. Installed only with bootstrap -EnableLabRdpSetup.
The protected policy pins gateway sources; no firewall source is accepted remotely.
Dot-source after accounts.ps1 to use its certificate and protected-path validators. #>
function Set-LatchLabRdpSecurity {
    param($Listener,[string]$Thumbprint)
    # Security settings are read-only CIM properties; use provider methods.
    foreach ($setting in @(
        @{Method='SetEncryptionLevel';Arguments=@{MinEncryptionLevel=[uint32]3}},
        @{Method='SetSecurityLayer';Arguments=@{SecurityLayer=[uint32]2}},
        @{Method='SetUserAuthenticationRequired';Arguments=@{UserAuthenticationRequired=[uint32]1}}
    )) {
        $result=Invoke-CimMethod -InputObject $listener -MethodName $setting.Method -Arguments $setting.Arguments
        if ($result.ReturnValue -ne 0) { throw 'RDP provider rejected a required security setting.' }
    }
    $listener | Set-CimInstance -Property @{SSLCertificateSHA1Hash=$Thumbprint} | Out-Null
}

function Enable-LatchLabRdp {
    param([string]$Name,[int]$Port,[string]$PolicyPath)
    $ErrorActionPreference='Stop'
    if ($Port -ne 3389) { throw 'Lab RDP setup requires managed TCP port 3389.' }
    $os=Get-CimInstance Win32_OperatingSystem
    $computer=Get-CimInstance Win32_ComputerSystem
    if ($computer.DomainRole -ge 4 -or $os.ProductType -notin @(1,3)) { throw 'Unsupported Windows target.' }
    # Home editions do not support incoming Remote Desktop; never patch system files.
    if ($os.ProductType -eq 1 -and ([long]$os.BuildNumber -lt 22000 -or $os.OperatingSystemSKU -notin @(4,27,48,49,72,84,121,122,125,126,161,162,164,165,171,172,175,188,191))) {
        return @{ok=$false;error='rdp_unsupported_edition'}
    }
    $policy=Get-Content -LiteralPath $PolicyPath -Raw | ConvertFrom-Json
    if ($policy.name -cne $Name -or $policy.port -ne $Port) { throw 'RDP endpoint differs from the protected bootstrap lab policy.' }
    $sources=@($policy.gateway_sources)
    if (-not $sources.Count) { throw 'Missing lab gateway sources.' }
    foreach ($source in $sources) {
        $parts=$source.Split('/');$address=$null
        if ($parts.Count -gt 2 -or -not [Net.IPAddress]::TryParse($parts[0],[ref]$address) -or
            $address.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork -or
            $address.Equals([Net.IPAddress]::Any) -or ($parts.Count -eq 2 -and $parts[1] -ne '32')) { throw 'Lab gateway must be an exact IPv4 source.' }
    }
    # Refuse policy-managed firewall overrides: local rules cannot enforce scope then.
    foreach ($profile in @(Get-NetFirewallProfile -PolicyStore ActiveStore)) {
        if (-not $profile.Enabled -or $profile.DefaultInboundAction -eq 'Allow' -or $profile.AllowLocalFirewallRules -eq 'False') { throw 'Firewall policy must enforce local scoped inbound rules.' }
    }
    $listener=Get-CimInstance -Namespace root/cimv2/terminalservices -ClassName Win32_TSGeneralSetting -Filter "TerminalName='RDP-tcp'"
    if (@($listener).Count -ne 1) { throw 'RDP listener missing; install a Windows edition with Remote Desktop hosting.' }
    $certificate=$null
    $friendly='Latch lab RDP '+$Name
    foreach ($candidate in @(Get-ChildItem Cert:\LocalMachine\My | Where-Object {$_.FriendlyName -eq $friendly})) {
        try {
            Assert-LatchRuntimeRdpCertificateIdentity $candidate $Name
            if ($candidate.HasPrivateKey -and $candidate.NotAfter -gt (Get-Date).AddDays(7) -and $candidate.Verify()) { $certificate=$candidate;break }
        } catch {}
    }
    if (-not $certificate) {
        $address=$null
        $san=if ([Net.IPAddress]::TryParse($Name,[ref]$address)) { 'IPAddress='+$Name } else { 'DNS='+$Name }
        $certificate=New-SelfSignedCertificate -Type Custom -Subject ('CN='+$Name) -FriendlyName $friendly -CertStoreLocation Cert:\LocalMachine\My -KeyAlgorithm RSA -KeyLength 3072 -HashAlgorithm SHA256 -KeyExportPolicy NonExportable -KeySpec KeyExchange -Provider 'Microsoft Software Key Storage Provider' -NotAfter (Get-Date).AddMonths(12) -TextExtension @(('2.5.29.17={text}'+$san),'2.5.29.37={text}1.3.6.1.5.5.7.3.1')
        $root=New-Object Security.Cryptography.X509Certificates.X509Store('Root','LocalMachine')
        try { $root.Open('ReadWrite');$root.Add([Security.Cryptography.X509Certificates.X509Certificate2]::new($certificate.RawData)) } finally { $root.Close() }
    }
    Assert-LatchRuntimeRdpCertificateIdentity $certificate $Name
    # TermService runs as NETWORK SERVICE; grant read access to this CNG key only.
    $rsa=[Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($certificate)
    try {
        $keyPath=Join-Path $env:ProgramData ('Microsoft\Crypto\Keys\'+$rsa.Key.UniqueName)
        $acl=Get-Acl -LiteralPath $keyPath
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule((New-Object Security.Principal.SecurityIdentifier('S-1-5-20')),'Read','Allow')))
        Set-Acl -LiteralPath $keyPath -AclObject $acl
    } finally { $rsa.Dispose() }
    # Narrow every effective inbound allow that includes RDP, including broad
    # application/service rules. Refuse centrally managed rules instead of claiming
    # that a local rule can override them. SSH firewall rules are unaffected.
    $rules=@(Get-NetFirewallRule -PolicyStore ActiveStore -Enabled True -Direction Inbound -Action Allow)
    $matching=@()
    foreach ($rule in $rules) {
        $filter=$rule | Get-NetFirewallPortFilter
        if ($filter.Protocol -notin @('TCP','6','Any','256')) { continue }
        $includes=$false
        foreach ($value in @($filter.LocalPort)) {
            if ($value -eq 'Any' -or $value -eq '3389') { $includes=$true }
            elseif ($value -match '^(\d+)-(\d+)$' -and [int]$Matches[1] -le 3389 -and [int]$Matches[2] -ge 3389) { $includes=$true }
        }
        if (-not $includes) { continue }
        if ('Any' -in @($filter.LocalPort) -and ($rule | Get-NetFirewallServiceFilter).Service -ne 'TermService') {
            $remote=@(($rule | Get-NetFirewallAddressFilter).RemoteAddress)
            if (@($remote | Where-Object {$_ -notin $sources}).Count) { throw 'A broad inbound firewall rule permits RDP; restrict it before setup.' }
            continue
        }
        if ($rule.PolicyStoreSourceType -ne 'Local') { throw 'A managed firewall rule permits RDP; restrict it to the gateway before setup.' }
        $matching+=,$rule
    }
    foreach ($rule in $matching) { $rule | Set-NetFirewallRule -RemoteAddress $sources }
    Get-NetFirewallRule -Name Latch-Lab-RDP -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -Name Latch-Lab-RDP -DisplayName 'Latch lab RDP gateway only' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 3389 -RemoteAddress $sources -Profile Any | Out-Null
    Set-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp' -Name PortNumber -Value 3389
    Set-LatchLabRdpSecurity -Listener $listener -Thumbprint $certificate.Thumbprint
    Set-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections -Value 0
    Set-Service TermService -StartupType Automatic
    Restart-Service TermService -Force
    $ready=$false
    for ($i=0;$i -lt 20;$i++) { if ((Get-LatchRdpReadiness -Name $Name -ExpectedPort 3389).ok) { $ready=$true;break };Start-Sleep -Seconds 1 }
    if (-not $ready) { throw 'RDP listener verification failed.' }
    return @{ok=$true;certificate=[Convert]::ToBase64String($certificate.RawData)}
}
