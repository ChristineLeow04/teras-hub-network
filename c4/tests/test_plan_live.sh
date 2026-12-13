#!/usr/bin/env bash
# C4 M3 test: PLAN on the live network, READ-ONLY. Host side (Git Bash, or any bash with Docker), with the
# network container running (c4/bootstrap.sh):
#   bash c4/tests/test_plan_live.sh            (CONTAINER=<name> for another container)
#
#   1. bash c4/pipeline.sh plan on the network bootstrap built: exit 0, "0 to create, 0 to update, 0 to delete,
#      0 unexpected", and c4/build/plan.json written. Then the read-only commands PLAN ran (--show-commands).
#   2. Changed intents (written into c4/build/test-plan/, rendered there, planned there; never applied):
#      a. paths swapped (r2 primary 100, r1 backup 200): exactly the 4 VTEP route metrics as "~ update", exit 3.
#      b. TCP 23 added to building-iot: "+ create flow ... tp_dst=23" on both VTEPs, exit 3, and a plan.json in
#         that folder whose C3 call passes POLICY_ENV=/workspace/c4/build/policy.env (C3_POLICY_ENV_SUPPORTED is True
#         since C3 merged the diff; before, this was refused with exit 1).
#      c. implementation nftables (RENDER passes it, PLAN refuses it), exit 1.
#   3. Lock: while another process in the container holds c4/build/.pipeline.lock, PLAN (in the container) and
#      pipeline.sh render (throwaway container) each wait 10 s and exit 2.
#   4. No network container: pipeline.sh plan exits 2.
#   5. The live state is identical before and after all of the above (OVS fail mode, flows, nft, links,
#      addresses, routes in every namespace).
# Writes only in c4/build/ (including the lock file c4/build/.pipeline.lock). Exit code: 0 if all passed, 1 otherwise.
set -u
cd "$(dirname "$0")/../.." || exit 2
export MSYS_NO_PATHCONV=1
C=${CONTAINER:-teras-c4}
T=c4/build/test-plan
PASS=0
FAIL=0
ok()   { PASS=$((PASS + 1)); echo "PASS $1"; }
bad()  { FAIL=$((FAIL + 1)); echo "FAIL $1"; }
show() { printf '%s\n' "$1" | sed 's/^/    | /'; }
inside() { docker exec -w /workspace "$C" sh -c "export PYTHONDONTWRITEBYTECODE=1; $1"; }

docker exec "$C" true 2>/dev/null || { echo "ERROR: container $C is not running (bash c4/bootstrap.sh)"; exit 2; }

snapshot() {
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
    *) echo "ERROR: the snapshot does not show the live network with C3 Way 2"; show "$(printf '%s\n' "$before" | head -n 5)"; exit 2 ;;
esac

# 1. The real intent through the host wrapper.
rm -f c4/build/plan.json
out=$(bash c4/pipeline.sh plan 2>&1); rc=$?
case "$out" in
    *"Plan: 0 to create, 0 to update, 0 to delete, 0 unexpected."*)
        [ "$rc" -eq 0 ] && [ -f c4/build/plan.json ] && ok "real intent: no changes (exit 0), plan.json written" \
            || bad "real intent: exit $rc, plan.json $( [ -f c4/build/plan.json ] && echo present || echo missing)" ;;
    *) bad "real intent: not an empty plan (exit $rc)" ;;
esac
show "$out"
echo "    Read-only commands PLAN ran (python3 c4/plan.py c4/build --show-commands):"
inside "python3 c4/plan.py c4/build --show-commands" | sed -n '/^Read-only commands run:/,$p' | sed 's/^/    | /'

# 2. Changed intents, rendered and planned in their own folders.
inside "rm -rf $T && mkdir -p $T"
mutate() {  # mutate <name> <python statements on d>: write $T/<name>.yaml from the real intent
    docker exec -i -w /workspace "$C" python3 - c1/intent/teras-hub.yaml "$T/$1.yaml" "$2" <<'PY'
import sys, yaml
src, out, code = sys.argv[1:4]
d = yaml.safe_load(open(src))
exec(code)
yaml.safe_dump(d, open(out, "w"), sort_keys=False, default_flow_style=False)
PY
}
plan_of() {  # plan_of <name>: render $T/<name>.yaml into $T/<name>/ and plan it; prints the output, returns PLAN's exit
    inside "python3 c4/render.py $T/$1.yaml $T/$1 > $T/$1.render.log 2>&1 || { cat $T/$1.render.log; exit 9; }
            python3 c4/plan.py $T/$1"
}

mutate swapped '
for p in d["underlay"]["path"]:
    p["role"], p["metric"] = ("backup", 200) if p["name"] == "r1" else ("primary", 100)'
out=$(plan_of swapped); rc=$?
n=$(printf '%s\n' "$out" | grep -c '^  ~ update      route ')
all=$(printf '%s\n' "$out" | grep -c '^  [-+~!] ')
if [ "$rc" -eq 3 ] && [ "$n" -eq 4 ] && [ "$all" -eq 4 ] && \
   printf '%s\n' "$out" | grep -q 'route vtep-a 10.62.255.2/32 via 10.62.0.2  metric 100 -> 200'; then
    ok "paths swapped: exactly 4 route metric updates, exit 3"
else
    bad "paths swapped: exit $rc, $n route updates, $all plan lines (expected 3, 4, 4)"
fi
show "$out"

mutate telnet '
d["access-policy"]["restricted-tenant"][0]["allow"].append({"name": "telnet", "protocol": "tcp", "port": 23})'
out=$(plan_of telnet); rc=$?
flows=$(printf '%s\n' "$out" | grep -c '^  + create      flow vtep-[ab]/ovs-iot  table=1 priority=90,ct_state=+new+trk,tcp,tp_dst=23 ')
if [ "$rc" -eq 3 ] && [ "$flows" -eq 2 ] && [ -e "$T/telnet/plan.json" ] && \
   printf '%s\n' "$out" | grep -qF 'POLICY_ENV=/workspace/c4/build/policy.env'; then
    ok "TCP 23 added: 2 flows to create, PLAN generated successfully, exit 3"
else
    bad "TCP 23 added: exit $rc, $flows flow lines, plan.json $( [ -e "$T/telnet/plan.json" ] && echo present || echo absent)"
fi
show "$out"

mutate nftables 'd["access-policy"]["implementation"] = "nftables"'
out=$(plan_of nftables); rc=$?
if [ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -q 'implementation nftables not supported'; then
    ok "implementation nftables: refused by PLAN, exit 1"
else
    bad "implementation nftables: exit $rc"
fi
show "$out"

# 3. Lock held by another process in teras-c4 (c4/lock.py: flock on c4/build/.pipeline.lock): PLAN in teras-c4 and
#    RENDER in a throwaway container (pipeline.sh render) each wait 10 s, then exit 2: the lock is seen across containers.
docker exec -d -w /workspace "$C" python3 -c "import fcntl,time; f=open('c4/build/.pipeline.lock','a'); fcntl.flock(f, fcntl.LOCK_EX); time.sleep(40)"
sleep 2
start=$(date +%s)
out=$(inside "python3 c4/plan.py c4/build" 2>&1); rc=$?
took=$(( $(date +%s) - start ))
if [ "$rc" -eq 2 ] && [ "$took" -ge 10 ] && printf '%s\n' "$out" | grep -q 'another pipeline run holds c4/build/.pipeline.lock'; then
    ok "lock held elsewhere: PLAN in $C exits 2 after ${took} s"
else
    bad "lock held elsewhere: PLAN in $C exit $rc after ${took} s"
fi
show "$out"
start=$(date +%s)
out=$(bash c4/pipeline.sh render 2>&1); rc=$?
took=$(( $(date +%s) - start ))
if [ "$rc" -eq 2 ] && [ "$took" -ge 10 ] && printf '%s\n' "$out" | grep -q 'another pipeline run holds c4/build/.pipeline.lock'; then
    ok "lock held in $C: pipeline.sh render (throwaway container) exits 2 after ${took} s"
else
    bad "lock held in $C: pipeline.sh render exit $rc after ${took} s"
fi
show "$out"
while docker exec "$C" sh -c "ps | grep -v grep | grep -q 'time.sleep(40)'"; do sleep 1; done   # holder finished

# 4. No network container.
out=$(CONTAINER=c4-no-such-container bash c4/pipeline.sh plan 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "no network container: exit 2" || bad "no network container: exit $rc"
show "$out"

# 5. Live state unchanged.
after=$(snapshot)
if [ "$before" = "$after" ]; then
    ok "live state identical before and after ($(printf '%s\n' "$before" | wc -l) lines)"
else
    bad "live state changed"; diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") | sed 's/^/    | /'
fi

echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]
