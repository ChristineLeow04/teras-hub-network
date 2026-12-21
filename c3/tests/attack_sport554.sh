#!/bin/sh
# Attack: abuse the "tcp sport 554 accept" rule. iot-a connects to a port that the policy
# should block (default 2323) but sends FROM port 554, pretending to be CCTV return traffic.
# Usage: sh c3/tests/attack_sport554.sh [blocked_port]
# Over IPv6: TARGET=fd00:4962:30::12 sh c3/tests/attack_sport554.sh   (default TARGET is iot-b's IPv4)
# Needs: apk add netcat-openbsd   (busybox nc can't choose its source port when connecting)
PORT="${1:-2323}"
TARGET="${TARGET:-10.62.30.12}"
NC=$(command -v nc.openbsd || command -v nc)

# Linux won't reuse local port 554 for ~60 s after a connection (TIME_WAIT): wait for it.
while ip netns exec iot-a ss -Htan state time-wait '( sport = :554 )' | grep -q .; do
    echo "waiting for port 554 to be free (TIME_WAIT)..."; sleep 5
done

rm -f /tmp/c3_attack.txt
ip netns exec iot-b timeout 5 busybox nc -l -p "$PORT" > /tmp/c3_attack.txt 2>/dev/null &
sleep 1
echo "attack-data" | ip netns exec iot-a timeout 3 "$NC" -N -p 554 -w 2 "$TARGET" "$PORT" >/dev/null 2>&1
sleep 1; wait 2>/dev/null
if grep -q attack-data /tmp/c3_attack.txt; then
    echo "[FAIL] source-port-554 attack reached iot-b ($TARGET) port $PORT"
    exit 1
else
    echo "[PASS] source-port-554 attack to $TARGET port $PORT was blocked"
fi
