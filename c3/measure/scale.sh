#!/bin/sh
# Does performance drop as the rule table grows?
# Usage: sh c3/measure/scale.sh way1|way2 ["0 10 100 1000"]
# Needs: apk add iperf3. The way must already be applied (Way 2: the default, stateless).
# For each N we add N extra "drop tcp dport 40001..40000+N" rules on BOTH VTEPs. They never
# match the test traffic, so every packet has to get past all of them. Then we measure
# delay (ping) and throughput (iperf3 on the allowed port 554) from iot-a to iot-b.
WAY="${1:?usage: scale.sh way1|way2 [sizes]}"; SIZES="${2:-0 10 100 1000}"

add_rules() {   # N
    for ns in vtep-a vtep-b; do
        case "$WAY" in
        way1)
            {
                echo "add chain netdev c3_iot extra"
                echo "flush chain netdev c3_iot extra"
                i=1; while [ "$i" -le "$1" ]; do echo "add rule netdev c3_iot extra tcp dport $((40000 + i)) drop"; i=$((i + 1)); done
            } | ip netns exec "$ns" nft -f -
            ip netns exec "$ns" nft -a list chain netdev c3_iot guard | grep -q 'jump extra' ||
                ip netns exec "$ns" nft insert rule netdev c3_iot guard jump extra ;;
        way2)
            export OVS_RUNDIR=/var/run/c3-ovs/$ns
            ovs-ofctl del-flows ovs-iot "cookie=0xc3/-1"
            i=1; while [ "$i" -le "$1" ]; do echo "cookie=0xc3,priority=350,tcp,tp_dst=$((40000 + i)),actions=drop"; i=$((i + 1)); done > /tmp/c3_scale_flows.txt
            [ "$1" -gt 0 ] && ovs-ofctl add-flows ovs-iot /tmp/c3_scale_flows.txt ;;
        esac
    done
}

remove_rules() {
    for ns in vtep-a vtep-b; do
        case "$WAY" in
        way1) h=$(ip netns exec "$ns" nft -a list chain netdev c3_iot guard | sed -n '/jump extra/s/.*handle //p')
              [ -n "$h" ] && ip netns exec "$ns" nft delete rule netdev c3_iot guard handle "$h"
              ip netns exec "$ns" nft delete chain netdev c3_iot extra 2>/dev/null ;;
        way2) OVS_RUNDIR=/var/run/c3-ovs/$ns ovs-ofctl del-flows ovs-iot "cookie=0xc3/-1" ;;
        esac
    done
}

ip netns exec iot-b iperf3 -s -p 554 -D
sleep 1
echo "way,extra_rules,ping_avg_ms,throughput_mbps"
for n in $SIZES; do
    add_rules "$n"
    sleep 1
    rtt=$(ip netns exec iot-a ping -c 20 -i 0.2 -q 10.62.30.12 | awk -F/ '/rtt/ {print $5}')
    mbps=$(ip netns exec iot-a iperf3 -c 10.62.30.12 -p 554 -t 5 | awk '/receiver/ { v=$7; if ($8 ~ /^G/) v=v*1000; if ($8 ~ /^K/) v=v/1000; print v }')
    echo "$WAY,$n,$rtt,$mbps"
done
remove_rules
pkill iperf3
