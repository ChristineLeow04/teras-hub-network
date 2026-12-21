#!/usr/bin/env bash
# Run every C1 and C4 test suite (24) and print one result line per suite, then a final PASS or FAIL.
# Run from Git Bash on the host (or any bash with Docker), from anywhere in the repo:
#   bash c4/tests/run_all.sh
#
# Needs: the image teras-hub-runner:1 and a running teras-c4 (CONTAINER=<name> for another; create it with
# bash c4/bootstrap.sh, then bash c4/pipeline.sh apply once: since M10a, C2's scripts build IPv4 only and that apply
# adds the hosts' IPv6 addresses), and committed c1/intent and c1/yang (the APPLY and DRIFT tests refuse uncommitted
# intent).
# Since the curveball (ADR-012) it also needs the API running in teras-c4 (bootstrap starts it) and c4/.env with both
# client secrets (c4/.env.example); c4/tests/test_api_live.sh runs bash c4/pipeline.sh approve.
# What it changes: c4/tests/test_plan_drift.sh CHANGES the live network in teras-c4 by hand and undoes every change
# (the only script allowed to; see CLAUDE.md). Every other suite is read-only on the network. The suites write only
# under c4/build/ (gitignored). The full output of every suite goes to c4/build/run_all.log.
# It does not run the probes (probe_*.sh), demo_metric_change.sh or rebuild_from_clone.sh, and writes no evidence.
#
# Exit code: 0 if every suite passed, 1 if any failed, 2 if it could not start.
set -u
cd "$(dirname "$0")/../.." || exit 2
export MSYS_NO_PATHCONV=1                  # Git Bash: keep /workspace as is in docker arguments
W="$(pwd -W 2>/dev/null || pwd)"           # the repo path in the form docker needs (C:/... in Git Bash)
C="${CONTAINER:-teras-c4}"
LOG=c4/build/run_all.log

if ! docker image inspect teras-hub-runner:1 >/dev/null 2>&1; then
    echo "ERROR: image teras-hub-runner:1 not found (create it with: bash c4/bootstrap.sh)"; exit 2
fi
if [ "$(docker container inspect -f '{{.State.Running}}' "$C" 2>/dev/null)" != true ]; then
    echo "ERROR: network container $C is not running (create it with: bash c4/bootstrap.sh)"; exit 2
fi
mkdir -p c4/build || exit 2

IMG() {   # a throwaway container: no network, repo read-only
    docker run --rm --pull never --network none -v "$W:/workspace:ro" -w /workspace teras-hub-runner:1 "$@"
}
IMG_BUILD() {   # the same, with c4/build/ writable
    docker run --rm --pull never --network none -v "$W:/workspace:ro" -v "$W/c4/build:/workspace/c4/build" \
        -w /workspace teras-hub-runner:1 "$@"
}

OUT=$(mktemp) || exit 2
TOTAL=0
FAILED=()
suite() {  # suite <name> <command...>: run it, print PASS/FAIL with its summary line, keep its output in $LOG
    local name=$1 rc summary
    shift
    TOTAL=$((TOTAL + 1))
    "$@" > "$OUT" 2>&1
    rc=$?
    { echo "=== $name: $*"; cat "$OUT"; echo "=== $name: exit $rc"; echo; } >> "$LOG"
    summary=$(grep -E 'RESULT:|SUMMARY:|PASS [0-9]+ */ *FAIL [0-9]+|^(IN)?VALID|SEMANTIC|VERIFY (OK|FAIL)|^DRIFT' "$OUT" | tail -n 1)
    [ -n "$summary" ] || summary=$(grep -v '^[[:space:]]*$' "$OUT" | tail -n 1)
    if [ "$rc" -eq 0 ]; then
        printf 'PASS  %-27s %s\n' "$name" "$summary"
    else
        printf 'FAIL  %-27s exit %s: %s\n' "$name" "$rc" "$summary"
        FAILED+=("$name")
    fi
}

{
    echo "# c4/tests/run_all.sh, $(date -u '+%Y-%m-%d %H:%M:%S UTC')"
    echo "# $(git log -1 --format='commit %h %s'); container $C"
    echo
} > "$LOG"
echo "run_all: $(git log -1 --format='commit %h'), container $C; full output in $LOG"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "note: tracked files have uncommitted changes"
fi

# C1
suite c1-lint_yang                IMG sh c1/lint_yang.sh
suite c1-validate                 IMG python3 c1/validate.py
suite c1-run_tests                IMG sh c1/tests/run_tests.sh
suite c1-semantic_check           IMG python3 c1/semantic_check.py
suite c1-run_semantic_tests       IMG sh c1/tests/semantic/run_semantic_tests.sh
# C4: CHECK and RENDER
suite c4-test_check               IMG sh c4/tests/test_check.sh
suite c4-test_check_untouched     bash c4/tests/test_check_untouched.sh
suite c4-test_render_rules        IMG python3 c4/tests/test_render_rules.py
suite c4-test_render              IMG_BUILD sh c4/tests/test_render.sh
suite c4-test_render_live         bash c4/tests/test_render_live.sh
suite c4-test_render_matches_c3   bash c4/tests/test_render_matches_c3.sh
# C4: PLAN, APPLY, DRIFT
suite c4-test_plan_rules          IMG python3 c4/tests/test_plan_rules.py
suite c4-test_plan_live           bash c4/tests/test_plan_live.sh
suite c4-test_apply_rules         IMG python3 c4/tests/test_apply_rules.py
suite c4-test_apply_live          bash c4/tests/test_apply_live.sh
suite c4-test_drift_rules         IMG python3 c4/tests/test_drift_rules.py
suite c4-test_drift_live          bash c4/tests/test_drift_live.sh
suite c4-test_plan_drift          bash c4/tests/test_plan_drift.sh
# M10a: C4's own network checks (VERIFY runs them too), inside the network container
suite c4-test_ipv6_tenants        docker exec -w /workspace "$C" sh c4/tests/test_ipv6_tenants.sh
suite c4-test_isolation           docker exec -w /workspace "$C" sh c4/tests/test_isolation.sh
# Curveball (ADR-012): the network API, its rules on data and the running API in teras-c4
suite c4-test_api_rules           IMG python3 c4/tests/test_api_rules.py
suite c4-test_api_live            bash c4/tests/test_api_live.sh
# The live network afterwards: VERIFY passes and DRIFT finds nothing
suite c4-pipeline_verify          bash c4/pipeline.sh verify
suite c4-pipeline_drift           bash c4/pipeline.sh drift
rm -f "$OUT"

echo
if [ "${#FAILED[@]}" -eq 0 ]; then
    echo "RUN_ALL: PASS ($TOTAL of $TOTAL suites passed)" | tee -a "$LOG"
    exit 0
fi
echo "RUN_ALL: FAIL (${#FAILED[@]} of $TOTAL suites failed: ${FAILED[*]}; see $LOG)" | tee -a "$LOG"
exit 1
