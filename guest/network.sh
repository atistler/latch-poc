#!/bin/bash
set -euo pipefail
if [[ -f /home/stack/latch/config/backend.env ]]; then
    source /home/stack/latch/config/backend.env
fi
if [[ "${LAB_BACKEND:-legacy}" == lima ]]; then
    # Docker owns the IPAM/gateway on latch-provider; veth supplies an L2
    # uplink into OVS without granting the gateway a tenant route.
    ip link show latch-provider >/dev/null
    if ! ip link show latch-ovs >/dev/null 2>&1; then
        ip link add latch-ovs type veth peer name latch-docker
    fi
    ip link set latch-docker master latch-provider
    ip link set latch-docker up
    ip link set latch-ovs up
    ovs-vsctl --may-exist add-br br-ex
    ip link set br-ex up
    # /32 avoids competing with Docker's connected provider /24 route.
    ip addr replace 100.64.10.1/32 dev br-ex
    ovs-vsctl --may-exist add-port br-ex latch-ovs
    # Docker's bridge isolation can drop forwarded frames between an
    # unmanaged veth and a published container. Permit only this lab bridge.
    iptables -C DOCKER-USER -i latch-provider -o latch-provider -j ACCEPT 2>/dev/null ||
        iptables -I DOCKER-USER 1 -i latch-provider -o latch-provider -j ACCEPT
    # Route the gateway's ingress address to the floating IP. Keep the source
    # intact: Neutron authorizes 10.1.1.2/32, never the host's provider address.
    ingress_if=$(ip -j route get 10.1.1.2 | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["dev"])')
    sysctl -q -w net.ipv4.ip_forward=1
    iptables -N LATCH-SERVER 2>/dev/null || true
    iptables -F LATCH-SERVER
    iptables -A LATCH-SERVER -i "$ingress_if" -s 10.1.1.2/32 -d 100.64.10.120/32 \
        -p tcp --dport 22001 -m conntrack --ctstate NEW,ESTABLISHED -j ACCEPT
    iptables -A LATCH-SERVER -i br-ex -s 100.64.10.120/32 -d 10.1.1.2/32 \
        -p tcp --sport 22001 -m conntrack --ctstate ESTABLISHED -j ACCEPT
    iptables -A LATCH-SERVER -i br-ex -s 100.64.10.120/32 -d 10.1.1.2/32 \
        -p tcp --sport 22001 -j DROP
    # Other ingress clients cannot use the host as a provider/tenant router.
    iptables -A LATCH-SERVER -i "$ingress_if" -o latch-provider -j DROP
    iptables -A LATCH-SERVER -i "$ingress_if" -d 192.168.20.0/24 -j DROP
    iptables -A LATCH-SERVER -j RETURN
    iptables -C DOCKER-USER -j LATCH-SERVER 2>/dev/null ||
        iptables -I DOCKER-USER 1 -j LATCH-SERVER
    # Docker's raw-table direct-access protection otherwise drops replies
    # arriving from br-ex before conntrack/FORWARD. Exempt only this tuple;
    # LATCH-SERVER still accepts it only as an established connection.
    iptables -t raw -C PREROUTING -i br-ex -s 100.64.10.120/32 -d 10.1.1.2/32 \
        -p tcp --sport 22001 -j ACCEPT 2>/dev/null ||
        iptables -t raw -I PREROUTING 1 -i br-ex -s 100.64.10.120/32 -d 10.1.1.2/32 \
            -p tcp --sport 22001 -j ACCEPT
    # This exemption must precede Docker's bridge MASQUERADE rules.
    iptables -t nat -C POSTROUTING -s 10.1.1.2/32 -d 100.64.10.120/32 \
        -p tcp --dport 22001 -j ACCEPT 2>/dev/null ||
        iptables -t nat -I POSTROUTING 1 -s 10.1.1.2/32 -d 100.64.10.120/32 \
            -p tcp --dport 22001 -j ACCEPT
    exit 0
fi
# Stable MAC identifies QEMU's provider NIC regardless of kernel naming.
provider_if=
for nic in /sys/class/net/*; do
    if [[ "$(cat "$nic/address")" == 52:54:00:12:34:57 ]]; then
        provider_if=${nic##*/}
    fi
done
[[ -n "$provider_if" ]] || { echo 'Missing QEMU provider NIC; rerun latch-lab up' >&2; exit 1; }
ovs-vsctl --may-exist add-br br-ex
ip link set br-ex up
ip addr replace 100.64.10.1/24 dev br-ex
ip link set "$provider_if" up
ovs-vsctl --may-exist add-port br-ex "$provider_if"
