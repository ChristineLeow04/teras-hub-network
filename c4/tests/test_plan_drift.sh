#!/usr/bin/env bash
# C4 M3/M4/M6 test: "bash c4/pipeline.sh drift" detects each hand change (plan section 5.8, c4/DESIGN.md section 8,
# and nine more that exercise the C2-area write commands), and ONE "bash c4/pipeline.sh apply" undoes it (DaoPhang's M4
# answer 6); then PLAN must be empty and VERIFY must pass (plan 5.8: hand change, drift, apply, verify).
# Host side (Git Bash, or any bash with Docker), with the network container running (c4/bootstrap.sh) and c1/intent +
# c1/yang committed (APPLY's and DRIFT's guard):
#   bash c4/tests/test_plan_drift.sh            (CONTAINER=<name> for another container)
#
# THIS IS THE ONLY SCRIPT ALLOWED TO CHANGE teras-c4 BY HAND (CLAUDE.md), and it undoes every change:
#   - each change is undone by one "bash c4/pipeline.sh apply" right after DRIFT has reported it;
#   - case 5 is the exception, by design: APPLY never deletes an unexpected object (design P1), so after its apply
#     the test checks that the chain is still there, then removes it with its own cleanup command (not a fallback);
#   - FALLBACKS, used only if PLAN is not empty after that apply (or after case 5's cleanup): first the change's reverse
#     command, then (if PLAN is still not empty, or a reverse command fails) "bash c4/bootstrap.sh" (re-creates
#     teras-c4 from the repo) followed by one "bash c4/pipeline.sh apply" (M10a: C2's scripts build IPv4 only; the
#     apply adds the hosts' IPv6 addresses), and stop;
#   - a trap runs every reverse command still pending if the script stops early (failure, Ctrl-C, kill).
#
# Before the first change, "bash c4/pipeline.sh plan" must give 0 changes (exit 0), else nothing is changed (exit 2).
# For each case: the hand change; "bash c4/pipeline.sh drift" (M6: the guard, CHECK, RENDER, then PLAN's comparison
# under the header DRIFT; report only) must exit 3 with exactly the expected lines and "DRIFT FOUND (exit 3)";
# "bash c4/pipeline.sh apply"; PLAN (python3 c4/plan.py c4/build, read-only) must be empty (exit 0);
# "bash c4/pipeline.sh verify" must pass. (M3-M4 ran PLAN directly at this step; the lines are the same.)
# The script records, per case, every write command the apply ran (C2-area commands and/or C3's script).
# Expected (design 5.1, 6.1, 6.2):
#   2. telnet flow added       -> C3's script (replace-flows removes the extra flow)
#   3. extra route metric 50   -> 1 C2-area command (ip route del ... metric 50)
#   4. peer rule deleted       -> C3's script (rewrites inet c3_underlay)
#   5. extra nft chain         -> nothing: APPLY exits 3, lists the chain as unexpected and deletes nothing (P1);
#                                 then the test's cleanup command removes the chain
#   6. bridge br-st deleted    -> C2-area commands: bridge create (step 2), then both ports' master (step 4)
#   7. VXLAN vx-st deleted     -> C2-area commands: vxlan create (step 3: add, mtu + master, up)
#   8. a host address removed  -> 1 C2-area command (ip addr replace, step 5)
#   9. a host MTU changed      -> 1 C2-area command (ip link set mtu, step 4)
#  10. ip_forward=0 on r1      -> 1 C2-area command (sysctl, step 1)
#  11. extra address on st-a0  -> 1 C2-area command (ip addr del, step 6)
#  12. vx-st set down          -> 1 C2-area command (ip link set up, step 4)
#  13. va-st0 set nomaster     -> 1 C2-area command (ip link set master br-st, step 4)
#  14. vx-st re-created with VNI 1099 by hand -> C2-area commands: link del, then the vxlan create with VNI 1001
#                                 (step 3). (DaoPhang asked for VNI 1002; the kernel refuses a second VXLAN with
#                                 vx-rs's VNI 1002 on the same local address and port, so DaoPhang chose 1099.)
#  15. host IPv6 removed (M10a)  -> 1 C2-area command (ip addr replace of the IPv6 address, step 5); then a second
#                                 apply must have nothing to apply
#  16. extra IPv6 on st-a0 (M10a) -> 1 C2-area command (ip addr del of the IPv6 address, step 6); then a second apply
#                                 must have nothing to apply
#  17. VERIFY's DAD wait, live (after M10a): an extra IPv6 address on st-a0, then verify.check_dad at once in the same
#                                 container shell -> it must wait > 0 s, then PASS; one apply deletes the address
#                                 (1 C2-area command, ip addr del) and PLAN is empty again. Not in the summary table.
#  18. API settings edited by hand (curveball, ADR-012): token-lifetime 900 -> 259200 (3 days) in the running API's
#                                 c4/build/api/settings.json -> 1 C4 command (install -D of the rendered api-settings.json,
#                                 step 10); the API reads the restored file at its next request
#   1. fail mode standalone    -> C3's script (fail-mode secure and C3's flows back; OVS replaced them, M3)
# Case 1 still runs last: if its apply did not restore the flow table, its fallback is C3's own script.
# Every command is printed ("$ ..."). Exit code: 0 if every case passed, 1 if any failed, 2 if it could not start.
set -u
cd "$(dirname "$0")/../.." || exit 2
export MSYS_NO_PATHCONV=1
C=${CONTAINER:-teras-c4}
C3_RESTORE="STATEFUL=1 sh c3/way2-openflow/apply.sh"   # case 1 reverse command: C3's own (c4/bootstrap.sh step 3)
EMPTY='Plan: 0 to create, 0 to update, 0 to delete, 0 unexpected.'
PASS=0
FAIL=0
PENDING=()                 # reverse commands not yet run
FALLBACK=no                # yes = run bootstrap.sh at the end
ROWS=()                    # summary rows
ok()   { PASS=$((PASS + 1)); echo "PASS $1"; }
bad()  { FAIL=$((FAIL + 1)); echo "FAIL $1"; }
show() { printf '%s\n' "$1" | sed 's/^/    | /'; }
has()  { printf '%s\n' "$1" | grep -qF -- "$2"; }
in_c() { echo "    \$ $1"; docker exec -w /workspace "$C" sh -c "$1" 2>&1 | sed 's/^/    | /'; return "${PIPESTATUS[0]}"; }
plan_now() { docker exec -w /workspace "$C" sh -c "PYTHONDONTWRITEBYTECODE=1 python3 c4/plan.py c4/build" 2>&1; }
plan_empty() { local out rc; out=$(plan_now); rc=$?; [ "$rc" -eq 0 ] && printf '%s\n' "$out" | grep -qF "$EMPTY"; }

run_reverse() {  # run_reverse <command>: the fallback; on failure ask for bootstrap
    if ! in_c "$1"; then
        echo "REVERSE COMMAND FAILED: $1"
        FALLBACK=yes
    fi
}
finish() {  # trap: run whatever reverse command is still pending, then bootstrap if needed
    local i
    for (( i=${#PENDING[@]}-1; i>=0; i-- )); do
        echo "trap: running a pending reverse command"
        run_reverse "${PENDING[$i]}"
    done
    PENDING=()
    if [ "$FALLBACK" = yes ]; then
        echo "FALLBACK: re-creating $C with bash c4/bootstrap.sh"
        CONTAINER="$C" bash c4/bootstrap.sh > c4/build/test-plan-drift-bootstrap.log 2>&1
        tail -n 1 c4/build/test-plan-drift-bootstrap.log | sed 's/^/    | /'
        CONTAINER="$C" bash c4/pipeline.sh apply 2>&1 | tail -n 1 | sed 's/^/    | /'   # M10a: adds the IPv6 addresses
    fi
}
trap finish EXIT
trap 'echo "interrupted"; exit 1' INT TERM

docker exec "$C" true 2>/dev/null || { echo "ERROR: container $C is not running (bash c4/bootstrap.sh)"; trap - EXIT; exit 2; }
if [ -n "$(git status --porcelain -- c1/intent c1/yang)" ]; then
    echo "ERROR: c1/intent or c1/yang has uncommitted changes: APPLY would refuse; nothing was changed."; trap - EXIT; exit 2
fi
echo "Start: bash c4/pipeline.sh plan must give 0 changes (CHECK + RENDER of the real intent into c4/build/, then PLAN)"
out=$(bash c4/pipeline.sh plan 2>&1); rc=$?
if [ "$rc" -ne 0 ]; then
    echo "ERROR: PLAN is not empty before the test (exit $rc); nothing was changed."; show "$out"
    trap - EXIT; exit 2
fi
show "$(printf '%s\n' "$out" | tail -n 4)"

hand_change() {  # hand_change <name> <change> <reverse> <expected plan lines> <expected apply: C2|C3|C4|unexpected>
                 #             [<still-there check> <expected unexpected line in APPLY's output>]  (only for "unexpected")
    local name=$1 change=$2 reverse=$3 want=$4 expect=$5 still=${6:-} uline=${7:-}
    local out rc got ran c2n c3 cmds aout arc fixed fb clean verify
    echo
    echo "## $name"
    echo "  hand change:"
    if ! in_c "$change"; then
        bad "$name: the hand change failed"
        run_reverse "$reverse"
        plan_empty || FALLBACK=yes
        ROWS+=("$name|-|-|-|-|-|-|-|hand change failed")
        return
    fi
    PENDING+=("$reverse")
    echo "  detect: DRIFT (report only)"
    echo "    \$ bash c4/pipeline.sh drift"
    out=$(bash c4/pipeline.sh drift 2>&1); rc=$?
    show "$(printf '%s\n' "$out" | sed -n '/^-- DRIFT:/,$p')"
    got=$(printf '%s\n' "$out" | grep '^  [-+~!] ')
    if [ "$rc" -eq 3 ] && [ "$got" = "$want" ] && has "$out" "DRIFT FOUND (exit 3)"; then
        ok "$name: DRIFT shows exactly the expected line(s), exit 3"
    else
        bad "$name: DRIFT exit $rc; expected exit 3 and exactly:"; show "$want"
    fi

    echo "  undo: one apply"
    echo "    \$ bash c4/pipeline.sh apply"
    aout=$(bash c4/pipeline.sh apply 2>&1); arc=$?
    show "$(printf '%s\n' "$aout" | sed -n '/^-- APPLY:/,$p')"
    cmds=$(printf '%s\n' "$aout" | sed -n '/^-- APPLY: [0-9]/,$ s/^  + //p')   # every write command APPLY ran, in order
    c2n=$(printf '%s\n' "$aout" | grep -E '^  \+ ip ' | grep -c .)
    c4n=$(printf '%s\n' "$aout" | grep -E '^  \+ install ' | grep -c .)   # curveball: the API settings (C4)
    c3=$(printf '%s\n' "$aout" | grep -qE '^  \+ STATEFUL=[01] POLICY_ENV=/workspace/c4/build/policy\.env sh c3/way2-openflow/apply\.sh$' && echo yes || echo no)
    if [ "$c3" = yes ]; then ran="C3"; elif [ "$c2n" -gt 0 ]; then ran="C2"; elif [ "$c4n" -gt 0 ]; then ran="C4"; else ran="none"; fi
    echo "  apply exit $arc; ran: $c2n C2-area command(s), C3's script: $c3"
    fixed=no; fb=no; clean=-
    if [ "$expect" = unexpected ]; then
        # Designed result (P1): APPLY runs nothing, lists the object as unexpected, exits 3, and deletes nothing.
        if [ "$arc" -eq 3 ] && [ "$ran" = none ] && has "$aout" "APPLY: nothing to apply (no write command run)." \
           && has "$aout" "APPLY: 1 unexpected object(s) remain" && printf '%s\n' "$aout" | grep -qxF "  $uline"; then
            ok "$name: apply ran nothing, listed the object as unexpected and exited 3, as designed (P1)"
        else
            bad "$name: apply exit $arc, ran: $ran (expected exit 3, nothing run, the object listed as unexpected)"
        fi
        echo "  nothing deleted: the object is still there"
        if in_c "$still"; then ok "$name: the object is still there after apply (nothing deleted)"
        else bad "$name: the object is gone after apply"; fi
        echo "  cleanup (the designed way to remove an unexpected object: by hand; not a fallback):"
        if in_c "$reverse"; then clean=yes; else clean=FAILED; bad "$name: the cleanup command failed"; FALLBACK=yes; fi
        PENDING=()
        if plan_empty; then
            fixed=yes
            ok "$name: PLAN is empty after the cleanup"
        else
            bad "$name: PLAN is not empty after the cleanup: bootstrap fallback"; show "$(plan_now)"
            FALLBACK=yes
        fi
    elif plan_empty; then
        fixed=yes
        PENDING=()
        if [ "$arc" -eq 0 ] && [ "$ran" = "$expect" ]; then
            ok "$name: one apply undid it (exit 0, ran: $ran as expected); PLAN is empty again"
        else
            bad "$name: PLAN is empty, but apply exit $arc ran: $ran (expected exit 0, ran: $expect)"
        fi
    else
        bad "$name: after apply (exit $arc, ran: $ran) PLAN is not empty"
        echo "  fallback: the reverse command"
        fb=yes
        run_reverse "$reverse"
        PENDING=()
        if plan_empty; then
            echo "    PLAN empty after the reverse command (exit 0)"
        else
            bad "$name: PLAN still not empty after the reverse command: bootstrap fallback"
            show "$(plan_now)"
            FALLBACK=yes
        fi
    fi
    verify="-"
    if [ "$FALLBACK" = no ]; then
        echo "    \$ bash c4/pipeline.sh verify"
        out=$(bash c4/pipeline.sh verify 2>&1); rc=$?
        show "$(printf '%s\n' "$out" | sed -n '/^VERIFY summary:/,$p')"
        if [ "$rc" -eq 0 ]; then verify=pass; ok "$name: VERIFY passes (exit 0)"; else verify="FAIL($rc)"; bad "$name: VERIFY exit $rc"; fi
    fi
    ROWS+=("$name|$arc|$c2n|$c3|$fixed|$clean|$fb|$verify|$(printf '%s\n' "$cmds" | sed '/^$/d' | paste -sd '\t' -)")
}

second_apply() {  # second_apply <name>: M10a, after an IPv6 case: one more apply must have nothing to apply
    local name=$1 out rc
    [ "$FALLBACK" = no ] || return
    echo "  second apply: must have nothing to apply"
    echo "    \$ bash c4/pipeline.sh apply"
    out=$(bash c4/pipeline.sh apply 2>&1); rc=$?
    show "$(printf '%s\n' "$out" | sed -n '/^-- APPLY:/,$p')"
    if [ "$rc" -eq 0 ] && has "$out" "APPLY: nothing to apply (no write command run)."; then
        ok "$name: a second apply had nothing to apply (exit 0)"
    else
        bad "$name: the second apply exit $rc, or it ran a write command"
    fi
}

hand_change "2. a telnet flow added on vtep-a" \
    'OVS_RUNDIR=/var/run/c3-ovs/vtep-a ovs-ofctl -O OpenFlow13 add-flow ovs-iot "table=1,priority=90,ct_state=+trk+new,tcp,tp_dst=23,actions=ct(commit),NORMAL"' \
    'OVS_RUNDIR=/var/run/c3-ovs/vtep-a ovs-ofctl -O OpenFlow13 del-flows --strict ovs-iot "table=1,priority=90,ct_state=+trk+new,tcp,tp_dst=23"' \
    '  - delete      flow vtep-a/ovs-iot  table=1 priority=90,ct_state=+new+trk,tcp,tp_dst=23 actions=ct(commit),NORMAL   [C3 area]' \
    C3
[ "$FALLBACK" = no ] && hand_change "3. a route to vtep-b via r2 with metric 50 on vtep-a" \
    'ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.10 metric 50' \
    'ip -n vtep-a route del 10.62.255.2/32 via 10.62.0.10 metric 50' \
    '  - delete      route vtep-a 10.62.255.2/32 via 10.62.0.10 metric 50' \
    C2
[ "$FALLBACK" = no ] && hand_change "4. the VTEP peer rule deleted on vtep-a" \
    'h=$(ip netns exec vtep-a nft -a list chain inet c3_underlay input | sed -n "s/.*comment \"c3: VXLAN from unknown VTEP\" # handle \([0-9]*\)$/\1/p") && [ -n "$h" ] && ip netns exec vtep-a nft delete rule inet c3_underlay input handle "$h"' \
    'ip netns exec vtep-a nft insert rule inet c3_underlay input udp dport 4789 ip saddr != 10.62.255.2 counter drop comment "\"c3: VXLAN from unknown VTEP\""' \
    '  + create      nft-rule vtep-a/inet c3_underlay/input  "c3: VXLAN from unknown VTEP"   [C3 area]' \
    C3
[ "$FALLBACK" = no ] && hand_change "5. an extra chain added to c3_underlay on vtep-a" \
    'ip netns exec vtep-a nft add chain inet c3_underlay extra' \
    'ip netns exec vtep-a nft delete chain inet c3_underlay extra' \
    '  ! unexpected  nft-chain vtep-a/inet c3_underlay/extra  (not managed; not deleted)' \
    unexpected \
    'ip netns exec vtep-a nft list chain inet c3_underlay extra' \
    '! unexpected nft-chain vtep-a/inet c3_underlay/extra  (not managed; not deleted)'

# Cases 6-10 (DaoPhang, after M4): the C2-area write commands that no other live test runs (bridge, VXLAN, address,
# MTU, sysctl). Each reverse command (the fallback) is C2's own command for that object (c2/setup_overlays.sh:44-79,
# c2/setup_underlay.sh:50-51).
[ "$FALLBACK" = no ] && hand_change "6. bridge br-st deleted on vtep-a" \
    'ip -n vtep-a link del br-st' \
    'ip -n vtep-a link add br-st type bridge && ip -n vtep-a link set br-st up && ip -n vtep-a link set va-st0 master br-st && ip -n vtep-a link set vx-st master br-st' \
    '  + create      bridge vtep-a/br-st
  ~ update      link vtep-a/va-st0  master none -> br-st
  ~ update      link vtep-a/vx-st  master none -> br-st' \
    C2
[ "$FALLBACK" = no ] && hand_change "7. VXLAN vx-st deleted on vtep-a" \
    'ip -n vtep-a link del vx-st' \
    'ip -n vtep-a link add vx-st type vxlan id 1001 local 10.62.255.1 remote 10.62.255.2 dstport 4789 && ip -n vtep-a link set vx-st mtu 1450 master br-st && ip -n vtep-a link set vx-st up' \
    '  + create      vxlan vtep-a/vx-st  id 1001 local 10.62.255.1 remote 10.62.255.2 dstport 4789 mtu 1450' \
    C2
[ "$FALLBACK" = no ] && hand_change "8. host address 10.62.10.11/24 removed from st-a0" \
    'ip -n startup-a addr del 10.62.10.11/24 dev st-a0' \
    'ip -n startup-a addr replace 10.62.10.11/24 dev st-a0' \
    '  + create      address startup-a/st-a0  10.62.10.11/24' \
    C2
[ "$FALLBACK" = no ] && hand_change "9. host interface rs-a0 MTU 1450 -> 1400" \
    'ip -n research-a link set rs-a0 mtu 1400' \
    'ip -n research-a link set rs-a0 mtu 1450' \
    '  ~ update      link research-a/rs-a0  mtu 1400 -> 1450' \
    C2
[ "$FALLBACK" = no ] && hand_change "10. ip_forward=0 on r1" \
    'ip netns exec r1 sysctl -qw net.ipv4.ip_forward=0' \
    'ip netns exec r1 sysctl -qw net.ipv4.ip_forward=1' \
    '  ~ update      sysctl r1 net.ipv4.ip_forward  0 -> 1' \
    C2

# Cases 11-14 (DaoPhang, after M6): the C2-area write commands still not run live after cases 6-10: address delete,
# link up, master after "nomaster", and the VXLAN delete + re-create.
[ "$FALLBACK" = no ] && hand_change "11. extra address 10.62.10.99/24 on st-a0" \
    'ip -n startup-a addr add 10.62.10.99/24 dev st-a0' \
    'ip -n startup-a addr del 10.62.10.99/24 dev st-a0' \
    '  - delete      address startup-a/st-a0  10.62.10.99/24' \
    C2
[ "$FALLBACK" = no ] && hand_change "12. VXLAN vx-st set down on vtep-a" \
    'ip -n vtep-a link set vx-st down' \
    'ip -n vtep-a link set vx-st up' \
    '  ~ update      link vtep-a/vx-st  down -> up' \
    C2
[ "$FALLBACK" = no ] && hand_change "13. port va-st0 set nomaster on vtep-a" \
    'ip -n vtep-a link set va-st0 nomaster' \
    'ip -n vtep-a link set va-st0 master br-st' \
    '  ~ update      link vtep-a/va-st0  master none -> br-st' \
    C2
[ "$FALLBACK" = no ] && hand_change "14. VXLAN vx-st re-created with VNI 1099 on vtep-a" \
    'ip -n vtep-a link del vx-st && ip -n vtep-a link add vx-st type vxlan id 1099 local 10.62.255.1 remote 10.62.255.2 dstport 4789 && ip -n vtep-a link set vx-st mtu 1450 master br-st && ip -n vtep-a link set vx-st up' \
    'ip -n vtep-a link del vx-st && ip -n vtep-a link add vx-st type vxlan id 1001 local 10.62.255.1 remote 10.62.255.2 dstport 4789 && ip -n vtep-a link set vx-st mtu 1450 master br-st && ip -n vtep-a link set vx-st up' \
    '  ~ update      vxlan vtep-a/vx-st  id 1099 -> 1001 (delete and re-create)' \
    C2

# Cases 15-16 (DaoPhang, M10a): IPv6 host addresses (tenant-only). The reverse commands are the same commands APPLY
# writes. Each is followed by a second apply, which must have nothing to apply.
[ "$FALLBACK" = no ] && hand_change "15. host IPv6 fd00:4962:10::11/64 removed from st-a0" \
    'ip -n startup-a addr del fd00:4962:10::11/64 dev st-a0' \
    'ip -n startup-a addr replace fd00:4962:10::11/64 dev st-a0' \
    '  + create      address startup-a/st-a0  fd00:4962:10::11/64' \
    C2
second_apply "15. host IPv6 fd00:4962:10::11/64 removed from st-a0"
[ "$FALLBACK" = no ] && hand_change "16. extra IPv6 fd00:4962:10::99/64 on st-a0" \
    'ip -n startup-a addr add fd00:4962:10::99/64 dev st-a0' \
    'ip -n startup-a addr del fd00:4962:10::99/64 dev st-a0' \
    '  - delete      address startup-a/st-a0  fd00:4962:10::99/64' \
    C2
second_apply "16. extra IPv6 fd00:4962:10::99/64 on st-a0"

# Case 17 (DaoPhang, after M10a): VERIFY's DAD wait, live. In "pipeline.sh verify" CHECK and RENDER run before the
# wait and take longer than DAD (about 2 s), so the wait always finds nothing tentative ("waited 0.0 s"). Here the
# wait (verify.check_dad, the same function VERIFY check 7 calls) runs in the same container shell right after the
# hand-added address, with nothing in between, so it must find the address tentative, wait > 0 s, then PASS.
# The address is extra (not in the intent), so one apply deletes it; PLAN must then be empty. Reverse command
# (fallback and trap): the same "ip addr del".
dad_case() {
    local name="17. VERIFY's DAD wait, live: extra IPv6 fd00:4962:10::77/64 on st-a0, wait called at once"
    local add='ip -n startup-a addr add fd00:4962:10::77/64 dev st-a0'
    local del='ip -n startup-a addr del fd00:4962:10::77/64 dev st-a0'
    local wait_py="PYTHONDONTWRITEBYTECODE=1 python3 -c 'import sys; sys.path.insert(0, \"c4\"); import verify; s, m = verify.check_dad(\"c4/build\"); print(\"DAD WAIT:\", s, m)'"
    local out rc waited aout arc
    echo
    echo "## $name"
    [ -f c4/build/desired-state.json ] || { bad "$name: c4/build/desired-state.json is missing"; return; }
    echo "  hand change, then the wait straight away (one container shell, no CHECK or RENDER in between):"
    echo "    \$ $add && $wait_py"
    PENDING+=("$del")
    out=$(docker exec -w /workspace "$C" sh -c "$add && $wait_py" 2>&1); rc=$?
    show "$out"
    waited=$(printf '%s\n' "$out" | sed -n 's/^DAD WAIT: PASS .*(waited \([0-9.]*\) s of at most .*/\1/p')
    if [ "$rc" -eq 0 ] && [ -n "$waited" ] && awk -v w="$waited" 'BEGIN { exit !(w > 0) }'; then
        ok "$name: the wait found the address tentative, waited $waited s (> 0), then PASS"
    else
        bad "$name: expected \"DAD WAIT: PASS\" with waited > 0 s (exit $rc, waited '${waited:-none}')"
    fi
    echo "  undo: one apply (the address is not in the intent, so APPLY deletes it)"
    echo "    \$ bash c4/pipeline.sh apply"
    aout=$(bash c4/pipeline.sh apply 2>&1); arc=$?
    show "$(printf '%s\n' "$aout" | sed -n '/^-- APPLY:/,$p')"
    if plan_empty; then
        PENDING=()
        if [ "$arc" -eq 0 ] && has "$aout" "+ $del"; then
            ok "$name: one apply removed the address (exit 0); PLAN is empty again"
        else
            bad "$name: PLAN is empty, but apply exit $arc or it did not run \"$del\""
        fi
    else
        bad "$name: after apply (exit $arc) PLAN is not empty"
        echo "  fallback: the reverse command"
        run_reverse "$del"
        PENDING=()
        plan_empty || { bad "$name: PLAN still not empty after the reverse command: bootstrap fallback"; FALLBACK=yes; }
    fi
}
[ "$FALLBACK" = no ] && dad_case

# Case 18 (curveball, ADR-012): someone raises the running API's token lifetime to 3 days by hand. DRIFT reports it,
# and one apply puts the intent's settings back (install -D, step 10). Its reverse command is the same install.
[ "$FALLBACK" = no ] && hand_change "18. API token-lifetime 900 -> 259200 s by hand" \
    'sed -i "s/\"token-lifetime\": 900$/\"token-lifetime\": 259200/" c4/build/api/settings.json && grep token-lifetime c4/build/api/settings.json' \
    'install -D -m 0644 c4/build/api-settings.json c4/build/api/settings.json' \
    '  ~ update      api-settings c4/build/api/settings.json  token-lifetime 259200 -> 900' \
    C4

# Case 1 runs last. Seen in teras-c4 on 2026-12-06 (and in c3/evidence/fail-way2-standalone-flows.txt):
# "set-fail-mode standalone" makes OVS replace C3's 15 flows (8 at M3; ADR-011 stage 1 added ND, ipv6, icmp6 and tcp6)
# with its own "priority=0 actions=NORMAL", so PLAN shows the fail mode AND the flow table (17 lines: 1 update, 15
# creates, 1 delete; 10 lines at M3). Its reverse command (the fallback) is C3's own script, because
# "set-fail-mode secure" does not bring C3's flows back (M3).
CASE1_PLAN='  ~ update      ovs-bridge vtep-b/ovs-iot  fail-mode standalone -> secure   [C3 area]
  + create      flow vtep-b/ovs-iot  priority=110,icmp6,icmp_type=133 actions=NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  priority=110,icmp6,icmp_type=134 actions=NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  priority=110,icmp6,icmp_type=135 actions=NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  priority=110,icmp6,icmp_type=136 actions=NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  priority=100,ip actions=ct(table=1)   [C3 area]
  + create      flow vtep-b/ovs-iot  priority=100,ipv6 actions=ct(table=1)   [C3 area]
  + create      flow vtep-b/ovs-iot  priority=10,arp actions=NORMAL   [C3 area]
  - delete      flow vtep-b/ovs-iot  priority=0 actions=NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  priority=0 actions=drop   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=100,ct_state=+est+trk actions=NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=100,ct_state=+rel+trk actions=NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=90,ct_state=+new+trk,icmp actions=ct(commit),NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=90,ct_state=+new+trk,icmp6 actions=ct(commit),NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=90,ct_state=+new+trk,tcp,tp_dst=554 actions=ct(commit),NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=90,ct_state=+new+trk,tcp6,tp_dst=554 actions=ct(commit),NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=0 actions=drop   [C3 area]'
[ "$FALLBACK" = no ] && hand_change "1. fail mode standalone on vtep-b (runs last)" \
    'OVS_RUNDIR=/var/run/c3-ovs/vtep-b ovs-vsctl set-fail-mode ovs-iot standalone' \
    "$C3_RESTORE" \
    "$CASE1_PLAN" \
    C3

echo
echo "Live C3 table on vtep-a at the end (C3's script rewrote it in cases 2, 4 and 1, so its counters restarted):"
in_c 'ip netns exec vtep-a nft list table inet c3_underlay'

echo
echo "What each apply needed (DaoPhang's M4 answer 6):"
printf '  %-52s | %-10s | %-11s | %-11s | %-16s | %-13s | %-16s | %s\n' "case" "apply exit" "C2 commands" "C3's script" "PLAN empty after" "case 5 cleanup" "reverse fallback" "VERIFY"
for r in "${ROWS[@]}"; do
    IFS='|' read -r n a c2 c3 f cl fb v _ <<< "$r"
    printf '  %-52s | %-10s | %-11s | %-11s | %-16s | %-13s | %-16s | %s\n' "$n" "$a" "$c2" "$c3" "$f" "$cl" "$fb" "$v"
done
echo
echo "Write commands each apply ran, in order (from APPLY's output, lines \"  + ...\"):"
for r in "${ROWS[@]}"; do
    IFS='|' read -r n _ _ _ _ _ _ _ cmds <<< "$r"
    echo "  $n:"
    if [ -z "$cmds" ]; then echo "      (none)"; else printf '%s\n' "$cmds" | tr '\t' '\n' | sed 's/^/      $ /'; fi
done

if [ "$FALLBACK" = yes ]; then
    trap - EXIT
    echo
    echo "FALLBACK: PLAN was not empty after the reverse command, or one failed; re-creating $C with bash c4/bootstrap.sh"
    echo "    \$ CONTAINER=$C bash c4/bootstrap.sh"
    if CONTAINER="$C" bash c4/bootstrap.sh > c4/build/test-plan-drift-bootstrap.log 2>&1; then
        tail -n 1 c4/build/test-plan-drift-bootstrap.log | sed 's/^/    | /'
        echo "    \$ bash c4/pipeline.sh apply   (M10a: C2's scripts build IPv4 only; this adds the IPv6 addresses)"
        bash c4/pipeline.sh apply 2>&1 | tail -n 1 | sed 's/^/    | /'
        out=$(bash c4/pipeline.sh plan 2>&1); rc=$?
        [ "$rc" -eq 0 ] && echo "    PLAN empty after the fallback (exit 0)" || { echo "    PLAN still not empty after the fallback (exit $rc)"; show "$out"; }
    else
        echo "    bootstrap fallback failed:"; show "$(tail -n 5 c4/build/test-plan-drift-bootstrap.log)"
    fi
fi
echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]
