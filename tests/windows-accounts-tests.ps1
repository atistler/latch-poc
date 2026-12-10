$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../scripts/windows/accounts.ps1')
$script:RealDisconnect = ${function:Disconnect-LatchRdpSessions}
$script:RealPrivateAcl = ${function:Assert-LatchRdpPrivateAcl}
$script:RealInitialize = ${function:Initialize-LatchRdpState}
$script:RealSshConfigure = ${function:Set-LatchSshLocalAccount}
$script:RealSshStop = ${function:Stop-LatchSshProcesses}
$script:RealSshStopOne = ${function:Stop-LatchSshProcess}
$script:RealSshProcesses = ${function:Get-LatchSshProcesses}
function Assert-LatchRdpPrivateAcl { param($Path,[switch]$Directory) }
$script:FakeNow = 2000000000L
$script:Accounts = @{}
$script:Events = [System.Collections.Generic.List[string]]::new()
$script:NextSid = 1000
$script:Crash = ''
function Get-LatchRdpNow { return $script:FakeNow }
function Initialize-LatchRdpState { [void][IO.Directory]::CreateDirectory($script:LatchRdpStatePath) }
$script:ArtifactCreations=[Collections.Generic.List[object]]::new()
function Open-LatchRdpPrivateFile {
    param([string]$Path,[IO.FileMode]$Mode,[IO.FileAccess]$Access,[IO.FileOptions]$Options,[string]$OwnerSid)
    $script:ArtifactCreations.Add(@{Path=$Path;Owner=$OwnerSid;Kind='file'})
    return [IO.FileStream]::new($Path,$Mode,$Access,[IO.FileShare]::None,4096,$Options)
}
function New-LatchRdpPrivateDirectory {
    param([string]$Path,[string]$OwnerSid)
    $script:ArtifactCreations.Add(@{Path=$Path;Owner=$OwnerSid;Kind='directory'})
    [void][IO.Directory]::CreateDirectory($Path)
}
function Get-LatchRdpLocalAccount($Username) { return $script:Accounts[$Username] }
function New-LatchRdpLocalAccount($Username, $Password, $Marker) {
    # Match New-LocalUser's Windows description limit, including RDP ownership.
    if ($Marker.Length -gt 48) { throw 'Account description exceeds 48 characters' }
    $script:Events.Add('create')
    $script:NextSid++
    $script:Accounts[$Username] = @{ Username=$Username; Sid="S-1-5-21-100-200-300-$script:NextSid"; Marker=$Marker; Enabled=$false }
    if ($script:Crash -eq 'create') { throw 'simulated crash after creation' }
}
function Set-LatchRdpLocalAccount($Username, $Password, $ExpiresAt) { $script:Events.Add('configure') }
function Enable-LatchRdpLocalAccount($Username) {
    $name=if ($Username.StartsWith('lat_')) { "$script:GrantId.json" } else { "ssh-$Username.json" }
    $state = Get-Content (Join-Path $script:LatchRdpStatePath $name) -Raw | ConvertFrom-Json
    if ($state.sid -ne $script:Accounts[$Username].Sid) { throw 'enabled before durable SID' }
    $script:Accounts[$Username].Enabled = $true
    $script:Events.Add('enable')
}
function Disable-LatchRdpLocalAccount($Username) { $script:Accounts[$Username].Enabled=$false; $script:Events.Add('disable') }
function Disconnect-LatchRdpSessions($Username, $Sid) {
    $script:Events.Add("logoff:$Sid")
    if ($script:Crash -eq 'logoff') { throw 'simulated WTS failure' }
}
function Remove-LatchRdpLocalAccount($Username) { $script:Accounts.Remove($Username); $script:Events.Add('delete');if ($script:Crash -eq 'delete') { throw 'simulated crash after deletion' } }
function Get-LatchRdpSessions { return @() }
function Set-LatchSshLocalAccount($Username, $ExpiresAt, $Ssh=$true, $Rdp=$false, $Password='') {
    $script:Events.Add("ssh-configure:$ExpiresAt")
    $script:Accounts[$Username].Ssh=$Ssh;$script:Accounts[$Username].Rdp=$Rdp
    if ($Password -ne '') {$script:Accounts[$Username].Password=$Password}
}
function Stop-LatchSshProcesses($Sid) {
    $script:Events.Add("ssh-stop:$Sid")
    if ($script:Crash -eq 'processes') { throw 'simulated process cleanup failure' }
}
function Assert($Condition, $Message) { if (-not $Condition) { throw $Message } }
function Reject([scriptblock]$Action) { $failed=$false; try { & $Action | Out-Null } catch { $failed=$true }; Assert $failed 'expected rejection' }
function Reset-Fixture {
    $script:LatchRdpStatePath=Join-Path ([IO.Path]::GetTempPath()) ('latch-rdp-test-'+[guid]::NewGuid().ToString('N'))
    $script:Accounts=@{}; $script:Events.Clear(); $script:ArtifactCreations.Clear(); $script:Crash=''
    $script:GrantId='12345678-1234-4234-8234-123456789abc'; $script:Username='lat_1234567812344234'
    $script:Request=@{operation='ensure';grant_id=$script:GrantId;username=$script:Username;expires_at=$script:FakeNow+300;password='Secret-never-write-me!123'}
}
function Request-Json($Request) { return ($Request | ConvertTo-Json -Compress) }
function Invoke-Request($Request) { return Invoke-LatchRdpAccountHelper -InputReader ([IO.StringReader]::new((Request-Json $Request))) }
$passed=0
function Test($Name, [scriptblock]$Body) {
    Reset-Fixture
    try { & $Body; $script:passed++; Write-Output "PASS $Name" }
    finally { if (Test-Path $script:LatchRdpStatePath) { Remove-Item -Recurse -Force $script:LatchRdpStatePath } }
}
Test 'ensure durably owns account before admitting login, retry does not recreate' {
    Assert ((Invoke-Request $script:Request).ok) 'missing acknowledgement'
    Assert ($script:Accounts[$script:Username].Enabled) 'account not enabled'
    Invoke-Request $script:Request | Out-Null
    Assert (($script:Events | Where-Object { $_ -eq 'create' }).Count -eq 1) 'duplicate creation'
    Assert (-not ((Get-Content (Join-Path $script:LatchRdpStatePath "$script:GrantId.json") -Raw).Contains($script:Request.password))) 'password leaked to state'
}
Test 'legacy RDP ownership markers remain readable for cleanup' {
    Invoke-Request $script:Request | Out-Null
    $path=Join-Path $script:LatchRdpStatePath "$script:GrantId.json"
    $lease=Read-LatchRdpLease $path
    Assert ($lease.marker.Length -eq 42) 'new ownership marker must fit Windows description'
    $lease.marker='Latch RDP '+$script:GrantId+' '+[guid]::NewGuid().ToString('N')
    Write-LatchRdpLease $lease
    $script:Accounts[$script:Username].Marker=$lease.marker
    $release=$script:Request.Clone();$release.operation='release';$release.Remove('password')
    Invoke-Request $release | Out-Null
    Assert (-not $script:Accounts.ContainsKey($script:Username)) 'legacy lease cleanup failed'
}
Test 'strict input rejects wrong name extra duplicate fields expired or excessive expiry before mutation' {
    foreach ($change in @(@{username='Administrator'}, @{unexpected='x'}, @{expires_at=$script:FakeNow-1}, @{expires_at=$script:FakeNow+331}, @{expires_at=2.5}, @{grant_id='not-a-uuid'})) {
        $bad=$script:Request.Clone(); foreach($key in $change.Keys) { $bad[$key]=$change[$key] }; Reject { Invoke-Request $bad }
    }
    $json=(Request-Json $script:Request).Replace('"operation":"ensure"','"operation":"ensure","operation":"ensure"')
    Reject { Invoke-LatchRdpAccountHelper -InputReader ([IO.StringReader]::new($json)) }
    Reject { Invoke-LatchRdpAccountHelper -InputReader ([IO.StringReader]::new((' '*8193))) }
    Assert ($script:Accounts.Count -eq 0) 'invalid request mutated accounts'
}
Test 'refuses unmanaged account and never deletes it' {
    $script:Accounts[$script:Username]=@{Username=$script:Username;Sid='foreign';Marker='unmanaged';Enabled=$true}
    Reject { Invoke-Request $script:Request }
    Assert ($script:Accounts[$script:Username].Sid -eq 'foreign') 'adopted account'
    $release=$script:Request.Clone(); $release.Remove('password');$release.operation='release'
    Invoke-Request $release | Out-Null
    Assert ($script:Accounts[$script:Username].Enabled) 'disabled unmanaged account'
}
Test 'creation crash recovers only disabled account bearing durable random ownership marker' {
    $script:Crash='create'; Reject { Invoke-Request $script:Request }
    Assert (-not $script:Accounts[$script:Username].Enabled) 'crash account enabled'
    $script:Crash=''; Invoke-Request $script:Request | Out-Null
    Assert ($script:Accounts[$script:Username].Enabled) 'retry failed'
    Assert (($script:Events | Where-Object { $_ -eq 'create' }).Count -eq 1) 'created twice'
}
Test 'SID or marker replacement is never managed' {
    Invoke-Request $script:Request | Out-Null
    $script:Accounts[$script:Username].Sid='replacement'
    $release=$script:Request.Clone();$release.Remove('password');$release.operation='release'
    Reject { Invoke-Request $release }
    Assert ($script:Accounts.ContainsKey($script:Username)) 'deleted replacement'
}
Test 'release disables logs off exact owned SID and deletes, and cannot be revived' {
    Invoke-Request $script:Request | Out-Null
    $sid=$script:Accounts[$script:Username].Sid
    $release=$script:Request.Clone();$release.Remove('password');$release.operation='release'
    Invoke-Request $release | Out-Null
    Assert (-not $script:Accounts.ContainsKey($script:Username)) 'not deleted'
    Assert (($script:Events -join ',').EndsWith("disable,logoff:$sid,delete")) 'unsafe cleanup order'
    Invoke-Request $release | Out-Null
    Reject { Invoke-Request $script:Request }
}
Test 'failed session cleanup remains disabled and durable for sweep retry' {
    Invoke-Request $script:Request | Out-Null
    $script:Crash='logoff';$release=$script:Request.Clone();$release.Remove('password');$release.operation='release'
    Reject { Invoke-Request $release }
    Assert (-not $script:Accounts[$script:Username].Enabled) 'cleanup failure leaves enabled account'
    $script:Crash='';Invoke-Request @{operation='sweep'} | Out-Null
    Assert (-not $script:Accounts.ContainsKey($script:Username)) 'sweep did not retry releasing lease'
}
Test 'sweep expires only expired lease and unknown release prevents delayed creation' {
    Invoke-Request $script:Request | Out-Null
    $script:FakeNow+=301
    Invoke-Request @{operation='sweep'} | Out-Null
    Assert (-not $script:Accounts.ContainsKey($script:Username)) 'expiry did not delete'
    $script:FakeNow-=301
    $script:Request.grant_id='22345678-1234-4234-8234-123456789abc';$script:Request.username='lat_2234567812344234'
    $release=$script:Request.Clone();$release.Remove('password');$release.operation='release'
    Invoke-Request $release | Out-Null
    Reject { Invoke-Request $script:Request }
}
Test 'release requires original immutable lease and does not affect peers' {
    Invoke-Request $script:Request | Out-Null
    $release=$script:Request.Clone();$release.Remove('password');$release.operation='release';$release.expires_at++
    Reject { Invoke-Request $release }
    Assert ($script:Accounts[$script:Username].Enabled) 'mismatched release changed account'
}
Test 'one invalid expired lease does not prevent cleanup of other expired leases' {
    Invoke-Request $script:Request | Out-Null
    $first=$script:Username;$script:Accounts[$first].Sid='replacement'
    $script:GrantId='22345678-1234-4234-8234-123456789abc';$script:Username='lat_2234567812344234'
    $script:Request.grant_id=$script:GrantId;$script:Request.username=$script:Username
    Invoke-Request $script:Request | Out-Null
    $script:FakeNow+=301
    try { Reject { Invoke-Request @{operation='sweep'} } }
    finally { $script:FakeNow-=301 }
    Assert ($script:Accounts.ContainsKey($first)) 'removed foreign account'
    Assert (-not $script:Accounts.ContainsKey($script:Username)) 'bad peer prevented cleanup'
}
Test 'deletion crash is retryable without reviving an account' {
    Invoke-Request $script:Request | Out-Null
    $script:Crash='delete';$release=$script:Request.Clone();$release.Remove('password');$release.operation='release'
    Reject { Invoke-Request $release }
    Assert (-not $script:Accounts.ContainsKey($script:Username)) 'deletion not reached'
    $script:Crash='';Invoke-Request @{operation='sweep'} | Out-Null
    $record=Get-Content (Join-Path $script:LatchRdpStatePath "$script:GrantId.json") -Raw | ConvertFrom-Json
    Assert ($record.state -eq 'released') 'deletion retry not durable'
    Reject { Invoke-Request $script:Request }
}
Test 'truncated grant name collision is rejected even after first grant is released' {
    Invoke-Request $script:Request | Out-Null
    $release=$script:Request.Clone();$release.Remove('password');$release.operation='release';Invoke-Request $release | Out-Null
    $script:Request.grant_id='12345678-1234-4234-8234-ffffffffffff'
    Reject { Invoke-Request $script:Request }
    Assert ($script:Accounts.Count -eq 0) 'reserved name reused'
}
Test 'exclusive filesystem lock blocks mutations' {
    Initialize-LatchRdpState
    $held=[IO.FileStream]::new((Join-Path $script:LatchRdpStatePath '.lock'),[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)
    try { Reject { Invoke-Request $script:Request };Assert ($script:Accounts.Count -eq 0) 'mutated while locked' }
    finally { $held.Dispose() }
}
Test 'session cleanup selects exact local SID and ignores foreign users and same-name domain accounts' {
    $script:Sessions=@(
        @{Id=1;User=$script:Username;Domain='LOCAL';Sid='owned'},
        @{Id=2;User=$script:Username;Domain='DOMAIN';Sid='foreign'},
        @{Id=3;User='another';Domain='LOCAL';Sid='owned'},
        @{Id=4;User=$script:Username;Domain='LOCAL';Sid='replacement'}
    )
    $script:Stopped=@()
    function Get-LatchRdpSessions { return $script:Sessions }
    function Resolve-LatchRdpSessionSid($Session) { return $Session.Sid }
    function Stop-LatchRdpSession($SessionId) { $script:Stopped+= $SessionId;$script:Sessions=@($script:Sessions | Where-Object { $_.Id -ne $SessionId }) }
    & $script:RealDisconnect $script:Username 'owned'
    Assert ($script:Stopped.Count -eq 1 -and $script:Stopped[0] -eq 1) 'logged off unrelated session'
}
Test 'private state ACL requires SYSTEM and Administrators ownership, access and directory inheritance' {
    $script:FakeAcl=[pscustomobject]@{AreAccessRulesProtected=$true;OwnerSid='S-1-5-32-544';Rules=@()}
    $script:FakeAcl | Add-Member ScriptMethod GetOwner {param($Type);return @{Value=$this.OwnerSid}}
    $script:FakeAcl | Add-Member ScriptMethod GetAccessRules {param($A,$B,$Type);return $this.Rules}
    foreach($sid in @('S-1-5-18','S-1-5-32-544')) {
        $script:FakeAcl.Rules+= @{IdentityReference=@{Value=$sid};AccessControlType='Allow';FileSystemRights=[Security.AccessControl.FileSystemRights]::FullControl;InheritanceFlags=[Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit';PropagationFlags=[Security.AccessControl.PropagationFlags]::None}
    }
    function Get-Acl { return $script:FakeAcl }
    & $script:RealPrivateAcl 'unused' -Directory
    $script:FakeAcl.OwnerSid='S-1-5-32-545';Reject { & $script:RealPrivateAcl 'unused' -Directory };$script:FakeAcl.OwnerSid='S-1-5-32-544'
    $script:FakeAcl.AreAccessRulesProtected=$false;Reject { & $script:RealPrivateAcl 'unused' -Directory };$script:FakeAcl.AreAccessRulesProtected=$true
    $script:FakeAcl.Rules[0].InheritanceFlags=[Security.AccessControl.InheritanceFlags]::None
    Reject { & $script:RealPrivateAcl 'unused' -Directory }
    $script:FakeAcl.Rules[0].InheritanceFlags=[Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit'
    $script:FakeAcl.Rules+=@{IdentityReference=@{Value='S-1-5-32-545'};AccessControlType='Allow';FileSystemRights=[Security.AccessControl.FileSystemRights]::Read}
    Reject { & $script:RealPrivateAcl 'unused' }
}
Test 'initialization audits OS ancestry for reparses but keeps private ACL checks to Latch directories' {
    $fixture=$script:LatchRdpStatePath
    $script:PrivatePaths=@();$script:ReparsePaths=@()
    function Test-Path {param($LiteralPath);if ($LiteralPath.StartsWith('C:\')) { return $true };return Microsoft.PowerShell.Management\Test-Path -LiteralPath $LiteralPath}
    function Split-Path {
        param([string]$Path,[switch]$Parent)
        switch -CaseSensitive ($Path) {
            'C:\ProgramData\Latch\RdpLeases' { return 'C:\ProgramData\Latch' }
            'C:\ProgramData\Latch' { return 'C:\ProgramData' }
            'C:\ProgramData' { return 'C:\' }
            'C:\' { return '' }
            default { throw 'unexpected path' }
        }
    }
    function Assert-LatchRdpNoReparse($Path) { $script:ReparsePaths+=$Path }
    function Assert-LatchRdpPrivateAcl {param($Path,[switch]$Directory);$script:PrivatePaths+=$Path;if ($Path -in @('C:\','C:\ProgramData')) { throw 'OS dirs need not be private' }}
    try {
        $script:LatchRdpStatePath='C:\ProgramData\Latch\RdpLeases'
        & $script:RealInitialize
        Assert ($script:ReparsePaths.Count -eq 4) 'OS ancestry not checked'
        Assert ($script:PrivatePaths.Count -eq 2 -and $script:PrivatePaths -contains 'C:\ProgramData\Latch' -and $script:PrivatePaths -contains 'C:\ProgramData\Latch\RdpLeases') 'wrong private ACL scope'
    } finally { $script:LatchRdpStatePath=$fixture }
}
Test 'ACL-aware lock creation requests actual read and write filesystem rights' {
    $rights=Get-LatchRdpFileRights -Access ReadWrite
    $read=[Security.AccessControl.FileSystemRights]::Read
    $write=[Security.AccessControl.FileSystemRights]::Write
    Assert ($null -ne $rights -and ($rights -band $read) -eq $read -and ($rights -band $write) -eq $write) 'exclusive lock cannot be opened for both read and write'
    Assert ((Get-LatchRdpFileRights -Access Write) -eq $write) 'lease file requested excess rights'
}
Test 'state directory lock and every durable temporary file are created with explicit Administrators owner' {
    function Assert-LatchRdpNoReparse { param($Path) }
    & $script:RealInitialize
    Invoke-Request $script:Request | Out-Null
    Assert ($script:ArtifactCreations.Count -ge 5) 'private creation boundary not used for every artifact'
    foreach($creation in $script:ArtifactCreations) { Assert ($creation.Owner -ceq 'S-1-5-32-544') 'creator token determines artifact owner' }
    Assert (@($script:ArtifactCreations | Where-Object { $_.Kind -eq 'directory' -and $_.Path -eq $script:LatchRdpStatePath }).Count -eq 1) 'state directory missing explicit owner'
    Assert (@($script:ArtifactCreations | Where-Object { [IO.Path]::GetFileName($_.Path) -eq '.lock' }).Count -eq 1) 'lock missing explicit owner'
    Assert (@($script:ArtifactCreations | Where-Object { [IO.Path]::GetFileName($_.Path).StartsWith('.pending-') }).Count -ge 3) 'lease intent, SID and active files missing explicit owner'
    # Reuse artifacts on a second process-style request: no dependence on who
    # the default Windows owner of this management account would have been.
    Invoke-Request $script:Request | Out-Null
}
function Ssh-Request($Grant='12345678-1234-4234-8234-123456789abc',$Actor='actor-1',$Username='alice') {
    return @{operation='ensure_ssh';grant_id=$Grant;actor_id=$Actor;username=$Username;expires_at=$script:FakeNow+300}
}
function Rdp-Request($Grant='22345678-1234-4234-8234-123456789abc') {
    $request=Ssh-Request $Grant;$request.operation='ensure_rdp';$request.password='Secret-shared-upstream!123';return $request
}
Test 'SSH and RDP share the Identity account and release only their own entitlement' {
    $ssh=Ssh-Request;$rdp=Rdp-Request
    Invoke-Request $ssh | Out-Null;$sid=$script:Accounts.alice.Sid
    Invoke-Request $rdp | Out-Null
    Assert ($script:Accounts.alice.Sid -ceq $sid -and $script:Accounts.alice.Ssh -and $script:Accounts.alice.Rdp) 'protocols did not share the same standard account'
    $ssh.operation='release_ssh';Invoke-Request $ssh | Out-Null
    Assert ($script:Accounts.alice.Enabled -and -not $script:Accounts.alice.Ssh -and $script:Accounts.alice.Rdp) 'SSH revoke disrupted RDP or retained SSH admission'
    Assert (@($script:Events | Where-Object {$_.StartsWith('logoff:')}).Count -eq 0) 'SSH revoke logged off RDP'
    $rdp.operation='release_rdp';$rdp.Remove('password');Invoke-Request $rdp | Out-Null
    Assert (-not $script:Accounts.ContainsKey('alice')) 'final RDP grant retained account'
    Assert (@($script:Events | Where-Object {$_ -ceq "logoff:$sid"}).Count -eq 1) 'final RDP session was not logged off'
    Assert (@($script:Events | Where-Object {$_.StartsWith('ssh-stop:')}).Count -eq 1) 'RDP repeated completed SSH cleanup'
}
Test 'RDP-only final cleanup does not scan SSH service processes' {
    $rdp=Rdp-Request;Invoke-Request $rdp | Out-Null
    $script:Crash='processes'
    $rdp.operation='release_rdp';$rdp.Remove('password');Invoke-Request $rdp | Out-Null
    Assert (-not $script:Accounts.ContainsKey('alice')) 'RDP-only cleanup depended on SSH process ownership queries'
}
Test 'RDP peers retain their password and desktop until the final RDP lease ends with SSH still active' {
    $rdp=Rdp-Request;Invoke-Request $rdp | Out-Null
    $peer=Rdp-Request '32345678-1234-4234-8234-123456789abc';Invoke-Request $peer | Out-Null
    $ssh=Ssh-Request;Invoke-Request $ssh | Out-Null
    Assert ($script:Accounts.alice.Password -ceq $rdp.password) 'SSH changed RDP password'
    $rdp.operation='release_rdp';$rdp.Remove('password');Invoke-Request $rdp | Out-Null
    Assert ($script:Accounts.alice.Rdp -and @($script:Events | Where-Object {$_.StartsWith('logoff:')}).Count -eq 0) 'first RDP revoke killed peer desktop'
    $peer.operation='release_rdp';$peer.Remove('password');Invoke-Request $peer | Out-Null
    Assert ($script:Accounts.alice.Ssh -and -not $script:Accounts.alice.Rdp -and $script:Accounts.alice.Enabled) 'last RDP revoke disrupted SSH'
    Assert (@($script:Events | Where-Object {$_.StartsWith('logoff:')}).Count -eq 1) 'last RDP revoke did not log off desktop'
    $json=Get-Content (Join-Path $script:LatchRdpStatePath 'ssh-alice.json') -Raw
    Assert (-not $json.Contains('Secret-shared-upstream')) 'RDP secret leaked into actor state'
}
Test 'legacy SSH actor state migrates without changing SID or abandoning grants' {
    $ssh=Ssh-Request;Invoke-Request $ssh | Out-Null;$sid=$script:Accounts.alice.Sid
    $path=Join-Path $script:LatchRdpStatePath 'ssh-alice.json';$actor=Read-LatchSshActor $path
    $actor.version=1;foreach($lease in $actor.leases) {$lease.PSObject.Properties.Remove('transport')};Write-LatchSshActor $actor
    Invoke-Request (Rdp-Request) | Out-Null
    $actor=Read-LatchSshActor $path
    Assert ($actor.version -eq 2 -and $actor.leases[0].transport -ceq 'ssh' -and $actor.sid -ceq $sid) 'legacy SSH state did not migrate safely'
}
Test 'SSH shares an owned actor account until the final effective grant closes' {
    $first=Ssh-Request; $second=Ssh-Request '22345678-1234-4234-8234-123456789abc'
    Invoke-Request $first | Out-Null; $sid=$script:Accounts.alice.Sid
    Invoke-Request $first | Out-Null; Invoke-Request $second | Out-Null
    Assert (@($script:Events | Where-Object {$_ -eq 'create'}).Count -eq 1) 'shared actor account recreated'
    $first.operation='release_ssh';Invoke-Request $first | Out-Null
    Assert ($script:Accounts.alice.Enabled) 'peer lease lost its account'
    Assert (@($script:Events | Where-Object {$_.StartsWith('ssh-stop:')}).Count -eq 0) 'peer processes killed'
    $second.operation='release_ssh';Invoke-Request $second | Out-Null
    Assert (-not $script:Accounts.ContainsKey('alice')) 'final account retained'
    Assert (($script:Events -join ',').EndsWith("disable,ssh-stop:$sid,delete")) 'unsafe final cleanup ordering'
    Reject { $second.operation='ensure_ssh';Invoke-Request $second }
}
Test 'SSH validates trusted actor, protected names and exact fields before mutation' {
    foreach($name in @('Administrator','administrator','guest','latch','latch_x','lat_foo','root','alice.dot',('a'*21))) {
        $request=Ssh-Request;$request.username=$name;Reject {Invoke-Request $request}
    }
    foreach($actor in @('',"bad`nactor",('x'*256))) { $request=Ssh-Request;$request.actor_id=$actor;Reject {Invoke-Request $request} }
    $request=Ssh-Request;$request.password='should-not-be-accepted';Reject {Invoke-Request $request}
    $request=Ssh-Request;$request.expires_at=$script:FakeNow+331;Reject {Invoke-Request $request}
    Assert ($script:Accounts.Count -eq 0) 'invalid request changed accounts'
}
Test 'SSH reserves actor names and rejects unmanaged accounts and grant collisions' {
    $request=Ssh-Request;Invoke-Request $request | Out-Null
    Reject {Invoke-Request (Ssh-Request '22345678-1234-4234-8234-123456789abc' 'actor-2')}
    Reject {Invoke-Request (Ssh-Request '22345678-1234-4234-8234-123456789abc' 'actor-1' 'bob')}
    Reject {Invoke-Request (Ssh-Request $request.grant_id 'actor-2' 'bob')}
    $request.operation='release_ssh';Invoke-Request $request | Out-Null
    Reject {Invoke-Request (Ssh-Request '22345678-1234-4234-8234-123456789abc' 'actor-2')}
    $script:Accounts.bob=@{Sid='S-1-5-21-1-2-3-777';Marker='unmanaged';Enabled=$false}
    Reject {Invoke-Request (Ssh-Request '32345678-1234-4234-8234-123456789abc' 'actor-3' 'bob')}
}
Test 'SSH creation intent survives a crash but never adopts an enabled or replaced account' {
    $request=Ssh-Request;$script:Crash='create';Reject {Invoke-Request $request};$script:Crash=''
    Assert (-not $script:Accounts.alice.Enabled) 'creation admitted login'
    Invoke-Request $request | Out-Null
    $script:Accounts.alice.Sid='S-1-5-21-1-2-3-777';Reject {Invoke-Request $request}
}
Test 'SSH final process failure remains disabled and retries cleanup safely' {
    $request=Ssh-Request;Invoke-Request $request | Out-Null;$request.operation='release_ssh'
    $script:Crash='processes';Reject {Invoke-Request $request}
    Assert (-not $script:Accounts.alice.Enabled) 'failed cleanup left login enabled'
    Assert ($script:Accounts.ContainsKey('alice')) 'deleted before process cleanup'
    $script:Crash='';Invoke-Request $request | Out-Null;Invoke-Request $request | Out-Null
    Assert (-not $script:Accounts.ContainsKey('alice')) 'retry failed'
}
Test 'SSH sweep expires peers independently and preserves RDP cleanup' {
    $first=Ssh-Request;$first.expires_at=$script:FakeNow+50;Invoke-Request $first | Out-Null
    $second=Ssh-Request '22345678-1234-4234-8234-123456789abc';Invoke-Request $second | Out-Null
    Invoke-Request $script:Request | Out-Null
    $script:FakeNow+=51
    try {
        Invoke-LatchRdpAccountHelper -SweepOnly | Out-Null
        Assert ($script:Accounts.alice.Enabled) 'live SSH peer deleted'
        $script:FakeNow+=250
        Invoke-LatchRdpAccountHelper -SweepOnly | Out-Null
        Assert ($script:Accounts.Count -eq 0) 'mixed lease sweep left expired accounts'
    } finally { $script:FakeNow=2000000000L }
}
Test 'SSH retained name can be safely recreated only for the original actor and a fresh grant' {
    $request=Ssh-Request;Invoke-Request $request | Out-Null;$old=$script:Accounts.alice.Sid
    $request.operation='release_ssh';Invoke-Request $request | Out-Null
    Invoke-Request (Ssh-Request '22345678-1234-4234-8234-123456789abc') | Out-Null
    Assert ($script:Accounts.alice.Sid -ne $old) 'fake OS did not create a fresh owned SID'
    $json=Get-Content (Join-Path $script:LatchRdpStatePath 'ssh-alice.json') -Raw
    Assert (-not $json.Contains('password')) 'SSH password leaked into ledger'
}
Test 'SSH refuses a new grant during incomplete final cleanup without preserving a blocking lease' {
    $request=Ssh-Request;Invoke-Request $request | Out-Null;$request.operation='release_ssh'
    $script:Crash='processes';Reject {Invoke-Request $request};$script:Crash=''
    Reject {Invoke-Request (Ssh-Request '22345678-1234-4234-8234-123456789abc')}
    Invoke-Request $request | Out-Null
    Assert (-not $script:Accounts.ContainsKey('alice')) 'failed issue left a live blocker for final cleanup'
}
Test 'SSH membership algorithm removes administrator and RDP admission before adding owned actor groups' {
    $script:Groups=@(
        @{Name='Administrators';SID=@{Value='S-1-5-32-544'}},
        @{Name='Users';SID=@{Value='S-1-5-32-545'}},
        @{Name='Remote Desktop Users';SID=@{Value='S-1-5-32-555'}},
        @{Name='latch_ssh_actors';SID=@{Value='S-1-5-21-100-200-300-999'}},
        @{Name='OpenSSH Users';SID=@{Value='S-1-5-21-100-200-300-998'}})
    $script:GroupMembers=@{'S-1-5-32-544'=$true;'S-1-5-32-555'=$true}
    function Get-LatchSshAdmissionGroup {return $script:Groups[3]}
    function Get-LocalUser {return @{SID=@{Value='S-1-5-21-100-200-300-1001'}}}
    function Set-LocalUser {param($Name,$AccountExpires,$UserMayChangePassword);Assert (-not $UserMayChangePassword) 'actor can set password';$script:ExpirySet=$AccountExpires}
    function Get-LocalGroup {param($Name,$SID);if($Name){return $script:Groups | Where-Object {$_.Name -eq $Name}};if($SID){return $script:Groups | Where-Object {$_.SID.Value -eq $SID}};return $script:Groups}
    function Get-LocalGroupMember {param($Group);if ($script:GroupMembers[$Group.SID.Value]) {return @{SID=@{Value='S-1-5-21-100-200-300-1001'}}}}
    function Remove-LocalGroupMember {param($Group,$Member);$script:GroupMembers.Remove($Group.SID.Value)}
    function Add-LocalGroupMember {param($Group,$Member);$script:GroupMembers[$Group.SID.Value]=$true}
    & $script:RealSshConfigure alice ($script:FakeNow+300)
    Assert (-not $script:GroupMembers.ContainsKey('S-1-5-32-544') -and -not $script:GroupMembers.ContainsKey('S-1-5-32-555')) 'privileged or RDP group retained'
    foreach($sid in @('S-1-5-32-545','S-1-5-21-100-200-300-999','S-1-5-21-100-200-300-998')) {Assert $script:GroupMembers[$sid] 'required standard SSH group missing'}
    Assert ($script:ExpirySet -eq [DateTimeOffset]::FromUnixTimeSeconds($script:FakeNow+300).UtcDateTime) 'OS account expiry missing'
    & $script:RealSshConfigure alice ($script:FakeNow+300) $true $true
    Assert ($script:GroupMembers['S-1-5-32-555'] -and $script:GroupMembers['S-1-5-21-100-200-300-999']) 'combined entitlements missing'
    & $script:RealSshConfigure alice ($script:FakeNow+300) $false $true
    Assert ($script:GroupMembers['S-1-5-32-555'] -and -not $script:GroupMembers.ContainsKey('S-1-5-21-100-200-300-999') -and -not $script:GroupMembers.ContainsKey('S-1-5-21-100-200-300-998')) 'RDP-only account retained SSH admission'
}
Test 'SSH process enumeration and termination exclude the same actor RDP session' {
    function Get-CimInstance {param($ClassName,$Filter);if ($Filter -like 'ProcessId=*') {return @{ProcessId=20;SessionId=2}};return @(@{ProcessId=10;SessionId=0},@{ProcessId=20;SessionId=2})}
    function Invoke-CimMethod {param($InputObject,$MethodName);if($MethodName -eq 'Terminate'){throw 'terminated RDP process'};if ($InputObject.SessionId -ne 0) {return @{ReturnValue=8}};return @{ReturnValue=0;Sid='S-1-5-21-100-200-300-1001'}}
    $selected=@(& $script:RealSshProcesses)
    Assert ($selected.Count -eq 1 -and $selected[0].Id -eq 10) 'RDP process selected for SSH cleanup'
    Reject {& $script:RealSshStopOne 20 'S-1-5-21-100-200-300-1001'}
}
Test 'SSH enumeration tolerates an exited process but rejects unresolved existing ownership' {
    $script:ProcessStillExists=$false
    function Get-CimInstance {param($ClassName,$Filter);if ($Filter -like 'ProcessId=*') {if($script:ProcessStillExists){return @{ProcessId=10;SessionId=0}};return};return @{ProcessId=10;SessionId=0}}
    function Invoke-CimMethod {throw 'Not found'}
    Assert (@(& $script:RealSshProcesses).Count -eq 0) 'exited process blocked cleanup'
    $script:ProcessStillExists=$true
    Reject {& $script:RealSshProcesses}
    function Invoke-CimMethod {return @{ReturnValue=8}}
    Reject {& $script:RealSshProcesses}
    $script:ProcessStillExists=$false
    Assert (@(& $script:RealSshProcesses).Count -eq 0) 'exited process status blocked cleanup'
}
Test 'SSH process cleanup selects exact SID and refuses a reused PID owner' {
    $script:Processes=@(@{Id=10;Sid='S-1-5-21-100-200-300-1001'},@{Id=20;Sid='S-1-5-21-100-200-300-1002'})
    $script:StoppedProcesses=@()
    function Get-LatchSshProcesses {return $script:Processes}
    function Stop-LatchSshProcess {param($Id,$Sid);$script:StoppedProcesses+=$Id;$script:Processes=@($script:Processes | Where-Object {$_.Id -ne $Id})}
    & $script:RealSshStop 'S-1-5-21-100-200-300-1001'
    Assert ($script:StoppedProcesses.Count -eq 1 -and $script:StoppedProcesses[0] -eq 10 -and $script:Processes[0].Id -eq 20) 'unrelated process killed'
    function Get-CimInstance {return @{ProcessId=10}}
    function Invoke-CimMethod {param($InputObject,$MethodName);if($MethodName -eq 'Terminate'){throw 'terminated reused PID'};return @{ReturnValue=0;Sid='S-1-5-21-100-200-300-1002'}}
    Reject {& $script:RealSshStopOne 10 'S-1-5-21-100-200-300-1001'}
}
Test 'SSH retained lease capacity rejects admission while retries release and sweep still work' {
    $first=Ssh-Request;Invoke-Request $first | Out-Null
    $second=Ssh-Request '22345678-1234-4234-8234-123456789abc';Invoke-Request $second | Out-Null
    $path=Join-Path $script:LatchRdpStatePath 'ssh-alice.json'
    $actor=Read-LatchSshActor $path
    $history=@(for($i=0;$i -lt 4094;$i++) {
        [pscustomobject]@{grant_id=[guid]::NewGuid().ToString('D');expires_at=$script:FakeNow-1;state='released';transport='ssh'}
    })
    $actor.leases=@($actor.leases)+$history;Write-LatchSshActor $actor
    $before=Get-Content -LiteralPath $path -Raw;$eventsBefore=$script:Events.Count
    Reject {Invoke-Request (Ssh-Request '32345678-1234-4234-8234-123456789abc')}
    Assert ((Get-Content -LiteralPath $path -Raw) -ceq $before) 'denied admission changed ledger'
    Assert ($script:Events.Count -eq $eventsBefore) 'denied admission changed account'
    Invoke-Request $first | Out-Null
    $first.operation='release_ssh';Invoke-Request $first | Out-Null
    Assert ($script:Accounts.alice.Enabled) 'capacity prevented release of a shared grant'
    $script:FakeNow+=301
    try {Invoke-LatchRdpAccountHelper -SweepOnly | Out-Null} finally {$script:FakeNow=2000000000L}
    Assert (-not $script:Accounts.ContainsKey('alice')) 'capacity blocked final expiry cleanup'
    $closed=Read-LatchSshActor $path
    Assert (@($closed.leases).Count -eq 4096 -and $closed.state -eq 'released') 'retained history was discarded'
    Assert ((Get-Item -LiteralPath $path).Length -lt 786432) 'cleanup exhausted serialized headroom'
    $readable=Get-Content -LiteralPath $path -Raw
    $closed.marker='x'*1048576
    Reject {Write-LatchSshActor $closed}
    Assert ((Get-Content -LiteralPath $path -Raw) -ceq $readable) 'oversized writer replaced readable cleanup state'
}
Write-Output "$passed tests passed"
