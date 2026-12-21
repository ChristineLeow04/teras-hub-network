#!/usr/bin/env bash
# C4 M6 test: the DRIFT stage on the live network, where nothing has drifted. It changes NOTHING in the network (hand
# changes are made only by c4/tests/test_plan_drift.sh, which also runs DRIFT on each of them). Host side (Git Bash, or
# any bash with Docker), with the network container running (c4/bootstrap.sh) and c1/intent + c1/yang committed:
#   bash c4/tests/test_drift_live.sh            (CONTAINER=<name> for another container)
#
#   1. "bash c4/pipeline.sh drift" on the converged network: exit 0, the header "-- DRIFT:" and "DRIFT  intent
#      c1/intent/teras-hub.yaml @ <commit>", the counts line "Drift: 0 to create, ...", "DRIFT: none"; CHECK and
#      RENDER ran first.
#   2. Report only, no plan.json: with no saved plan.json, DRIFT writes none; with one saved by "plan", DRIFT leaves it
#      byte for byte as it was (so a reviewed plan is never replaced by DRIFT).
#   3. The committed intent only (the same guard as APPLY, design 2): refused (exit 1) BEFORE CHECK when INTENT_CLEAN
#      is no, when COMMIT is missing (run.sh started without pipeline.sh), and when INTENT is a test file.
#   4. Could not run (exit 2): no network container; the pipeline lock held by another process for more than 10 s.
#   5. The live state is identical before and after all of the above (OVS fail mode, ports, flows, nft, links,
#      addresses, routes in every namespace).
# Writes only in c4/build/. Exit code: 0 if all passed, 1 if any failed, 2 if it could not start.
set -u
cd "$(dirname "$0")/../.." || exit 2
export MSYS_NO_PATHCONV=1
C=${CONTAINER:-teras-c4}
PASS=0
FAIL=0
ok()   { PASS=$((PASS + 1)); echo "PASS $1"; }
bad()  { FAIL=$((FAIL + 1)); echo "FAIL $1"; }
show() { printf '%s\n' "$1" | sed 's/^/    | /'; }
has()  { printf '%s\n' "$1" | grep -qF -- "$2"; }

docker exec "$C" true 2>/dev/null || { echo "ERROR: container $C is not running (bash c4/bootstrap.sh)"; exit 2; }
if [ -n "$(git status --porcelain -- c1/intent c1/yang)" ]; then
    echo "ERROR: c1/intent or c1/yang has uncommitted changes: DRIFT would refuse (commit them first)"; exit 2
fi
commit=$(git rev-parse --short HEAD)

snapshot() {   # the same live-state snapshot as test_plan_live.sh and test_apply_live.sh
    docker exec "$C" sh -c '
        for v in vtep-a vtep-b; do
            export OVS_RUNDIR=/var/run/c3-ovs/$v
            echo "== $v fail-mode: $(ovs-vsctl get-fail-mode ovs-iot) ports: $(ovs-vsctl list-ports ovs-iot | tr "\n" " ")"
            echo "== $v flows"; ovs-ofctl -O OpenFlow13 --no-stats dump-flows ovs-iot
            echo "== $v nft";   ip netns exec $v nft -s list ruleset
        done
        for n in $(ip netns list | cut -d" " -f1 | sort); do
            echo "== $n"; ip -n $n -br link show; ip -n $n -br -4 addr show; ip -n $n route show
        done' 2>&1
}

before=$(snapshot)
case "$before" in
    *"== vtep-a fail-mode: secure"*"== vtep-b fail-mode: secure"*) ;;
    *) echo "ERROR: the snapshot does not show the live network with C3 Way 2"; exit 2 ;;
esac

# 1. No drift.
echo "## 1. drift on the converged network"
rm -f c4/build/plan.json
echo "  \$ rm -f c4/build/plan.json; bash c4/pipeline.sh drift"
out=$(bash c4/pipeline.sh drift 2>&1); rc=$?
show "$out"
if [ "$rc" -eq 0 ] && has "$out" "== C4 pipeline: stage drift" && has "$out" "CHECK OK: c1/intent/teras-hub.yaml" \
   && has "$out" "RENDER OK: c1/intent/teras-hub.yaml" && has "$out" "-- DRIFT: c4/build/ against the live network (read-only)" \
   && has "$out" "DRIFT  intent c1/intent/teras-hub.yaml @ $commit" && has "$out" "DRIFT: none." \
   && has "$out" "Drift: 0 to create, 0 to update, 0 to delete, 0 unexpected." && ! has "$out" "Plan: " \
   && ! printf '%s\n' "$out" | grep -qE '^  [-+~!] '; then
    ok "1. no drift: CHECK, RENDER, then DRIFT under its header; 'Drift: 0 to create, ...', 'DRIFT: none' (exit 0)"
else
    bad "1. no drift: exit $rc"
fi

# 2. No plan.json.
echo
echo "## 2. report only: no plan.json written, a saved one left as it is"
[ ! -f c4/build/plan.json ] && ok "2a. no plan.json after drift" || bad "2a. drift wrote c4/build/plan.json"
echo "  \$ bash c4/pipeline.sh plan; sha256sum c4/build/plan.json; bash c4/pipeline.sh drift; sha256sum c4/build/plan.json"
bash c4/pipeline.sh plan >/dev/null 2>&1
h1=$(sha256sum c4/build/plan.json 2>/dev/null | cut -d' ' -f1)
out=$(bash c4/pipeline.sh drift 2>&1); rc=$?
h2=$(sha256sum c4/build/plan.json 2>/dev/null | cut -d' ' -f1)
echo "    | before drift: ${h1:-none}"
echo "    | after drift:  ${h2:-none}"
[ -n "$h1" ] && [ "$h1" = "$h2" ] && [ "$rc" -eq 0 ] \
    && ok "2b. a plan.json saved by plan is byte for byte the same after drift (exit 0)" \
    || bad "2b. saved plan.json changed or missing (drift exit $rc)"
rm -f c4/build/plan.json

# 3. The committed-intent guard.
echo
echo "## 3. committed intent only (guard)"
guard_case() {  # guard_case <name> <command> <expected reason text>
    echo "  \$ $2"
    out=$(eval "$2" 2>&1); rc=$?
    show "$out"
    if [ "$rc" -eq 1 ] && has "$out" "DRIFT REFUSED (exit 1): committed-intent guard" && has "$out" "$3" \
       && ! has "$out" "-- CHECK"; then
        ok "3. guard: $1: refused before CHECK (exit 1)"
    else
        bad "3. guard: $1: exit $rc"
    fi
}
guard_case "INTENT_CLEAN=no" \
    "docker exec -w /workspace -e COMMIT=$commit -e INTENT_CLEAN=no $C sh c4/run.sh drift" "INTENT_CLEAN is no"
guard_case "no COMMIT (run.sh without pipeline.sh)" \
    "docker exec -w /workspace $C sh c4/run.sh drift" "COMMIT is missing"
guard_case "a test intent" \
    "INTENT=c1/tests/bad-fail-mode-standalone.yaml bash c4/pipeline.sh drift" "INTENT is c1/tests/bad-fail-mode-standalone.yaml"

# 4. Could not run.
echo
echo "## 4. could not run (exit 2)"
echo "  \$ CONTAINER=c4-no-such-container bash c4/pipeline.sh drift"
out=$(CONTAINER=c4-no-such-container bash c4/pipeline.sh drift 2>&1); rc=$?
show "$out"
[ "$rc" -eq 2 ] && has "$out" "network container c4-no-such-container is not running" \
    && ok "4a. no network container: exit 2" || bad "4a. no network container: exit $rc"
echo "  (another process in $C holds c4/build/.pipeline.lock for 40 s)"
docker exec -d -w /workspace "$C" python3 -c "import fcntl,time; f=open('c4/build/.pipeline.lock','a'); fcntl.flock(f, fcntl.LOCK_EX); time.sleep(40)"
sleep 2
echo "  \$ bash c4/pipeline.sh drift"
start=$(date +%s)
out=$(bash c4/pipeline.sh drift 2>&1); rc=$?
took=$(( $(date +%s) - start ))
show "$out"
if [ "$rc" -eq 2 ] && [ "$took" -ge 10 ] && has "$out" "another pipeline run holds c4/build/.pipeline.lock"; then
    ok "4b. lock held elsewhere: drift waits, then exits 2 after ${took} s"
else
    bad "4b. lock held elsewhere: drift exit $rc after ${took} s"
fi
while docker exec "$C" sh -c "ps | grep -v grep | grep -q 'time.sleep(40)'"; do sleep 1; done   # holder finished

# 5. Live state unchanged.
echo
after=$(snapshot)
if [ "$before" = "$after" ]; then
    ok "5. live state identical before and after ($(printf '%s\n' "$before" | wc -l) lines)"
else
    bad "5. live state changed"; diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") | sed 's/^/    | /'
fi

echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]
