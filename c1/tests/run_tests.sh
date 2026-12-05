#!/bin/sh
# C1 schema tests: good intent files must pass validate.py, every bad-*.yaml must fail
# for the rule it targets (we read the error message, not only the exit code).
#
# Run it in the pipeline image, from the repo root (repo can be mounted read-only):
#   docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 sh c1/tests/run_tests.sh
#
# Each bad file has one or more lines "# expect: <text>". The test passes only if validate.py
# exits 1 AND its output contains every expect text. Before comparing, all runs of whitespace
# (spaces, newlines) become one space, because our YANG error-messages span two lines.
# This script writes no files itself; validate.py only uses a temporary file in /tmp.
# Exit code: 0 if every test behaved as expected, 1 otherwise.

TESTS=c1/tests                   # folder with good.yaml and bad-*.yaml
PASS=0
FAIL=0

norm() {  # norm <text>: squeeze every run of whitespace into one space
    printf '%s' "$1" | tr -s '[:space:]' ' '
}

show() {  # show <text>: print validate.py output indented under the PASS/FAIL line
    printf '%s\n' "$1" | sed 's/^/      | /'
}

ok()  { PASS=$((PASS + 1)); echo "PASS  $1"; }   # count and print a passing test
bad() { FAIL=$((FAIL + 1)); echo "FAIL  $1"; }   # count and print a failing test

echo "yanglint: $(yanglint --version)    python: $(python3 --version 2>&1)"
echo

# 1. Files that must be VALID: the real intent and its copy good.yaml (exit code 0).
for f in c1/intent/teras-hub.yaml "$TESTS/good.yaml"; do
    out=$(python3 c1/validate.py "$f" 2>&1); rc=$?      # run the gate, keep output and exit code
    if [ "$rc" -eq 0 ]; then
        ok "$f: accepted (exit 0), as expected"
    else
        bad "$f: must be accepted, but exit $rc"
        show "$out"
    fi
done

# 2. Files that must be INVALID for one named rule (exit code 1 and every expect text).
for f in "$TESTS"/bad-*.yaml; do
    out=$(python3 c1/validate.py "$f" 2>&1); rc=$?
    flat=$(norm "$out")                                  # output on one line, single spaces
    pats=$(sed -n 's/^# expect: //p' "$f")               # the file's expect texts, one per line
    if [ -z "$pats" ]; then                              # a bad file without expect lines is a broken test
        bad "$f: no '# expect:' line in the file"
        continue
    fi
    if [ "$rc" -ne 1 ]; then                             # 0 = accepted, 2 = gate could not run
        bad "$f: must be rejected with exit 1, but exit $rc"
        show "$out"
        continue
    fi
    missing=""
    while IFS= read -r p; do                             # check each expect text in turn
        p=$(norm "$p")
        case "$flat" in
            *"$p"*) ;;                                   # found (quoted: plain text, not a pattern)
            *) missing="$missing [$p]" ;;
        esac
    done <<EOF
$pats
EOF
    if [ -z "$missing" ]; then
        ok "$f: rejected (exit 1) for the expected rule"
    else
        bad "$f: rejected for the wrong reason; missing:$missing"
    fi
    show "$out"                                          # always show why it was rejected
done

echo
echo "PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]                                        # script exit code: 0 only if nothing failed
