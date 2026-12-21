#!/bin/sh
# C4 M3 probe (DaoPhang's M3 answer 6): how does "nft -j -s" list C3's VNI rule when only ONE VNI is allowed,
# and does RENDER's comparison file (c4/render.py render_nft) match it? In a THROWAWAY namespace (c4-probe)
# inside the network container; the real tables in vtep-a/vtep-b are never touched.
#   For ALLOWED_VNIS="1001" (the case under test), "1001 1002 1003" (control, today's value) and "1003 1001 1002"
#   (does nft list the set sorted, as RENDER writes it?):
#   1. apply C3's batch shape (c3/way1-nftables/apply.sh:27-40; since C3 4bd04e9 it has the line "VXLAN over IPv6
#      not in use" when there is no IPv6 peer, as for our intent), with its own "1001 1002" -> "1001, 1002"
#      conversion, :10) for vtep-a's peer, in namespace c4-probe;
#   2. list it with "nft -s" and "nft -j -s";
#   3. compare the JSON (without metainfo and handles, as PLAN does: c4/live.py _strip_nft) with render_nft() for
#      the real intent with access-policy/allowed-vni set to the same VNIs (render_nft only; no CHECK, no files).
# Run inside the network container from the repo root: docker exec teras-c4 sh c4/tests/probe_nft_single_vni.sh
# Every command is printed ("+ ...") before it runs, with its exit code after it. Writes only /tmp/c4-vni.nft
# (removed at the end) and the c4-probe namespace (deleted at the end).
set -u
NS=c4-probe
PEER=10.62.255.2                      # vtep-a's peer, as C3 writes it for vtep-a (way1:59)
export PYTHONDONTWRITEBYTECODE=1
cmd() { echo "+ $*"; "$@"; echo "  (exit=$?)"; }

if ip netns list | grep -q "^$NS\b"; then echo "STOP: namespace $NS already exists"; exit 2; fi
cmd ip netns add "$NS"
rc=0
for VNIS in "1001" "1001 1002 1003" "1003 1001 1002"; do
    echo
    echo "## ALLOWED_VNIS=\"$VNIS\""
    vni_set=$(echo "$VNIS" | sed 's/ /, /g')              # the same conversion as c3/way1-nftables/apply.sh:10
    cat > /tmp/c4-vni.nft <<NFT
add table inet c3_underlay
flush table inet c3_underlay
table inet c3_underlay {
    chain input {
        type filter hook input priority 0; policy accept;
        udp dport 4789 ip saddr != $PEER counter drop comment "c3: VXLAN from unknown VTEP"
        udp dport 4789 meta nfproto ipv6 counter drop comment "c3: VXLAN over IPv6 not in use"
        udp dport 4789 @th,96,24 != { $vni_set } counter drop comment "c3: unknown VNI"
    }
}
NFT
    echo "  batch (C3's shape, in $NS):"; sed 's/^/  | /' /tmp/c4-vni.nft
    cmd ip netns exec "$NS" nft -f /tmp/c4-vni.nft
    cmd ip netns exec "$NS" nft -s list table inet c3_underlay
    echo "+ ip netns exec $NS nft -j -s list table inet c3_underlay  (compared with render_nft, allowed-vni [$vni_set])"
    ip netns exec "$NS" nft -j -s list table inet c3_underlay | python3 -c '
import json, sys
sys.path.insert(0, "c4"); sys.path.insert(0, "c1")
import live, render
from validate import load_yaml
vnis = [int(v) for v in sys.argv[1].split()]
data = load_yaml("c1/intent/teras-hub.yaml")
data["access-policy"]["allowed-vni"] = vnis
want = render.render_nft(data)["vtep-a"]["nftables"]
have = live._strip_nft(json.load(sys.stdin)["nftables"])
def vni_right(objs):
    for o in objs:
        r = o.get("rule")
        if r and r.get("comment") == "c3: unknown VNI":
            return json.dumps(r["expr"][1]["match"]["right"])
print("  VNI rule right-hand side, live nft -j -s:", vni_right(have))
print("  VNI rule right-hand side, render_nft:    ", vni_right(want))
print("  RESULT:", "EQUAL" if have == want else "DIFFERENT")
sys.exit(0 if have == want else 1)
' "$VNIS"
    r=$?; echo "  (exit=$r)"; [ "$r" -eq 0 ] || rc=1
done
echo
echo "## Clean up"
cmd ip netns del "$NS"
cmd rm -f /tmp/c4-vni.nft
echo "+ ip netns list | wc -l"; ip netns list | wc -l
exit "$rc"
