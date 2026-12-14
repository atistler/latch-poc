<#
Shared Identity actor SSH/RDP accounts, plus legacy RDP cleanup. Install with SYSTEM/Administrators-only write access.
SSH invokes this script with bounded JSON on stdin; SYSTEM invokes -Sweep.
Dot-source to test the state machine with Windows boundaries replaced.
#>
[CmdletBinding()]
param([switch]$Sweep)

$script:LatchRdpStatePath = 'C:\ProgramData\Latch\RdpLeases'

function Read-LatchRdpDerLength {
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

function Assert-LatchRuntimeRdpCertificateIdentity {
    param($Certificate, [string]$Name)
    # DnsNameList is unsuitable for IP identities: require typed SAN entries,
    # never a common name or a DNS SAN containing the textual IP address.
    $extensions=@($Certificate.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.17' })
    if ($extensions.Count -ne 1) { throw 'Exactly one certificate SAN is required.' }
    [byte[]]$bytes=$extensions[0].RawData
    if ($bytes.Count -lt 2 -or $bytes.Count -gt 65536 -or $bytes[0] -ne 48) { throw 'Invalid certificate SAN.' }
    $offset=1
    $length=Read-LatchRdpDerLength $bytes ([ref]$offset) $bytes.Count
    if ($offset+$length -ne $bytes.Count) { throw 'Invalid certificate SAN sequence.' }
    $address=$null
    $isIp=[Net.IPAddress]::TryParse($Name,[ref]$address)
    $matched=$false
    while ($offset -lt $bytes.Count) {
        $tag=$bytes[$offset];$offset++
        $length=Read-LatchRdpDerLength $bytes ([ref]$offset) $bytes.Count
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

function Get-LatchRdpReadiness {
    param([string]$Name,[int]$ExpectedPort=0)
    # Read-only and per request: RDP can change independently of bootstrap.
    try {
        $settings=Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections -ErrorAction Stop
        if ($settings.fDenyTSConnections -eq 1) { return @{ok=$false;error='rdp_disabled'} }
        if ($null -eq $settings.fDenyTSConnections -or $settings.fDenyTSConnections -ne 0) { throw 'Invalid RDP enablement' }
        if ((Get-Service TermService -ErrorAction Stop).Status -ne 'Running') { throw 'RDP service is not running' }
        $listener=@(Get-CimInstance -Namespace root/cimv2/terminalservices -ClassName Win32_TSGeneralSetting -Filter "TerminalName='RDP-tcp'" -ErrorAction Stop)
        if ($listener.Count -ne 1 -or $listener[0].UserAuthenticationRequired -ne 1 -or
            $listener[0].SecurityLayer -ne 2 -or $listener[0].MinEncryptionLevel -lt 3) { throw 'Insecure RDP listener' }
        $thumbprint=([string]$listener[0].SSLCertificateSHA1Hash).Replace(' ','')
        if ($thumbprint -notmatch '^[A-Fa-f0-9]{40}$') { throw 'Missing RDP certificate binding' }
        $certificate=Get-Item -LiteralPath ('Cert:\LocalMachine\My\'+$thumbprint) -ErrorAction Stop
        Assert-LatchRuntimeRdpCertificateIdentity -Certificate $certificate -Name $Name
        if (-not $certificate.HasPrivateKey -or $certificate.NotBefore -gt (Get-Date) -or
            $certificate.NotAfter -le (Get-Date) -or
            '1.3.6.1.5.5.7.3.1' -notin @($certificate.EnhancedKeyUsageList | ForEach-Object {$_.ObjectId}) -or
            -not $certificate.Verify()) { throw 'Invalid RDP certificate' }
        $port=Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp' -Name PortNumber -ErrorAction Stop
        if ($null -eq $port.PortNumber -or $port.PortNumber -lt 1 -or $port.PortNumber -gt 65535 -or
            ($ExpectedPort -ne 0 -and $port.PortNumber -ne $ExpectedPort)) { throw 'RDP listener port differs from managed forwarding' }
        if (-not @(Get-NetTCPConnection -State Listen -LocalPort $port.PortNumber -ErrorAction Stop).Count) { throw 'No RDP listener' }
        return @{ok=$true}
    } catch { return @{ok=$false;error='rdp_misconfigured'} }
}

function Get-LatchRdpNow { return [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() }

function ConvertFrom-LatchRdpRequest {
    param([string]$Json)
    # Flat, primitive-only JSON also rejects duplicate keys (ConvertFrom-Json alone
    # silently accepts duplicates). Parse tokens before converting string escapes.
    $stringToken = '"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"'
    $result = [Collections.Generic.Dictionary[string,object]]::new([StringComparer]::Ordinal)
    $position = 0
    $match = [regex]::new('\G\s*\{\s*').Match($Json, $position)
    if (-not $match.Success) { throw 'Invalid request' }
    $position += $match.Length
    if ([regex]::IsMatch($Json.Substring($position), '^\}\s*$')) { return ,$result }
    while ($true) {
        $match = [regex]::new(('\G\s*('+$stringToken+')\s*:\s*('+$stringToken+'|-?(?:0|[1-9][0-9]*))\s*([,}])')).Match($Json, $position)
        if (-not $match.Success) { throw 'Invalid request' }
        $key = ConvertFrom-Json -InputObject $match.Groups[1].Value -ErrorAction Stop
        $token = $match.Groups[2].Value
        if ($token.StartsWith('"')) { $value = ConvertFrom-Json -InputObject $token -ErrorAction Stop }
        else { $number = 0L; if (-not [long]::TryParse($token, [ref]$number)) { throw 'Invalid integer' }; $value=$number }
        if ($result.ContainsKey($key)) { throw 'Duplicate field' }
        $result.Add($key, $value)
        $position += $match.Length
        if ($match.Groups[3].Value -eq '}') {
            if ($Json.Substring($position) -notmatch '^\s*$') { throw 'Trailing input' }
            return ,$result
        }
    }
}

function Assert-LatchRdpRequest {
    param($Request)
    if (-not $Request.ContainsKey('operation') -or $Request['operation'] -isnot [string]) { throw 'Missing operation' }
    $operation = $Request['operation']
    if ($operation -cin @('check_rdp','enable_rdp')) { $fields=@('operation','name','port') }
    elseif ($operation -ceq 'sweep') { $fields=@('operation') }
    elseif ($operation -ceq 'ensure') { $fields=@('operation','grant_id','username','expires_at','password') }
    elseif ($operation -ceq 'release') { $fields=@('operation','grant_id','username','expires_at') }
    elseif ($operation -cin @('ensure_ssh','release_ssh')) { $fields=@('operation','grant_id','actor_id','username','expires_at') }
    elseif ($operation -ceq 'ensure_rdp') { $fields=@('operation','grant_id','actor_id','username','expires_at','password') }
    elseif ($operation -ceq 'release_rdp') { $fields=@('operation','grant_id','actor_id','username','expires_at') }
    else { throw 'Invalid operation' }
    if ($Request.Count -ne $fields.Count) { throw 'Invalid fields' }
    foreach ($field in $Request.Keys) { if ($fields -cnotcontains $field) { throw 'Invalid field' } }
    if ($operation -cin @('check_rdp','enable_rdp')) {
        if ($operation -ceq 'enable_rdp' -and $Request['port'] -ne 3389) { throw 'Lab RDP port must be 3389' }
        if ($Request['port'] -isnot [long] -or $Request['port'] -lt 0 -or $Request['port'] -gt 65535) { throw 'Invalid RDP port' }
        if ($Request['name'] -isnot [string] -or $Request['name'] -cnotmatch '^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.:-]*[A-Za-z0-9])?$') { throw 'Invalid endpoint identity' }
        return
    }
    if ($operation -ceq 'sweep') { return }
    $id = [guid]::Empty
    if ($Request['grant_id'] -isnot [string] -or -not [guid]::TryParseExact($Request['grant_id'], 'D', [ref]$id) -or
        $Request['grant_id'] -cne $id.ToString('D') -or $id -eq [guid]::Empty) { throw 'Invalid grant' }
    if ($operation.EndsWith('_ssh') -or $operation.EndsWith('_rdp')) {
        if ($Request['actor_id'] -isnot [string] -or $Request['actor_id'] -cnotmatch '^[\x20-\x7e]{1,255}$') { throw 'Invalid actor' }
        $username=$Request['username']
        if ($username -isnot [string] -or $username -cnotmatch '^[a-z][a-z0-9_-]{0,19}$' -or
            $username -cmatch '^(?:lat_|latch)' -or $username -cin @('administrator','admin','guest','defaultaccount','defaultuser0','wdagutilityaccount','system','localservice','networkservice','root','ubuntu')) { throw 'Invalid username' }
    } else {
        $username = 'lat_'+$id.ToString('N').Substring(0,16)
        if ($Request['username'] -isnot [string] -or $Request['username'] -cne $username) { throw 'Invalid username' }
    }
    if ($Request['expires_at'] -isnot [long] -or $Request['expires_at'] -lt 1 -or $Request['expires_at'] -gt 253402300799L) { throw 'Invalid expiry' }
    if ($operation -cin @('ensure','ensure_rdp')) {
        if ($Request['password'] -isnot [string] -or $Request['password'].Length -lt 16 -or
            $Request['password'].Length -gt 256 -or $Request['password'] -match '[\x00-\x1f\x7f]') { throw 'Invalid password' }
    }
}

function Assert-LatchRdpNoReparse {
    param([string]$Path)
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'Reparse path forbidden' }
}

function Initialize-LatchRdpState {
    # OS-installed C:\ and ProgramData retain their standard OS ACLs. Bootstrap
    # protects the controlled Latch subtree; reject reparses throughout ancestry.
    $path = $script:LatchRdpStatePath
    while ($path) {
        if (Test-Path -LiteralPath $path) { Assert-LatchRdpNoReparse $path }
        $parent = Split-Path -Parent $path
        if ($parent -eq $path) { break }; $path=$parent
    }
    # Bootstrap must protect the Latch parent too: a writable parent could
    # otherwise permit replacement of this protected state directory.
    Assert-LatchRdpPrivateAcl (Split-Path -Parent $script:LatchRdpStatePath) -Directory
    $created = -not (Test-Path -LiteralPath $script:LatchRdpStatePath)
    if ($created) {
        New-LatchRdpPrivateDirectory -Path $script:LatchRdpStatePath -OwnerSid 'S-1-5-32-544'
    }
    Assert-LatchRdpPrivateAcl $script:LatchRdpStatePath -Directory
}

function New-LatchRdpPrivateSecurity {
    param([string]$OwnerSid,[switch]$Directory)
    if ($OwnerSid -cne 'S-1-5-32-544') { throw 'Invalid artifact owner' }
    $security = if ($Directory) { [Security.AccessControl.DirectorySecurity]::new() }
                else { [Security.AccessControl.FileSecurity]::new() }
    $security.SetOwner([Security.Principal.SecurityIdentifier]::new($OwnerSid))
    $security.SetAccessRuleProtection($true,$false)
    $inheritance = if ($Directory) { [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit' }
                   else { [Security.AccessControl.InheritanceFlags]::None }
    foreach ($sid in @('S-1-5-18','S-1-5-32-544')) {
        $security.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
            [Security.Principal.SecurityIdentifier]::new($sid),
            [Security.AccessControl.FileSystemRights]::FullControl,$inheritance,
            [Security.AccessControl.PropagationFlags]::None,[Security.AccessControl.AccessControlType]::Allow))
    }
    return $security
}
function New-LatchRdpPrivateDirectory {
    param([string]$Path,[string]$OwnerSid)
    $security=New-LatchRdpPrivateSecurity -OwnerSid $OwnerSid -Directory
    $directory=[IO.DirectoryInfo]::new($Path)
    $create=[IO.DirectoryInfo].GetMethod('Create',[type[]]@([Security.AccessControl.DirectorySecurity]))
    if ($null -ne $create) { [void]$create.Invoke($directory,[object[]]@($security)) }
    else { [IO.FileSystemAclExtensions]::Create($directory,$security) }
}
function Get-LatchRdpFileRights {
    param([IO.FileAccess]$Access)
    $rights = switch ($Access) {
        'Read' { [Security.AccessControl.FileSystemRights]::Read }
        'Write' { [Security.AccessControl.FileSystemRights]::Write }
        'ReadWrite' { [Security.AccessControl.FileSystemRights]::Read -bor [Security.AccessControl.FileSystemRights]::Write }
        default { throw 'Invalid file access' }
    }
    return $rights
}
function Open-LatchRdpPrivateFile {
    param([string]$Path,[IO.FileMode]$Mode,[IO.FileAccess]$Access,[IO.FileOptions]$Options,[string]$OwnerSid)
    # Apply owner and protected DACL in the OS create operation. A later Set-Acl
    # would leave a crash window, particularly for the persistent lock file.
    $security=New-LatchRdpPrivateSecurity -OwnerSid $OwnerSid
    $rights=Get-LatchRdpFileRights -Access $Access
    $constructor=[IO.FileStream].GetConstructor([type[]]@([string],[IO.FileMode],
        [Security.AccessControl.FileSystemRights],[IO.FileShare],[int],[IO.FileOptions],
        [Security.AccessControl.FileSecurity]))
    if ($null -ne $constructor) {
        return $constructor.Invoke([object[]]@($Path,$Mode,$rights,[IO.FileShare]::None,4096,$Options,$security))
    }
    return [IO.FileSystemAclExtensions]::Create([IO.FileInfo]::new($Path),$Mode,$rights,[IO.FileShare]::None,4096,$Options,$security)
}

function Assert-LatchRdpPrivateAcl {
    param([string]$Path,[switch]$Directory)
    $acl = Get-Acl -LiteralPath $Path -ErrorAction Stop
    if (($Directory -and -not $acl.AreAccessRulesProtected) -or $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin @('S-1-5-18','S-1-5-32-544')) { throw 'Unsafe state owner' }
    $allowed=@{}
    foreach ($rule in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($rule.IdentityReference.Value -notin @('S-1-5-18','S-1-5-32-544') -or $rule.AccessControlType -ne 'Allow') { throw 'Unsafe state ACL' }
        $inheritable=(-not $Directory) -or (($rule.InheritanceFlags -band [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit') -eq [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit' -and $rule.PropagationFlags -eq [Security.AccessControl.PropagationFlags]::None)
        if ($inheritable -and ($rule.FileSystemRights -band [Security.AccessControl.FileSystemRights]::FullControl) -eq [Security.AccessControl.FileSystemRights]::FullControl) { $allowed[$rule.IdentityReference.Value]=$true }
    }
    if ($allowed.Count -ne 2) { throw 'Incomplete state ACL' }
}

function Read-LatchRdpLease {
    param([string]$Path)
    Assert-LatchRdpNoReparse $Path
    Assert-LatchRdpPrivateAcl $Path
    $info = Get-Item -LiteralPath $Path -ErrorAction Stop
    if ($info.Length -gt 8192) { throw 'Invalid lease file' }
    $record = Get-Content -LiteralPath $Path -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
    $fields=@('version','grant_id','username','expires_at','marker','sid','state')
    if (@($record.PSObject.Properties).Count -ne $fields.Count) { throw 'Invalid lease fields' }
    foreach ($property in $record.PSObject.Properties) { if ($fields -cnotcontains $property.Name) { throw 'Invalid lease field' } }
    $request=[Collections.Generic.Dictionary[string,object]]::new([StringComparer]::Ordinal)
    $request.Add('operation','release');$request.Add('grant_id',$record.grant_id);$request.Add('username',$record.username);$request.Add('expires_at',[long]$record.expires_at)
    Assert-LatchRdpRequest $request
    if ($record.version -ne 1 -or $record.state -cnotin @('creating','active','releasing','released') -or
        $record.marker -cnotmatch ('^Latch RDP (?:'+[regex]::Escape($record.grant_id)+' )?[0-9a-f]{32}$') -or
        ($record.sid -ne '' -and $record.sid -cnotmatch '^S-1-5-21-(?:[0-9]+-){3}[0-9]+$') -or
        [IO.Path]::GetFileName($Path) -cne ($record.grant_id+'.json')) { throw 'Invalid lease state' }
    return $record
}

function Write-LatchRdpLease {
    param($Lease,[string]$FileName=($Lease.grant_id+'.json'))
    if ($FileName -cnotmatch '^(?:[0-9a-f-]{36}|ssh-[a-z][a-z0-9_-]{0,19})\.json$') { throw 'Invalid state path' }
    $path = Join-Path $script:LatchRdpStatePath $FileName
    if (Test-Path -LiteralPath $path) { Assert-LatchRdpNoReparse $path;Assert-LatchRdpPrivateAcl $path }
    $temporary=Join-Path $script:LatchRdpStatePath ('.pending-'+[guid]::NewGuid().ToString('N'))
    $bytes=[Text.UTF8Encoding]::new($false).GetBytes(($Lease | ConvertTo-Json -Compress -Depth 6))
    $stream=$null
    try {
        $stream=Open-LatchRdpPrivateFile -Path $temporary -Mode CreateNew -Access Write -Options WriteThrough -OwnerSid 'S-1-5-32-544'
        $stream.Write($bytes,0,$bytes.Length); $stream.Flush($true);$stream.Dispose();$stream=$null
        if (Test-Path -LiteralPath $path) { [IO.File]::Replace($temporary,$path,[System.Management.Automation.Language.NullString]::Value) }
        else { [IO.File]::Move($temporary,$path) }
    } finally { if ($null -ne $stream) { $stream.Dispose() };if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Force -ErrorAction Stop } }
}

function Get-LatchRdpLocalAccount {
    param([string]$Username)
    $account = Get-LocalUser -Name $Username -ErrorAction SilentlyContinue
    if ($null -eq $account) { return $null }
    return @{ Username=$account.Name;Sid=$account.SID.Value;Marker=$account.Description;Enabled=$account.Enabled }
}
function New-LatchRdpLocalAccount {
    param([string]$Username,[string]$Password,[string]$Marker)
    $secret = ConvertTo-SecureString -String $Password -AsPlainText -Force
    New-LocalUser -Name $Username -Password $secret -Description $Marker -Disabled -UserMayNotChangePassword -ErrorAction Stop | Out-Null
}
function Set-LatchRdpLocalAccount {
    param([string]$Username,[string]$Password,[long]$ExpiresAt)
    $secret=ConvertTo-SecureString -String $Password -AsPlainText -Force
    Set-LocalUser -Name $Username -Password $secret -AccountExpires ([DateTimeOffset]::FromUnixTimeSeconds($ExpiresAt).UtcDateTime) -UserMayChangePassword $false -ErrorAction Stop
    $account=Get-LocalUser -Name $Username -ErrorAction Stop
    $allowed=@('S-1-5-32-545','S-1-5-32-555')
    foreach ($group in Get-LocalGroup -ErrorAction Stop) {
        $members=@(Get-LocalGroupMember -Group $group -ErrorAction Stop)
        if (@($members | Where-Object { $_.SID.Value -eq $account.SID.Value }).Count -gt 0 -and $group.SID.Value -notin $allowed) {
            Remove-LocalGroupMember -Group $group -Member $account -ErrorAction Stop
        }
    }
    foreach ($sid in $allowed) {
        $group=Get-LocalGroup -SID $sid -ErrorAction Stop
        if (@(Get-LocalGroupMember -Group $group -ErrorAction Stop | Where-Object { $_.SID.Value -eq $account.SID.Value }).Count -eq 0) {
            Add-LocalGroupMember -Group $group -Member $account -ErrorAction Stop
        }
    }
}
function Enable-LatchRdpLocalAccount { param([string]$Username);Enable-LocalUser -Name $Username -ErrorAction Stop }
function Disable-LatchRdpLocalAccount { param([string]$Username);Disable-LocalUser -Name $Username -ErrorAction Stop }
function Remove-LatchRdpLocalAccount { param([string]$Username);Remove-LocalUser -Name $Username -ErrorAction Stop }

function Initialize-LatchRdpWts {
    if ('Latch.RdpSessions' -as [type]) { return }
    Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Runtime.InteropServices;
namespace Latch {
 public static class RdpSessions {
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] struct Session { public int Id; public IntPtr Station; public int State; }
  [DllImport("wtsapi32.dll", EntryPoint="WTSEnumerateSessionsW", SetLastError=true)] static extern bool Enumerate(IntPtr server,int reserved,int version,out IntPtr data,out int count);
  [DllImport("wtsapi32.dll", EntryPoint="WTSQuerySessionInformationW", SetLastError=true)] static extern bool Query(IntPtr server,int id,int kind,out IntPtr data,out int bytes);
  [DllImport("wtsapi32.dll", SetLastError=true)] static extern bool WTSLogoffSession(IntPtr server,int id,bool wait);
  [DllImport("wtsapi32.dll")] static extern void WTSFreeMemory(IntPtr memory);
  static string Text(int id,int kind) { IntPtr p;int n;if(!Query(IntPtr.Zero,id,kind,out p,out n))throw new Win32Exception();try{return Marshal.PtrToStringUni(p)??"";}finally{WTSFreeMemory(p);} }
  static int Protocol(int id) { IntPtr p;int n;if(!Query(IntPtr.Zero,id,16,out p,out n))throw new Win32Exception();try{if(n<2)throw new InvalidOperationException();return Marshal.ReadInt16(p);}finally{WTSFreeMemory(p);} }
  public sealed class Entry { public int Id;public string User;public string Domain; }
  public static Entry[] List() {
   IntPtr p;int count;if(!Enumerate(IntPtr.Zero,0,1,out p,out count))throw new Win32Exception();
   var result=new List<Entry>();try{int size=Marshal.SizeOf(typeof(Session));for(int i=0;i<count;i++){
    var s=(Session)Marshal.PtrToStructure(IntPtr.Add(p,i*size),typeof(Session));
    // Session 0 hosts services; states >=6 are listeners/reset/down/init.
    // Query protocol first so console/service sessions need no user query.
    if(s.Id==0 || s.State>=6 || Protocol(s.Id)!=2)continue;
    string user=Text(s.Id,5);if(user.Length==0)continue;
    result.Add(new Entry{Id=s.Id,User=user,Domain=Text(s.Id,7)});
   }}finally{WTSFreeMemory(p);}return result.ToArray();
  }
  public static void Logoff(int id) { if(!WTSLogoffSession(IntPtr.Zero,id,true))throw new Win32Exception(); }
 }
}
'@ -ErrorAction Stop
}
function Get-LatchRdpSessions { Initialize-LatchRdpWts; return [Latch.RdpSessions]::List() }
function Stop-LatchRdpSession { param([int]$SessionId);[Latch.RdpSessions]::Logoff($SessionId) }
function Resolve-LatchRdpSessionSid {
    param($Session)
    if ($Session.Domain -ine $env:COMPUTERNAME) { return '' }
    return [Security.Principal.NTAccount]::new($Session.Domain,$Session.User).Translate([Security.Principal.SecurityIdentifier]).Value
}
function Disconnect-LatchRdpSessions {
    param([string]$Username,[string]$Sid)
    foreach ($session in @(Get-LatchRdpSessions)) {
        if ($session.User -ieq $Username -and (Resolve-LatchRdpSessionSid $session) -ceq $Sid) { Stop-LatchRdpSession $session.Id }
    }
    foreach ($session in @(Get-LatchRdpSessions)) {
        if ($session.User -ieq $Username -and (Resolve-LatchRdpSessionSid $session) -ceq $Sid) { throw 'Session remains' }
    }
}

function Assert-LatchRdpOwnedAccount {
    param($Lease,$Account)
    if ($Account.Marker -cne $Lease.marker -or ($Lease.sid -ne '' -and $Account.Sid -cne $Lease.sid) -or
        ($Lease.sid -eq '' -and $Account.Enabled)) { throw 'Unmanaged account' }
}
function Close-LatchRdpLease {
    param($Lease)
    if ($Lease.state -ceq 'released') { return }
    $Lease.state='releasing';Write-LatchRdpLease $Lease
    $account=Get-LatchRdpLocalAccount $Lease.username
    if ($null -ne $account) {
        Assert-LatchRdpOwnedAccount $Lease $account
        if ($Lease.sid -eq '') { $Lease.sid=$account.Sid;Write-LatchRdpLease $Lease }
        Disable-LatchRdpLocalAccount $Lease.username
        Disconnect-LatchRdpSessions $Lease.username $Lease.sid
        Remove-LatchRdpLocalAccount $Lease.username
    } elseif ($Lease.sid -ne '') {
        # The SID cannot be resolved after deletion. Sessions must have been
        # stopped before our deletion; externally removed accounts fail closed
        # until any surviving RDP sessions have been checked by their WTS name.
        foreach ($session in @(Get-LatchRdpSessions)) {
            if ($session.User -ieq $Lease.username -and $session.Domain -ieq $env:COMPUTERNAME) { throw 'Unresolvable owned session' }
        }
    }
    $Lease.state='released';Write-LatchRdpLease $Lease
}
function Read-LatchSshActor {
    param([string]$Path)
    Assert-LatchRdpNoReparse $Path;Assert-LatchRdpPrivateAcl $Path
    if ((Get-Item -LiteralPath $Path).Length -gt 1048576) { throw 'Oversized SSH state' }
    $actor=Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json -ErrorAction Stop
    $fields=@('version','actor_id','username','marker','sid','state','leases')
    if (@($actor.PSObject.Properties).Count -ne $fields.Count) { throw 'Invalid SSH state' }
    foreach($property in $actor.PSObject.Properties) { if ($fields -cnotcontains $property.Name) { throw 'Invalid SSH state' } }
    if ($actor.version -notin @(1,2) -or $actor.state -cnotin @('creating','active','releasing','released') -or
        $actor.marker -cnotmatch '^Latch SSH [0-9a-f]{32}$' -or ($actor.sid -ne '' -and $actor.sid -cnotmatch '^S-1-5-21-(?:[0-9]+-){3}[0-9]+$') -or
        [IO.Path]::GetFileName($Path) -cne ('ssh-'+$actor.username+'.json') -or @($actor.leases).Count -lt 1) { throw 'Invalid SSH state' }
    $seen=@{}
    foreach($lease in @($actor.leases)) {
        if ($actor.version -eq 1) { $lease | Add-Member -NotePropertyName transport -NotePropertyValue ssh }
        if (@($lease.PSObject.Properties).Count -ne 4 -or @($lease.PSObject.Properties.Name | Where-Object {$_ -cnotin @('grant_id','expires_at','state','transport')}).Count -or $lease.transport -cnotin @('ssh','rdp') -or $lease.state -cnotin @('creating','active','releasing','released')) { throw 'Invalid actor lease' }
        $request=ConvertFrom-LatchRdpRequest (@{operation='release_ssh';grant_id=$lease.grant_id;actor_id=$actor.actor_id;username=$actor.username;expires_at=$lease.expires_at} | ConvertTo-Json -Compress)
        Assert-LatchRdpRequest $request
        if ($seen.ContainsKey($lease.grant_id)) { throw 'Duplicate SSH grant' };$seen[$lease.grant_id]=$true
    }
    $actor.version=2
    return $actor
}
function Write-LatchSshActor {
    param($Actor)
    # Never replace readable state with a file that the next process refuses.
    if ([Text.Encoding]::UTF8.GetByteCount(($Actor | ConvertTo-Json -Compress -Depth 6)) -gt 1048576) {throw 'SSH state capacity exceeded'}
    Write-LatchRdpLease $Actor ('ssh-'+$Actor.username+'.json')
}
function Get-LatchSshAdmissionGroup {
    $path='C:\ProgramData\Latch\WindowsAccess\latch_ssh_actors.group.json'
    Assert-LatchRdpNoReparse (Split-Path -Parent $path);Assert-LatchRdpPrivateAcl (Split-Path -Parent $path) -Directory
    Assert-LatchRdpNoReparse $path;Assert-LatchRdpPrivateAcl $path
    $marker=Get-Content -LiteralPath $path -Raw | ConvertFrom-Json -ErrorAction Stop
    $group=Get-LocalGroup -Name latch_ssh_actors -ErrorAction Stop
    if (@($marker.PSObject.Properties).Count -ne 2 -or $marker.name -cne 'latch_ssh_actors' -or $marker.sid -cne $group.SID.Value) { throw 'Unmanaged SSH group' }
    return $group
}
function Set-LatchSshLocalAccount {
    param([string]$Username,[long]$ExpiresAt,[bool]$Ssh=$true,[bool]$Rdp=$false,[string]$Password='')
    $account=Get-LocalUser -Name $Username -ErrorAction Stop
    # Membership is the union of unexpired protocol entitlements, never admin.
    Set-LocalUser -Name $Username -AccountExpires ([DateTimeOffset]::FromUnixTimeSeconds($ExpiresAt).UtcDateTime) -UserMayChangePassword $false -ErrorAction Stop
    if ($Password -ne '') { Set-LocalUser -Name $Username -Password (ConvertTo-SecureString -String $Password -AsPlainText -Force) -ErrorAction Stop }
    $allowed=@('S-1-5-32-545')
    if ($Rdp) { $allowed+='S-1-5-32-555' }
    if ($Ssh) {
        $admission=Get-LatchSshAdmissionGroup;$allowed+=$admission.SID.Value
        $openSsh=Get-LocalGroup -Name 'OpenSSH Users' -ErrorAction SilentlyContinue
        if ($openSsh) { $allowed+= $openSsh.SID.Value }
    }
    foreach($group in Get-LocalGroup -ErrorAction Stop) {
        if (@(Get-LocalGroupMember -Group $group -ErrorAction Stop | Where-Object {$_.SID.Value -eq $account.SID.Value}).Count -and $group.SID.Value -notin $allowed) {
            Remove-LocalGroupMember -Group $group -Member $account -ErrorAction Stop
        }
    }
    foreach($sid in $allowed) {
        $group=Get-LocalGroup -SID $sid -ErrorAction Stop
        if (-not @(Get-LocalGroupMember -Group $group -ErrorAction Stop | Where-Object {$_.SID.Value -eq $account.SID.Value}).Count) { Add-LocalGroupMember -Group $group -Member $account -ErrorAction Stop }
    }
}
function Get-LatchSshProcesses {
    # Protected OS processes can deny owner queries. They cannot be owned by a
    # standard actor. Only an exact successful SID query admits termination.
    foreach($process in Get-CimInstance -ClassName Win32_Process -Filter 'SessionId=0' -ErrorAction Stop) {
        # Exclude interactive processes before querying ownership. A disconnected
        # RDP process can reject that query and must not block SSH cleanup.
        if ($process.SessionId -ne 0) { continue }
        try { $owner=Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid -ErrorAction Stop }
        catch {
            # Short-lived service processes may exit after enumeration. Ignore
            # only a confirmed absence; an existing or reused PID fails closed.
            if (-not (Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$($process.ProcessId)" -ErrorAction Stop)) { continue }
            throw
        }
        if ($owner.ReturnValue -eq 0 -and $owner.Sid) { [pscustomobject]@{Id=$process.ProcessId;Sid=$owner.Sid} }
        elseif ($owner.ReturnValue -notin @(0,2,3)) {
            if (-not (Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$($process.ProcessId)" -ErrorAction Stop)) { continue }
            throw 'Process ownership unavailable'
        }
    }
}
function Stop-LatchSshProcess {
    param([uint32]$Id,[string]$Sid)
    $process=Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$Id" -ErrorAction Stop
    if (-not $process) { return }
    $owner=Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid -ErrorAction Stop
    # Recheck after enumeration so a reused PID never selects another actor.
    if ($owner.ReturnValue -ne 0 -or $owner.Sid -cne $Sid -or $process.SessionId -ne 0) { throw 'Process owner or session changed' }
    $result=Invoke-CimMethod -InputObject $process -MethodName Terminate -ErrorAction Stop
    if ($result.ReturnValue -ne 0) { throw 'Process termination failed' }
}
function Stop-LatchSshProcesses {
    param([string]$Sid)
    if ($Sid -cnotmatch '^S-1-5-21-(?:[0-9]+-){3}[0-9]+$') { throw 'Invalid owned SID' }
    for($attempt=0;$attempt -lt 5;$attempt++) {
        $owned=@(Get-LatchSshProcesses | Where-Object {$_.Sid -ceq $Sid})
        if (-not $owned.Count) { return }
        foreach($process in $owned) { Stop-LatchSshProcess $process.Id $Sid }
    }
    if (@(Get-LatchSshProcesses | Where-Object {$_.Sid -ceq $Sid}).Count) { throw 'Owned processes remain' }
}
function Close-LatchSshLease {
    param($Actor,$Lease)
    if ($Lease.state -ceq 'released') { return }
    $Lease.state='releasing';Write-LatchSshActor $Actor
    $peers=@($Actor.leases | Where-Object {$_.state -cin @('creating','active') -and $_.expires_at -gt (Get-LatchRdpNow)})
    if ($peers.Count) {
        $account=Get-LatchRdpLocalAccount $Actor.username
        if (-not $account) {throw 'Owned actor account missing'}
        Assert-LatchRdpOwnedAccount $Actor $account
        $ssh=@($peers | Where-Object {$_.transport -ceq 'ssh'}).Count -gt 0
        $rdp=@($peers | Where-Object {$_.transport -ceq 'rdp'}).Count -gt 0
        $expiry=($peers | Measure-Object expires_at -Maximum).Maximum
        Set-LatchSshLocalAccount $Actor.username ([long]$expiry) $ssh $rdp
        if ($Lease.transport -ceq 'rdp' -and -not $rdp) {Disconnect-LatchRdpSessions $Actor.username $Actor.sid}
        if ($Lease.transport -ceq 'ssh' -and -not $ssh) {Stop-LatchSshProcesses $Actor.sid}
        $Lease.state='released';Write-LatchSshActor $Actor;return
    }
    $Actor.state='releasing';Write-LatchSshActor $Actor
    $account=Get-LatchRdpLocalAccount $Actor.username
    if ($account) {
        Assert-LatchRdpOwnedAccount $Actor $account
        if ($Actor.sid -eq '') {$Actor.sid=$account.Sid;Write-LatchSshActor $Actor}
        Disable-LatchRdpLocalAccount $Actor.username
    }
    if ($Actor.sid -ne '') {
        if (@($Actor.leases | Where-Object {$_.transport -ceq 'rdp'}).Count) {Disconnect-LatchRdpSessions $Actor.username $Actor.sid}
        # A released SSH lease has already completed its process cleanup. RDP
        # final release must not repeat that scan across unrelated OS processes.
        if (@($Actor.leases | Where-Object {$_.transport -ceq 'ssh' -and $_.state -cne 'released'}).Count) {Stop-LatchSshProcesses $Actor.sid}
    }
    if ($account) { Remove-LatchRdpLocalAccount $Actor.username }
    foreach($item in $Actor.leases) { $item.state='released' }
    $Actor.state='released';Write-LatchSshActor $Actor
}
function Invoke-LatchSshOperation {
    param($Request)
    $now=Get-LatchRdpNow;$actor=$null;$lease=$null
    $transport=$Request['operation'].Split('_')[1]
    $ensure=$Request['operation'].StartsWith('ensure_')
    foreach($file in @(Get-ChildItem -LiteralPath $script:LatchRdpStatePath -Filter 'ssh-*.json' -File -ErrorAction Stop)) {
        $other=Read-LatchSshActor $file.FullName
        if (($other.username -ceq $Request['username']) -or ($other.actor_id -ceq $Request['actor_id'])) {
            if ($other.username -cne $Request['username'] -or $other.actor_id -cne $Request['actor_id']) { throw 'Actor name reserved' }
            $actor=$other
        }
        foreach($item in $other.leases) {
            if ($item.grant_id -ceq $Request['grant_id']) {
                if ($other.username -cne $Request['username'] -or $other.actor_id -cne $Request['actor_id'] -or $item.expires_at -ne $Request['expires_at'] -or $item.transport -cne $transport) { throw 'Actor grant conflict' }
                $lease=$item
            }
        }
    }
    if ($ensure -and $Request['expires_at'] -le $now) {
        if ($lease -and $lease.state -cne 'released') {Close-LatchSshLease $actor $lease};throw 'SSH lease expired'
    }
    if (-not $lease -and $ensure -and $Request['expires_at'] -gt $now+330) { throw 'Actor lease exceeds maximum TTL' }
    if (-not $actor) {
        if ($ensure -and (Get-LatchRdpLocalAccount $Request['username'])) {throw 'Unmanaged account exists'}
        $actor=[pscustomobject]@{version=2;actor_id=$Request['actor_id'];username=$Request['username'];marker=('Latch SSH '+[guid]::NewGuid().ToString('N'));sid='';state='released';leases=@()}
    }
    # A failed final cleanup must complete before any new lease can retain this
    # account. Persisting a new lease here would block its own cleanup retry.
    if ($ensure -and $actor.state -ceq 'releasing') {throw 'Actor account cleanup incomplete'}
    if (-not $lease) {
        # Each fixed-schema lease is under 160 serialized bytes, including its
        # longest cleanup state. Retaining at most 4096 leaves nearly half of
        # the 1 MiB reader budget for SID/state transitions and future schema
        # overhead. This admission-only limit never blocks existing cleanup.
        if (@($actor.leases).Count -ge 4096 -or [Text.Encoding]::UTF8.GetByteCount(($actor | ConvertTo-Json -Compress -Depth 6)) -gt 786432) {throw 'SSH retained lease capacity reached'}
        $lease=[pscustomobject]@{grant_id=$Request['grant_id'];expires_at=$Request['expires_at'];state='creating';transport=$transport}
        $actor.leases=@($actor.leases)+@($lease)
        if (-not $ensure) { $lease.state='released';Write-LatchSshActor $actor;return }
        if ($actor.state -ceq 'released') {
            if (Get-LatchRdpLocalAccount $actor.username) {throw 'Unexpected reserved account exists'}
            $actor.marker='Latch SSH '+[guid]::NewGuid().ToString('N');$actor.sid='';$actor.state='creating'
        }
        Write-LatchSshActor $actor
    }
    if (-not $ensure) {Close-LatchSshLease $actor $lease;return}
    if ($lease.state -cin @('releasing','released') -or $actor.state -ceq 'releasing') {throw 'SSH lease closed'}
    $account=Get-LatchRdpLocalAccount $actor.username
    if ($account) {Assert-LatchRdpOwnedAccount $actor $account}
    elseif ($actor.sid -ne '') {throw 'Owned SSH account missing'}
    else {
        # The random password never crosses stdin or enters persistent state.
        $bytes=New-Object byte[] 48;$rng=[Security.Cryptography.RandomNumberGenerator]::Create()
        try {$rng.GetBytes($bytes)} finally {$rng.Dispose()}
        New-LatchRdpLocalAccount $actor.username ('aA1!'+[Convert]::ToBase64String($bytes)) $actor.marker
        $account=Get-LatchRdpLocalAccount $actor.username
        if (-not $account) {throw 'SSH account creation incomplete'}
        Assert-LatchRdpOwnedAccount $actor $account
    }
    $actor.sid=$account.Sid;Write-LatchSshActor $actor
    $peers=@($actor.leases | Where-Object {$_.state -cin @('creating','active') -and $_.expires_at -gt $now})
    $expiry=($peers | Measure-Object expires_at -Maximum).Maximum
    $ssh=@($peers | Where-Object {$_.transport -ceq 'ssh'}).Count -gt 0
    $rdp=@($peers | Where-Object {$_.transport -ceq 'rdp'}).Count -gt 0
    $password=if ($transport -ceq 'rdp') {$Request['password']} else {''}
    Set-LatchSshLocalAccount $actor.username ([long]$expiry) $ssh $rdp $password
    Enable-LatchRdpLocalAccount $actor.username
    $lease.state='active';$actor.state='active';Write-LatchSshActor $actor
}
function Invoke-LatchRdpOperation {
    param($Request)
    $now=Get-LatchRdpNow
    if ($Request['operation'] -ceq 'sweep') {
        $incomplete=$false
        foreach ($file in @(Get-ChildItem -LiteralPath $script:LatchRdpStatePath -Filter '*.json' -File -ErrorAction Stop)) {
            try {
                if ($file.Name.StartsWith('ssh-')) {
                    $actor=Read-LatchSshActor $file.FullName
                    foreach($lease in @($actor.leases)) {
                        if ($lease.state -ceq 'releasing' -or ($lease.state -cne 'released' -and $lease.expires_at -le $now)) {Close-LatchSshLease $actor $lease}
                    }
                } else {
                    $lease=Read-LatchRdpLease $file.FullName
                    if ($lease.state -ceq 'releasing' -or ($lease.state -cne 'released' -and $lease.expires_at -le $now)) { Close-LatchRdpLease $lease }
                }
            } catch { $incomplete=$true }
        }
        if ($incomplete) { throw 'Sweep incomplete' }
        return
    }
    if ($Request['operation'].EndsWith('_ssh') -or $Request['operation'].EndsWith('_rdp')) {Invoke-LatchSshOperation $Request;return}
    $path=Join-Path $script:LatchRdpStatePath ($Request['grant_id']+'.json')
    $lease=$null
    if (Test-Path -LiteralPath $path) {
        $lease=Read-LatchRdpLease $path
        if ($lease.username -cne $Request['username'] -or $lease.expires_at -ne $Request['expires_at']) { throw 'Lease conflict' }
    }
    if ($Request['operation'] -ceq 'release') {
        if ($null -eq $lease) {
            $lease=[pscustomobject]@{version=1;grant_id=$Request['grant_id'];username=$Request['username'];expires_at=$Request['expires_at'];marker=('Latch RDP '+[guid]::NewGuid().ToString('N'));sid='';state='released'}
            Write-LatchRdpLease $lease
        } else { Close-LatchRdpLease $lease }
        return
    }
    if ($Request['expires_at'] -le $now) {
        if ($null -ne $lease -and $lease.state -cne 'released') { Close-LatchRdpLease $lease }
        throw 'Lease expired'
    }
    if ($null -eq $lease) {
        if ($Request['expires_at'] -gt $now+330) { throw 'Lease exceeds maximum TTL' }
        foreach ($file in @(Get-ChildItem -LiteralPath $script:LatchRdpStatePath -Filter '*.json' -File -ErrorAction Stop)) {
            if ($file.Name.StartsWith('ssh-')) { continue }
            $other=Read-LatchRdpLease $file.FullName
            if ($other.username -ceq $Request['username']) { throw 'Username reserved' }
        }
        if ($null -ne (Get-LatchRdpLocalAccount $Request['username'])) { throw 'Unmanaged account exists' }
        # New-LocalUser limits Description to 48 characters. Keep the full
        # random ownership nonce (42 characters total); grant_id is in the lease.
        $lease=[pscustomobject]@{version=1;grant_id=$Request['grant_id'];username=$Request['username'];expires_at=$Request['expires_at'];marker=('Latch RDP '+[guid]::NewGuid().ToString('N'));sid='';state='creating'}
        Write-LatchRdpLease $lease
    }
    if ($lease.state -cin @('releasing','released')) { throw 'Lease closed' }
    $account=Get-LatchRdpLocalAccount $lease.username
    if ($null -ne $account) { Assert-LatchRdpOwnedAccount $lease $account }
    elseif ($lease.sid -ne '') { throw 'Owned account missing' }
    else { New-LatchRdpLocalAccount $lease.username $Request['password'] $lease.marker; $account=Get-LatchRdpLocalAccount $lease.username; if ($null -eq $account) { throw 'Account creation incomplete' };Assert-LatchRdpOwnedAccount $lease $account }
    if ($lease.state -ceq 'active') { return }
    $lease.sid=$account.Sid;Write-LatchRdpLease $lease
    Set-LatchRdpLocalAccount $lease.username $Request['password'] $lease.expires_at
    Enable-LatchRdpLocalAccount $lease.username
    $lease.state='active';Write-LatchRdpLease $lease
}

function Invoke-LatchRdpAccountHelper {
    param([IO.TextReader]$InputReader=[Console]::In,[switch]$SweepOnly)
    $lock=$null
    try {
        if ($SweepOnly) { $request=ConvertFrom-LatchRdpRequest '{"operation":"sweep"}' }
        else {
            $buffer=New-Object char[] 8193
            $length=0
            while ($length -lt $buffer.Length) { $count=$InputReader.Read($buffer,$length,$buffer.Length-$length);if ($count -eq 0) { break };$length+=$count }
            if ($length -gt 8192) { throw 'Input too long' }
            $request=ConvertFrom-LatchRdpRequest ([string]::new($buffer,0,$length))
        }
        Assert-LatchRdpRequest $request
        if ($request['operation'] -ceq 'enable_rdp') {
            $labHelper=Join-Path $PSScriptRoot 'enable-rdp.ps1'
            $labPolicy=Join-Path $PSScriptRoot 'lab-rdp-policy.json'
            foreach ($path in @($labHelper,$labPolicy)) { Assert-LatchRdpNoReparse $path; Assert-LatchRdpPrivateAcl $path }
            . $labHelper
            return Enable-LatchLabRdp -Name $request['name'] -Port $request['port'] -PolicyPath $labPolicy
        }
        if ($request['operation'] -ceq 'check_rdp') { return Get-LatchRdpReadiness -Name $request['name'] -ExpectedPort $request['port'] }
        Initialize-LatchRdpState
        $lockPath=Join-Path $script:LatchRdpStatePath '.lock'
        if (Test-Path -LiteralPath $lockPath) { Assert-LatchRdpNoReparse $lockPath;Assert-LatchRdpPrivateAcl $lockPath }
        $deadline=[DateTime]::UtcNow.AddSeconds(5)
        do {
            try { $lock=Open-LatchRdpPrivateFile -Path $lockPath -Mode OpenOrCreate -Access ReadWrite -Options None -OwnerSid 'S-1-5-32-544' }
            catch [IO.IOException] { if ([DateTime]::UtcNow -ge $deadline) { throw 'Busy' };Start-Sleep -Milliseconds 50 }
        } while ($null -eq $lock)
        Invoke-LatchRdpOperation $request
        return @{ok=$true}
    } catch { throw 'RDP account operation rejected or incomplete.' }
    finally { if ($null -ne $lock) { $lock.Dispose() } }
}
if ($MyInvocation.InvocationName -ne '.') {
    $ErrorActionPreference='Stop'
    try { Invoke-LatchRdpAccountHelper -SweepOnly:$Sweep | ConvertTo-Json -Compress;exit 0 }
    catch { [Console]::Error.WriteLine('RDP account operation rejected or incomplete.');exit 1 }
}
