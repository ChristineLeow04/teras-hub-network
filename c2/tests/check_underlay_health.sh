#!/bin/sh

FAIL=0

check_path() {
    name="$1"
    router="$2"
    interface="$3"
    neighbor="$4"

    echo "=== $name ==="

    if ! ip -n "$router" -o link show "$interface" 2>/dev/null |
        grep -q 'UP,LOWER_UP'; then
        echo "[UNHEALTHY] $interface is not operational"
        FAIL=$((FAIL + 1))
        return
    fi

    if ip netns exec "$router" ping \
        -I "$interface" -c 2 -W 1 "$neighbor" \
        >/dev/null 2>&1; then
        echo "[HEALTHY] $interface reaches $neighbor"
    else
        echo "[UNHEALTHY] $interface cannot reach $neighbor"
        FAIL=$((FAIL + 1))
    fi
}

echo "================================="
echo "TERAS HUB - UNDERLAY HEALTH CHECK"
echo "================================="

check_path "R1 LINK TO VTEP A" r1 r1-a 10.62.0.1
check_path "R1 LINK TO VTEP B" r1 r1-b 10.62.0.6

check_path "R2 LINK TO VTEP A" r2 r2-a 10.62.0.9
check_path "R2 LINK TO VTEP B" r2 r2-b 10.62.0.14

echo
echo "Health-check failures: $FAIL"

if [ "$FAIL" -ne 0 ]; then
    exit 1
fi

exit 0
