#!/usr/bin/env bash
# C4 M4 test: APPLY on the live network when nothing needs to change, and every way APPLY refuses. It writes NOTHING
# to the network (every apply here must find nothing to apply or refuse). Host side (Git Bash, or any bash with
# Docker), with the network container running (c4/bootstrap.sh) and c1/intent + c1/yang committed:
#   bash c4/tests/test_apply_live.sh            (CONTAINER=<name> for another container)
#
#   1. Second run makes no changes: "bash c4/pipeline.sh apply" twice on the converged network. Each: exit 0,
#      "nothing to apply", no write command, C3's script NOT called, "next: bash c4/pipeline.sh verify".
#      Proof that C3's script did not run: the nft rule handles in inet c3_underlay are the same before and after
#      (C3's script flushes and re-adds the rules, which gives them new handles and resets their counters), and the
#      counters did not go back. (OVS flow durations are printed too, but they prove nothing here: C3's
#      "replace-flows" keeps flows that do not change.)
#   2. apply --reviewed:
#      a. no saved plan.json: refused (exit 1);
#      b. "plan" then "apply --reviewed": the new plan equals the saved one, nothing to apply (exit 0), plan.json
#         removed;
#      c. "plan", then the saved c4/build/plan.json is edited (its "unchanged" count, as if the network had changed
#         since PLAN; c4/build/ is the pipeline's own folder, nothing in the network is changed), then
#         "apply --reviewed": refused (exit 1), "network or intent changed since PLAN, run plan again".
#   3. The committed-intent guard (design 2): refused (exit 1) BEFORE CHECK when INTENT_CLEAN is no, when COMMIT is
#      missing (run.sh started without pipeline.sh), and when INTENT is a test file.
#   4. The live state is identical before and after all of the above (OVS fail mode, ports, flows, nft, links,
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
    echo "ERROR: c1/intent or c1/yang has uncommitted changes: APPLY would refuse (commit them first)"; exit 2
fi

snapshot() {   # the same live-state snapshot as test_plan_live.sh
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
nft_rules() {  # every rule of inet c3_underlay on both VTEPs with its handle and counter
    docker exec "$C" sh -c 'for v in vtep-a vtep-b; do ip netns exec $v nft -a list table inet c3_underlay | grep -E "comment|policy" | sed "s/^[[:space:]]*/$v: /"; done' 2>&1
}
handles() { printf '%s\n' "$1" | sed -E 's/counter packets [0-9]+ bytes [0-9]+ //'; }
packets() { printf '%s\n' "$1" | sed -nE 's/.*counter packets ([0-9]+) .*/\1/p'; }
durations() { docker exec "$C" sh -c 'for v in vtep-a vtep-b; do OVS_RUNDIR=/var/run/c3-ovs/$v ovs-ofctl -O OpenFlow13 dump-flows ovs-iot | sed -nE "s/.*duration=([0-9.]+)s.*(priority=[^ ]*).*/$v \2 duration=\1s/p"; done' 2>&1; }

before=$(snapshot)
case "$before" in
    *"== vtep-a fail-mode: secure"*"== vtep-b fail-mode: secure"*) ;;
    *) echo "ERROR: the snapshot does not show the live network with C3 Way 2"; exit 2 ;;
esac
out=$(bash c4/pipeline.sh plan 2>&1); rc=$?
if [ "$rc" -ne 0 ]; then echo "ERROR: PLAN is not empty before the test (exit $rc): nothing was run"; show "$out"; exit 2; fi

# 1. Second run makes no changes.
echo "## 1. apply twice on the converged network"
rules_before=$(nft_rules); dur_before=$(durations)
echo "  nft rules (handle, counter) before:"; show "$rules_before"
echo "  OVS flow durations before:"; show "$dur_before"
for n in 1 2; do
    echo "  \$ bash c4/pipeline.sh apply      (run $n)"
    out=$(bash c4/pipeline.sh apply 2>&1); rc=$?
    show "$(printf '%s\n' "$out" | sed -n '/^-- APPLY/,$p')"
    if [ "$rc" -eq 0 ] && has "$out" "APPLY: nothing to apply (no write command run)." \
       && ! printf '%s\n' "$out" | grep -qE '^\[[0-9]+/[0-9]+\]' && ! has "$out" "sh c3/way2-openflow/apply.sh" \
       && has "$out" "next: bash c4/pipeline.sh verify"; then
        ok "apply run $n: nothing to apply, no write command, C3's script not called (exit 0)"
    else
        bad "apply run $n: exit $rc (expected 0, nothing to apply)"
    fi
done
rules_after=$(nft_rules); dur_after=$(durations)
echo "  nft rules (handle, counter) after:"; show "$rules_after"
echo "  OVS flow durations after:"; show "$dur_after"
if [ "$(handles "$rules_before")" = "$(handles "$rules_after")" ]; then
    ok "nft rule handles unchanged: C3's script did not run (it would flush and re-add the rules)"
else
    bad "nft rule handles changed"; diff <(handles "$rules_before") <(handles "$rules_after") | sed 's/^/    | /'
fi
back=no
paste <(packets "$rules_before") <(packets "$rules_after") | while read -r a b; do [ "$b" -ge "$a" ] || echo x; done | grep -q x && back=yes
[ "$back" = no ] && ok "nft counters did not go back (no reset)" || bad "an nft counter went back (reset)"

# 2. apply --reviewed.
echo
echo "## 2. apply --reviewed"
rm -f c4/build/plan.json
echo "  \$ rm -f c4/build/plan.json; bash c4/pipeline.sh apply --reviewed"
out=$(bash c4/pipeline.sh apply --reviewed 2>&1); rc=$?
show "$(printf '%s\n' "$out" | sed -n '/^APPLY REFUSED/,$p')"
[ "$rc" -eq 1 ] && has "$out" "--reviewed, but there is no saved c4/build/plan.json" \
    && ok "2a. --reviewed without a saved plan: refused (exit 1)" || bad "2a. --reviewed without a saved plan: exit $rc"

echo "  \$ bash c4/pipeline.sh plan; bash c4/pipeline.sh apply --reviewed"
bash c4/pipeline.sh plan >/dev/null 2>&1
saved=$([ -f c4/build/plan.json ] && echo yes || echo no)
out=$(bash c4/pipeline.sh apply --reviewed 2>&1); rc=$?
show "$(printf '%s\n' "$out" | sed -n '/^--reviewed:/,$p')"
[ "$saved" = yes ] && [ "$rc" -eq 0 ] && has "$out" "--reviewed: the new plan equals the reviewed c4/build/plan.json" \
    && has "$out" "APPLY: nothing to apply" && [ ! -f c4/build/plan.json ] \
    && ok "2b. --reviewed with the same plan: applied (nothing to apply), plan.json removed (exit 0)" \
    || bad "2b. --reviewed with the same plan: exit $rc, plan.json saved=$saved"

echo "  \$ bash c4/pipeline.sh plan; (edit c4/build/plan.json: \"unchanged\" + 1); bash c4/pipeline.sh apply --reviewed"
bash c4/pipeline.sh plan >/dev/null 2>&1
docker exec -w /workspace "$C" python3 -c '
import json
p = "c4/build/plan.json"
d = json.load(open(p)); d["unchanged"] += 1
open(p, "w").write(json.dumps(d, indent=2, sort_keys=True) + "\n")'
out=$(bash c4/pipeline.sh apply --reviewed 2>&1); rc=$?
show "$(printf '%s\n' "$out" | sed -n '/^APPLY REFUSED/,$p')"
[ "$rc" -eq 1 ] && has "$out" "network or intent changed since PLAN, run plan again" && has "$out" "unchanged: saved" \
    && ok "2c. --reviewed with a stale saved plan: refused (exit 1)" || bad "2c. --reviewed with a stale saved plan: exit $rc"
rm -f c4/build/plan.json

# 3. The committed-intent guard.
echo
echo "## 3. committed-intent guard"
commit=$(git rev-parse --short HEAD)
guard_case() {  # guard_case <name> <command> <expected reason text>
    echo "  \$ $2"
    out=$(eval "$2" 2>&1); rc=$?
    show "$out"
    if [ "$rc" -eq 1 ] && has "$out" "APPLY REFUSED (exit 1): committed-intent guard" && has "$out" "$3" \
       && ! has "$out" "-- CHECK"; then
        ok "guard: $1: refused before CHECK (exit 1)"
    else
        bad "guard: $1: exit $rc"
    fi
}
guard_case "INTENT_CLEAN=no" \
    "docker exec -w /workspace -e COMMIT=$commit -e INTENT_CLEAN=no $C sh c4/run.sh apply" "INTENT_CLEAN is no"
guard_case "no COMMIT (run.sh without pipeline.sh)" \
    "docker exec -w /workspace $C sh c4/run.sh apply" "COMMIT is missing"
guard_case "a test intent" \
    "INTENT=c1/tests/bad-fail-mode-standalone.yaml bash c4/pipeline.sh apply" "INTENT is c1/tests/bad-fail-mode-standalone.yaml"

# 4. Live state unchanged.
echo
after=$(snapshot)
if [ "$before" = "$after" ]; then
    ok "live state identical before and after ($(printf '%s\n' "$before" | wc -l) lines)"
else
    bad "live state changed"; diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") | sed 's/^/    | /'
fi

echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]
