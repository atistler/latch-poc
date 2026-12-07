"""Secret-free Windows vendor data selected by an operator's Nova image map."""
import base64
import gzip
import ipaddress
import struct
import json
from pathlib import Path
import re
from uuid import UUID

WINDOWS_VENDOR_HEADER = '#ps1_sysnative\n# latch-windows-vendor-data-v1\n'
_FIELDS = {'account_name', 'ssh_ca_public_key', 'gateway_sources', 'management_sources',
           'rdp_dns_name', 'rdp_certificate_thumbprint', 'ca_certificate_path'}
_REQUIRED = _FIELDS - {'ca_certificate_path', 'account_name'}


def validate_profile(profile):
    if not isinstance(profile, dict) or set(profile) - _FIELDS or _REQUIRED - set(profile):
        raise ValueError('Windows profile has unknown or missing fields; passwords are forbidden')
    profile = json.loads(json.dumps(profile))
    # Optional migration hint only. New SSH account names come from trusted
    # actors and durable leases; bootstrap never creates this standing account.
    if 'account_name' in profile:
        name = profile['account_name']
        if (not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,19}', name)
                or name in ('latch', 'administrator', 'guest', 'defaultaccount', 'wdagutilityaccount', 'krbtgt')):
            raise ValueError('Windows legacy account_name must identify a dedicated lowercase migration account')
    ca = profile['ssh_ca_public_key']
    try:
        parts = ca.split()
        if len(parts) < 2 or parts[0] not in ('ssh-ed25519', 'ssh-rsa', 'ecdsa-sha2-nistp256') or '\n' in ca or '\r' in ca:
            raise ValueError()
        wire = base64.b64decode(parts[1], validate=True)
        length = struct.unpack('>I', wire[:4])[0]
        if wire[4:4 + length].decode('ascii') != parts[0] or len(wire) < length + 12:
            raise ValueError()
    except (ValueError, TypeError, AttributeError, struct.error, UnicodeError):
        raise ValueError('Windows profile requires an OpenSSH CA public key') from None
    for key in ('gateway_sources', 'management_sources'):
        sources = profile.get(key, [])
        if not isinstance(sources, list) or not sources:
            raise ValueError('Windows profile requires explicit firewall source lists')
        for source in sources:
            try:
                network = ipaddress.ip_network(source, strict=False)
                address = ipaddress.ip_address(source.split('/')[0])
                if network.prefixlen == 0 or address.is_unspecified:
                    raise ValueError()
            except (ValueError, TypeError, AttributeError):
                raise ValueError('Windows profile firewall sources must be restricted IP addresses or CIDRs') from None
    # Historical key; the identity must equal Warpgate's endpoint host (DNS or IP).
    if not isinstance(profile['rdp_dns_name'], str) or not re.fullmatch(
            r'(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?', profile['rdp_dns_name']):
        raise ValueError('Windows profile requires an RDP certificate endpoint DNS name or IP address')
    if not isinstance(profile['rdp_certificate_thumbprint'], str) or not re.fullmatch(
            r'[A-Fa-f0-9]{40}', profile['rdp_certificate_thumbprint']):
        raise ValueError('Windows profile requires an installed RDP certificate thumbprint')
    if 'ca_certificate_path' in profile and (not isinstance(profile['ca_certificate_path'], str)
            or not re.fullmatch(r'C:\\ProgramData\\Latch\\[A-Za-z0-9._\\-]+\.(?:cer|crt)',
                                profile['ca_certificate_path'], re.I)
            or '..' in profile['ca_certificate_path']):
        raise ValueError('Windows profile CA reference must be a guest-local public certificate')
    return profile


def validate_windows_profiles(profiles):
    if not isinstance(profiles, dict):
        raise ValueError('Windows profiles must map Nova image UUIDs to platform profiles')
    result = {}
    for image_id, profile in profiles.items():
        try:
            canonical = str(UUID(image_id))
        except (ValueError, TypeError, AttributeError):
            raise ValueError('Windows profile keys must be Nova image UUIDs') from None
        if canonical in result:
            raise ValueError('Duplicate Windows image profile')
        result[canonical] = validate_profile(profile)
    return result


def render_windows(profile, revision, *, rdp_certificate=None):
    """Render stock Cloudbase user-data. API rendering never embeds private keys.

    The optional certificate delivery bundle is used only by the operator CLI;
    that output and its config drive contain TLS private material and are secrets.
    Local OS account passwords are generated on Windows and never delivered.
    """
    profile = validate_profile(profile)
    if not re.fullmatch(r'[A-Za-z0-9._-]{1,64}', revision):
        raise ValueError('Invalid platform profile revision')
    source = Path(__file__).resolve().parents[1] / 'scripts/windows'
    def packed(name):
        return base64.b64encode(gzip.compress((source / name).read_bytes(), mtime=0)).decode('ascii')
    bootstrap = packed('bootstrap.ps1')
    helper = packed('accounts.ps1')
    encoded_profile = base64.b64encode(json.dumps(profile).encode()).decode('ascii')
    certificate = base64.b64encode(json.dumps(rdp_certificate).encode()).decode('ascii') if rdp_certificate else ''
    return WINDOWS_VENDOR_HEADER + r'''$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
function Expand-LatchScript {
    param([string]$Value)
    $memory = New-Object IO.MemoryStream(,[Convert]::FromBase64String($Value))
    $gzip = New-Object IO.Compression.GZipStream($memory,[IO.Compression.CompressionMode]::Decompress)
    $reader = New-Object IO.StreamReader($gzip,[Text.Encoding]::UTF8)
    try { return $reader.ReadToEnd() } finally { $reader.Dispose(); $gzip.Dispose(); $memory.Dispose() }
}
try {
    . ([scriptblock]::Create((Expand-LatchScript '__BOOTSTRAP__')))
    # LATCH VENDOR WRAPPER: local account passwords are never delivered.
    $profile = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__PROFILE__')) | ConvertFrom-Json
    Assert-LatchWindowsServer -OperatingSystem (Get-CimInstance Win32_OperatingSystem) -ComputerSystem (Get-CimInstance Win32_ComputerSystem)
    $AccountName = [string]$profile.account_name
    $SshCaPublicKey = [string]$profile.ssh_ca_public_key
    $HelperScript = Expand-LatchScript '__HELPER__'
    $GatewaySources = @($profile.gateway_sources)
    $ManagementSources = @($profile.management_sources)
    $RdpDnsName = [string]$profile.rdp_dns_name
    $RdpCertificateThumbprint = [string]$profile.rdp_certificate_thumbprint
    $CaCertificatePath = [string]$profile.ca_certificate_path
    $ValidateOnly = $false
    if ('__CERTIFICATE__') {
        $delivery = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__CERTIFICATE__')) | ConvertFrom-Json
        Install-LatchRdpCertificate -Delivery $delivery -Thumbprint $RdpCertificateThumbprint
        $delivery=$null
    }
    Invoke-LatchWindowsBootstrap | Out-Null
    $markerPath = Join-Path $env:ProgramData 'Latch\bootstrap.json'
    if (Test-Path -LiteralPath $markerPath) { Assert-LatchProtectedPath $markerPath; Remove-Item -LiteralPath $markerPath -Force }
    @{ schema_version = 1; profile_revision = '__REVISION__' } | ConvertTo-Json | Set-Content -LiteralPath $markerPath -Encoding UTF8
    exit 0
} catch {
    [Console]::Error.WriteLine('Windows user-data bootstrap failed; inspect prerequisites and target console.')
    exit 1
}
'''.replace('__BOOTSTRAP__', bootstrap).replace('__HELPER__', helper).replace('__PROFILE__', encoded_profile).replace('__REVISION__', revision).replace('__CERTIFICATE__', certificate)
