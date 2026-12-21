#!/bin/sh
# C3 policy test over IPv6 (ADR-011). The same policy as test_policy.sh, checked with IPv6 addresses
# from fd00:4962::/32: tenants still reach each other, and IoT allows only ICMPv6 and the TCP ports in
# policy.env. Kept apart from test_policy.sh, whose "PASS: 7" C4's VERIFY reads.
# Needs the hosts' IPv6 addresses (written by C2's scripts or by C4's apply); exits 2 without them.

HERE="$(cd "$(dirname "$0")" && pwd)"
. "${POLICY_ENV:-$HERE/../policy.env}"
PASS=0; FAIL=0

ST_B=fd00:4962:10::12      # startup-b and research-b (shared on purpose, like 10.62.10.12)
IOT_A=fd00:4962:30::11
IOT_B=fd00:4962:30::12

result() {  # result "description" <0 if behaved as policy wants>
    if [ "$2" -eq 0 ]; then echo "[PASS] $1"; PASS=$((PASS + 1))
    else echo "[FAIL] $1"; FAIL=$((FAIL + 1)); fi
}

has_addr() {       # ns address -> 0 if the namespace has it
    ip -n "$1" -6 addr show 2>/dev/null | grep -q "inet6 $2/"
}

for pair in "iot-a $IOT_A" "iot-b $IOT_B"; do
    set -- $pair
    if ! has_addr "$1" "$2"; then
        echo "$1 has no IPv6 address $2: add the IoT IPv6 addresses first (C2 scripts or C4 apply)"
        exit 2
    fi
done

# A new IPv6 address is "tentative" for about a second (duplicate address detection); wait for it.
for i in 1 2 3 4 5 6 7 8 9 10; do
    ip -n iot-a -6 addr show tentative | grep -q inet6 || ip -n iot-b -6 addr show tentative | grep -q inet6 || break
    sleep 1
done

expect_ping6() {   # ns dest description
    ip netns exec "$1" ping -6 -c 2 -W 1 "$2" >/dev/null 2>&1; result "$3" $?
}

tcp6_works() {     # client_ns server_ns server_ip port -> 0 if a TCP message got through
    rm -f /tmp/c3_tcp6.txt
    ip netns exec "$2" timeout 4 busybox nc -l -p "$4" > /tmp/c3_tcp6.txt 2>/dev/null &
    sleep 1
    echo "c3-hello6" | ip netns exec "$1" timeout 3 busybox nc -w 2 "$3" "$4" >/dev/null 2>&1
    sleep 1; wait 2>/dev/null
    grep -q c3-hello6 /tmp/c3_tcp6.txt 2>/dev/null
}

udp6_works() {     # client_ns server_ns server_ip port -> 0 if a UDP message got through
    rm -f /tmp/c3_udp6.txt
    ip netns exec "$2" timeout 4 busybox nc -u -l -p "$4" > /tmp/c3_udp6.txt 2>/dev/null &
    sleep 1
    echo "c3-udp6" | ip netns exec "$1" timeout 3 busybox nc -u -w 1 "$3" "$4" >/dev/null 2>&1
    sleep 2; kill $! 2>/dev/null; wait 2>/dev/null
    grep -q c3-udp6 /tmp/c3_udp6.txt 2>/dev/null
}

echo "== Allowed IPv6 traffic must work"
if has_addr startup-a fd00:4962:10::11; then
    expect_ping6 startup-a  "$ST_B" "startup: a -> b (ICMPv6)"
    expect_ping6 research-a "$ST_B" "research: a -> b (ICMPv6)"
    # Control for the UDP check below: UDP over IPv6 works where no C3 policy applies.
    udp6_works startup-a startup-b "$ST_B" 5000; result "startup: a -> b UDP over IPv6 works (control)" $?
else
    echo "(startup and research have no IPv6 addresses: skipped)"
fi
expect_ping6 iot-a "$IOT_B" "iot: a -> b (ICMPv6, needs neighbour discovery)"
for p in $IOT_ALLOWED_TCP_PORTS; do
    tcp6_works iot-a iot-b "$IOT_B" "$p"; result "iot: a -> b TCP $p over IPv6 allowed" $?
done

for p in $IOT_ALLOWED_TCP_PORTS; do
    tcp6_works iot-b iot-a "$IOT_A" "$p"; result "iot: b -> a TCP $p over IPv6 allowed (both directions)" $?
done

echo "== IPv6 traffic outside the policy must be blocked"
tcp6_works iot-a iot-b "$IOT_B" 23
[ $? -ne 0 ]; result "iot: a -> b TCP 23 (telnet) over IPv6 blocked" $?
for p in $IOT_ALLOWED_TCP_PORTS; do
    udp6_works iot-a iot-b "$IOT_B" "$p"
    [ $? -ne 0 ]; result "iot: a -> b UDP $p over IPv6 blocked (only TCP $p is allowed)" $?
done
ip netns exec startup-a ping -6 -c 2 -W 1 "$IOT_B" >/dev/null 2>&1
[ $? -ne 0 ]; result "startup cannot reach iot-b over IPv6 (tenant isolation)" $?

echo "== VXLAN over IPv6 from a host that is not the peer VTEP"
# r1 sends a UDP packet to port 4789 on vtep-b over the r1-b link (link-local IPv6, so this works
# before the IPv6 underlay exists). r1 is never the peer VTEP: if the tunnels run over IPv4, all VXLAN
# over IPv6 is dropped; if they run over IPv6 (VTEP_*_IP6 set), only the peer's is accepted. Either
# way vtep-b's c3_underlay table must count and drop it.
b_ll=$(ip -n vtep-b -6 addr show dev b-r1 scope link | awk '/inet6/ {sub("/.*", "", $2); print $2; exit}')
v6count() {
    ip netns exec vtep-b nft list table inet c3_underlay 2>/dev/null |
        sed -n '/VXLAN over IPv6 not in use\|unknown VTEP (IPv6)/s/.*packets \([0-9]*\).*/\1/p'
}
before=$(v6count)
NC6=$(command -v nc.openbsd || command -v nc)
echo "c3-vxlan6" | ip netns exec r1 timeout 3 "$NC6" -6 -u -w 1 "$b_ll%r1-b" 4789 >/dev/null 2>&1
sleep 1
after=$(v6count)
[ -n "$after" ] && [ "$after" -gt "${before:-0}" ]; result "vtep-b drops VXLAN that arrives over IPv6 from r1" $?

echo
echo "PASS: $PASS"
echo "FAIL: $FAIL"
[ "$FAIL" -eq 0 ]
