#!/bin/sh
# C4 stage 1, CHECK: the C1 gate, then C4's own rules. Runs c1/validate.py (YANG, via yanglint),
# c1/semantic_check.py (rules YANG cannot express), then c4/check_support.py (what the pipeline supports:
# implementation openflow only, design Q7). Stops at the first step that fails.
# Reads only the intent file; needs no network and no credentials, and never touches the network.
#
#   sh c4/check.sh [INTENT]        (default c1/intent/teras-hub.yaml; run from the repo root)
#
# Exit codes (pipeline scheme, see c4/run.sh; the C1 scripts use the same 0/1/2): 0 = intent accepted,
# 1 = intent rejected, 2 = the check could not run (missing file, yanglint not installed, ...).
# A Python crash also exits 1, so a step whose output has a traceback is reported as 2, not as a rejection.
# CHECK never returns 3 (changes pending), which only PLAN and DRIFT use.
set -u
export PYTHONDONTWRITEBYTECODE=1
INTENT=${1:-c1/intent/teras-hub.yaml}

step() {  # step <n> <name> <script>: run one check script on the intent, stop the check if it fails
    echo "-- CHECK $1/3: $2 ($3)"
    out=$(python3 "$3" "$INTENT" 2>&1)
    rc=$?
    [ -z "$out" ] || printf '%s\n' "$out"
    case "$out" in
        *"Traceback (most recent call last)"*)
            echo "CHECK ERROR at step $1/3 ($2): $3 crashed (exit $rc). Reporting 2 (could not run): $INTENT"
            exit 2 ;;
    esac
    if [ "$rc" -ne 0 ]; then
        echo "CHECK FAILED at step $1/3 ($2), exit $rc: $INTENT. Nothing was rendered or applied."
        exit "$rc"
    fi
}

step 1 YANG c1/validate.py
step 2 semantic c1/semantic_check.py
step 3 support c4/check_support.py
echo "CHECK OK: $INTENT"
