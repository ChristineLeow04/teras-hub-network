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
#   sh c4/run.sh apply [--reviewed]
#                          the committed-intent guard, CHECK, RENDER, then APPLY (c4/apply.py): plans again and
#                          runs exactly the plan's commands (with --reviewed only if the plan equals the saved
#                          c4/build/plan.json). The only stage that writes to the network. Needs the network container.
#   sh c4/run.sh verify    CHECK, RENDER, then VERIFY (c4/verify.py): C2's and C3's tests, the OVS checks, then
#                          PLAN last (must be empty). Writes nothing to the network except test_policy.sh's
#                          short-lived test devices. Needs the network container.
#   sh c4/run.sh drift     the committed-intent guard, CHECK, RENDER, then DRIFT (c4/drift.py): PLAN's comparison of
#                          the COMMITTED intent with the live network, under the header "DRIFT". Report only: writes
#                          nothing to the network and no plan.json. Needs the network container.
#
# Environment (set by c4/pipeline.sh):
#   INTENT        intent file, relative to the repo root (default c1/intent/teras-hub.yaml)
#   COMMIT        the Git commit the run comes from (short hash)
#   INTENT_CLEAN  "yes" if c1/intent, c1/yang and INTENT have no uncommitted changes, "no" otherwise
# run.sh prints COMMIT and INTENT_CLEAN on every run. CHECK, RENDER, PLAN and VERIFY only report them; APPLY and
# DRIFT refuse (exit 1, before CHECK) when either is missing, INTENT_CLEAN is not "yes", or INTENT is not the default
# intent (c4/apply.py guard(); design section 2, ADR-004).
#
# Exit codes (the same for every stage and for c4/pipeline.sh):
#   0 = success / no changes      1 = rejected, refused or failed      2 = could not run
#   3 = changes pending (PLAN), drift found (DRIFT), or unexpected objects present (PLAN, DRIFT; APPLY: applied,
#       but unexpected objects remain). CHECK, RENDER and VERIFY never return it.
# Any other code from a stage is reported as 2.
set -u
export PYTHONDONTWRITEBYTECODE=1          # Python must not write __pycache__ into the repo

INTENT=${INTENT:-c1/intent/teras-hub.yaml}
export INTENT                             # plan.py records it in plan.json
BUILD=c4/build

usage() { echo "usage: sh c4/run.sh check|render|plan|verify|drift | sh c4/run.sh apply [--reviewed]" >&2; exit 2; }
finish() {  # finish <exit code>: keep 0-3, report anything else as 2 (could not run)
    case "$1" in
        0|1|2|3) exit "$1" ;;
        *) echo "ERROR: the stage ended with unexpected exit $1; reporting 2 (could not run)"; exit 2 ;;
    esac
}
case "$#:${1:-}:${2:-}" in
    1:*:|2:apply:--reviewed) ;;
    *) usage ;;
esac
if [ ! -f c4/run.sh ] || [ ! -f c1/validate.py ]; then
    echo "ERROR: run this from the repo root (c4/run.sh not found)" >&2
    exit 2
fi

# Stages that write c4/build/ run as one locked unit (c4/lock.py, DaoPhang's M3 answer 5): run.sh starts itself
# again under the lock, so nothing can change c4/build/ between RENDER and PLAN. Busy for 10 s: exit 2.
# APPLY and VERIFY hold it too: APPLY so the plan it applies is the plan it made; VERIFY because test_policy.sh
# briefly adds test devices, and because its PLAN must not run while another stage writes. DRIFT holds it because
# its RENDER writes c4/build/ like PLAN's.
case "$1" in
    render|plan|apply|verify|drift)
        if [ "${C4_LOCK_HELD:-}" != 1 ]; then
            python3 c4/lock.py sh c4/run.sh "$@"
            finish $?
        fi
        ;;
esac

echo "== C4 pipeline: stage $*"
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
    apply)
        python3 c4/apply.py --guard-only || finish $?          # refuse before anything else (design 2)
        sh c4/check.sh "$INTENT" || finish $?
        python3 c4/render.py "$INTENT" "$BUILD" || finish $?
        if [ "${2:-}" = --reviewed ]; then
            python3 c4/apply.py --reviewed "$BUILD"
        else
            python3 c4/apply.py "$BUILD"
        fi
        finish $?
        ;;
    verify)
        sh c4/check.sh "$INTENT" || finish $?
        python3 c4/render.py "$INTENT" "$BUILD" || finish $?
        python3 c4/verify.py "$BUILD"
        finish $?
        ;;
    drift)
        python3 c4/drift.py --guard-only || finish $?          # the committed intent only (design 2, 8)
        sh c4/check.sh "$INTENT" || finish $?
        python3 c4/render.py "$INTENT" "$BUILD" || finish $?
        python3 c4/drift.py "$BUILD"
        finish $?
        ;;
    *)
        usage
        ;;
esac
