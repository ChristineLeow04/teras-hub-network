#!/bin/sh
# Remove Way 2: put br-iot's ports back on the Linux bridge and stop the OVS instances.
HERE="$(cd "$(dirname "$0")" && pwd)"
. "${POLICY_ENV:-$HERE/../policy.env}"
for pair in "vtep-a $IOT_PORT_A" "vtep-b $IOT_PORT_B"; do
    set -- $pair; ns="$1"; iot_port="$2"
    export OVS_RUNDIR=/var/run/c3-ovs/$ns OVS_DBDIR=/var/run/c3-ovs/$ns OVS_LOGDIR=/var/run/c3-ovs/$ns
    ovs-vsctl --timeout=2 --if-exists del-br ovs-iot 2>/dev/null
    for port in "$iot_port" vx-iot; do ip -n "$ns" link set "$port" master "$IOT_BRIDGE" up; done
    ovs-appctl -t ovs-vswitchd exit 2>/dev/null
    ovs-appctl -t ovsdb-server exit 2>/dev/null
    sleep 1; rm -rf "/var/run/c3-ovs/$ns" 2>/dev/null
    host=$( [ "$ns" = vtep-a ] && echo iot-a || echo iot-b )
    ip netns exec "$host" ethtool -K "${host}0" tx on >/dev/null 2>&1
done
sh "$HERE/../way1-nftables/remove.sh" >/dev/null
echo "Way 2 removed."
