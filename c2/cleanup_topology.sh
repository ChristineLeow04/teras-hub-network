#!/bin/sh
set -eu

echo "================================="
echo "Teras Hub - C2 Topology Cleanup"
echo "================================="

for ns in \
    startup-a startup-b \
    research-a research-b \
    iot-a iot-b \
    vtep-a vtep-b \
    r1 r2
do
    if ip netns list | grep -q "^${ns}\( \|$\)"; then
        echo "Deleting namespace: $ns"
        ip netns del "$ns"
    else
        echo "Already absent: $ns"
    fi
done

echo "Topology cleanup completed."
