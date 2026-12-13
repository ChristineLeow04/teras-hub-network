#!/bin/sh
# Way 1: enforce the C3 policy with nftables on both VTEPs.
# Safe to re-run: each table is created if missing, then flushed and rewritten,
# so running it twice leaves exactly the same rules (no duplicates).
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
. "${POLICY_ENV:-$HERE/../policy.env}"

# "1001 1002 1003" -> "1001, 1002, 1003" for an nft set
vni_set=$(echo "$ALLOWED_VNIS" | sed 's/ /, /g')
tcp_set=$(echo "$IOT_ALLOWED_TCP_PORTS" | sed 's/ /, /g')

# The VTEPs' IPv6 loopbacks are optional (VTEP_A_IP6, VTEP_B_IP6). Without them, no VTEP sends
# VXLAN over IPv6, so any VXLAN that arrives over IPv6 is dropped. With them, only the peer's.
vxlan6_rule() {    # peer6 -> the IPv6 line of rule 1
    if [ -n "$1" ]; then
        echo "udp dport 4789 ip6 saddr != $1 counter drop comment \"c3: VXLAN from unknown VTEP (IPv6)\""
    else
        echo "udp dport 4789 meta nfproto ipv6 counter drop comment \"c3: VXLAN over IPv6 not in use\""
    fi
}

apply_vtep() {
    ns="$1"; peer="$2"; iot_port="$3"; peer6="$4"
    echo "Applying nftables policy on $ns (peer VTEP $peer${peer6:+, $peer6})..."
    ip netns exec "$ns" nft -f - <<NFT
add table inet c3_underlay
flush table inet c3_underlay
table inet c3_underlay {
    chain input {
        type filter hook input priority 0; policy accept;
        # 1. Only the peer VTEP may send us VXLAN, over IPv4 or IPv6.
        udp dport 4789 ip saddr != $peer counter drop comment "c3: VXLAN from unknown VTEP"
        $(vxlan6_rule "$peer6")
        # 2. Only known VNIs. The VNI is 24 bits at bit offset 96 from the UDP header
        #    (8-byte UDP header, then VXLAN flags 8 bits + reserved 24 bits).
        udp dport 4789 @th,96,24 != { $vni_set } counter drop comment "c3: unknown VNI"
    }
}

NFT

    # IoT guard. We hook "ingress" on the two ports that feed br-iot (the local IoT port and
    # the vx-iot tunnel), using the netdev family. (The bridge family isn't available in
    # Docker Desktop's kernel: "add table bridge" fails with "Not supported".)
    # Separate nft batch, so the underlay rules above still apply if this part fails.
    ip netns exec "$ns" nft -f - <<NFT || echo "WARNING: IoT guard not applied on $ns (see error above)"
add table netdev c3_iot
flush table netdev c3_iot
table netdev c3_iot {
    chain guard {
        ether type arp accept
        ip protocol icmp accept
        # IPv6: ICMPv6 like ICMP; it also carries neighbour discovery, which does ARP's job.
        ip6 nexthdr ipv6-icmp accept
        tcp dport { $tcp_set } counter accept
        tcp sport { $tcp_set } counter accept
        counter drop comment "c3: IoT traffic not in policy"
    }
    chain from_port {
        type filter hook ingress device "$iot_port" priority 0; policy accept;
        jump guard
    }
    chain from_tunnel {
        type filter hook ingress device "vx-iot" priority 0; policy accept;
        jump guard
    }
}
NFT
}

apply_vtep vtep-a "$VTEP_B_IP" "$IOT_PORT_A" "${VTEP_B_IP6:-}"
apply_vtep vtep-b "$VTEP_A_IP" "$IOT_PORT_B" "${VTEP_A_IP6:-}"
echo "Way 1 applied. Show rules with: ip netns exec vtep-a nft list ruleset"
