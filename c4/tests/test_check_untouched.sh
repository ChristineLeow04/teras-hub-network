#!/usr/bin/env bash
# C4 M1 test: a rejected intent leaves the live network unchanged.
# Host side (Git Bash, or any bash with Docker), from anywhere in the repo, with the network container
# running (c4/bootstrap.sh). Read-only on the network: it only lists state with docker exec.
#   bash c4/tests/test_check_untouched.sh            (CONTAINER=<name> for another container)
#
# For each bad intent below: snapshot the live state, run "bash c4/pipeline.sh check" with that intent
# (must exit 1), snapshot again, and compare. The snapshot holds, on both VTEPs: the OVS fail mode and
# flows (--no-stats), the nft table inet c3_underlay (-s: rules without counters), the VXLAN devices,
# and the routes in vtep-a, vtep-b, r1 and r2.
# Exit code: 0 if every bad intent was rejected and the snapshots match, 1 otherwise.
set -u
cd "$(dirname "$0")/../.." || exit 2
C=${CONTAINER:-teras-c4}
PASS=0
FAIL=0

snapshot() {
    docker exec "$C" sh -c '
        for v in vtep-a vtep-b; do
            export OVS_RUNDIR=/var/run/c3-ovs/$v
            echo "== $v fail-mode: $(ovs-vsctl get-fail-mode ovs-iot)"
            echo "== $v flows"; ovs-ofctl -O OpenFlow13 --no-stats dump-flows ovs-iot
            echo "== $v nft";   ip netns exec $v nft -s list table inet c3_underlay
            echo "== $v vxlan"; ip -n $v -d -br link show type vxlan
        done
        for n in vtep-a vtep-b r1 r2; do echo "== $n routes"; ip -n $n route show; done' 2>&1
}

for f in c1/tests/bad-fail-mode-standalone.yaml c1/tests/bad-openflow-stateless.yaml \
         c1/tests/bad-backup-metric-not-higher.yaml c1/tests/semantic/bad-paths-shared.yaml; do
    before=$(snapshot)
    out=$(INTENT="$f" bash c4/pipeline.sh check 2>&1); rc=$?
    after=$(snapshot)
    last=$(printf '%s\n' "$out" | tail -n 1)
    case "$before" in   # an empty or error-only snapshot would also be "identical": make sure it is real
        *"== vtep-a fail-mode: secure"*"== vtep-b fail-mode: secure"*"== r2 routes"*) real=yes ;;
        *) real=no ;;
    esac
    if [ "$real" != yes ]; then
        FAIL=$((FAIL + 1)); echo "FAIL $f: the snapshot does not show the live network (is $C running with C3 Way 2?)"
        printf '%s\n' "$before" | head -n 5 | sed 's/^/    | /'
    elif [ "$rc" -ne 1 ]; then
        FAIL=$((FAIL + 1)); echo "FAIL $f: pipeline.sh check exit $rc (expected 1)"
    elif [ "$before" != "$after" ]; then
        FAIL=$((FAIL + 1)); echo "FAIL $f: live state changed"
        diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") | sed 's/^/    | /'
    else
        PASS=$((PASS + 1)); echo "PASS $f: rejected (exit 1), live state identical ($(printf '%s\n' "$before" | wc -l) lines)"
    fi
    echo "    | $last"
done

echo
echo "Live state snapshot (the same before and after every run above):"
printf '%s\n' "$after" | sed 's/^/    | /'
echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]
