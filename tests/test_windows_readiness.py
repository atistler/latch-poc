"""Run the request-time RDP readiness helper with Windows boundaries stubbed."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which('pwsh'), 'PowerShell is required')
class WindowsRdpReadiness(unittest.TestCase):
    def test_readiness_is_read_only_and_has_safe_structured_failures(self):
        helper = Path(__file__).resolve().parents[1] / 'scripts/windows/accounts.ps1'
        script = r'''
$ErrorActionPreference='Stop'
. '__HELPER__'
function Get-ItemProperty {
    param($LiteralPath,$Name)
    if ($Name -eq 'PortNumber') { return [pscustomobject]@{PortNumber=$(if($script:scenario -eq 'wrong-port'){3390}else{3389})} }
    if ($script:scenario -eq 'missing-setting') {return [pscustomobject]@{}}
    [pscustomobject]@{fDenyTSConnections=$(if($script:scenario -eq 'disabled'){1}else{0})}
}
function Get-Service { [pscustomobject]@{Status=$(if($script:scenario -eq 'stopped'){'Stopped'}else{'Running'})} }
function Get-CimInstance {
    $listener=[pscustomobject]@{UserAuthenticationRequired=1;SecurityLayer=2;MinEncryptionLevel=3;SSLCertificateSHA1Hash=('A'*40)}
    switch($script:scenario) {
        'no-listener' {return}
        'no-nla' {$listener.UserAuthenticationRequired=0}
        'no-tls' {$listener.SecurityLayer=1}
        'weak-encryption' {$listener.MinEncryptionLevel=1}
        'missing-binding' {$listener.SSLCertificateSHA1Hash=$null}
    }
    $listener
}
function Get-Item {
    $certificate=[pscustomobject]@{
        HasPrivateKey=($script:scenario -ne 'no-key');NotBefore=(Get-Date).AddDays(-1)
        NotAfter=$(if($script:scenario -eq 'expired'){(Get-Date).AddDays(-1)}else{(Get-Date).AddDays(1)})
        EnhancedKeyUsageList=@([pscustomobject]@{ObjectId=$(if($script:scenario -eq 'wrong-eku'){'bad'}else{'1.3.6.1.5.5.7.3.1'})})
        Extensions=@([pscustomobject]@{Oid=[pscustomobject]@{Value='2.5.29.17'};RawData=[byte[]](0x30,6,0x87,4,100,64,10,121)})
    }
    $certificate | Add-Member ScriptMethod Verify {return ($script:scenario -ne 'untrusted')}
    $certificate
}
function Get-NetTCPConnection { if($script:scenario -ne 'no-socket'){[pscustomobject]@{State='Listen'}} }
function Initialize-LatchRdpState {throw 'Readiness must not mutate account state'}
function Set-ItemProperty {throw 'Readiness must not change RDP settings'}
function Set-CimInstance {throw 'Readiness must not change RDP settings'}
function Set-Service {throw 'Readiness must not change RDP settings'}
$results=foreach($scenario in @('valid','disabled','missing-setting','stopped','no-listener','no-nla','no-tls','weak-encryption','missing-binding','no-key','expired','wrong-eku','untrusted','no-socket','wrong-san','wrong-port')) {
    $script:scenario=$scenario
    $name=if($scenario -eq 'wrong-san'){'100.64.10.122'}else{'100.64.10.121'}
    $reader=[IO.StringReader]::new((@{operation='check_rdp';name=$name;port=3389}|ConvertTo-Json -Compress))
    @{scenario=$scenario;result=(Invoke-LatchRdpAccountHelper -InputReader $reader)}
}
ConvertTo-Json -Depth 5 -InputObject @($results)
'''.replace('__HELPER__', str(helper).replace("'", "''"))
        result = subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command', script],
                                text=True, capture_output=True, check=True)
        rows = json.loads(result.stdout)
        self.assertEqual(len(rows), 16)
        for row in rows:
            with self.subTest(scenario=row['scenario']):
                expected = ({'ok': True} if row['scenario'] == 'valid' else
                            {'ok': False, 'error': 'rdp_disabled' if row['scenario'] == 'disabled'
                             else 'rdp_misconfigured'})
                self.assertEqual(row['result'], expected)
