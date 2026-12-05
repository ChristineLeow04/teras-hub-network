#!/bin/sh
# Check the YANG module itself (no intent data). Read-only. Exits non-zero if any check fails.
#   1. pyang --strict, with warnings treated as errors (-W error)
#   2. yanglint compiles the module (libyang)
# Run it in the pipeline image, from the repo root:
#   docker run --rm -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 sh c1/lint_yang.sh
MODULE="${1:-c1/yang/teras-hub-intent.yang}"   # optional argument: another module file
FAIL=0

run() {  # run <label> <command...>: print the command, its output and its exit code
    label="$1"; shift
    echo "== $label"
    echo "\$ $*"
    "$@" 2>&1
    rc=$?
    echo "exit=$rc"
    echo
    [ "$rc" -eq 0 ] || FAIL=$((FAIL + 1))
}

run "pyang $(pyang --version | cut -d' ' -f2): strict, warnings are errors" pyang --strict -W error "$MODULE"
run "yanglint $(yanglint --version | cut -d' ' -f2): compile the module" yanglint "$MODULE"

if [ "$FAIL" -eq 0 ]; then echo "RESULT: PASS (0 failed checks)"; else echo "RESULT: FAIL ($FAIL failed checks)"; fi
[ "$FAIL" -eq 0 ]
