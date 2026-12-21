#!/bin/sh

# Reuse C2's four link checks. A link failure is a monitoring result.
link_report=$(sh /workspace/c2/tests/check_underlay_health.sh)
if ! printf '%s\n' "$link_report" | grep -q '^Health-check failures:'; then
    echo "Could not collect link health."
    exit 1
fi

r1_healthy=$(printf '%s\n' "$link_report" | grep -c '^\[HEALTHY\] r1-')
r2_healthy=$(printf '%s\n' "$link_report" | grep -c '^\[HEALTHY\] r2-')

# Measure packet loss from startup-a to startup-b.
ping_report=$(ip netns exec startup-a ping -c 5 -W 1 10.62.10.12 2>&1)
packet_loss=$(printf '%s\n' "$ping_report" | awk -F ', ' '/packet loss/ {
    for (i = 1; i <= NF; i++)
        if ($i ~ /packet loss/)
            print $i
}')

echo "Teras Hub network health"
echo "R1 healthy links: $r1_healthy / 2"
echo "R2 healthy links: $r2_healthy / 2"
ipv6_report=$(LC_ALL=C ip netns exec startup-a ping -6 -c 5 -W 1 fd00:4962:10::12 2>&1)
ipv6_loss=$(printf '%s\n' "$ipv6_report" | awk -F ', ' '/packet loss/ {
    for (i = 1; i <= NF; i++)
        if ($i ~ /packet loss/)
            print $i
}')

echo "Start-up IPv4: ${packet_loss:-measurement unavailable}"
echo "Start-up IPv6: ${ipv6_loss:-measurement unavailable}"

if [ "$r1_healthy" -lt 2 ]; then
    echo "WARNING: Primary path R1 has an unhealthy link."
    if [ "$r2_healthy" -eq 2 ]; then
        echo "Both R2 links are healthy. Backup is a candidate for recovery."
    else
        echo "R2 also has an unhealthy link. Operator action is needed."
    fi
elif [ "$r2_healthy" -lt 2 ]; then
    echo "WARNING: Backup path R2 has an unhealthy link."
fi

case "$packet_loss" in
    "0% packet loss")
        ;;
    "")
        echo "WARNING: Could not measure start-up connectivity."
        ;;
    *)
        echo "WARNING: Start-up traffic has packet loss. Check the end-to-end path."
        ;;
esac

if [ "$r1_healthy" -eq 2 ] && [ "$packet_loss" = "100% packet loss" ]; then
    echo "C5: R1 links are healthy, but start-up traffic is failing."
    exit 10
fi
exit 0