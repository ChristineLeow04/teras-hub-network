#!/bin/sh
# C4 M10a check (VERIFY runs it; c4/tests/run_all.sh too): tenants that share addresses stay apart, over IPv4 and IPv6.
# startup and research both use 10.62.10.11/.12 and fd00:4962:10::11/::12, so a ping that works proves nothing about
# isolation: the answer could come from the other tenant's host. This test checks WHO answered: for each host H, each
# other host P of H's tenant, and each family (4, 6), where a host of ANOTHER tenant has P's address (the "twin"):
#   - P's MAC and every twin's MAC are read (ip -j link show) and must differ (else nothing can be proven: FAIL);
#   - tcpdump on H's interface captures the echo replies from P's address while H pings it (ping -c 2 -W 1);
#   - PASS only if the ping works, at least one reply was captured, and EVERY reply's source MAC is P's MAC
#     (so none came from a twin in the other tenant).
# Method chosen at M10a step 0 (a throwaway container built by C2's scripts): the reply source MAC is read from the
# wire; nothing is changed (no neighbour flush). Before M10a no test showed this, not even for IPv4.
# Run inside the network container (teras-c4), from the repo root, after IPv6 DAD has finished (VERIFY waits for it):
#   sh c4/tests/test_isolation.sh                 (INTENT=<file> for another intent)
# Hosts come from the intent (c4/tests/tenant_hosts.py). Writes nothing except a temporary capture file in /tmp.
# Exit code: 0 if every case passed and there was at least one, 1 otherwise, 2 if it could not run.
PASS=0
FAIL=0
HOSTS=$(python3 c4/tests/tenant_hosts.py) || { echo "ERROR: cannot read the hosts from the intent"; exit 2; }
command -v tcpdump >/dev/null 2>&1 || { echo "ERROR: tcpdump not found"; exit 2; }
CAP=$(mktemp) || exit 2
trap 'rm -f "$CAP"' EXIT

mac() {  # mac <namespace> <interface>: its MAC address
    ip -n "$1" -j link show "$2" 2>/dev/null | sed -n 's/.*"address":"\([^"]*\)".*/\1/p'
}

echo "Tenant hosts (from the intent: tenant, host, interface, IPv4, IPv6):"
printf '%s\n' "$HOSTS" | sed 's/^/  /'
echo

# Cases: family, tenant, H, H's interface, P, P's interface, P's address, then the twins as host:interface ... .
cases=$(printf '%s\n' "$HOSTS" | awk '
    {t[NR]=$1; h[NR]=$2; d[NR]=$3; a4[NR]=$4; a6[NR]=$5}
    END {
        for (fam = 4; fam <= 6; fam += 2)
            for (i = 1; i <= NR; i++) for (j = 1; j <= NR; j++) {
                if (i == j || t[i] != t[j]) continue
                addr = (fam == 4) ? a4[j] : a6[j]
                if (addr == "-") continue
                twins = ""
                for (k = 1; k <= NR; k++) {
                    other = (fam == 4) ? a4[k] : a6[k]
                    if (t[k] != t[j] && other == addr) twins = twins " " h[k] ":" d[k]
                }
                if (twins != "") print fam, t[i], h[i], d[i], h[j], d[j], addr twins
            }
    }')

while read -r fam tenant h hdev p pdev addr twins; do
    [ -n "$fam" ] || continue
    name="IPv$fam $tenant: $h -> $p ($addr)"
    pmac=$(mac "$p" "$pdev")
    tmacs=""
    for tw in $twins; do tmacs="$tmacs ${tw%%:*}/${tw#*:}=$(mac "${tw%%:*}" "${tw#*:}")"; done
    echo "## $name; twin(s) in another tenant:$tmacs"
    echo "  $p/$pdev MAC: $pmac"
    same=no
    for tm in $tmacs; do [ "${tm#*=}" = "$pmac" ] && same=yes; done
    if [ -z "$pmac" ] || [ "$same" = yes ]; then
        FAIL=$((FAIL + 1)); echo "FAIL $name: cannot tell the hosts apart (MAC '$pmac', twins:$tmacs)"; continue
    fi
    if [ "$fam" = 4 ]; then filt="icmp[icmptype] = icmp-echoreply and src host $addr"
    else filt="icmp6 and ip6[40] = 129 and src host $addr"; fi
    echo "  \$ ip netns exec $h tcpdump -i $hdev -e -n -l -c 2 '$filt'   (in the background, up to 8 s)"
    ip netns exec "$h" timeout 8 tcpdump -i "$hdev" -e -n -l -c 2 "$filt" > "$CAP" 2>/dev/null &
    tpid=$!
    sleep 1
    echo "  \$ ip netns exec $h ping -c 2 -W 1 $addr"
    ip netns exec "$h" ping -c 2 -W 1 "$addr" >/dev/null 2>&1; prc=$?
    wait "$tpid"
    sed 's/^/    | /' "$CAP"
    srcs=$(awk '{print $2}' "$CAP" | sort -u | tr '\n' ' ')
    n=$(grep -c . "$CAP")
    if [ "$prc" -eq 0 ] && [ "$n" -gt 0 ] && [ "$srcs" = "$pmac " ]; then
        PASS=$((PASS + 1)); echo "PASS $name: $n reply(ies), all from $p's MAC $pmac (not from:$tmacs)"
    else
        FAIL=$((FAIL + 1)); echo "FAIL $name: ping exit $prc, $n reply(ies) captured, source MAC(s): ${srcs:-none} (expected only $pmac)"
    fi
done <<EOF
$cases
EOF

if [ $((PASS + FAIL)) -eq 0 ]; then
    FAIL=1; echo "FAIL no two tenants share an address in the intent: nothing to prove"
fi
echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]
