#!/bin/sh
# C4 pipeline entry point. Runs INSIDE a container made from the pipeline image (teras-hub-runner:1),
# from the repo root (/workspace). Normally started by the host wrapper c4/pipeline.sh, which also
# checks that the intent is committed and passes the result in.
#
#   sh c4/run.sh check     CHECK only: c1/validate.py (YANG) then c1/semantic_check.py; touches nothing
#   sh c4/run.sh render    CHECK, then RENDER into c4/build/ (policy.env, apply.env, routes, desired-state.json,
#                          and the comparison-only ovs-iot.flows and nft/<vtep>.c3_underlay.json)
#   sh c4/run.sh plan      CHECK, RENDER, then PLAN (c4/plan.py): compare c4/build/ with the live network,
#                          read-only; writes c4/build/plan.json unless refused. Needs the network container.
#
# Environment (set by c4/pipeline.sh):
#   INTENT        intent file, relative to the repo root (default c1/intent/teras-hub.yaml)
#   COMMIT        the Git commit the run comes from (short hash)
#   INTENT_CLEAN  "yes" if c1/intent, c1/yang and INTENT have no uncommitted changes, "no" otherwise
# run.sh prints COMMIT and INTENT_CLEAN on every run. CHECK and RENDER only report them; APPLY
# (a later milestone) must refuse to run when either is missing or INTENT_CLEAN is not "yes".
#
# Exit codes (the same for every stage and for c4/pipeline.sh):
#   0 = success / no changes      1 = rejected, refused or failed      2 = could not run
#   3 = changes pending or drift (PLAN, and DRIFT later; CHECK and RENDER never return it)
# Any other code from a stage is reported as 2.
set -u
export PYTHONDONTWRITEBYTECODE=1          # Python must not write __pycache__ into the repo

INTENT=${INTENT:-c1/intent/teras-hub.yaml}
export INTENT                             # plan.py records it in plan.json
BUILD=c4/build

usage() { echo "usage: sh c4/run.sh check|render|plan" >&2; exit 2; }
finish() {  # finish <exit code>: keep 0-3, report anything else as 2 (could not run)
    case "$1" in
        0|1|2|3) exit "$1" ;;
        *) echo "ERROR: the stage ended with unexpected exit $1; reporting 2 (could not run)"; exit 2 ;;
    esac
}
[ $# -eq 1 ] || usage
if [ ! -f c4/run.sh ] || [ ! -f c1/validate.py ]; then
    echo "ERROR: run this from the repo root (c4/run.sh not found)" >&2
    exit 2
fi

# Stages that write c4/build/ run as one locked unit (c4/lock.py, DaoPhang's M3 answer 5): run.sh starts itself
# again under the lock, so nothing can change c4/build/ between RENDER and PLAN. Busy for 10 s: exit 2.
case "$1" in
    render|plan)
        if [ "${C4_LOCK_HELD:-}" != 1 ]; then
            python3 c4/lock.py sh c4/run.sh "$1"
            finish $?
        fi
        ;;
esac

echo "== C4 pipeline: stage $1"
echo "   commit:       ${COMMIT:-MISSING (not started through c4/pipeline.sh)}"
echo "   intent clean: ${INTENT_CLEAN:-MISSING (not started through c4/pipeline.sh)}"
echo "   intent:       $INTENT"

case "$1" in
    check)
        sh c4/check.sh "$INTENT"
        finish $?
        ;;
    render)
        sh c4/check.sh "$INTENT" || finish $?
        python3 c4/render.py "$INTENT" "$BUILD"
        finish $?
        ;;
    plan)
        sh c4/check.sh "$INTENT" || finish $?
        python3 c4/render.py "$INTENT" "$BUILD" || finish $?
        python3 c4/plan.py "$BUILD"
        finish $?
        ;;
    *)
        usage
        ;;
esac
