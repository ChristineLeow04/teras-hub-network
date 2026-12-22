#!/bin/sh
set -eu

echo "================================="
echo "Teras Hub - C2 Overlay Setup"
echo "================================="

create_tenant() {
    tenant="$1"
    vni="$2"
    subnet_a="$3"
    subnet_b="$4"
    host_a="$5"
    host_b="$6"
    if_a="$7"
    if_b="$8"
    vtep_if_a="$9"
    shift 9
    vtep_if_b="$1"
    bridge="$2"
    vxlan="$3"

    echo "Configuring $tenant (VNI $vni)..."

    for ns in "$host_a" "$host_b"; do
        if ! ip netns list | grep -q "^${ns} "; then
            ip netns add "$ns"
        fi
        ip -n "$ns" link set lo up
    done

    if ! ip -n "$host_a" link show "$if_a" >/dev/null 2>&1; then
        ip link add "$if_a" type veth peer name "$vtep_if_a"
        ip link set "$if_a" netns "$host_a"
        ip link set "$vtep_if_a" netns vtep-a
    fi

    if ! ip -n "$host_b" link show "$if_b" >/dev/null 2>&1; then
        ip link add "$if_b" type veth peer name "$vtep_if_b"
        ip link set "$if_b" netns "$host_b"
        ip link set "$vtep_if_b" netns vtep-b
    fi

    ip -n "$host_a" addr replace "$subnet_a" dev "$if_a"
    ip -n "$host_b" addr replace "$subnet_b" dev "$if_b"

    for ns in vtep-a vtep-b; do
        if ! ip -n "$ns" link show "$bridge" >/dev/null 2>&1; then
            ip -n "$ns" link add "$bridge" type bridge
        fi
        ip -n "$ns" link set "$bridge" up
    done

    ip -n "$host_a" link set "$if_a" mtu 1450 up
    ip -n "$host_b" link set "$if_b" mtu 1450 up

    ip -n vtep-a link set "$vtep_if_a" mtu 1450 master "$bridge"
    ip -n vtep-b link set "$vtep_if_b" mtu 1450 master "$bridge"

    ip -n vtep-a link set "$vtep_if_a" up
    ip -n vtep-b link set "$vtep_if_b" up

    if ! ip -n vtep-a link show "$vxlan" >/dev/null 2>&1; then
        ip -n vtep-a link add "$vxlan" type vxlan \
            id "$vni" local 10.62.255.1 \
            remote 10.62.255.2 dstport 4789
    fi

    if ! ip -n vtep-b link show "$vxlan" >/dev/null 2>&1; then
        ip -n vtep-b link add "$vxlan" type vxlan \
            id "$vni" local 10.62.255.2 \
            remote 10.62.255.1 dstport 4789
    fi

    ip -n vtep-a link set "$vxlan" mtu 1450 master "$bridge"
    ip -n vtep-b link set "$vxlan" mtu 1450 master "$bridge"

    ip -n vtep-a link set "$vxlan" up
    ip -n vtep-b link set "$vxlan" up

    echo "$tenant configured."
}

create_tenant startup 1001 \
    10.62.10.11/24 10.62.10.12/24 \
    startup-a startup-b st-a0 st-b0 \
    va-st0 vb-st0 br-st vx-st

create_tenant research 1002 \
    10.62.10.11/24 10.62.10.12/24 \
    research-a research-b rs-a0 rs-b0 \
    va-rs0 vb-rs0 br-rs vx-rs

create_tenant building-iot 1003 \
    10.62.30.11/24 10.62.30.12/24 \
    iot-a iot-b iot-a0 iot-b0 \
    va-iot0 vb-iot0 br-iot vx-iot


# Tenant-only IPv6 configuration from C1 intent.
# Startup and Research deliberately share IPv6 addresses.
# Each tenant remains isolated by its own namespace, bridge and VXLAN VNI.
# Building IoT has separate IPv6 addresses protected by the C3 policy.

ip -n startup-a -6 addr replace fd00:4962:10::11/64 dev st-a0
ip -n startup-b -6 addr replace fd00:4962:10::12/64 dev st-b0
ip -n research-a -6 addr replace fd00:4962:10::11/64 dev rs-a0
ip -n research-b -6 addr replace fd00:4962:10::12/64 dev rs-b0

ip -n iot-a -6 addr replace fd00:4962:30::11/64 dev iot-a0
ip -n iot-b -6 addr replace fd00:4962:30::12/64 dev iot-b0

echo "================================="
echo "All three overlays configured."
echo "================================="
