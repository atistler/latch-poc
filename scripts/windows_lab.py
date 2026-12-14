"""Explicit operator setup of a selected lab Windows target."""
import re
import hashlib
import ssl
import subprocess


def enable_rdp(target_id, options):
    import json
    import server_integration
    if not isinstance(target_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}', target_id):
        raise ValueError('Invalid Windows target ID')
    compose = lambda args: server_integration.compose(args, options)
    # Preserve the running services while excluding new admissions during setup.
    known_services = ('server-api','device-api','latch-api')
    status = subprocess.run(compose(['ps','--status','running','--services',*known_services]),
                            check=True,capture_output=True,text=True)
    running = [name for name in status.stdout.splitlines() if name in known_services]
    if 'server-api' not in running:
        raise RuntimeError('Start the lab server API before enabling RDP')
    try:
        subprocess.run(compose(['stop', *running]),check=True,capture_output=True,text=True)
        response = subprocess.run(compose(['run', '--rm', '--no-deps', '-T', '--volume', 'latch-poc_ise-grants:/device-data:ro', '--entrypoint', 'python',
                                           'server-api', '-m', 'latch_api.windows_lab']),
                                  input=json.dumps({'target': target_id}), check=False, capture_output=True, text=True, timeout=180)
        if response.returncode:
            raise RuntimeError('Lab RDP setup failed. Verify bootstrap -EnableLabRdpSetup, supported Windows edition, scoped firewall and management SSH. Revoke outstanding gateway grants and close all gateway sessions and retry. Partial target configuration may remain.')
        pem = response.stdout
        if len(pem) > 32768 or pem.count('-----BEGIN CERTIFICATE-----') != 1:
            raise ValueError('Invalid public RDP certificate')
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=pem)
        der = ssl.PEM_cert_to_DER_cert(pem)
        # Public certificate only, validated locally. A fingerprint filename cannot
        # inject shell syntax; /config persists across container recreation.
        filename = hashlib.sha256(der).hexdigest() + '.crt'
        install = ('import os,pathlib,sys; p=pathlib.Path("/config/windows-rdp-ca"); '
                   'p.mkdir(mode=0o755,exist_ok=True); '
                   'f=p/"' + filename + '"; f.write_text(sys.stdin.read()); os.chmod(f,0o644)')
        subprocess.run(compose(['exec', '-T', '--user', '0:0', 'warpgate', 'python3', '-c', install]), input=pem, check=True, capture_output=True, text=True)
        subprocess.run(compose(['exec', '-T', '--user', '0:0', 'warpgate', 'sh', '-ec',
                               'mkdir -p /usr/local/share/ca-certificates/latch-windows; cp /config/windows-rdp-ca/*.crt /usr/local/share/ca-certificates/latch-windows/; update-ca-certificates >/dev/null']),
                       check=True, capture_output=True, text=True)
        subprocess.run(compose(['restart', 'warpgate']),check=True,capture_output=True,text=True)
        subprocess.run(compose(['up','-d','--no-deps','--wait','warpgate']),check=True,capture_output=True,text=True)
    finally:
        subprocess.run(compose(['up', '-d', '--no-deps', '--wait', *running]), check=True, capture_output=True, text=True)
    print('RDP enabled and verified; public certificate trusted by the lab gateway. Request an RDP grant to connect. No RDP DNAT rule was created.')
