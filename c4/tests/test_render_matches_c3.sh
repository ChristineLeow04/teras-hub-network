#!/usr/bin/env bash
# C4 M3 test (design N13, P3): C4's comparison-only copies of C3's flows and nft rules equal what C3's own
# script wrote. READ-ONLY. Host side (Git Bash, or any bash with Docker), with the network container running:
#   bash c4/tests/test_render_matches_c3.sh            (CONTAINER=<name> for another container)
#
# The live C3 area in the container was written by C3's command "STATEFUL=1 sh c3/way2-openflow/apply.sh"
# (c4/bootstrap.sh step 3). This test does not run C3's script again; it compares with what it wrote:
#   1. RENDER the real intent into c4/build/test-matches/.
#   2. On each VTEP: "ovs-ofctl -O OpenFlow13 diff-flows ovs-iot <rendered ovs-iot.flows>" exits 0 (equal).
#   3. On each VTEP: "nft -j -s list table inet c3_underlay", without metainfo and handle fields, equals the
#      rendered nft/<vtep>.c3_underlay.json. (Compared here with its own few lines of Python, not with plan.py.)
#   4. C3_POLICY_ENV_SUPPORTED in c4/constants.py agrees with whether c3/way2-openflow/apply.sh reads POLICY_ENV.
# Exit code: 0 if all passed, 1 if any failed, 2 if it could not run.
set -u
cd "$(dirname "$0")/../.." || exit 2
export MSYS_NO_PATHCONV=1
C=${CONTAINER:-teras-c4}
T=c4/build/test-matches
PASS=0
FAIL=0
ok()   { PASS=$((PASS + 1)); echo "PASS $1"; }
bad()  { FAIL=$((FAIL + 1)); echo "FAIL $1"; }
show() { printf '%s\n' "$1" | sed 's/^/    | /'; }
inside() { docker exec -w /workspace "$C" sh -c "export PYTHONDONTWRITEBYTECODE=1; $1"; }

docker exec "$C" true 2>/dev/null || { echo "ERROR: container $C is not running (bash c4/bootstrap.sh)"; exit 2; }
inside "rm -rf $T && python3 c4/render.py c1/intent/teras-hub.yaml $T" > /dev/null \
    || { echo "ERROR: RENDER of the real intent failed"; exit 2; }
echo "Rendered $T/ovs-iot.flows:"
show "$(cat "$T/ovs-iot.flows")"

for v in vtep-a vtep-b; do
    out=$(inside "OVS_RUNDIR=/var/run/c3-ovs/$v ovs-ofctl -O OpenFlow13 diff-flows ovs-iot $T/ovs-iot.flows" 2>&1); rc=$?
    if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
        ok "$v: live flows equal the rendered ovs-iot.flows (diff-flows exit 0, no output)"
    else
        bad "$v: diff-flows exit $rc (- = only in the switch, + = only in the rendered file)"; show "$out"
    fi
    out=$(inside "ip netns exec $v nft -j -s list table inet c3_underlay | python3 -c '
import json, sys
live = [{k: {f: x for f, x in b.items() if f != \"handle\"} for k, b in o.items()}
        for o in json.load(sys.stdin)[\"nftables\"] if \"metainfo\" not in o]
want = json.load(open(\"$T/nft/$v.c3_underlay.json\"))[\"nftables\"]
print(\"EQUAL\" if live == want else \"DIFFERENT\")
print(\"objects: live %d, rendered %d\" % (len(live), len(want)))
if live != want:
    print(\"live:    \", json.dumps(live, sort_keys=True))
    print(\"rendered:\", json.dumps(want, sort_keys=True))
'" 2>&1)
    case "$out" in
        EQUAL*) ok "$v: live nft table inet c3_underlay (JSON, no handles) equals nft/$v.c3_underlay.json" ;;
        *) bad "$v: nft table differs from the rendered file" ;;
    esac
    show "$out"
done

if grep -q POLICY_ENV c3/way2-openflow/apply.sh; then c3_reads=True; else c3_reads=False; fi
setting=$(inside "python3 -c 'import sys; sys.path.insert(0, \"c4\"); import constants; print(constants.C3_POLICY_ENV_SUPPORTED)'")
if [ "$setting" = "$c3_reads" ]; then
    ok "C3_POLICY_ENV_SUPPORTED = $setting, and c3/way2-openflow/apply.sh reads POLICY_ENV: $c3_reads"
else
    bad "C3_POLICY_ENV_SUPPORTED = $setting, but c3/way2-openflow/apply.sh reads POLICY_ENV: $c3_reads (flip the setting in its own commit)"
fi

echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]
