#!/bin/sh
# How long after a policy change does it actually take effect?
# Usage: sh c3/measure/rule_change.sh way1|way2 [runs]     (default 5 runs)
# Needs: apk add coreutils   (GNU date, for millisecond timestamps)
# The way must already be applied (way1-nftables/apply.sh or way2-openflow/apply.sh).
#
# Method: iot-a pings iot-b every 10 ms. We add ONE new rule on vtep-a, "drop ICMP",
# and measure (a) how long the command takes and (b) how long until pings stop getting
# replies. Then we remove the rule and wait for pings to recover. Resolution: about 10 ms.
WAY="${1:?usage: rule_change.sh way1|way2 [runs]}"; RUNS="${2:-5}"
export OVS_RUNDIR=/var/run/c3-ovs/vtep-a

change_on() {
    case "$WAY" in
        way1) ip netns exec vtep-a nft insert rule netdev c3_iot guard ip protocol icmp drop comment '"c3-measure"' ;;
        way2) ovs-ofctl add-flow ovs-iot "priority=400,icmp,actions=drop" ;;
    esac
}
change_off() {
    case "$WAY" in
        way1) h=$(ip netns exec vtep-a nft -a list chain netdev c3_iot guard | sed -n '/c3-measure/s/.*handle //p')
              [ -n "$h" ] && ip netns exec vtep-a nft delete rule netdev c3_iot guard handle "$h" ;;
        way2) ovs-ofctl --strict del-flows ovs-iot "priority=400,icmp" ;;
    esac
}

echo "run,command_ms,effective_ms"
i=1
while [ "$i" -le "$RUNS" ]; do
    ip netns exec iot-a ping -D -O -i 0.01 10.62.30.12 > /tmp/c3_ping.txt 2>&1 &
    pid=$!
    sleep 1
    t0=$(date +%s.%N); change_on; t1=$(date +%s.%N)
    sleep 1
    kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
    change_off
    # First "no answer yet" after t0 is printed ~10 ms after the lost ping was sent.
    lost=$(awk -v t0="$t0" '/no answer yet/ { t=$1; gsub(/[][]/, "", t); if (t+0 > t0+0) { print t; exit } }' /tmp/c3_ping.txt)
    if [ -n "$lost" ]; then
        awk -v r="$i" -v t0="$t0" -v t1="$t1" -v l="$lost" 'BEGIN { e=(l-t0)*1000-10; if (e<0) e=0; printf "%d,%.1f,%.1f\n", r, (t1-t0)*1000, e }'
    else
        echo "$i,?,never (rule had no effect)"
    fi
    sleep 1   # let pings recover before the next run
    i=$((i + 1))
done
