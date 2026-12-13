#!/bin/sh
# Way 2: enforce the IoT part of the C3 policy with OpenFlow rules in Open vSwitch.
# On each VTEP, br-iot's two ports (the IoT host port and the vx-iot tunnel) are moved
# from the Linux bridge into an OVS bridge "ovs-iot" with fail-mode secure, and the policy
# from ../policy.env is written as flow rules. The underlay rules (VXLAN source + VNI) stay
# in nftables for both ways, so only the IoT guard differs between Way 1 and Way 2.
# Safe to re-run: --may-exist, and "ovs-ofctl replace-flows" only changes flows that differ.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
. "${POLICY_ENV:-$HERE/../policy.env}"
SCHEMA=/usr/share/openvswitch/vswitch.ovsschema

# 1. Underlay rules from Way 1, then remove Way 1's IoT guard (Way 2 replaces it).
sh "$HERE/../way1-nftables/apply.sh" >/dev/null
for ns in vtep-a vtep-b; do ip netns exec "$ns" nft delete table netdev c3_iot 2>/dev/null || true; done

# 2. The flow table, generated from the policy.
#    Default: stateless (like Way 1). STATEFUL=1 sh apply.sh: use OVS connection tracking,
#    so only NEW connections TO the allowed ports are accepted, plus replies to them.
#    IPv6 gets the same policy as IPv4: ICMPv6 like ICMP, and the same TCP ports. IPv6 neighbour
#    discovery (ICMPv6 types 133-136) does the job ARP does for IPv4, so it is always allowed,
#    before connection tracking (conntrack does not treat ND as part of a connection).
FLOWS=/tmp/c3-iot-flows.txt
ND_TYPES="133 134 135 136"   # router solicitation/advertisement, neighbour solicitation/advertisement
if [ "${STATEFUL:-0}" = 1 ]; then
    {
        for t in $ND_TYPES; do
            echo "table=0,priority=110,icmp6,icmp_type=$t,actions=NORMAL"
        done
        echo "table=0,priority=100,ip,actions=ct(table=1)"
        echo "table=0,priority=100,ipv6,actions=ct(table=1)"
        echo "table=0,priority=10,arp,actions=NORMAL"
        echo "table=0,priority=0,actions=drop"
        echo "table=1,priority=100,ct_state=+trk+est,actions=NORMAL"
        echo "table=1,priority=100,ct_state=+trk+rel,actions=NORMAL"
        echo "table=1,priority=90,ct_state=+trk+new,icmp,actions=ct(commit),NORMAL"
        echo "table=1,priority=90,ct_state=+trk+new,icmp6,actions=ct(commit),NORMAL"
        for p in $IOT_ALLOWED_TCP_PORTS; do
            echo "table=1,priority=90,ct_state=+trk+new,tcp,tp_dst=$p,actions=ct(commit),NORMAL"
            echo "table=1,priority=90,ct_state=+trk+new,tcp6,tp_dst=$p,actions=ct(commit),NORMAL"
        done
        echo "table=1,priority=0,actions=drop"
    } > "$FLOWS"
else
    {
        echo "priority=300,arp,actions=NORMAL"
        echo "priority=300,icmp,actions=NORMAL"
        echo "priority=300,icmp6,actions=NORMAL"
        for p in $IOT_ALLOWED_TCP_PORTS; do
            echo "priority=300,tcp,tp_dst=$p,actions=NORMAL"
            echo "priority=300,tcp,tp_src=$p,actions=NORMAL"
            echo "priority=300,tcp6,tp_dst=$p,actions=NORMAL"
            echo "priority=300,tcp6,tp_src=$p,actions=NORMAL"
        done
        echo "priority=0,actions=drop"
    } > "$FLOWS"
fi

apply_vtep() {
    ns="$1"; iot_port="$2"
    # One OVS instance per VTEP namespace, each with its own run directory.
    export OVS_RUNDIR=/var/run/c3-ovs/$ns OVS_DBDIR=/var/run/c3-ovs/$ns OVS_LOGDIR=/var/run/c3-ovs/$ns
    mkdir -p "$OVS_RUNDIR"
    # Start whichever daemon isn't running (so this also repairs a crashed ovs-vswitchd).
    if ! ovs-appctl -t ovsdb-server version >/dev/null 2>&1; then
        echo "Starting ovsdb-server in $ns..."
        [ -f "$OVS_DBDIR/conf.db" ] || ovsdb-tool create "$OVS_DBDIR/conf.db" "$SCHEMA"
        ip netns exec "$ns" ovsdb-server "$OVS_DBDIR/conf.db" \
            --remote=punix:"$OVS_RUNDIR/db.sock" --pidfile --detach --log-file
        ovs-vsctl --no-wait init
    fi
    if ! ovs-appctl -t ovs-vswitchd version >/dev/null 2>&1; then
        echo "Starting ovs-vswitchd in $ns..."
        ip netns exec "$ns" ovs-vswitchd --pidfile --detach --log-file 2>/dev/null
    fi
    echo "Applying OpenFlow policy on $ns..."
    # Userspace datapath (no OVS kernel module in Docker Desktop), secure: no rules = no traffic.
    ovs-vsctl --may-exist add-br ovs-iot -- set bridge ovs-iot datapath_type=netdev fail-mode=secure
    ovs-vsctl del-controller ovs-iot
    for port in "$iot_port" vx-iot; do
        ip -n "$ns" link set "$port" nomaster 2>/dev/null || true
        ovs-vsctl --may-exist add-port ovs-iot "$port"
    done
    ip -n "$ns" link set ovs-iot up
    # The userspace datapath doesn't finish TCP checksums that the kernel left to "offload",
    # so TCP through ovs-iot would be dropped by the receiver. Turn TX checksum offload off on
    # the IoT hosts' interfaces (needs: apk add ethtool). ICMP/ARP work either way.
    host=$( [ "$ns" = vtep-a ] && echo iot-a || echo iot-b )
    ip netns exec "$host" ethtool -K "${host}0" tx off >/dev/null
    ovs-ofctl -O OpenFlow13 replace-flows ovs-iot "$FLOWS"
}

apply_vtep vtep-a "$IOT_PORT_A"
apply_vtep vtep-b "$IOT_PORT_B"
echo "Way 2 applied. Show flows with:"
echo "  OVS_RUNDIR=/var/run/c3-ovs/vtep-a ovs-ofctl -O OpenFlow13 dump-flows ovs-iot"
