#!/bin/bash
set -euo pipefail
umask 077
update-ca-certificates >/dev/null
if [[ -f /config/warpgate.yaml && ! -f /data/tls.certificate.pem ]]; then
    mv /config/warpgate.yaml "/config/warpgate.yaml.previous.$(date +%s)"
fi
if [[ ! -f /config/warpgate.yaml ]]; then
    export WARPGATE_ADMIN_PASSWORD
    WARPGATE_ADMIN_PASSWORD=$(cat /config/admin-password)
    warpgate --config /config/warpgate.yaml unattended-setup \
        --data-path /data --http-port 8888 --ssh-port 2222 \
        --record-sessions --host-key-verification auto-reject \
        --external-host localhost --listen-address 0.0.0.0 \
        --if-config-exists skip
    unset WARPGATE_ADMIN_PASSWORD
fi
python3 - <<'PY'
from pathlib import Path
import yaml
p = Path('/config/warpgate.yaml')
config = yaml.safe_load(p.read_text())
config['kubernetes'] = dict(enable=True, listen='0.0.0.0:8443',
    certificate=config['http']['certificate'], key=config['http']['key'])
p.write_text(yaml.safe_dump(config))
PY
cp /data/tls.certificate.pem /config/tls.certificate.pem
python3 /usr/local/bin/configure-warpgate /config/warpgate.yaml
nginx -t -c /etc/nginx/latch-gateway.conf
warpgate --config /config/warpgate.yaml run &
gateway_pid=$!
nginx -c /etc/nginx/latch-gateway.conf -g 'daemon off;' &
filter_pid=$!
cleanup() { kill -TERM "$gateway_pid" "$filter_pid" 2>/dev/null || true; wait || true; }
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
wait -n "$gateway_pid" "$filter_pid"
