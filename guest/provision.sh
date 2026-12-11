#!/bin/bash
source /home/stack/latch/guest/common.sh
[[ -f "$DATA/install-complete" ]] || { echo 'Run latch-lab install first'; exit 1; }
os_auth
bash "$BASE/guest/time-configure.sh"
bash "$BASE/guest/vendor-data-configure.sh"
openstack extension list --network -f value -c Alias | grep -qx floating-ip-port-forwarding
# OpenStack names are independent of the Linux/Docker bridge latch-provider.
management_network=latch-target-management
management_subnet=latch-target-management-subnet
management_network_id=$(openstack network list --name "$management_network" -f value -c ID)
legacy_network_id=$(openstack network list --name latch-provider -f value -c ID)
if [[ "$management_network_id" == *$'\n'* || "$legacy_network_id" == *$'\n'* ]]; then
    echo 'Multiple matching target-management/provider networks exist; resolve the duplicate explicitly.' >&2
    exit 1
fi
if [[ -n "$management_network_id" && -n "$legacy_network_id" ]]; then
    echo 'Both target-management and legacy provider networks exist; resolve the duplicate explicitly.' >&2
    exit 1
fi
if [[ -z "$management_network_id" ]]; then
    if [[ -n "$legacy_network_id" ]]; then
        openstack network set --name "$management_network" "$legacy_network_id"
        management_network_id=$legacy_network_id
    else
        management_network_id=$(openstack network create "$management_network" --external \
            --provider-network-type flat --provider-physical-network public -f value -c id)
    fi
fi
management_subnet_id=$(openstack subnet list --network "$management_network_id" \
    --name "$management_subnet" -f value -c ID)
legacy_subnet_id=$(openstack subnet list --network "$management_network_id" \
    --name latch-provider-subnet -f value -c ID)
if [[ "$management_subnet_id" == *$'\n'* || "$legacy_subnet_id" == *$'\n'* ]]; then
    echo 'Multiple matching target-management/provider subnets exist; resolve the duplicate explicitly.' >&2
    exit 1
fi
if [[ -n "$management_subnet_id" && -n "$legacy_subnet_id" ]]; then
    echo 'Both target-management and legacy provider subnets exist; resolve the duplicate explicitly.' >&2
    exit 1
fi
if [[ -z "$management_subnet_id" ]]; then
    if [[ -n "$legacy_subnet_id" ]]; then
        openstack subnet set --name "$management_subnet" "$legacy_subnet_id"
    else
        openstack subnet create "$management_subnet" --network "$management_network_id" \
            --subnet-range 100.64.10.0/24 --gateway 100.64.10.1 --no-dhcp \
            --allocation-pool start=100.64.10.100,end=100.64.10.249
    fi
fi
# Migrate names using immutable IDs; do not replace attached resources.
migrate_resource_name() {
    local kind=$1 old_name=$2 new_name=$3 old_id new_id
    shift 3
    if [[ "$kind" == server ]]; then
        # Nova's name filter is a regular expression, unlike Neutron's filter.
        old_id=$(openstack "$kind" list --name "^${old_name}$" "$@" -f value -c ID) || return
        new_id=$(openstack "$kind" list --name "^${new_name}$" "$@" -f value -c ID) || return
    else
        old_id=$(openstack "$kind" list --name "$old_name" "$@" -f value -c ID) || return
        new_id=$(openstack "$kind" list --name "$new_name" "$@" -f value -c ID) || return
    fi
    if [[ "$old_id" == *$'\n'* || "$new_id" == *$'\n'* || ( -n "$old_id" && -n "$new_id" ) ]]; then
        echo "Conflicting $kind resources for $old_name/$new_name; resolve the duplicate explicitly." >&2
        return 1
    fi
    if [[ -n "$old_id" ]]; then
        openstack "$kind" set --name "$new_name" "$old_id" >&2 || return
        new_id=$old_id
    fi
    printf '%s' "$new_id"
}
tenant_network_id=$(migrate_resource_name network latch-tenant latch-customer-tenant)
if [[ -z "$tenant_network_id" ]]; then
    tenant_network_id=$(openstack network create latch-customer-tenant -f value -c id)
fi
tenant_subnet_id=$(migrate_resource_name subnet latch-tenant-subnet latch-customer-tenant-subnet \
    --network "$tenant_network_id")
if [[ -z "$tenant_subnet_id" ]]; then
    openstack subnet create latch-customer-tenant-subnet --network "$tenant_network_id" \
        --subnet-range 192.168.20.0/24 --gateway 192.168.20.1
fi
migrate_resource_name port latch-vm-port latch-linux-target-port >/dev/null
migrate_resource_name server latch-vm latch-linux-target >/dev/null
# End resource name migration.
if ! openstack router show latch-router >/dev/null 2>&1; then
    openstack router create latch-router --centralized --no-ha
    openstack router set latch-router --external-gateway "$management_network_id"
    openstack router add subnet latch-router latch-customer-tenant-subnet
fi
if ! openstack security group show latch-ssh >/dev/null 2>&1; then
    openstack security group create latch-ssh
    openstack security group rule create latch-ssh --ingress --ethertype IPv4 \
        --protocol tcp --dst-port 22 --remote-ip "$GATEWAY_SOURCE_IP/32"
fi
if ! openstack flavor show latch-ubuntu >/dev/null 2>&1; then
    openstack flavor create latch-ubuntu --ram 1024 --disk 8 --vcpus 1
fi
if ! openstack port show latch-linux-target-port >/dev/null 2>&1; then
    openstack port create latch-linux-target-port --network latch-customer-tenant \
        --fixed-ip subnet=latch-customer-tenant-subnet,ip-address="$TENANT" --security-group latch-ssh
fi
if ! openstack server show latch-linux-target >/dev/null 2>&1; then
    if ! openstack image show latch-ubuntu-noble >/dev/null 2>&1; then
        image_dir="$DATA/ubuntu-image"
        mkdir -p "$image_dir"
        url=https://cloud-images.ubuntu.com/noble/current
        arch=amd64
        image_properties=()
        if [[ "$(uname -m)" == aarch64 ]]; then
            arch=arm64
            image_properties=(--property architecture=aarch64 --property hw_machine_type=virt --property hw_firmware_type=uefi)
        fi
        filename="noble-server-cloudimg-$arch.img"
        curl -fL --retry 3 "$url/SHA256SUMS" -o "$image_dir/SHA256SUMS"
        curl -fL --retry 3 "$url/$filename" -o "$image_dir/$filename"
        (cd "$image_dir" || exit; awk -v file="$filename" '$2 == file || $2 == "*" file {print}' SHA256SUMS > selected.sha256
            [[ -s selected.sha256 ]]; sha256sum -c selected.sha256)
        openstack image create latch-ubuntu-noble --disk-format qcow2 --container-format bare \
            "${image_properties[@]}" --file "$image_dir/$filename"
    fi
    openstack server create latch-linux-target --image latch-ubuntu-noble --flavor latch-ubuntu \
        --port latch-linux-target-port --config-drive true \
        --property latch_auth=openbao-v1 --property latch_bootstrap=dynamic-vendor-data-v1
else
    if ! openstack server show latch-linux-target -f json | jq -e '.properties.latch_auth == "openbao-v1"' >/dev/null; then
        echo 'Existing latch-linux-target predates certificate authentication. Rename or delete that disposable VM before provisioning.' >&2
        exit 1
    fi
    if ! openstack server show latch-linux-target -f json | jq -e '.properties.latch_bootstrap == "dynamic-vendor-data-v1"' >/dev/null; then
        echo 'Existing latch-linux-target retains its original config drive. New vendor data applies to newly created VMs only.' >&2
    fi
fi
for ((i=0; i<360; i++)); do
    status=$(openstack server show latch-linux-target -f value -c status)
    [[ "$status" != ERROR ]] || { openstack server show latch-linux-target; exit 1; }
    [[ "$status" != ACTIVE ]] || break
    sleep 5
done
[[ "$status" == ACTIVE ]] || { echo 'VM did not reach ACTIVE in 30 minutes'; exit 1; }
fip_id=$(openstack floating ip list --floating-ip-address "$FIP" -f value -c ID)
if [[ -z "$fip_id" ]]; then
    openstack floating ip create "$management_network_id" --floating-ip-address "$FIP"
fi
echo 'OpenStack resources provisioned. VM access is granted through the Latch API.'
