#!/bin/sh
# C4 M4 probe: what "ip route replace" replaces. PLAN's write commands rely on two kernel behaviours:
#   A. "route replace DST via NEW" (no metric) when "DST via OLD" exists: the old route is REPLACED (the key is the
#      destination and metric, not the gateway), so PLAN gives the matching "- delete" no command (a "route del" of
#      the old route would then fail: no such route).
#   B. "route replace DST via GW metric 250" when "DST via GW metric 200" exists: a SECOND route is added (another
#      metric is another key), so a metric change is "replace with the new metric, then del the old one" (design Q6;
#      the same behaviour c2/setup_underlay.sh:63-69 relies on to install metric 100 and 200 side by side).
#   C. the same as A with a metric: "replace DST via NEW metric 100" replaces "DST via OLD metric 100".
#   D. paths swapped (r1 100 -> 200, r2 200 -> 100), with exactly the commands PLAN gives for it: the two replaces
#      only ("replace via r2 metric 100", then "replace via r1 metric 200"); each replace removes the other path's old
#      route, so the end state is right with no "route del", and a del of an old route would fail.
# Runs in a THROWAWAY namespace inside a THROWAWAY container (not teras-c4), from the host:
#   MSYS_NO_PATHCONV=1 docker run --rm --privileged --network none -v "$(pwd -W):/workspace:ro" -w /workspace \
#       teras-hub-runner:1 sh c4/tests/probe_route_replace.sh
# Every command is printed ("+ ...") with its exit code. Exit 0 if A, B and C behave as described, else 1.
set -u
NS=c4-probe
cmd() { echo "+ $*"; "$@" 2>&1; echo "  (exit=$?)"; }
routes() { echo "+ ip -n $NS route show $1"; ip -n "$NS" route show "$1" | sed 's/^/  | /'; }
rc=0
check() {  # check <name> <expected route list, one per line> <destination>
    got=$(ip -n "$NS" route show "$3" | sed 's/ *$//')
    if [ "$got" = "$2" ]; then echo "  RESULT $1: as expected"; else echo "  RESULT $1: DIFFERENT (expected: $2)"; rc=1; fi
}
cmd ip netns add "$NS"
cmd ip -n "$NS" link add d0 type dummy
cmd ip -n "$NS" addr add 10.99.0.1/24 dev d0
cmd ip -n "$NS" link set d0 up

echo; echo "## A. replace without a metric, other gateway"
cmd ip -n "$NS" route add 10.62.255.9/32 via 10.99.0.2
cmd ip -n "$NS" route replace 10.62.255.9/32 via 10.99.0.3
routes 10.62.255.9/32
check A "10.62.255.9 via 10.99.0.3 dev d0" 10.62.255.9/32
echo "  (the next command is expected to fail: it shows why PLAN gives that delete no command)"
cmd ip -n "$NS" route del 10.62.255.9/32 via 10.99.0.2

echo; echo "## B. replace with another metric, same gateway"
cmd ip -n "$NS" route add 10.62.255.8/32 via 10.99.0.3 metric 200
cmd ip -n "$NS" route replace 10.62.255.8/32 via 10.99.0.3 metric 250
routes 10.62.255.8/32
check B "10.62.255.8 via 10.99.0.3 dev d0 metric 200
10.62.255.8 via 10.99.0.3 dev d0 metric 250" 10.62.255.8/32
cmd ip -n "$NS" route del 10.62.255.8/32 via 10.99.0.3 metric 200
routes 10.62.255.8/32
check "B (after del of metric 200)" "10.62.255.8 via 10.99.0.3 dev d0 metric 250" 10.62.255.8/32

echo; echo "## C. replace with the same metric, other gateway"
cmd ip -n "$NS" route add 10.62.255.7/32 via 10.99.0.2 metric 100
cmd ip -n "$NS" route replace 10.62.255.7/32 via 10.99.0.3 metric 100
routes 10.62.255.7/32
check C "10.62.255.7 via 10.99.0.3 dev d0 metric 100" 10.62.255.7/32

echo; echo "## D. paths swapped: PLAN's two route replaces, no route del"
cmd ip -n "$NS" route add 10.62.255.6/32 via 10.99.0.2 metric 100
cmd ip -n "$NS" route add 10.62.255.6/32 via 10.99.0.3 metric 200
routes 10.62.255.6/32
cmd ip -n "$NS" route replace 10.62.255.6/32 via 10.99.0.3 metric 100
cmd ip -n "$NS" route replace 10.62.255.6/32 via 10.99.0.2 metric 200
routes 10.62.255.6/32
check D "10.62.255.6 via 10.99.0.3 dev d0 metric 100
10.62.255.6 via 10.99.0.2 dev d0 metric 200" 10.62.255.6/32
echo "  (the next command is expected to fail: the old route via 10.99.0.2 metric 100 is already gone)"
cmd ip -n "$NS" route del 10.62.255.6/32 via 10.99.0.2 metric 100

echo; echo "## Clean up"
cmd ip netns del "$NS"
exit "$rc"
