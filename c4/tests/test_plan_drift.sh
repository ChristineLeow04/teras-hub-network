#!/usr/bin/env bash
# C4 M3 test: PLAN detects each hand change of plan section 5.8 (c4/DESIGN.md section 8). Cases 2-5 show up as
# exactly one plan line; case 1 (fail mode standalone) cannot, because OVS also replaces the flow table (below).
# Host side (Git Bash, or any bash with Docker), with the network container running (c4/bootstrap.sh):
#   bash c4/tests/test_plan_drift.sh            (CONTAINER=<name> for another container)
#
# THIS IS THE ONLY SCRIPT ALLOWED TO CHANGE teras-c4 BY HAND (CLAUDE.md), and it undoes every change:
#   - each change is undone right after PLAN has looked at it, with its reverse command;
#   - a trap runs every undo still pending if the script stops early (failure, Ctrl-C, kill);
#   - if an undo fails, or PLAN is not empty again after an undo, the script runs "bash c4/bootstrap.sh"
#     (re-creates teras-c4 from the repo) as the fallback, and stops.
# Detection only: the reverse command (or the fallback) restores the network. "apply fixes it" waits for M4.
#
# Before the first change, "bash c4/pipeline.sh plan" must give 0 changes (exit 0), else nothing is changed (exit 2).
# Cases 2-5: run the hand change, run PLAN (python3 c4/plan.py c4/build, read-only), expect exit 3 and exactly the
# one expected line, undo it, run PLAN again and expect 0 changes (exit 0).
# Case 1 runs last: OVS replaces C3's flows when the fail mode changes, so PLAN shows 10 lines. The reverse command
# (set-fail-mode secure) leaves C3's 8 flows missing, so the undo is C3's own "STATEFUL=1 sh c3/way2-openflow/apply.sh"
# (it also rewrites the nft table, so the nft counters reset); then PLAN must be empty, else the bootstrap fallback.
# Every command is printed ("$ ..."). Exit code: 0 if every case passed, 1 if any failed, 2 if it could not start.
set -u
cd "$(dirname "$0")/../.." || exit 2
export MSYS_NO_PATHCONV=1
C=${CONTAINER:-teras-c4}
C3_RESTORE="STATEFUL=1 sh c3/way2-openflow/apply.sh"   # case 1 undo: C3's own command (c4/bootstrap.sh step 3)
PASS=0
FAIL=0
PENDING=()                 # undo commands not yet run
FALLBACK=no
ok()   { PASS=$((PASS + 1)); echo "PASS $1"; }
bad()  { FAIL=$((FAIL + 1)); echo "FAIL $1"; }
show() { printf '%s\n' "$1" | sed 's/^/    | /'; }
in_c() { echo "    \$ $1"; docker exec -w /workspace "$C" sh -c "$1" 2>&1 | sed 's/^/    | /'; return "${PIPESTATUS[0]}"; }
plan_now() { docker exec -w /workspace "$C" sh -c "PYTHONDONTWRITEBYTECODE=1 python3 c4/plan.py c4/build" 2>&1; }

run_undo() {  # run_undo <command>: undo one change; on failure ask for the bootstrap fallback
    if ! in_c "$1"; then
        echo "UNDO FAILED: $1"
        FALLBACK=yes
    fi
}
finish() {  # trap: undo whatever is still pending, then the fallback if needed
    local i
    for (( i=${#PENDING[@]}-1; i>=0; i-- )); do
        echo "trap: undoing a pending change"
        run_undo "${PENDING[$i]}"
    done
    PENDING=()
    if [ "$FALLBACK" = yes ]; then
        echo "FALLBACK: an undo failed or PLAN was not empty after it; re-creating $C with bash c4/bootstrap.sh"
        CONTAINER="$C" bash c4/bootstrap.sh 2>&1 | tail -n 3 | sed 's/^/    | /'
    fi
}
trap finish EXIT
trap 'echo "interrupted"; exit 1' INT TERM

docker exec "$C" true 2>/dev/null || { echo "ERROR: container $C is not running (bash c4/bootstrap.sh)"; exit 2; }
echo "Start: bash c4/pipeline.sh plan must give 0 changes (CHECK + RENDER of the real intent into c4/build/, then PLAN)"
out=$(bash c4/pipeline.sh plan 2>&1); rc=$?
if [ "$rc" -ne 0 ]; then
    echo "ERROR: PLAN is not empty before the test (exit $rc); nothing was changed."; show "$out"
    trap - EXIT; exit 2
fi
show "$(printf '%s\n' "$out" | tail -n 4)"

hand_change() {  # hand_change <name> <change command> <undo command> <expected plan line>
    local name=$1 change=$2 undo=$3 want=$4 out rc got n
    echo
    echo "## $name"
    echo "  hand change:"
    if ! in_c "$change"; then
        bad "$name: the hand change failed"
        PENDING+=("$undo"); run_undo "$undo"; PENDING=()
        out=$(plan_now); [ $? -eq 0 ] || FALLBACK=yes
        return
    fi
    PENDING+=("$undo")
    echo "  PLAN (read-only):"
    out=$(plan_now); rc=$?
    show "$out"
    got=$(printf '%s\n' "$out" | grep '^  [-+~!] ')
    n=$(printf '%s\n' "$got" | grep -c .)
    if [ "$rc" -eq 3 ] && [ "$n" -eq 1 ] && [ "$got" = "$want" ]; then
        ok "$name: exactly one plan line, exit 3: $(printf '%s' "$got" | sed 's/^ *//')"
    else
        bad "$name: exit $rc, $n plan line(s); expected exit 3 and exactly:"; show "$want"
    fi
    echo "  undo:"
    run_undo "$undo"
    PENDING=()
    out=$(plan_now); rc=$?
    if [ "$rc" -eq 0 ] && printf '%s\n' "$out" | grep -q 'Plan: 0 to create, 0 to update, 0 to delete, 0 unexpected.'; then
        ok "$name: after the undo, PLAN is empty again (exit 0)"
    else
        bad "$name: after the undo, PLAN is not empty (exit $rc)"; show "$out"
        FALLBACK=yes
    fi
}

hand_change "2. a telnet flow added on vtep-a" \
    'OVS_RUNDIR=/var/run/c3-ovs/vtep-a ovs-ofctl -O OpenFlow13 add-flow ovs-iot "table=1,priority=90,ct_state=+trk+new,tcp,tp_dst=23,actions=ct(commit),NORMAL"' \
    'OVS_RUNDIR=/var/run/c3-ovs/vtep-a ovs-ofctl -O OpenFlow13 del-flows --strict ovs-iot "table=1,priority=90,ct_state=+trk+new,tcp,tp_dst=23"' \
    '  - delete      flow vtep-a/ovs-iot  table=1 priority=90,ct_state=+new+trk,tcp,tp_dst=23 actions=ct(commit),NORMAL   [C3 area]'
[ "$FALLBACK" = no ] && hand_change "3. a route to vtep-b via r2 with metric 50 on vtep-a" \
    'ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.10 metric 50' \
    'ip -n vtep-a route del 10.62.255.2/32 via 10.62.0.10 metric 50 && ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.10 metric 200' \
    '  - delete      route vtep-a 10.62.255.2/32 via 10.62.0.10 metric 50'
[ "$FALLBACK" = no ] && hand_change "4. the VTEP peer rule deleted on vtep-a" \
    'h=$(ip netns exec vtep-a nft -a list chain inet c3_underlay input | sed -n "s/.*comment \"c3: VXLAN from unknown VTEP\" # handle \([0-9]*\)$/\1/p") && [ -n "$h" ] && ip netns exec vtep-a nft delete rule inet c3_underlay input handle "$h"' \
    'ip netns exec vtep-a nft insert rule inet c3_underlay input udp dport 4789 ip saddr != 10.62.255.2 counter drop comment "\"c3: VXLAN from unknown VTEP\""' \
    '  + create      nft-rule vtep-a/inet c3_underlay/input  "c3: VXLAN from unknown VTEP"   [C3 area]'
[ "$FALLBACK" = no ] && hand_change "5. an extra chain added to c3_underlay on vtep-a" \
    'ip netns exec vtep-a nft add chain inet c3_underlay extra' \
    'ip netns exec vtep-a nft delete chain inet c3_underlay extra' \
    '  ! unexpected  nft-chain vtep-a/inet c3_underlay/extra  (not managed; not deleted)'

echo
echo "Live C3 table on vtep-a after cases 2-5 (the re-inserted peer rule's counter starts from 0 again):"
in_c 'ip netns exec vtep-a nft list table inet c3_underlay'
[ "$FALLBACK" = no ] || bad "an undo failed or did not restore the network: bootstrap fallback runs at exit"

# Case 1 runs last, because its reverse command cannot restore the network. Seen in teras-c4 on 2026-12-06 (and in
# c3/evidence/fail-way2-standalone-flows.txt): "set-fail-mode standalone" makes OVS replace C3's 8 flows with its
# own "priority=0 actions=NORMAL", and "set-fail-mode secure" removes that flow but does not bring C3's flows back.
# So PLAN shows the fail mode AND the flow table, and after the reverse command it still shows the 8 missing flows.
# So the undo is C3's own script; PLAN must then be empty, else the bootstrap fallback runs.
CASE1_PLAN='  ~ update      ovs-bridge vtep-b/ovs-iot  fail-mode standalone -> secure   [C3 area]
  + create      flow vtep-b/ovs-iot  priority=100,ip actions=ct(table=1)   [C3 area]
  + create      flow vtep-b/ovs-iot  priority=10,arp actions=NORMAL   [C3 area]
  - delete      flow vtep-b/ovs-iot  priority=0 actions=NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  priority=0 actions=drop   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=100,ct_state=+est+trk actions=NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=100,ct_state=+rel+trk actions=NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=90,ct_state=+new+trk,icmp actions=ct(commit),NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=90,ct_state=+new+trk,tcp,tp_dst=554 actions=ct(commit),NORMAL   [C3 area]
  + create      flow vtep-b/ovs-iot  table=1 priority=0 actions=drop   [C3 area]'
if [ "$FALLBACK" = no ]; then
    echo
    echo "## 1. fail mode standalone on vtep-b (runs last: its reverse command cannot restore C3's flows)"
    echo "  hand change:"
    undo1="$C3_RESTORE"                          # DaoPhang's answer: C3's own script is the undo for case 1
    PENDING+=("$undo1")
    if in_c 'OVS_RUNDIR=/var/run/c3-ovs/vtep-b ovs-vsctl set-fail-mode ovs-iot standalone'; then
        echo "  PLAN (read-only):"
        out=$(plan_now); rc=$?
        show "$out"
        got=$(printf '%s\n' "$out" | grep '^  [-+~!] ')
        if [ "$rc" -eq 3 ] && [ "$got" = "$CASE1_PLAN" ]; then
            ok "1. fail mode standalone: the fail-mode line, plus C3's 8 flows missing and OVS's NORMAL flow extra (exit 3)"
        else
            bad "1. fail mode standalone: exit $rc; expected exit 3 and exactly:"; show "$CASE1_PLAN"
        fi
    else
        bad "1. fail mode standalone: the hand change failed"
    fi
    echo "  the reverse command alone (shows why it is not the undo):"
    if in_c 'OVS_RUNDIR=/var/run/c3-ovs/vtep-b ovs-vsctl set-fail-mode ovs-iot secure'; then
        out=$(plan_now); rc=$?
        show "$out"
        left=$(printf '%s\n' "$out" | grep -c '^  + create      flow vtep-b/ovs-iot ')
        if [ "$rc" -eq 3 ] && [ "$left" -eq 8 ] && [ "$(printf '%s\n' "$out" | grep -c '^  [-+~!] ')" -eq 8 ]; then
            ok "1. after set-fail-mode secure: the fail mode is back, C3's 8 flows are still missing (as seen before)"
        else
            bad "1. after set-fail-mode secure: exit $rc, $left missing flows (expected 3 and 8)"
        fi
    else
        bad "1. set-fail-mode secure failed"
    fi
    echo "  undo: C3's own script (sets fail-mode secure and replaces the flows; rewrites the nft table, so its counters reset)"
    run_undo "$undo1"
    PENDING=()
    out=$(plan_now); rc=$?
    show "$out"
    if [ "$FALLBACK" = no ] && [ "$rc" -eq 0 ] && printf '%s\n' "$out" | grep -q 'Plan: 0 to create, 0 to update, 0 to delete, 0 unexpected.'; then
        ok "1. after C3's script, PLAN is empty again (exit 0)"
    else
        bad "1. after C3's script, PLAN is not empty (exit $rc): bootstrap fallback"
        FALLBACK=yes
    fi
fi
if [ "$FALLBACK" = yes ]; then
    trap - EXIT
    echo
    echo "FALLBACK: an undo failed or PLAN was not empty after it; re-creating $C with bash c4/bootstrap.sh"
    echo "    \$ CONTAINER=$C bash c4/bootstrap.sh"
    if CONTAINER="$C" bash c4/bootstrap.sh > c4/build/test-plan-drift-bootstrap.log 2>&1; then
        tail -n 1 c4/build/test-plan-drift-bootstrap.log | sed 's/^/    | /'
        out=$(bash c4/pipeline.sh plan 2>&1); rc=$?
        [ "$rc" -eq 0 ] && echo "    PLAN empty after the fallback (exit 0)" || { echo "    PLAN still not empty after the fallback (exit $rc)"; show "$out"; }
    else
        echo "    bootstrap fallback failed:"; show "$(tail -n 5 c4/build/test-plan-drift-bootstrap.log)"
    fi
fi
echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]
