#!/bin/sh
# C4 M10a check (VERIFY runs it; c4/tests/run_all.sh too): IPv6 works inside each tenant that has IPv6 in the intent
# (CLAUDE.md "IPv6 dual-stack", tenant-only half). For each such tenant, every host pings every other host of the
# tenant on its ipv6-address (ping -c 2 -W 1). It does NOT show which host answered: startup and research share
# their addresses, so that is c4/tests/test_isolation.sh's job.
# Run inside the network container (teras-c4), from the repo root, after IPv6 DAD has finished (VERIFY waits for it):
#   sh c4/tests/test_ipv6_tenants.sh                 (INTENT=<file> for another intent)
# Hosts come from the intent (c4/tests/tenant_hosts.py). Writes nothing (a ping only fills the neighbour cache).
# Exit code: 0 if every ping worked and there was at least one, 1 otherwise, 2 if it could not run.
PASS=0
FAIL=0
HOSTS=$(python3 c4/tests/tenant_hosts.py) || { echo "ERROR: cannot read the hosts from the intent"; exit 2; }

echo "Tenant hosts with IPv6 (from the intent: tenant, host, interface, IPv4, IPv6):"
printf '%s\n' "$HOSTS" | awk '$5 != "-"' | sed 's/^/  /'
echo "Tenants without IPv6 (not tested here): $(printf '%s\n' "$HOSTS" | awk '$5 == "-" {print $1}' | sort -u | tr '\n' ' ')"
echo

pairs=$(printf '%s\n' "$HOSTS" | awk '$5 != "-" {t[NR]=$1; h[NR]=$2; a[NR]=$5}
    END {for (i in t) for (j in t) if (i != j && t[i] == t[j]) print t[i], h[i], h[j], a[j]}' | sort)
while read -r tenant from to addr; do
    [ -n "$tenant" ] || continue
    echo "\$ ip netns exec $from ping -c 2 -W 1 $addr"
    out=$(ip netns exec "$from" ping -c 2 -W 1 "$addr" 2>&1); rc=$?
    printf '%s\n' "$out" | tail -n 2 | sed 's/^/    | /'
    if [ "$rc" -eq 0 ]; then
        PASS=$((PASS + 1)); echo "PASS $tenant: $from -> $to ($addr) over IPv6"
    else
        FAIL=$((FAIL + 1)); echo "FAIL $tenant: $from -> $to ($addr) over IPv6 (ping exit $rc)"
    fi
done <<EOF
$pairs
EOF

if [ $((PASS + FAIL)) -eq 0 ]; then
    FAIL=1; echo "FAIL no tenant has two hosts with IPv6 in the intent: nothing was tested"
fi
echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]
