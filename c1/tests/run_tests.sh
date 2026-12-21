#!/bin/sh
# C1 schema tests: good intent files must pass validate.py, every bad-*.yaml must fail
# for the rule it targets, and only that rule (we read the errors, not only the exit code).
#
# Run it in the pipeline image, from the repo root (repo can be mounted read-only):
#   docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 sh c1/tests/run_tests.sh
#
# Each bad file has:
#   - one or more lines "# expect: <text>": validate.py's output must contain every text.
#     Before comparing, all runs of whitespace (spaces, newlines) become one space,
#     because our YANG error-messages span two lines.
#   - exactly one line "# errors: N": the output must have exactly N "libyang error lines".
#     A libyang error line is a line that STARTS with "libyang err". libyang 2 and 3 both
#     print each error as one "libyang err : <message> (<data path>)" line; the second line
#     of a two-line error-message and yanglint's "YANGLINT[E]: Failed to parse ..." summary
#     do not start with it, so each error counts once. An extra number means another rule
#     (or a follow-on error) fired too.
#     bad-duplicate-key.yaml has "# errors: 0": validate.py rejects it while reading the YAML,
#     before yanglint runs, so there must be no libyang line at all.
# A bad file passes only if validate.py exits 1, every expect text is found, and the count is N.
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

# 1. Files that must be VALID (exit code 0): the real intent, its copy good.yaml, and each good-*.yaml
#    (M9a: IPv4-only, IoT with IPv6, IPv6 in other text forms).
for f in c1/intent/teras-hub.yaml "$TESTS/good.yaml" "$TESTS"/good-*.yaml; do
    out=$(python3 c1/validate.py "$f" 2>&1); rc=$?      # run the gate, keep output and exit code
    if [ "$rc" -eq 0 ]; then
        ok "$f: accepted (exit 0), as expected"
    else
        bad "$f: must be accepted, but exit $rc"
        show "$out"
    fi
done

# 2. Files that must be INVALID for one named rule (exit 1, every expect text, N error lines).
for f in "$TESTS"/bad-*.yaml; do
    out=$(python3 c1/validate.py "$f" 2>&1); rc=$?
    flat=$(norm "$out")                                  # output on one line, single spaces
    pats=$(sed -n 's/^# expect: //p' "$f")               # the file's expect texts, one per line
    want=$(sed -n 's/^# errors: //p' "$f")               # the file's expected error count
    if [ -z "$pats" ]; then                              # a bad file without expect lines is a broken test
        bad "$f: no '# expect:' line in the file"
        continue
    fi
    case "$want" in                                      # must be one line with digits only
        ''|*[!0-9]*) bad "$f: needs exactly one '# errors: N' line (N = a number)"; continue ;;
    esac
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
    done <<END
$pats
END
    got=$(printf '%s\n' "$out" | grep -c '^libyang err') # number of libyang error lines
    why=""
    [ -z "$missing" ] || why="rejected for the wrong reason; missing:$missing"
    if [ "$got" -ne "$want" ]; then
        [ -z "$why" ] || why="$why; "
        why="${why}expected $want libyang error line(s), got $got (another rule fired, or one is missing)"
    fi
    if [ -z "$why" ]; then
        ok "$f: rejected (exit 1) for the expected rule, $got libyang error line(s) as expected"
    else
        bad "$f: $why"
    fi
    show "$out"                                          # always show why it was rejected
done

echo
echo "PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]                                        # script exit code: 0 only if nothing failed
