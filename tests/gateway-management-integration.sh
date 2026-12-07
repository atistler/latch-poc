#!/bin/bash
set -euo pipefail
# Reuse the real target, helper and CA fixture, including its independent
# certificate/account checks. Sourcing keeps Bao alive until this shell exits.
source tests/certificates-integration.sh
mkdir -p /tmp/gateway-state/warpgate /tmp/gateway-data
python3 - <<'PY'
from pathlib import Path
import secrets
path = Path('/tmp/gateway-state/warpgate/admin-password')
path.write_text(secrets.token_urlsafe(32))
path.chmod(0o600)
PY
WARPGATE_ADMIN_PASSWORD=$(cat /tmp/gateway-state/warpgate/admin-password)
export WARPGATE_ADMIN_PASSWORD
warpgate --config /tmp/gateway.yaml unattended-setup \
    --data-path /tmp/gateway-data --http-port 8888 --ssh-port 2222 \
    --record-sessions --host-key-verification auto-reject \
    --external-host localhost --listen-address 0.0.0.0 --if-config-exists skip >/tmp/gateway-setup.log 2>&1
unset WARPGATE_ADMIN_PASSWORD
cp /tmp/gateway-data/tls.certificate.pem /tmp/gateway-state/warpgate/tls.certificate.pem
python3 /usr/local/bin/configure-warpgate /tmp/gateway.yaml
nginx -t -c /etc/nginx/latch-gateway.conf
warpgate --config /tmp/gateway.yaml run >/tmp/gateway.log 2>&1 &
gateway_pid=$!
nginx -c /etc/nginx/latch-gateway.conf -g 'daemon off;' >/tmp/gateway-filter.log 2>&1 &
filter_pid=$!
cleanup() {
    kill "$filter_pid" "$gateway_pid" "$bao_pid" 2>/dev/null || true
    wait "$filter_pid" "$gateway_pid" "$bao_pid" 2>/dev/null || true
}
trap cleanup EXIT
LATCH_GATEWAY_MANAGEMENT_INTEGRATION=1 python3 tests/test_gateway_management.py
python3 -m unittest discover -s tests -p test_gateway_http_filter.py -v
python3 -m unittest discover -s tests -p test_gateway_rdp_config.py -v
