#!/bin/sh

PASS=0
FAIL=0

check() {
    description="$1"
    shift

    if "$@" >/dev/null 2>&1; then
        echo "[PASS] $description"
        PASS=$((PASS + 1))
    else
        echo "[FAIL] $description"
        FAIL=$((FAIL + 1))
    fi
}

check_ping() {
    description="$1"
    namespace="$2"
    destination="$3"

    check "$description" \
        ip netns exec "$namespace" ping -c 3 -W 1 "$destination"
}

check_blocked() {
    description="$1"
    namespace="$2"
    destination="$3"

    if ip netns exec "$namespace" ping -c 2 -W 1 \
        "$destination" >/dev/null 2>&1; then
        echo "[FAIL] $description"
        FAIL=$((FAIL + 1))
    else
        echo "[PASS] $description"
        PASS=$((PASS + 1))
    fi
}

check_bridge() {
    ns="$1"
    interface="$2"
    bridge="$3"

    # Member of a Linux bridge (kernel "master"), or a port of an Open vSwitch
    # bridge. C3 Way 2 runs one OVS per VTEP with the userspace datapath, so the
    # kernel shows no master for OVS ports; ask that VTEP's OVS instead.
    check "$ns: $interface belongs to $bridge" \
        sh -c "ip -n '$ns' -o link show '$interface' | grep -q 'master $bridge' ||
               [ \"\$(OVS_RUNDIR=/var/run/c3-ovs/$ns ovs-vsctl --timeout=2 port-to-br '$interface' 2>/dev/null)\" = '$bridge' ]"
}

# Bridge that holds the IoT host ports: br-iot (C2 baseline, C3 Way 1) or
# ovs-iot (C3 Way 2). The C4 pipeline sets it from the intent.
IOT_BRIDGE_EXPECTED="${IOT_BRIDGE_EXPECTED:-br-iot}"

check_vni() {
    ns="$1"
    interface="$2"
    vni="$3"

    check "$ns: $interface uses VNI $vni" \
        sh -c "ip -n '$ns' -d link show '$interface' | grep -q 'vxlan id $vni '"
}

echo "================================="
echo "TERAS HUB - C2 AUTOMATED TESTS"
echo "================================="

echo
echo "=== NAMESPACE CHECKS ==="

for ns in \
    vtep-a vtep-b r1 r2 \
    startup-a startup-b \
    research-a research-b \
    iot-a iot-b
do
    check "Namespace $ns exists" \
        sh -c "ip netns list | grep -Eq '^$ns( |$)'"
done

echo
echo "=== UNDERLAY CONNECTIVITY ==="

check "VTEP A can reach VTEP B" \
    ip netns exec vtep-a ping -I 10.62.255.1 \
    -c 3 -W 1 10.62.255.2

echo
echo "=== TENANT CONNECTIVITY ==="

check_ping "Startup A -> Startup B" \
    startup-a 10.62.10.12

check_ping "Research A -> Research B" \
    research-a 10.62.10.12

check_ping "IoT A -> IoT B" \
    iot-a 10.62.30.12

echo
echo "=== OVERLAPPING IP ADDRESSES ==="

check "Startup A has 10.62.10.11/24" \
    sh -c "ip -n startup-a -4 addr show st-a0 | grep -q 'inet 10.62.10.11/24'"

check "Research A has 10.62.10.11/24" \
    sh -c "ip -n research-a -4 addr show rs-a0 | grep -q 'inet 10.62.10.11/24'"

echo
echo "=== TENANT BRIDGE ISOLATION ==="

check_bridge vtep-a va-st0 br-st
check_bridge vtep-a va-rs0 br-rs
check_bridge vtep-a va-iot0 "$IOT_BRIDGE_EXPECTED"

check_bridge vtep-b vb-st0 br-st
check_bridge vtep-b vb-rs0 br-rs
check_bridge vtep-b vb-iot0 "$IOT_BRIDGE_EXPECTED"

echo
echo "=== VXLAN VNI CHECKS ==="

check_vni vtep-a vx-st 1001
check_vni vtep-a vx-rs 1002
check_vni vtep-a vx-iot 1003

check_vni vtep-b vx-st 1001
check_vni vtep-b vx-rs 1002
check_vni vtep-b vx-iot 1003

echo
echo "=== BUILDING IOT ISOLATION ==="

check_blocked "Startup cannot reach IoT B" \
    startup-a 10.62.30.12

check_blocked "Research cannot reach IoT B" \
    research-a 10.62.30.12

echo
echo "================================="
echo "TEST SUMMARY"
echo "PASS: $PASS"
echo "FAIL: $FAIL"
echo "================================="

if [ "$FAIL" -ne 0 ]; then
    exit 1
fi

exit 0
