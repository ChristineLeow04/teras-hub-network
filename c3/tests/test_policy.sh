#!/bin/sh
# C3 policy test. Every line says what the POLICY wants; PASS means the network behaved that way.
# Run it before any rules (baseline: the attack tests should FAIL), then after Way 1, then after Way 2.
# Run inside the teras-c2 container, after c2/setup_underlay.sh and c2/setup_overlays.sh.

HERE="$(cd "$(dirname "$0")" && pwd)"
. "${POLICY_ENV:-$HERE/../policy.env}"
PASS=0; FAIL=0

result() {  # result "description" <0 if behaved as policy wants>
    if [ "$2" -eq 0 ]; then echo "[PASS] $1"; PASS=$((PASS + 1))
    else echo "[FAIL] $1"; FAIL=$((FAIL + 1)); fi
}

expect_ping() {    # ns dest description
    ip netns exec "$1" ping -c 2 -W 1 "$2" >/dev/null 2>&1; result "$3" $?
}

tcp_works() {      # client_ns server_ns server_ip port -> 0 if a TCP message got through
    rm -f /tmp/c3_tcp.txt
    ip netns exec "$2" timeout 4 busybox nc -l -p "$4" > /tmp/c3_tcp.txt 2>/dev/null &
    sleep 1
    echo "c3-hello" | ip netns exec "$1" timeout 3 busybox nc -w 2 "$3" "$4" >/dev/null 2>&1
    sleep 1; wait 2>/dev/null
    grep -q c3-hello /tmp/c3_tcp.txt 2>/dev/null
}

echo "== Allowed traffic must still work"
expect_ping startup-a  10.62.10.12 "startup: a -> b (ICMP)"
expect_ping research-a 10.62.10.12 "research: a -> b (ICMP)"
expect_ping iot-a      10.62.30.12 "iot: a -> b (ICMP)"
for p in $IOT_ALLOWED_TCP_PORTS; do
    tcp_works iot-a iot-b 10.62.30.12 "$p"; result "iot: a -> b TCP $p allowed" $?
done

echo "== Traffic outside the policy must be blocked"
tcp_works iot-a iot-b 10.62.30.12 23
[ $? -ne 0 ]; result "iot: a -> b TCP 23 (telnet) blocked" $?

echo "== VXLAN injection: a rogue VTEP on r2 tries to join the IoT network (VNI 1003)"
# r2 is in the underlay, like a compromised router or a laptop plugged into the wrong port.
ip -n r2 link del rogue 2>/dev/null
ip -n r2 link add rogue type vxlan id 1003 local 10.62.0.13 remote "$VTEP_B_IP" dstport 4789
ip -n r2 addr add 10.62.30.66/24 dev rogue
ip -n r2 link set rogue mtu 1450 up
ip netns exec r2 ping -c 2 -W 1 10.62.30.12 >/dev/null 2>&1
[ $? -ne 0 ]; result "rogue VTEP cannot reach iot-b" $?

echo "== Unknown VNI: a config mistake on vtep-a sends VXLAN with VNI 4242"
# This comes from the REAL peer VTEP address, so only the VNI rule can stop it.
ip -n vtep-a link del badvni 2>/dev/null
ip -n vtep-a link add badvni type vxlan id 4242 local "$VTEP_A_IP" remote "$VTEP_B_IP" dstport 4789
ip -n vtep-a addr add 192.0.2.1/24 dev badvni
ip -n vtep-a link set badvni up
before=$(ip netns exec vtep-b nft list table inet c3_underlay 2>/dev/null | sed -n '/unknown VNI/s/.*packets \([0-9]*\).*/\1/p')
ip netns exec vtep-a ping -c 2 -W 1 192.0.2.2 >/dev/null 2>&1
after=$(ip netns exec vtep-b nft list table inet c3_underlay 2>/dev/null | sed -n '/unknown VNI/s/.*packets \([0-9]*\).*/\1/p')
ip -n vtep-a link del badvni 2>/dev/null
[ -n "$after" ] && [ "$after" -gt "${before:-0}" ]; result "vtep-b drops VXLAN with unknown VNI 4242" $?

# Clean up the rogue devices and anything vtep-b learned from them.
rogue_mac=$(ip -n r2 link show rogue 2>/dev/null | awk '/ether/ {print $2}')
ip -n r2 link del rogue 2>/dev/null
[ -n "$rogue_mac" ] && bridge -n vtep-b fdb del "$rogue_mac" dev vx-iot dst 10.62.0.13 2>/dev/null
ip -n vtep-b neigh flush 10.62.30.66 2>/dev/null

echo
echo "PASS: $PASS"
echo "FAIL: $FAIL"
[ "$FAIL" -eq 0 ]
